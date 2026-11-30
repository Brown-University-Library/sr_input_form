"""Keep each profile with its Django user and verify the contributor credited for edits."""

from django.contrib.auth.models import User
from django.utils import timezone

from disa_app.lib.ra_identity import AccountProblem
from disa_app.lib.ra_store import contributor_ids
from disa_app.models import UserProfile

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
    UserProfile.objects.filter(user_id=user.pk).update(last_logged_in=timezone.now())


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
    if link is None or UserProfile.objects.filter(old_db_id=link).count() != 1 or not contributor_ids(contributor_id=link):
        raise AccountProblem(REVIEW)
    return int(link)
