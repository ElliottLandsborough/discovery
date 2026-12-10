from django.contrib.auth.models import User
from rest_framework import status
from rest_framework.test import APITestCase


class ApiAuthenticationTests(APITestCase):
    """The API must be closed to anyone who isn't logged in."""

    def test_logged_out_user_is_refused(self):
        response = self.client.get('/api/')
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_wrong_password_is_refused(self):
        User.objects.create_user('musician', password='correct-password')
        self.client.login(username='musician', password='wrong-password')
        response = self.client.get('/api/')
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_logged_in_user_is_allowed(self):
        user = User.objects.create_user('musician', password='correct-password')
        self.client.force_authenticate(user)
        response = self.client.get('/api/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)