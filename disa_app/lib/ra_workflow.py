"""Coordinate previews, acceptance and welcome messages for the research assistant form."""

import logging
from dataclasses import asdict
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib.auth.models import User
from django.core import signing
from django.core.exceptions import ValidationError
from django.core.mail import EmailMessage
from django.core.validators import URLValidator
from django.utils.crypto import constant_time_compare, salted_hmac
from django.views.decorators.debug import sensitive_variables

from disa_app.lib import ra_accounts, ra_passwords
from disa_app.lib.account_profiles import can_coordinate
from disa_app.lib.ra_identity import (
    AccountProblem,
    DirectoryForm,
    PasswordAccountForm,
    Person,
    directory_person,
    welcome_addresses,
)
from disa_app.lib.ra_store import account_lock

log = logging.getLogger(__name__)
LOGIN_TIPS = 'Your list starts empty if you have never edited a record. Clear “Show only your entries” to see all records.'


def login_url() -> str:
    """
    Requires the login link for the intended environment before creating or resetting an account.
    Called by: password_step(), shib_step()
    """
    url = settings.RA_LOGIN_URL
    try:
        local = urlsplit(url).hostname in ('localhost', '127.0.0.1', '::1')
        URLValidator(schemes=['http', 'https'] if local else ['https'])(url)
    except (ValueError, ValidationError):
        raise AccountProblem('Configure the editor login URL. Use HTTPS on servers or HTTP on localhost.') from None
    return url


def audit(actor_id: int, target_id, operation: str, outcome: str) -> None:
    """
    Records the acting user and target IDs without including personal or directory details.
    Called by: password_step(), shib_step(), views.add_research_assistant()
    """
    log.info(
        'RA account operation, actor_id=%s target_id=%s operation=%s outcome=%s', actor_id, target_id, operation, outcome
    )


def require_coordinator(actor_id: int) -> None:
    """
    Rechecks group membership after acquiring the account lock.
    Called by: password_step(), shib_step()
    """
    actor = User.objects.filter(pk=actor_id).first()
    if actor is None or not can_coordinate(actor):
        raise AccountProblem('Coordinator access is required.')


@sensitive_variables()
def password_step(actor_id, action, post):
    """
    Shows the saved person's details and only writes account changes on acceptance of the latest suggestion.
    Called by: views.add_research_assistant()
    """
    url = login_url()
    with account_lock():
        require_coordinator(actor_id)
        if action == 'password':
            form = PasswordAccountForm(post)
            if not form.is_valid():
                return {'password_form': form}
            target = ra_accounts.inspect_account(Person(**form.cleaned_data), 'password')
            if target.action == 'reset':
                token = ra_passwords.save_preview(actor_id, target, '')
                return {'person': target.person, 'stage': 'offer_reset', 'token': token}
        else:
            token = post.get('token', '')
            data = ra_passwords.read_preview(actor_id, token)
            person = Person(**data['target']['person'])
            target = ra_accounts.inspect_account(person, 'password')
            if asdict(target) != data['target'] or target.user_id == actor_id:
                raise AccountProblem(ra_passwords.STALE)
            if action == 'accept':
                password = post.get('password', '')
                digest = salted_hmac('ra.choice', token + password).hexdigest()
                if not password or not constant_time_compare(digest, data['digest']):
                    raise AccountProblem(ra_passwords.STALE)
                if target.action == 'reset':
                    user = ra_accounts.reset_password(target, password)
                else:
                    user = ra_accounts.create_account(target, password)
                ra_passwords.clear_preview(actor_id)
                audit(actor_id, user.pk, target.action, 'saved')
                return {
                    'stage': 'virtru',
                    'person': target.person,
                    'password': password,
                    'login_url': url,
                    'tips': LOGIN_TIPS,
                }
            if (action == 'suggest') != (data['digest'] == ''):
                raise AccountProblem(ra_passwords.STALE)
        password = ra_passwords.suggest(target)
        token = ra_passwords.save_preview(actor_id, target, password)
        return {
            'stage': 'suggestion',
            'person': target.person,
            'password': password,
            'token': token,
            'reset': target.action == 'reset',
            'reconnecting': target.contributor_id is not None,
        }


def shib_ticket(actor_id, action, person, **extra):
    """
    Binds a directory review or explicit mail retry to this coordinator and operation.
    Called by: shib_step()
    """
    return signing.dumps({'actor': actor_id, 'action': action, 'person': asdict(person), **extra}, salt='ra.shib')


def shib_step(actor_id, action, post):
    """
    Repeats the directory lookup before creation and sends mail only after finishing both database writes.
    Called by: views.add_research_assistant()
    """
    url = login_url()
    welcome_addresses()
    data = {}
    if action == 'shib':
        form = DirectoryForm(post, auto_id='shib_%s')
        if not form.is_valid():
            return {'directory_form': form}
        email = form.cleaned_data['email']
    else:
        try:
            data = signing.loads(post.get('token', ''), salt='ra.shib', max_age=900)
        except signing.BadSignature:
            raise AccountProblem('This confirmation expired. Look up the address again.') from None
        if data['actor'] != actor_id or data['action'] != action:
            raise AccountProblem('Look up the address again to review this account.')
        email = data['lookup']
    person = directory_person(email)
    with account_lock():
        require_coordinator(actor_id)
        target = ra_accounts.inspect_account(person, 'shib')
        if data and asdict(person) != data['person']:
            raise AccountProblem('The directory details changed. Look up the email again and review the new details.')
        if target.action in ('existing', 'privileged') and action != 'resend':
            result = {
                'person': target.person,
                'stage': 'existing',
                'message': 'This Shibboleth account already exists and is active.',
            }
            if target.action == 'existing':
                result.update(
                    stage='mail_retry', token=shib_ticket(actor_id, 'resend', person, lookup=email, user_id=target.user_id)
                )
            return result
        if action == 'shib':
            token = shib_ticket(actor_id, 'create_shib', person, lookup=email, contributor_id=target.contributor_id)
            return {
                'person': person,
                'stage': 'shib_review',
                'token': token,
                'reconnecting': target.contributor_id is not None,
            }
        if action == 'resend':
            if target.action != 'existing' or target.user_id != data['user_id']:
                raise AccountProblem('The account changed. Ask a developer to check before sending mail.')
            user_id = target.user_id
        else:
            if data.get('contributor_id') != target.contributor_id:
                raise AccountProblem('The contributor match changed. Look up the email again.')
            user = ra_accounts.create_account(target, None)
            user_id = user.pk
            audit(actor_id, user_id, 'shib_create', 'saved')
    try:
        accepted = (
            EmailMessage(
                'Welcome to Stolen Relations',
                f'Hello {person.first_name},\n\nYour Stolen Relations account is ready. Visit {url} and choose Brown Shibboleth Login.\n\n{LOGIN_TIPS}',
                from_email=settings.RA_WELCOME_FROM,
                to=[person.email],
                cc=[settings.RA_COORDINATOR_EMAIL],
            ).send()
            == 1
        )
    except (OSError, ValueError):
        accepted = False
    audit(actor_id, user_id, action, 'mail_accepted' if accepted else 'mail_unconfirmed')
    if accepted:
        return {
            'stage': 'notified',
            'person': person,
            'message': 'The account is active. The mail service accepted the welcome email.',
        }
    token = shib_ticket(actor_id, 'resend', person, lookup=email, user_id=user_id)
    return {
        'stage': 'mail_retry',
        'person': person,
        'token': token,
        'message': 'The account is active. The mail service did not confirm delivery. Check before resending.',
    }
