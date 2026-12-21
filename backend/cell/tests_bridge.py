from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from rest_framework.authtoken.models import Token

User = get_user_model()


class BridgeTokenCommandTest(TestCase):
    def test_creates_bridge_account_and_reuses_token(self):
        first = StringIO()
        call_command("bridge_token", stdout=first)
        call_command("bridge_token", stdout=StringIO())

        user = User.objects.get(username="sim-bridge")
        self.assertFalse(user.has_usable_password())
        self.assertEqual(Token.objects.filter(user=user).count(), 1)
        self.assertIn(Token.objects.get(user=user).key, first.getvalue())

    def test_reset_issues_new_token(self):
        call_command("bridge_token", stdout=StringIO())
        old = Token.objects.get(user__username="sim-bridge").key
        call_command("bridge_token", "--reset", stdout=StringIO())
        self.assertNotEqual(Token.objects.get(user__username="sim-bridge").key, old)
