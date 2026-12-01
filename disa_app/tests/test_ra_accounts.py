import re
from datetime import timedelta
from typing import Any, Dict
from unittest.mock import Mock, patch

from django.contrib.auth.models import Group, Permission, User
from django.contrib.sessions.models import Session
from django.core import mail
from django.core.management import call_command
from django.test import Client, RequestFactory, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from requests import Timeout
from sqlalchemy import text

from disa_app import settings_app
from disa_app.lib import ra_passwords, ra_store
from disa_app.lib.account_profiles import COORDINATORS, PASSWORD_RAS, PENDING, sync_profile
from disa_app.lib.ra_identity import Person
from disa_app.lib.shib_auth import trusted_attributes
from disa_app.models import UserProfile


def sample_response(email):
    """
    Returns the LDAP API's exact identifier-response shape for a fictional person.
    Called by: Shibboleth onboarding tests
    """
    return {
        'status': {'ok': True, 'outcome': 'unique'},
        'info': {'givenName': 'Sample', 'sn': 'Assistant', 'mail': email, 'AuthId': 'sample-ra-id'},
    }


@override_settings(
    RA_DIRECTORY_URL='https://directory.example.org/api/v1/lookup/',
    RA_DIRECTORY_TOKEN='fictional-test-value',
    RA_LOGIN_URL='https://editor.example.org/login/',
    RA_WELCOME_FROM='welcome@example.org',
    RA_COORDINATOR_EMAIL='coordinator@example.org',
    RA_SHARED_MYSQL=False,
    EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
)
class AccountFormTests(TestCase):
    def setUp(self):
        self.actor = User.objects.create_user(username='coordinator')
        self.actor.groups.add(Group.objects.create(name=COORDINATORS))
        self.client.force_login(self.actor)
        self.url = reverse('add_research_assistant')
        self.email = f'{self._testMethodName}@example.org'
        self.brown = f'{self._testMethodName}@brown.edu'
        self.fields = {'first_name': 'Sample', 'last_name': 'Assistant', 'email': self.email}
        patcher = patch('disa_app.lib.ra_identity.requests.post')
        self.addCleanup(patcher.stop)
        self.lookup = patcher.start()
        self.lookup.return_value = Mock(status_code=200, json=Mock(return_value=sample_response(self.brown)))

    def post(self, action, **fields):
        return self.client.post(self.url, {'action': action, **fields}, secure=True)

    def save_password_account(self):
        review = self.post('password', **self.fields)
        password = review.context['password']
        result = self.post('accept', token=review.context['token'], password=password)
        self.assertContains(result, 'Virtru message')
        return User.objects.get(email=self.email), password

    def check_first_edit(self, user):
        record = self.client.post(
            reverse('data_record_url'),
            {
                'citation_id': 768,
                'date': '',
                'locations': [],
                'national_context': 1,
                'record_type': {'id': 1},
                'transcription': 'Sample first edit',
                'researcher_notes': '',
            },
            content_type='application/json',
        )
        record_id = int(record.json()['redirect'].split('/')[-2])
        with ra_store.legacy_engine(settings_app.DB_URL).connect() as conn:
            credit = conn.execute(
                text('SELECT user_id FROM `5_reference_edits` WHERE reference_id = :id'), id=record_id
            ).scalar()
        self.assertEqual(credit, UserProfile.objects.get(user=user).old_db_id)

    def test_only_coordinators_and_superusers_can_use_form(self):
        """
        Checks coordinator access on HTTP and HTTPS, CSRF and direct access to every action.
        """
        self.assertContains(self.client.get(self.url), 'Add research assistant')
        self.assertContains(self.client.get(self.url, secure=True), 'Add research assistant')
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.actor)
        self.assertEqual(csrf_client.post(self.url, {'action': 'shib'}, secure=True).status_code, 403)
        self.actor.groups.clear()
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.client.post(self.url, {'action': 'shib', 'email': self.brown}).status_code, 403)
        for action in ('password', 'suggest', 'regenerate', 'accept', 'shib', 'create_shib', 'resend'):
            self.assertEqual(self.post(action).status_code, 403)
        self.actor.is_superuser = True
        self.actor.save(update_fields=['is_superuser'])
        self.assertEqual(self.client.get(self.url, secure=True).status_code, 200)
        self.actor.is_active = False
        self.actor.save(update_fields=['is_active'])
        self.assertEqual(self.client.get(self.url, secure=True).status_code, 403)
        self.lookup.assert_not_called()

    def test_shib_lookup_over_https_with_csrf_checks(self):
        """
        Checks the form permits same-origin referrers and a coordinator can submit a Brown email over HTTPS.
        """
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.actor)
        page = client.get(self.url, secure=True)
        self.assertContains(page, '<meta name="referrer" content="same-origin">', html=True)
        review = client.post(
            self.url,
            {'action': 'shib', 'email': self.brown, 'csrfmiddlewaretoken': str(page.context['csrf_token'])},
            secure=True,
            HTTP_ORIGIN='https://testserver',
        )
        self.assertContains(review, 'Create and Notify Shib User')

    @override_settings(ALLOWED_HOSTS=['localhost'], RA_LOGIN_URL='http://localhost:8000/login/')
    def test_password_signup_over_local_http(self):
        """
        Checks a coordinator can create an account over local HTTP with the form's CSRF token.
        """
        client = Client(enforce_csrf_checks=True, HTTP_HOST='localhost:8000')
        client.force_login(self.actor)
        page = client.get(self.url)
        self.assertContains(page, 'Add research assistant')
        fields = {'action': 'password', **self.fields}
        self.assertEqual(client.post(self.url, fields).status_code, 403)
        csrf = str(page.context['csrf_token'])
        preview = client.post(self.url, {**fields, 'csrfmiddlewaretoken': csrf})
        self.assertContains(preview, 'Suggested password')
        chosen = preview.context['password']
        result = client.post(
            self.url,
            {
                'action': 'accept',
                'token': preview.context['token'],
                'password': chosen,
                'csrfmiddlewaretoken': csrf,
            },
        )
        self.assertContains(result, 'http://localhost:8000/login/')
        self.assertTrue(User.objects.get(email=self.email).check_password(chosen))

    @override_settings(RA_LOGIN_URL='http://editor.example.org/login/')
    def test_remote_welcome_link_requires_https(self):
        """
        Checks that a remote HTTP login link stops the form before an account is created.
        """
        self.assertContains(self.post('password', **self.fields), 'Use HTTPS on servers')
        self.assertFalse(User.objects.filter(email=self.email).exists())

    @override_settings(RA_LOGIN_URL='http://127.0.0.1:8000/login/')
    def test_shib_confirm_notify_replay_and_login(self):
        """
        Checks the exact lookup, directory identity, welcome recipients, repeated submission and callback.
        """
        review = self.client.post(self.url, {'action': 'shib', 'email': self.brown})
        self.assertContains(review, 'sample-ra-id@brown.edu')
        self.assertFalse(User.objects.filter(email=self.brown).exists())
        result = self.client.post(self.url, {'action': 'create_shib', 'token': review.context['token']})
        self.assertContains(result, 'mail service accepted')
        self.lookup.assert_called_with(
            'https://directory.example.org/api/v1/lookup/',
            json={'email': self.brown},
            headers={'Authorization': 'Bearer fictional-test-value'},
            timeout=(3, 8),
            allow_redirects=False,
        )
        self.assertEqual(self.lookup.call_count, 2)
        user = User.objects.get(username='sample-ra-id@brown.edu')
        self.assertFalse(user.has_usable_password())
        self.assertEqual(ra_store.contributor_ids(email=self.brown), [UserProfile.objects.get(user=user).old_db_id])
        replay = self.post('create_shib', token=review.context['token'])
        self.assertContains(replay, 'already exists')
        self.assertContains(replay, 'Resend welcome email')
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [self.brown])
        self.assertEqual(mail.outbox[0].cc, ['coordinator@example.org'])
        self.assertIn('Brown Shibboleth Login', mail.outbox[0].body)
        self.assertIn('http://127.0.0.1:8000/login/', mail.outbox[0].body)
        self.client.logout()
        attributes: Dict[str, Any] = {
            'Shib-Session-ID': 'sample-session',
            'Shibboleth-eppn': user.username,
            'Shibboleth-brownNetId': 'sample-net',
            'Shibboleth-mail': self.brown,
        }
        callback = reverse('shib_login_url')
        self.assertEqual(self.client.get(callback, HTTP_SHIBBOLETH_EPPN=user.username).status_code, 403)
        self.assertEqual(self.client.get(reverse('redesign_citations_url'), **attributes).status_code, 302)
        calls = self.lookup.call_count
        response = self.client.get(callback, {'next': 'https://outside.example.org/'}, **attributes)
        self.assertEqual(response['Location'], reverse('redesign_citations_url'))
        self.assertEqual(self.lookup.call_count, calls)
        self.assertEqual(self.client.get(reverse('redesign_citations_url')).status_code, 200)
        self.check_first_edit(user)
        self.client.logout()
        for changes in (
            {'Shibboleth-eppn': 'unknown@brown.edu'},
            {'Shibboleth-mail': ''},
            {'Shib-Session-ID': ''},
            {'Shibboleth-mail': 'changed@brown.edu'},
        ):
            self.assertEqual(self.client.get(callback, **{**attributes, **changes}).status_code, 403)
        user.refresh_from_db()
        self.assertEqual(user.email, self.brown)
        user.is_active = False
        user.save(update_fields=['is_active'])
        self.assertEqual(self.client.get(callback, **attributes).status_code, 403)
        self.assertFalse(User.objects.filter(username='unknown@brown.edu').exists())

    def test_existing_shib_conflicts_or_interrupted_directory_confirmation(self):
        """
        Checks that inactive, incomplete and conflicting accounts and a failed second lookup cannot send a welcome.
        """
        preview = self.post('shib', email=self.brown)
        self.lookup.side_effect = Timeout()
        self.assertContains(self.post('create_shib', token=preview.context['token']), 'unavailable')
        self.lookup.side_effect = None
        user = User.objects.create_user('sample-ra-id@brown.edu', email=self.brown)
        profile = sync_profile(user)
        self.assertContains(self.post('shib', email=self.brown), 'incomplete')
        user.is_active = False
        user.save(update_fields=['is_active'])
        self.assertContains(self.post('shib', email=self.brown), 'inactive')
        user.is_active = True
        user.email = 'other@example.org'
        user.save(update_fields=['is_active', 'email'])
        self.assertContains(self.post('shib', email=self.brown), 'review')
        profile.refresh_from_db()
        self.assertEqual(profile.email, self.brown)
        self.assertFalse(ra_store.contributor_ids(email=self.brown))
        self.assertFalse(mail.outbox)

    def test_dashboard_permissions_and_busy_lock(self):
        """
        Checks the dashboard link, a busy SQLite lock and a permission change after password preview.
        """
        profile = sync_profile(self.actor)
        profile.old_db_id = 1
        profile.save(update_fields=['old_db_id'])
        dashboard = reverse('redesign_citations_url')
        self.assertEqual(self.url, '/editor/research_assistants/add/')
        self.assertContains(self.client.get(dashboard), self.url)
        preview = self.post('password', **self.fields)
        with ra_store.account_lock():
            self.assertContains(
                self.post('accept', token=preview.context['token'], password=preview.context['password']), 'in progress'
            )
        self.actor.groups.clear()
        self.assertNotContains(self.client.get(dashboard), self.url)
        self.assertEqual(
            self.post('accept', token=preview.context['token'], password=preview.context['password']).status_code, 403
        )
        self.assertFalse(User.objects.filter(email=self.email).exists())

    def test_normalized_email_conflict_and_legacy_privilege(self):
        """
        Checks conflicts in the contributor table and an RA with a legacy administrative role.
        """
        user, _ = self.save_password_account()
        with ra_store.legacy_engine(settings_app.DB_URL).begin() as conn:
            conn.execute(text("UPDATE `1_users` SET role='Admin' WHERE email=:email"), email=user.email)
        self.assertNotContains(self.post('password', **self.fields), 'Preview a new password')
        ra_store.insert_contributor(Person('Another', 'Editor', self.email.upper()))
        self.assertContains(self.post('password', **self.fields), 'conflicting')

    @override_settings(DEBUG=True, ALLOWED_HOSTS=['localhost', '127.0.0.1', 'editor.example.org'])
    def test_local_shib_uses_configured_identity_only_on_local_debug_requests(self):
        """
        Checks that only a populated sample on a local debug request replaces the server's Shibboleth attributes.
        """
        sample = {'Shib-Session-ID': 'fictional-local-session'}
        factory = RequestFactory()
        request = factory.get('/shib_login/', HTTP_HOST='localhost', REMOTE_ADDR='127.0.0.1')
        with patch.object(settings_app, 'TEST_META_DCT', {}):
            self.assertIs(trusted_attributes(request), request.META)
        with patch.object(settings_app, 'TEST_META_DCT', sample):
            self.assertIs(trusted_attributes(request), sample)
            local = factory.get('/shib_login/', HTTP_HOST='127.0.0.1:8000', REMOTE_ADDR='127.0.0.1')
            self.assertIs(trusted_attributes(local), sample)
            with override_settings(DEBUG=False):
                self.assertIs(trusted_attributes(request), request.META)
            for host, address in [('localhost', '192.0.2.10'), ('editor.example.org', '127.0.0.1'), ('localhost', '')]:
                remote = factory.get('/shib_login/', HTTP_HOST=host, REMOTE_ADDR=address)
                self.assertIs(trusted_attributes(remote), remote.META)

    def test_directory_failures_create_nothing(self):
        """
        Checks empty, ambiguous, incomplete, malformed, denied and unavailable lookups.
        """
        for payload, message in [
            ({'status': {'ok': True, 'outcome': 'no_match'}, 'info': None}, 'No matching directory email'),
            ({'status': {'ok': True, 'outcome': 'ambiguous'}, 'info': None}, 'More than one'),
            ({'status': {'ok': True, 'outcome': 'unique'}, 'info': {}}, 'incomplete'),
            ([], 'unavailable'),
        ]:
            self.lookup.return_value.json.return_value = payload
            self.assertContains(self.post('shib', email=self.brown), message)
        for key, replacement in [('mail', ''), ('AuthId', None), ('sn', ['one', 'two']), ('mail', 'other@brown.edu')]:
            data = sample_response(self.brown)
            data['info'][key] = replacement
            self.lookup.return_value.json.return_value = data
            self.assertNotContains(self.post('shib', email=self.brown), 'Create and Notify')
        for status in (302, 404, 503):
            self.lookup.return_value.status_code = status
            self.assertContains(self.post('shib', email=self.brown), 'unavailable')
        self.lookup.side_effect = Timeout()
        self.assertContains(self.post('shib', email=self.brown), 'unavailable')
        self.assertFalse(User.objects.filter(email=self.brown).exists())
        self.assertFalse(ra_store.contributor_ids(email=self.brown))
        self.assertFalse(mail.outbox)

    def test_changed_confirmation_and_mail_retry(self):
        """
        Checks directory changes, invalid coordinator mail and an explicit retry after mail failure.
        """
        preview = self.post('shib', email=self.brown)
        original = sample_response(self.brown)
        original['info']['givenName'] = 'Changed'
        self.lookup.return_value.json.return_value = original
        self.assertContains(self.post('create_shib', token=preview.context['token']), 'directory details changed')
        review = self.post('shib', email=self.brown)
        with override_settings(RA_COORDINATOR_EMAIL=''):
            self.assertContains(self.post('create_shib', token=review.context['token']), 'configure')
        self.assertFalse(ra_store.contributor_ids(email=self.brown))
        with patch('disa_app.lib.ra_workflow.EmailMessage.send', side_effect=OSError):
            retry = self.post('create_shib', token=review.context['token'])
        self.assertContains(retry, 'Resend welcome email')
        self.assertTrue(User.objects.get(email=self.brown).is_active)
        self.assertContains(self.post('resend', token=retry.context['token']), 'mail service accepted')
        self.assertEqual(len(mail.outbox), 1)

    def test_password_creation_regeneration_and_first_edit(self):
        """
        Checks that only the accepted password works and the first record edit credits the linked contributor.
        """
        preview = self.post('password', **self.fields)
        self.assertContains(preview, 'Suggested password')
        self.assertIn('no-store', preview['Cache-Control'])
        old = preview.context['password']
        for word in re.split('[0-9]', old):
            self.assertIn(word, ra_passwords.approved_words())
        self.assertRegex(old, r'^[a-z]+(?:[0-9][a-z]+){3}$')
        suggestion = self.post('regenerate', token=preview.context['token'])
        password = suggestion.context['password']
        self.assertNotEqual(password, old)
        self.assertFalse(ra_store.contributor_ids(email=self.email))
        self.assertFalse(User.objects.filter(email=self.email).exists())
        self.assertContains(self.post('accept', token=preview.context['token'], password=old), 'expired')
        self.assertContains(self.post('accept', token=suggestion.context['token'], password=old), 'expired')
        for row in Session.objects.all():
            self.assertNotIn(password, str(row.get_decoded()))
        result = self.post('accept', token=suggestion.context['token'], password=password)
        self.assertContains(result, f'Password: {password}')
        self.assertContains(result, f'To: {self.email}')
        self.assertIn('no-store', result['Cache-Control'])
        self.assertFalse(mail.outbox)
        self.assertContains(self.post('accept', token=suggestion.context['token'], password=password), 'expired')
        user = User.objects.get(email=self.email)
        profile = UserProfile.objects.get(user=user)
        self.assertTrue(user.check_password(password))
        self.assertFalse(user.is_staff or user.is_superuser or profile.can_delete_doc)
        self.assertNotEqual(user.pk, profile.old_db_id)
        self.client.logout()
        handler = reverse('user_pass_handler_url')
        self.client.post(handler, {'manual_login_username': user.username, 'manual_login_password': old})
        self.assertNotIn('manual_login_password', self.client.session)
        self.assertNotContains(self.client.get(reverse('login_url')), old)
        signed_in = self.client.post(handler, {'manual_login_username': user.username, 'manual_login_password': password})
        self.assertEqual(signed_in['Location'], reverse('redesign_citations_url'))
        self.check_first_edit(user)
        self.lookup.assert_not_called()

    def test_password_reset_and_credential_version(self):
        """
        Checks existing details, regeneration, another coordinator resetting first, and replay.
        """
        user, initial = self.save_password_account()
        offer = self.post('password', **{**self.fields, 'first_name': 'Wrong'})
        self.assertContains(offer, 'Preview a new password')
        self.assertContains(offer, 'Sample Assistant')
        review = self.post('suggest', token=offer.context['token'])
        another = self.post('regenerate', token=review.context['token'])
        user.refresh_from_db()
        self.assertTrue(user.check_password(initial))
        other = User.objects.create_superuser(username='other', email='', password=None)
        self.client.force_login(other)
        self.assertContains(
            self.post('accept', token=another.context['token'], password=another.context['password']), 'expired'
        )
        other_offer = self.post('password', **self.fields)
        other_review = self.post('suggest', token=other_offer.context['token'])
        chosen = other_review.context['password']
        self.assertContains(self.post('accept', token=other_review.context['token'], password=chosen), f'Password: {chosen}')
        self.client.force_login(self.actor)
        self.assertContains(
            self.post('accept', token=another.context['token'], password=another.context['password']), 'expired'
        )
        user.refresh_from_db()
        self.assertTrue(user.check_password(chosen))
        self.assertFalse(user.check_password(initial))

    def test_confirmed_legacy_password_user_keeps_original_username(self):
        """
        Checks that explicit membership distinguishes a confirmed password RA with a Brown-style username.
        """
        user, _ = self.save_password_account()
        user.username = 'sample-legacy@brown.edu'
        user.save(update_fields=['username'])
        review = self.post('password', **self.fields)
        self.assertContains(review, 'Preview a new password')
        self.assertContains(review, user.username)
        user.groups.clear()
        self.assertNotContains(self.post('password', **self.fields), 'Preview a new password')

    def test_password_exclusions_and_ambiguous_matches(self):
        """
        Checks staff, coordinators, unmarked and disabled accounts, privilege flags and repeated owners.
        """
        user, _ = self.save_password_account()
        for field in ('is_staff', 'is_superuser'):
            User.objects.filter(pk=user.pk).update(**{field: True})
            self.assertNotContains(self.post('password', **self.fields), 'Preview a new password')
            User.objects.filter(pk=user.pk).update(**{field: False})
        user.groups.add(Group.objects.get(name=COORDINATORS))
        self.assertNotContains(self.post('password', **self.fields), 'Preview a new password')
        user.groups.remove(Group.objects.get(name=COORDINATORS))
        user.user_permissions.add(Permission.objects.first())
        self.assertNotContains(self.post('password', **self.fields), 'Preview a new password')
        user.user_permissions.clear()
        user.groups.clear()
        self.assertNotContains(self.post('password', **self.fields), 'Preview a new password')
        user.groups.add(Group.objects.get(name=PASSWORD_RAS))
        user.is_active = False
        user.save(update_fields=['is_active'])
        self.assertContains(self.post('password', **self.fields), 'inactive')
        user.is_active = True
        user.save(update_fields=['is_active'])
        UserProfile.objects.create(email=' ' + self.email.upper() + ' ')
        self.assertContains(self.post('password', **self.fields), 'verify')
        self.assertEqual(len(ra_store.contributor_ids(email=self.email)), 1)

    def test_pending_resume_and_committed_contributor_review(self):
        """
        Checks recovery on either side of the separate contributor commit.
        """
        review = self.post('password', **self.fields)
        with patch.object(ra_store, 'insert_contributor', side_effect=OSError):
            self.assertContains(
                self.post('accept', token=review.context['token'], password=review.context['password']),
                'could not be confirmed',
            )
        user = User.objects.get(email=self.email)
        self.assertFalse(user.is_active)
        self.assertTrue(user.groups.filter(name=PENDING).exists())
        self.assertFalse(user.has_usable_password())
        resumed = self.post('password', **self.fields)
        self.assertContains(
            self.post('accept', token=resumed.context['token'], password=resumed.context['password']), 'Virtru message'
        )
        user.refresh_from_db()
        self.assertTrue(user.is_active)
        self.assertFalse(user.groups.filter(name=PENDING).exists())
        fields = {**self.fields, 'email': 'interrupted-contributor@example.org'}
        review = self.post('password', **fields)
        with patch.object(UserProfile, 'save', autospec=True, side_effect=fail_link_only):
            self.post('accept', token=review.context['token'], password=review.context['password'])
        self.assertContains(self.post('password', **fields), 'unfinished addition')
        self.assertEqual(len(ra_store.contributor_ids(email=fields['email'])), 1)
        self.assertFalse(User.objects.get(email=fields['email']).is_active)

    def test_new_id_claimed_by_old_profile_rolls_back_legacy_insert(self):
        """
        Checks that an old link cannot acquire a new contributor when SQLite allocates its ID again.
        """
        with ra_store.legacy_engine(settings_app.DB_URL).connect() as conn:
            next_id = conn.execute(text('SELECT MAX(id) + 1 FROM `1_users`')).scalar()
        old_profile = UserProfile.objects.create(old_db_id=next_id)
        preview = self.post('password', **self.fields)
        result = self.post('accept', token=preview.context['token'], password=preview.context['password'])
        self.assertContains(result, 'already appears in a profile or edit')
        self.assertFalse(ra_store.contributor_ids(email=self.email))
        self.assertTrue(UserProfile.objects.filter(pk=old_profile.pk, old_db_id=next_id).exists())
        self.assertFalse(User.objects.get(email=self.email).is_active)

    def test_expiry_collisions_and_validation(self):
        """
        Checks expiration, normalized username collisions and both field limits.
        """
        User.objects.create_user(username='sample_assistant')
        preview = self.post('password', **self.fields)
        self.assertContains(preview, 'sample_assistant_2')
        Session.objects.filter(session_key=ra_passwords.preview_key(self.actor.pk)).update(
            expire_date=timezone.now() - timedelta(seconds=1)
        )
        self.assertContains(
            self.post('accept', token=preview.context['token'], password=preview.context['password']), 'expired'
        )
        self.assertContains(self.post('password', **{**self.fields, 'last_name': 'a' * 60}), '64 characters')
        self.assertNotContains(self.post('password', **{**self.fields, 'email': 'bad'}), 'Suggested password')
        self.assertFalse(User.objects.filter(email=self.email).exists())

    def test_password_reconnects_to_one_unclaimed_contributor(self):
        """
        Checks that a password signup links by email and rolls back if the profile cannot be saved.
        """
        original = ra_store.insert_contributor(Person('Earlier', 'Name', self.email.upper()))
        preview = self.post('password', **self.fields)
        self.assertContains(preview, 'will reconnect')
        with patch.object(UserProfile, 'save', autospec=True, side_effect=fail_link_only):
            self.post('accept', token=preview.context['token'], password=preview.context['password'])
        self.assertFalse(User.objects.filter(email=self.email).exists())
        user, password = self.save_password_account()
        self.assertTrue(user.check_password(password))
        self.assertEqual(UserProfile.objects.get(user=user).old_db_id, original)
        self.assertEqual(ra_store.contributor_ids(email=self.email), [original])

    def test_reconnection_rejects_other_owners_and_duplicates(self):
        """
        Checks a profile using a different email, an unowned profile, a privileged contributor and duplicate email addresses.
        """
        original = ra_store.insert_contributor(Person('Earlier', 'Name', self.email))
        preview = self.post('password', **self.fields)
        owner = User.objects.create_user('another-owner', email='other@example.org')
        claim = UserProfile.objects.create(user=owner, email=owner.email, old_db_id=original)
        self.assertContains(
            self.post('accept', token=preview.context['token'], password=preview.context['password']), 'review'
        )
        owner.delete()
        self.assertContains(self.post('password', **self.fields), 'review')
        claim.delete()
        with ra_store.legacy_engine(settings_app.DB_URL).begin() as conn:
            conn.execute(text("UPDATE `1_users` SET role='Admin' WHERE id=:id"), id=original)
        self.assertContains(self.post('password', **self.fields), 'review')
        with ra_store.legacy_engine(settings_app.DB_URL).begin() as conn:
            conn.execute(text("UPDATE `1_users` SET role='user' WHERE id=:id"), id=original)
        ra_store.insert_contributor(Person('Another', 'Person', self.email.upper()))
        self.assertContains(self.post('password', **self.fields), 'review')
        self.assertFalse(User.objects.filter(email=self.email).exists())

    def test_shib_contributor_changes_between_preview_and_confirmation(self):
        """
        Checks that a new match appearing after a directory preview requires a fresh confirmation.
        """
        preview = self.post('shib', email=self.brown)
        ra_store.insert_contributor(Person('Earlier', 'Name', self.brown))
        self.assertContains(self.post('create_shib', token=preview.context['token']), 'match changed')
        self.assertFalse(User.objects.filter(email=self.brown).exists())
        self.assertFalse(mail.outbox)


original_profile_save = UserProfile.save


def fail_link_only(profile, *args, **kwargs):
    if profile.old_db_id is not None:
        raise RuntimeError('Test interruption')
    return original_profile_save(profile, *args, **kwargs)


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
