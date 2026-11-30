"""
Remove a development login while preserving the records and edits credited to its contributor.
"""

from dataclasses import dataclass, replace

from django.contrib.auth import SESSION_KEY
from django.contrib.auth.models import User
from django.contrib.sessions.models import Session
from django.db import transaction
from django.db.models.functions import Trim
from sqlalchemy import text

from disa_app import settings_app
from disa_app.lib import ra_store
from disa_app.lib.account_profiles import COORDINATORS
from disa_app.lib.ra_accounts import marker
from disa_app.lib.ra_identity import AccountProblem
from disa_app.models import UserProfile

DELETING = 'Demo accounts being deleted'
CHANGED = 'The account or its edit history changed. Run the preview again.'


@dataclass(frozen=True)
class DemoAccount:
    username: str
    user_id: int
    profile_id: int
    email: str
    contributor_id: int
    edit_count: int
    started: bool
    contributor_removed: bool


def inspect_account(username: str) -> DemoAccount:
    """
    Finds the exact login and checks who owns its profile, email and contributor ID.
    Called by: delete_demo_user.Command.handle(), delete_account()
    """
    user = User.objects.filter(username=username).first()
    if user is None or user.username != username:
        raise AccountProblem('No account has that exact username.')
    if user.is_staff or user.is_superuser or user.groups.filter(name=COORDINATORS).exists():
        raise AccountProblem('This command protects staff, superusers and RA coordinators.')
    profile = UserProfile.objects.filter(user_id=user.pk).first()
    email = user.email.strip().lower()
    if profile is None or profile.old_db_id is None or not email or profile.email.strip().lower() != email:
        raise AccountProblem('The account needs a linked profile and contributor with matching email addresses.')
    if (
        User.objects.exclude(pk=user.pk).annotate(address=Trim('email')).filter(address__iexact=email).exists()
        or UserProfile.objects.exclude(pk=profile.pk).annotate(address=Trim('email')).filter(address__iexact=email).exists()
        or UserProfile.objects.exclude(pk=profile.pk).filter(old_db_id=profile.old_db_id).exists()
    ):
        raise AccountProblem('Another user or profile shares this email or contributor. Review the records first.')
    started = user.groups.filter(name=DELETING).exists()
    if started and user.is_active:
        raise AccountProblem('An account marked for deletion is active. Review the account first.')
    with ra_store.legacy_engine(settings_app.DB_URL).connect() as conn:
        rows = conn.execute(
            text('SELECT id, email, role FROM `1_users` WHERE id=:id OR LOWER(TRIM(email))=:email LIMIT 2'),
            id=profile.old_db_id,
            email=email,
        ).fetchall()
        edits = conn.execute(
            text('SELECT COUNT(*) FROM `5_reference_edits` WHERE user_id=:id'), id=profile.old_db_id
        ).scalar()
    removed = not rows and started and not edits
    if not removed:
        if len(rows) != 1 or rows[0].id != profile.old_db_id:
            raise AccountProblem(
                'The contributor is missing or the email has more than one owner. Review the records first.'
            )
        address = (rows[0].email or '').strip().lower()
        if address != email or (rows[0].role or '').strip().lower() not in ('', 'user'):
            raise AccountProblem('The contributor has a different email or a privileged role. Review the records first.')
    return DemoAccount(username, user.pk, profile.pk, email, profile.old_db_id, int(edits), started, removed)


def remove_unused_contributor(account: DemoAccount) -> None:
    """
    Removes the matching contributor only while there are still no edits credited to that ID.
    Called by: delete_account()
    """
    sql = (
        'DELETE FROM `1_users` '
        "WHERE id=:id AND LOWER(TRIM(email))=:email AND (role IS NULL OR LOWER(TRIM(role)) IN ('', 'user')) "
        'AND NOT EXISTS (SELECT 1 FROM `5_reference_edits` WHERE user_id=:id)'
    )
    with ra_store.legacy_engine(settings_app.DB_URL).begin() as conn:
        result = conn.execute(text(sql), id=account.contributor_id, email=account.email)
        if result.rowcount != 1:
            raise AccountProblem(CHANGED)


def delete_login(user, profile) -> None:
    """
    Removes the selected user's saved sessions, profile and Django login together.
    Called by: delete_account()
    """
    session_keys = [
        session.pk
        for session in Session.objects.all().iterator()
        if str(session.get_decoded().get(SESSION_KEY)) == str(user.pk)
    ]
    Session.objects.filter(pk__in=session_keys).delete()
    profile.delete()
    user.delete()


def locked_login(preview: DemoAccount):
    """
    Locks the login and profile and verifies that the preview still describes them.
    Called by: delete_account()
    """
    user = User.objects.select_for_update().filter(pk=preview.user_id).first()
    profile = UserProfile.objects.select_for_update().filter(pk=preview.profile_id, user_id=preview.user_id).first()
    if user is None or profile is None or inspect_account(preview.username) != preview:
        raise AccountProblem(CHANGED)
    return user, profile


def delete_account(preview: DemoAccount) -> None:
    """
    Removes the login in one Django transaction when DISA keeps the contributor.
    For an unused contributor, disables the login first so a retry can finish across both databases.
    Called by: delete_demo_user.Command.handle()
    """
    with ra_store.account_lock():
        with transaction.atomic():
            user, profile = locked_login(preview)
            if preview.edit_count or preview.contributor_removed:
                delete_login(user, profile)
                return
            user.groups.add(marker(DELETING))
            user.is_active = False
            user.save(update_fields=['is_active'])
        with transaction.atomic():
            user, profile = locked_login(replace(preview, started=True))
            remove_unused_contributor(preview)
            delete_login(user, profile)
