from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from disa_app.lib.account_profiles import sync_profile
from disa_app.models import UserProfile


class ProfileOwnershipTests(TestCase):
    def test_admin_create_and_edit_preserves_link_and_timestamp(self):
        """
        Checks the normal Django admin add and edit forms, then a successful login.
        """
        admin_user = User.objects.create_superuser(username='admin', email='', password=None)
        self.client.force_login(admin_user)
        create = self.client.post(
            reverse('admin:auth_user_add'),
            {
                'username': 'sample-admin-created',
                'password1': 'a-valid-fixture-choice',
                'password2': 'a-valid-fixture-choice',
            },
        )
        self.assertEqual(create.status_code, 302)
        user = User.objects.get(username='sample-admin-created')
        profile = UserProfile.objects.get(user=user)
        profile.old_db_id = 1
        profile.can_delete_doc = True
        profile.save()
        retired = User.objects.create_user(username='retired', email='reused@example.org')
        orphan = sync_profile(retired)
        retired.delete()
        other = User.objects.create_user(username='other', email='reused@example.org')
        separate = sync_profile(other)
        change = self.client.post(
            reverse('admin:auth_user_change', args=[user.pk]),
            {
                'username': user.username,
                'email': other.email,
                'first_name': 'New',
                'last_name': 'Name',
                'is_active': 'on',
                'date_joined_0': '2025-01-01',
                'date_joined_1': '09:00:00',
            },
        )
        self.assertEqual(change.status_code, 302)
        saved = UserProfile.objects.get(user=user)
        self.assertEqual(
            (saved.pk, saved.uu_id, saved.old_db_id, saved.can_delete_doc), (profile.pk, profile.uu_id, 1, True)
        )
        self.assertEqual(saved.email, other.email)
        self.assertIsNone(saved.last_logged_in)
        self.client.force_login(user)
        saved.refresh_from_db()
        self.assertIsNotNone(saved.last_logged_in)
        self.assertTrue(UserProfile.objects.filter(pk=orphan.pk, user__isnull=True).exists())
        self.assertTrue(UserProfile.objects.filter(pk=separate.pk, user=other, last_logged_in=None).exists())

    def test_superuser_setup_and_missing_editor_links(self):
        """
        Checks the command-line superuser and denies editing for absent, duplicate or missing contributors.
        """
        call_command('createsuperuser', username='admin-only', email='admin@example.org', interactive=False, verbosity=0)
        user = User.objects.get(username='admin-only')
        self.client.force_login(user)
        self.assertTrue(UserProfile.objects.filter(user=user, old_db_id=None).exists())
        self.assertEqual(self.client.get(reverse('admin:index')).status_code, 200)
        page = reverse('redesign_citations_url')
        self.assertEqual(self.client.get(page).status_code, 403)
        UserProfile.objects.filter(user=user).update(old_db_id=999999)
        self.assertEqual(self.client.get(page).status_code, 403)
        UserProfile.objects.filter(user=user).update(old_db_id=1)
        UserProfile.objects.create(old_db_id=1)
        self.assertEqual(self.client.get(page).status_code, 403)
        UserProfile.objects.filter(user=user).delete()
        self.assertEqual(self.client.get(page).status_code, 403)
