"""Sign in through Django and retain only the username after an unsuccessful attempt."""

import logging

from django.contrib.auth import authenticate, login
from django.views.debug import SafeExceptionReporterFilter
from django.views.decorators.debug import sensitive_variables

log = logging.getLogger(__name__)


class CredentialErrorFilter(SafeExceptionReporterFilter):
    """
    Omits submitted form data and local variables from error reports on pages handling passwords.
    """

    def get_post_parameters(self, request):
        return {}

    def get_traceback_frame_variables(self, request, tb_frame):
        return {}.items()


@sensitive_variables()
def run_authentication(request) -> bool:
    """
    Verifies the submitted credentials and starts the Django session on success.
    Called by: views.user_pass_handler()
    """
    request.session.pop('manual_login_password', None)
    username = request.POST.get('manual_login_username', '')
    user = authenticate(request, username=username, password=request.POST.get('manual_login_password', ''))
    if user is None:
        log.debug('Password login failed.')
        request.session['manual_login_username'] = username
        request.session['manual_login_error'] = True
        return False
    login(request, user)
    log.debug('Password login succeeded. user_id, ``%s``', user.pk)
    request.session.pop('manual_login_username', None)
    request.session.pop('manual_login_error', None)
    return True
