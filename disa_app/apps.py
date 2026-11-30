"""
"apps.py" tells Django when to update a DISA user's profile.

Because 'disa_app' is listed in INSTALLED_APPS, Django looks in this file
when it starts the website or runs a management command. It finds DisaConfig,
loads the models, and then calls ready(). The two connect() calls tell Django
which functions to run later, when something happens to a user account.
Both functions live in disa_app/lib/account_profiles.py.

- When someone successfully signs in, record_login() finds their existing
  profile by their Django user ID and sets last_logged_in to the current time.
- Whenever Django saves a user, it calls superuser_created(). If the user is
  a newly created superuser, for example from the createsuperuser command,
  the function ensures they have a linked profile with their email address.
  It skips users being loaded from a Django data file.

The Add research assistant form creates the assistant's profile when the
coordinator adds the account. It also links that profile to the contributor
who receives credit for the assistant's edits.
"""

from django.apps import AppConfig


class DisaConfig(AppConfig):
    name = 'disa_app'

    def ready(self) -> None:
        """
        Connects the profile handlers after Django loads the user and profile models.
        Called by: Django's Apps.populate()
        """
        from django.contrib.auth.models import User
        from django.contrib.auth.signals import user_logged_in
        from django.db.models.signals import post_save

        from disa_app.lib.account_profiles import record_login, superuser_created

        user_logged_in.connect(record_login, dispatch_uid='disa.profile.login')
        post_save.connect(superuser_created, sender=User, dispatch_uid='disa.profile.superuser')
