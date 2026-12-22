from django.contrib.auth import SESSION_KEY
from django.contrib.auth.models import User
from django.test import Client, TestCase
from django.urls import reverse


class LoginTest(TestCase):
    def test_password_login_and_logout(self) -> None:
        """
        Checks that the login form starts an authenticated session and logout ends it.
        """
        user = User.objects.create_user('reader', password='test-password')
        client = Client(enforce_csrf_checks=True)
        form = client.get(reverse('login_url'))
        self.assertContains(form, 'name="csrfmiddlewaretoken"')

        response = client.post(
            reverse('user_pass_handler_url'),
            {
                'manual_login_username': 'reader',
                'manual_login_password': 'test-password',
                'csrfmiddlewaretoken': client.cookies['csrftoken'].value,
            },
        )
        self.assertRedirects(response, reverse('redesign_citations_url'), fetch_redirect_response=False)
        self.assertEqual(client.session[SESSION_KEY], str(user.pk))

        response = client.get(reverse('logout_url'))
        self.assertRedirects(response, reverse('info_url'), fetch_redirect_response=False)
        self.assertNotIn(SESSION_KEY, client.session)

    def test_login_requires_csrf_token(self) -> None:
        """
        Checks that submitting the form without its token leaves the user signed out.
        """
        client = Client(enforce_csrf_checks=True)
        client.get(reverse('login_url'))
        response = client.post(
            reverse('user_pass_handler_url'),
            {'manual_login_username': 'reader', 'manual_login_password': 'test-password'},
        )
        self.assertContains(response, 'CSRF', status_code=403)
        self.assertNotIn(SESSION_KEY, client.session)
