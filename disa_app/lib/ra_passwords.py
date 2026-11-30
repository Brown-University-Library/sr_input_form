"""Generate suggestions and remember only a digest of the coordinator's latest password."""

import secrets
from dataclasses import asdict
from datetime import timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict

from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.contrib.sessions.backends.db import SessionStore
from django.contrib.sessions.models import Session
from django.core.exceptions import ValidationError
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac
from django.views.decorators.debug import sensitive_variables

from disa_app.lib.ra_accounts import Target
from disa_app.lib.ra_identity import AccountProblem

STALE = 'This preview expired, was replaced, or has already been used. Start a new preview.'


@lru_cache(maxsize=1)
def approved_words():
    """
    Reads the reviewed local selection from the EFF Long Wordlist.
    Called by: suggest()
    """
    return (Path(__file__).with_name('ra_words.txt')).read_text(encoding='ascii').splitlines()


@sensitive_variables()
def suggest(target: Target) -> str:
    """
    Chooses four words and three independent digits and validates the candidate for this person.
    Called by: ra_workflow.password_step()
    """
    user = User(**asdict(target.person))
    words = approved_words()
    for _ in range(20):
        password = secrets.choice(words)
        for _ in range(3):
            password += secrets.choice('0123456789') + secrets.choice(words)
        try:
            validate_password(password, user)
            return password
        except ValidationError:
            continue
    raise AccountProblem('The password validators declined the suggestions. Try again.')


def preview_key(actor_id: int) -> str:
    """
    Names a separate server-side session row shared by all tabs and workers for this coordinator.
    Called by: save_preview(), read_preview(), clear_preview()
    """
    return salted_hmac('ra.preview.row', str(actor_id)).hexdigest()


@sensitive_variables()
def save_preview(actor_id: int, target: Target, password: str) -> str:
    """
    Replaces the previous preview while the account lock is held. The row carries no login credentials.
    Called by: ra_workflow.password_step()
    """
    token = secrets.token_urlsafe(32)
    data = {
        'target': asdict(target),
        'token': token,
        'digest': salted_hmac('ra.choice', token + password).hexdigest() if password else '',
    }
    Session.objects.update_or_create(
        session_key=preview_key(actor_id),
        defaults={'session_data': SessionStore().encode(data), 'expire_date': timezone.now() + timedelta(minutes=10)},
    )
    return token


def read_preview(actor_id: int, token: str) -> Dict[str, Any]:
    """
    Checks the latest unexpired preview before regeneration or acceptance under the account lock.
    Called by: ra_workflow.password_step()
    """
    row = Session.objects.filter(session_key=preview_key(actor_id), expire_date__gt=timezone.now()).first()
    data = row.get_decoded() if row else {}
    stored = data.get('token')
    if not token or not isinstance(stored, str) or not constant_time_compare(stored, token):
        raise AccountProblem(STALE)
    return data


def clear_preview(actor_id: int) -> None:
    """
    Consumes the coordinator's suggestion while other form actions are locked out.
    Called by: ra_workflow.password_step()
    """
    Session.objects.filter(session_key=preview_key(actor_id)).delete()
