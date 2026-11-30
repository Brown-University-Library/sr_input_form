from io import StringIO
from unittest.mock import Mock, patch

from django.contrib.auth.models import Group, User
from django.contrib.sessions.models import Session
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import DatabaseError
from django.test import Client, TransactionTestCase, override_settings
from django.urls import reverse
from sqlalchemy import text

from disa_app import settings_app
from disa_app.lib import ra_accounts, ra_store
from disa_app.lib.account_profiles import COORDINATORS
from disa_app.lib.demo_account_deletion import DELETING
from disa_app.lib.ra_identity import Person
from disa_app.models import UserProfile
from disa_app.tests.test_ra_accounts import sample_response


@override_settings(RA_DEMO_DELETE_ENABLED=True)
class DemoDeletionTests(TransactionTestCase):
    def setUp(self):
        host = patch('disa_app.management.commands.delete_demo_user.socket.gethostname', return_value='dev')
        host.start()
        self.addCleanup(host.stop)
        self.engine = ra_store.legacy_engine(settings_app.DB_URL)
        self.email = f'{self._testMethodName}@example.org'

    def create_ra(self, method):
        username = 'sample-ra-id@brown.edu' if method == 'shib' else ''
        person = Person('Demo', 'Assistant', self.email, username)
        target = ra_accounts.inspect_account(person, method)
        user = ra_accounts.create_account(target, None if method == 'shib' else 'sample-password')
        return user, UserProfile.objects.get(user=user)

    def command(self, user, *flags):
        output = StringIO()
        call_command('delete_demo_user', user.username, *flags, stdout=output)
        return output.getvalue()

    def test_password_account_without_edits(self):
        """
        Checks the preview, cancellation, session cleanup and re-adding a password account with the same email.
        """
        user, profile = self.create_ra('password')
        other = User.objects.create_user('other-demo')
        self.client.force_login(user)
        other_client = Client()
        other_client.force_login(other)
        own_key, other_key = self.client.session.session_key, other_client.session.session_key
        with patch('builtins.input', side_effect=AssertionError):
            self.assertIn('Recorded edits: 0', self.command(user))
        with patch('builtins.input', return_value='different'), self.assertRaisesMessage(CommandError, 'did not match'):
            self.command(user, '--delete')
        self.assertTrue(User.objects.get(pk=user.pk).is_active)
        self.assertFalse(Group.objects.filter(name=DELETING).exists())
        with patch('builtins.input', return_value=user.username):
            self.command(user, '--delete')
        self.assertFalse(User.objects.filter(pk=user.pk).exists())
        self.assertFalse(UserProfile.objects.filter(pk=profile.pk).exists())
        self.assertFalse(Session.objects.filter(pk=own_key).exists())
        self.assertTrue(Session.objects.filter(pk=other_key).exists())
        self.assertEqual(ra_store.contributor_ids(contributor_id=profile.old_db_id), [])
        recreated, _ = self.create_ra('password')
        self.assertEqual(recreated.username, user.username)

    @override_settings(RA_DIRECTORY_URL='https://directory.example.org/api/v1/lookup/', RA_DIRECTORY_TOKEN='sample')
    def test_shib_account_with_history(self):
        """
        Checks the original document, edit and named contributor survive deletion and a second Shibboleth signup.
        """
        self.email = 'sample-ra@brown.edu'
        user, profile = self.create_ra('shib')
        retained_email = self.email.upper()
        with self.engine.begin() as conn:
            conn.execute(
                text("UPDATE `1_users` SET email=:email, role='user' WHERE id=:id"),
                email=retained_email,
                id=profile.old_db_id,
            )
            contributor_query = text('SELECT * FROM `1_users` WHERE id=:id')
            original = tuple(conn.execute(contributor_query, id=profile.old_db_id).fetchone())
            record_ids = [4, 49, 895, 896, 1524]
            conn.execute(
                text(
                    'INSERT INTO `5_reference_edits` (reference_id, user_id, timestamp) VALUES (:record, :id, CURRENT_TIMESTAMP)'
                ),
                [{'record': record_id, 'id': profile.old_db_id} for record_id in record_ids],
            )
        self.assertIn('Recorded edits: 5', self.command(user))
        with patch('builtins.input', return_value=user.username):
            self.command(user, '--delete')
        self.assertFalse(User.objects.filter(pk=user.pk).exists())
        self.assertFalse(UserProfile.objects.filter(pk=profile.pk).exists())
        with self.engine.connect() as conn:
            self.assertEqual(tuple(conn.execute(contributor_query, id=profile.old_db_id).fetchone()), original)
            credits = conn.execute(
                text(
                    'SELECT r.id FROM `4_references` r JOIN `5_reference_edits` e ON e.reference_id=r.id '
                    'WHERE e.user_id=:id ORDER BY r.id'
                ),
                id=profile.old_db_id,
            ).fetchall()
        self.assertEqual([r[0] for r in credits], record_ids)

        coordinator = User.objects.create_user('demo-coordinator')
        coordinator.groups.add(Group.objects.create(name=COORDINATORS))
        self.client.force_login(coordinator)
        form = reverse('add_research_assistant')
        directory = Mock(status_code=200, json=Mock(return_value=sample_response(self.email)))
        with patch('disa_app.lib.ra_identity.requests.post', return_value=directory):
            preview = self.client.post(form, {'action': 'shib', 'email': self.email}, secure=True)
            self.assertContains(preview, 'will reconnect')
            result = self.client.post(form, {'action': 'create_shib', 'token': preview.context['token']}, secure=True)
        self.assertContains(result, 'mail service accepted')
        recreated = User.objects.get(email=self.email)
        self.assertEqual(recreated.username, user.username)
        self.assertNotEqual(recreated.pk, user.pk)
        self.assertFalse(recreated.has_usable_password())
        self.assertEqual(UserProfile.objects.get(user=recreated).old_db_id, profile.old_db_id)
        self.assertEqual(ra_store.contributor_ids(email=self.email), [profile.old_db_id])
        with self.engine.connect() as conn:
            self.assertEqual(tuple(conn.execute(contributor_query, id=profile.old_db_id).fetchone()), original)
        self.client.force_login(recreated)
        sources = self.client.get(reverse('redesign_citations_url'), {'format': 'json'}).json()['user_documents']
        self.assertIn((768, retained_email), [(source['doc']['id'], source['email']) for source in sources])

    def test_protected_accounts_and_databases(self):
        """
        Checks production, disabled deletion, privileged users and a second claim on a contributor.
        """
        user, profile = self.create_ra('password')
        production = patch('disa_app.management.commands.delete_demo_user.socket.gethostname', return_value='production')
        with production, self.assertRaisesMessage(CommandError, 'production'):
            self.command(user, '--delete')
        with self.settings(RA_DEMO_DELETE_ENABLED=False), self.assertRaisesMessage(CommandError, 'disabled'):
            self.command(user, '--delete')
        user.is_staff = True
        user.save()
        with self.assertRaisesMessage(CommandError, 'protects staff'):
            self.command(user, '--delete')
        user.is_staff = False
        user.save()
        UserProfile.objects.create(old_db_id=profile.old_db_id)
        with self.assertRaisesMessage(CommandError, 'shares'):
            self.command(user, '--delete')
        self.assertTrue(User.objects.get(pk=user.pk).is_active)
        self.assertEqual(ra_store.contributor_ids(email=self.email), [profile.old_db_id])

    def test_interrupted_deletion_can_finish(self):
        """
        Checks retry after the contributor change commits but Django cannot finish removing the login.
        """
        user, profile = self.create_ra('password')
        with patch('builtins.input', return_value=user.username):
            with patch.object(User, 'delete', side_effect=DatabaseError), self.assertRaisesMessage(CommandError, 'resume'):
                self.command(user, '--delete')
            self.assertFalse(User.objects.get(pk=user.pk).is_active)
            self.assertTrue(UserProfile.objects.filter(pk=profile.pk).exists())
            self.assertEqual(ra_store.contributor_ids(contributor_id=profile.old_db_id), [])
            self.assertIn('already finished', self.command(user))
            self.command(user, '--delete')
        self.assertFalse(User.objects.filter(pk=user.pk).exists())
        self.assertFalse(UserProfile.objects.filter(pk=profile.pk).exists())

    def test_account_changes_during_confirmation(self):
        """
        Checks that a change made while the operator reviews the preview cancels the deletion.
        """
        user, profile = self.create_ra('password')
        confirm = patch('builtins.input', side_effect=self.grant_staff_access)
        with confirm, self.assertRaisesMessage(CommandError, 'protects staff'):
            self.command(user, '--delete')
        self.assertTrue(User.objects.get(pk=user.pk).is_active)
        self.assertTrue(UserProfile.objects.filter(pk=profile.pk).exists())
        self.assertEqual(ra_store.contributor_ids(email=self.email), [profile.old_db_id])

    def grant_staff_access(self, prompt):
        """
        Promotes the test account just before the command receives confirmation.
        Called by: test_account_changes_during_confirmation()
        """
        user = User.objects.get(email=self.email)
        user.is_staff = True
        user.save(update_fields=['is_staff'])
        return user.username
