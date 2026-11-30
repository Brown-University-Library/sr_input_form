"""Use trusted browser sign-in attributes only at the protected callback."""

from functools import partial, wraps
from ipaddress import ip_address

from django.conf import settings
from django.contrib.auth import login
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db.models.functions import Trim
from django.http import HttpResponseForbidden, HttpResponseRedirect
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme

from disa_app import settings_app
from disa_app.lib.account_profiles import PASSWORD_RAS, PENDING, editor_contributor
from disa_app.lib.ra_identity import SHORT_ID, AccountProblem
from disa_app.lib.ra_store import contributor_ids
from disa_app.models import UserProfile


def editor_required(view):
    """
    Requires an active Django session and supplies the verified contributor ID for this request.
    Called by: editor endpoint decorators in views.py
    """
    return wraps(view)(partial(check_editor, view))


def check_editor(view, request, *args, **kwargs):
    """
    Checks the editor session and link before passing the request to the view.
    Called by: editor_required()
    """
    if not request.user.is_authenticated or not request.user.is_active:
        request.session['redirect_url'] = request.path
        return HttpResponseRedirect(reverse('login_url'))
    try:
        request.contributor_id = editor_contributor(request.user)
    except AccountProblem as exc:
        return HttpResponseForbidden(str(exc))
    return view(request, *args, **kwargs)


def trusted_attributes(request):
    """
    Uses a configured sample identity on local debug requests and server variables for all other sign-ins.
    Called by: sign_in()
    """
    sample = settings_app.TEST_META_DCT
    if not settings.DEBUG or not isinstance(sample, dict) or not sample:
        return request.META
    if request.get_host().split(':')[0] in ('localhost', '127.0.0.1'):
        try:
            if ip_address(request.META.get('REMOTE_ADDR', '')).is_loopback:
                return sample
        except ValueError:
            pass
    return request.META


def sign_in(request):
    """
    Looks up the existing active account by ePPN and never changes privilege flags or profile ownership.
    Called by: views.handle_shib_login()
    """
    meta = trusted_attributes(request)
    session_id = meta.get('Shib-Session-ID')
    username = meta.get('Shibboleth-eppn', '')
    netid = meta.get('Shibboleth-brownNetId')
    email = meta.get('Shibboleth-mail')
    if not isinstance(email, str) or not email.strip():
        raise AccountProblem('Brown did not supply a directory email. Contact the coordinator about a password login.')
    if not all(
        isinstance(value, str) and value and not any(c.isspace() or c in ';,' for c in value)
        for value in (session_id, username, netid, email)
    ):
        raise AccountProblem('A complete Brown Shibboleth sign-in is required.')
    try:
        validate_email(email)
    except ValidationError:
        raise AccountProblem('A single directory email is required.') from None
    short_id, _, domain = username.lower().partition('@')
    if domain != 'brown.edu' or not SHORT_ID.fullmatch(short_id):
        raise AccountProblem('A Brown Shibboleth login is required.')
    users = list(User.objects.filter(username__iexact=username)[:2])
    if len(users) != 1 or not users[0].is_active or users[0].username.lower() != username.lower():
        raise AccountProblem('This Brown login has no active editing account. Contact the coordinator.')
    user = users[0]
    if user.has_usable_password() or user.groups.filter(name__in=[PASSWORD_RAS, PENDING]).exists():
        raise AccountProblem('Contact the coordinator to verify the login method for this account.')
    contributor_id = editor_contributor(user)
    if user.email.strip().lower() != email.lower():
        if (
            User.objects.exclude(pk=user.pk).annotate(address=Trim('email')).filter(address__iexact=email).exists()
            or UserProfile.objects.exclude(user=user).annotate(address=Trim('email')).filter(address__iexact=email).exists()
            or any(match != contributor_id for match in contributor_ids(email=email))
        ):
            raise AccountProblem(
                'The directory email conflicts with an existing record. Ask a developer to check the account.'
            )
        raise AccountProblem('Your directory email has changed. Ask the coordinator to verify the account email.')
    login(request, user, backend='django.contrib.auth.backends.ModelBackend')
    previous = request.session.pop('redirect_url', '')
    destination = request.GET.get('next') or previous
    if not url_has_allowed_host_and_scheme(destination, {request.get_host()}, require_https=request.is_secure()):
        destination = reverse('redesign_citations_url')
    return HttpResponseRedirect(destination)
