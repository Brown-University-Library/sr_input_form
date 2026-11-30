"""Validate the identity and contact details used to add research assistants."""

import re
from dataclasses import dataclass

import requests
from django import forms
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.views.decorators.debug import sensitive_variables


class AccountProblem(Exception):
    """A message the coordinator can act on."""


@dataclass(frozen=True)
class Person:
    first_name: str
    last_name: str
    email: str
    username: str = ''


class DirectoryForm(forms.Form):
    email = forms.EmailField(label='Brown directory email', max_length=120)

    def clean_email(self):
        email = self.cleaned_data['email'].strip().lower()
        if not email.endswith('@brown.edu'):
            raise ValidationError('Enter the primary Brown email address for this Shibboleth login.')
        return email


class PasswordAccountForm(forms.Form):
    first_name = forms.CharField(max_length=64)
    last_name = forms.CharField(max_length=64)
    email = forms.EmailField(max_length=120)

    def clean(self):
        values = super().clean()
        name = ' '.join([values.get('first_name', ''), values.get('last_name', '')])
        if not name.isprintable():
            raise ValidationError('Enter each name on one line using printable characters.')
        if len(name) > 64:
            raise ValidationError('The first and last names together, including the space, must fit in 64 characters.')
        if 'email' in values:
            values['email'] = values['email'].lower()
        return values


SHORT_ID = re.compile(r'[a-zA-Z0-9][a-zA-Z0-9._-]*')
UNAVAILABLE = 'The directory lookup is unavailable. Try again in a few minutes.'


@sensitive_variables()
def directory_person(email: str) -> Person:
    """
    Requests the exact mail match and reads only the fields needed for this account.
    Called by: ra_workflow.shib_step()
    """
    if not settings.RA_DIRECTORY_URL.startswith('https://') or not settings.RA_DIRECTORY_TOKEN:
        raise AccountProblem(UNAVAILABLE)
    try:
        response = requests.post(
            settings.RA_DIRECTORY_URL,
            json={'email': email},
            headers={'Authorization': f'Bearer {settings.RA_DIRECTORY_TOKEN}'},
            timeout=(3, 8),
            allow_redirects=False,
        )
        if response.status_code != 200:
            raise AccountProblem(UNAVAILABLE)
        data = response.json()
    except (requests.RequestException, ValueError):
        raise AccountProblem(UNAVAILABLE) from None
    status = data.get('status') if isinstance(data, dict) else None
    if not isinstance(status, dict) or status.get('ok') is not True:
        raise AccountProblem(UNAVAILABLE)
    if status.get('outcome') == 'no_match':
        raise AccountProblem('No matching directory email. Check the spelling and use the primary Brown address.')
    if status.get('outcome') == 'ambiguous':
        raise AccountProblem('More than one directory record matches. Ask a developer to review the address.')
    if status.get('outcome') != 'unique' or not isinstance(data.get('info'), dict):
        raise AccountProblem(UNAVAILABLE)
    info = data['info']
    fields = [info.get(key) for key in ('givenName', 'sn', 'mail', 'AuthId')]
    if not all(isinstance(value, str) and value.strip() for value in fields):
        raise AccountProblem('The directory record is incomplete. Ask a developer to check the names, mail and AuthID.')
    first, last, mail, short_id = [value.strip() for value in fields]
    username = short_id.lower() + '@brown.edu'
    if mail.lower() != email.lower() or not SHORT_ID.fullmatch(short_id) or len(username) > 150:
        raise AccountProblem('The returned email or AuthID does not match a usable Brown identity. Ask for review.')
    form = PasswordAccountForm({'first_name': first, 'last_name': last, 'email': mail})
    if not form.is_valid():
        raise AccountProblem('The directory name or email does not fit the account fields. Ask for review.')
    return Person(first, last, mail, username)


def welcome_addresses() -> None:
    """
    Checks both configured mailboxes before an account is saved or mail sent.
    Called by: shib_step()
    """
    try:
        validate_email(settings.RA_WELCOME_FROM)
        validate_email(settings.RA_COORDINATOR_EMAIL)
    except ValidationError:
        raise AccountProblem('Ask a developer to configure the welcome sender and coordinator email addresses.') from None
