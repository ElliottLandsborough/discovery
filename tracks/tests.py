from django.contrib.auth.models import User
from rest_framework import status
from rest_framework.test import APITestCase


class ApiAuthenticationTests(APITestCase):
    """The API must be closed to anyone who isn't logged in."""

    API_ROOT = '/api/'
    TEST_USER = 'musician'
    CORRECT_PASSWORD = 'correct-password'
    WRONG_PASSWORD = 'wrong-password'

    def test_logged_out_user_is_refused(self):
        response = self.client.get(self.API_ROOT)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_logged_in_user_is_allowed(self):
        user = User.objects.create_user(self.TEST_USER, password=self.CORRECT_PASSWORD)
        self.client.force_authenticate(user)
        response = self.client.get(self.API_ROOT)
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_wrong_password_is_refused(self):
        User.objects.create_user(self.TEST_USER, password=self.CORRECT_PASSWORD)
        self.client.login(username=self.TEST_USER, password=self.WRONG_PASSWORD)
        response = self.client.get(self.API_ROOT)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_correct_password_is_allowed(self):
        User.objects.create_user(self.TEST_USER, password=self.CORRECT_PASSWORD)
        self.client.login(username=self.TEST_USER, password=self.CORRECT_PASSWORD)
        response = self.client.get(self.API_ROOT)
        self.assertEqual(response.status_code, status.HTTP_200_OK)