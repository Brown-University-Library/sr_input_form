"""Match both stores before creating an RA or changing an explicitly eligible password."""

from contextlib import nullcontext
from dataclasses import asdict, dataclass
from typing import Optional

from django.contrib.auth.models import Group, User
from django.db import transaction
from django.db.models.functions import Trim
from django.utils.text import slugify
from django.views.decorators.debug import sensitive_variables

from disa_app.lib import ra_store
from disa_app.lib.account_profiles import PASSWORD_RAS, PENDING, REVIEW, sync_profile
from disa_app.lib.ra_identity import AccountProblem, Person
from disa_app.models import UserProfile


@dataclass
class Target:
    person: Person
    action: str
    user_id: Optional[int] = None
    version: str = ''
    contributor_id: Optional[int] = None


def available_username(person: Person) -> str:
    """
    Keeps Unicode letters and digits, joins name parts with underscores and numbers collisions.
    Called by: inspect_account()
    """
    parts = [slugify(name, allow_unicode=True).replace('-', '_') for name in (person.first_name, person.last_name)]
    base = '_'.join(filter(None, parts)) or 'research_assistant'
    candidate = base[:150]
    number = 1
    while User.objects.filter(username__iexact=candidate).exists():
        number += 1
        suffix = f'_{number}'
        candidate = base[: 150 - len(suffix)] + suffix
    return candidate


def ordinary(user, profile, allowed_group: str) -> bool:
    """
    Excludes privileged users and people with any additional group membership.
    Called by: inspect_account()
    """
    return not (
        user.is_staff
        or user.is_superuser
        or profile.can_delete_doc
        or user.user_permissions.exists()
        or user.groups.exclude(name=allowed_group).exists()
        or user.groups.filter(permissions__isnull=False).exists()
    )


def inspect_account(person: Person, method: str) -> Target:
    """
    Checks all owners of the normalized email and the directory username before allowing a write.
    Called by: ra_workflow.password_step(), ra_workflow.shib_step()
    """
    email = person.email.strip()
    users = list(User.objects.annotate(address=Trim('email')).filter(address__iexact=email)[:2])
    profiles = list(UserProfile.objects.annotate(address=Trim('email')).filter(address__iexact=email)[:2])
    contributors = ra_store.contributor_ids(email=email)
    if method == 'shib':
        identities = list(User.objects.filter(username__iexact=person.username)[:2])
        if identities != users or any(user.username.lower() != person.username for user in identities):
            raise AccountProblem('An existing username or email needs review. ' + REVIEW)
    if not users and not profiles:
        if method == 'password':
            person = Person(person.first_name, person.last_name, email, available_username(person))
        if not contributors:
            return Target(person, 'create')
        if (
            len(contributors) != 1
            or UserProfile.objects.filter(old_db_id=contributors[0]).exists()
            or ra_store.contributor_ids(email=email, ordinary_only=True) != contributors
        ):
            raise AccountProblem('The matching DISA contributor needs review. ' + REVIEW)
        return Target(person, 'reconnect', contributor_id=contributors[0])
    if len(users) != 1 or len(profiles) != 1 or profiles[0].user != users[0]:
        raise AccountProblem(REVIEW)
    user, profile = users[0], profiles[0]
    if any(address.strip().lower() != email.lower() for address in (user.email, profile.email)):
        raise AccountProblem(REVIEW)
    stored = Person(user.first_name, user.last_name, user.email.strip(), user.username)
    if user.groups.filter(name=PENDING).exists():
        if (
            user.is_active
            or user.has_usable_password()
            or not ordinary(user, profile, PENDING)
            or profile.old_db_id is not None
            or contributors
            or stored.first_name != person.first_name
            or stored.last_name != person.last_name
            or (method == 'password') != ('@' not in stored.username)
        ):
            raise AccountProblem('An unfinished addition needs review. ' + REVIEW)
        return Target(stored, 'resume', user.pk)
    if not user.is_active:
        raise AccountProblem('This account is inactive. ' + REVIEW)
    if (
        profile.old_db_id is None
        or contributors != [profile.old_db_id]
        or UserProfile.objects.filter(old_db_id=profile.old_db_id).count() != 1
    ):
        raise AccountProblem('The existing account has an incomplete or conflicting contributor link. ' + REVIEW)
    if method == 'shib' and not user.has_usable_password() and not user.groups.filter(name=PASSWORD_RAS).exists():
        return Target(stored, 'existing' if ordinary(user, profile, PASSWORD_RAS) else 'privileged', user.pk)
    if (
        method == 'password'
        and user.has_usable_password()
        and user.groups.filter(name=PASSWORD_RAS).exists()
        and ordinary(user, profile, PASSWORD_RAS)
        and ra_store.contributor_ids(email=email, ordinary_only=True) == contributors
    ):
        return Target(stored, 'reset', user.pk, user.get_session_auth_hash())
    raise AccountProblem('This account is outside coordinator password management. ' + REVIEW)


def marker(name: str):
    """
    Refuses to use a provisioning group that grants permissions.
    Called by: create_account()
    """
    group, _ = Group.objects.get_or_create(name=name)
    if group.permissions.exists():
        raise AccountProblem('Ask a developer to remove permissions from the RA account marker group.')
    return group


@sensitive_variables()
def create_account(target: Target, password: Optional[str]):
    """
    Links the new login to a verified existing contributor or to the ID allocated for a new contributor.
    Reconnection writes only to Django, so it can commit or roll back in one transaction.
    Called by: ra_workflow.password_step(), ra_workflow.shib_step()
    """
    person = target.person
    shared = ra_store.shared_table() is not None
    with transaction.atomic() if shared or target.contributor_id is not None else nullcontext():
        if (
            target.contributor_id is not None
            and inspect_account(person, 'password' if password is not None else 'shib') != target
        ):
            raise AccountProblem('The contributor match changed. Start a new preview.')
        with transaction.atomic():
            if password is not None:
                marker(PASSWORD_RAS)
            if target.action == 'resume':
                user = User.objects.select_for_update().get(pk=target.user_id, is_active=False, groups__name=PENDING)
            else:
                user = User(**asdict(person), is_active=False)
                user.set_unusable_password()
                user.save()
                sync_profile(user)
                user.groups.add(marker(PENDING))
        contributor_id = target.contributor_id
        if contributor_id is None:
            contributor_id = ra_store.insert_contributor(person)
        with transaction.atomic():
            user = User.objects.select_for_update().get(pk=user.pk, is_active=False, groups__name=PENDING)
            profile = UserProfile.objects.select_for_update().get(user_id=user.pk)
            if (
                profile.old_db_id is not None
                or UserProfile.objects.filter(old_db_id=contributor_id).exists()
                or not ordinary(user, profile, PENDING)
                or user.email != person.email
                or profile.email != person.email
                or user.username != person.username
                or user.has_usable_password()
            ):
                raise AccountProblem(REVIEW)
            profile.old_db_id = contributor_id
            profile.save(update_fields=['old_db_id'])
            if password is not None:
                user.set_password(password)
                user.groups.add(marker(PASSWORD_RAS))
            user.groups.remove(marker(PENDING))
            user.is_active = True
            user.save(update_fields=['password', 'is_active'])
    return user


@sensitive_variables()
@transaction.atomic
def reset_password(target: Target, password: str):
    """
    Locks the user and verifies reset eligibility and the credential version before replacement.
    Called by: ra_workflow.password_step()
    """
    user = User.objects.select_for_update().get(pk=target.user_id)
    if inspect_account(target.person, 'password') != target:
        raise AccountProblem('The account changed. Start a new preview.')
    user.set_password(password)
    user.save(update_fields=['password'])
    return user
