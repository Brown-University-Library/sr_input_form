"""Keep each profile with its Django user and verify the contributor credited for edits."""

import logging

from django.contrib.auth.models import User
from django.utils import timezone

from disa_app.lib.ra_identity import AccountProblem
from disa_app.lib.ra_store import contributor_ids
from disa_app.models import UserProfile

log = logging.getLogger(__name__)

COORDINATORS = 'RA coordinators'
PASSWORD_RAS = 'Password research assistants'
PENDING = 'Pending research assistants'
REVIEW = 'Ask a developer to verify the account and its contributor link before continuing.'


def sync_profile(user, using='default'):
    """
    Creates or updates only the profile owned by the saved user.
    Called by: AccountAdmin.save_model(), superuser_created(), ra_accounts.create_account()
    """
    profile, _ = UserProfile.objects.using(using).update_or_create(user_id=user.pk, defaults={'email': user.email})
    return profile


def superuser_created(sender, instance, created, raw, using, **kwargs):
    """
    Gives a newly created command-line superuser an admin-only profile.
    Called by: Django's User post_save signal
    """
    if created and not raw and instance.is_superuser:
        sync_profile(instance, using)


def record_login(sender, user, **kwargs):
    """
    Records a successful login on the user's existing profile.
    Called by: Django's user_logged_in signal
    """
    profiles_updated = UserProfile.objects.filter(user_id=user.pk).update(last_logged_in=timezone.now())
    log.debug('Recording last login. user_id, ``%s``, profiles_updated, ``%s``', user.pk, profiles_updated)


def can_coordinate(user) -> bool:
    """
    Checks current access to the coordinator page.
    Called by: views.add_research_assistant(), views.redesign_citations()
    """
    return bool(
        user.is_authenticated and user.is_active and (user.is_superuser or user.groups.filter(name=COORDINATORS).exists())
    )


def editor_contributor(user: User) -> int:
    """
    Requires one existing contributor claimed by exactly one profile.
    Called by: shib_auth.editor_required(), shib_auth.sign_in()
    """
    link = UserProfile.objects.filter(user_id=user.pk).values_list('old_db_id', flat=True).first()
    profile_count = UserProfile.objects.filter(old_db_id=link).count() if link is not None else None
    if link is None or profile_count != 1 or not contributor_ids(contributor_id=link):
        log.debug(
            'Editor contributor check failed. user_id, ``%s``, old_db_id, ``%s``, profile_count, ``%s`` '
            '(if exactly one profile uses this ID, the DISA contributor is missing).',
            user.pk,
            link,
            profile_count,
        )
        raise AccountProblem(REVIEW)
    return int(link)
