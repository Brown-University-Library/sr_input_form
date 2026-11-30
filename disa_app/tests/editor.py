from django.contrib.auth.models import User

from disa_app.lib.account_profiles import sync_profile


def sign_in_editor(client):
    """
    Links a fictional editor to the contributor seeded by the guarded test runner.
    Called by: editor endpoint tests
    """
    user = User.objects.create_user(username='fixture_editor', email='test@example.org')
    profile = sync_profile(user)
    profile.old_db_id = 1
    profile.save(update_fields=['old_db_id'])
    client.force_login(user)
    return user
