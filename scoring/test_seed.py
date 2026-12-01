from decimal import Decimal

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings

from accounts.models import User
from curriculum.models import ProgramOutcome
from grading.models import Grade
from scoring.models import StudentPOScore

STRONG = "Gx7-admin-Long-Passphrase-42"


def snapshot():
    return {
        "users": User.objects.count(),
        "pos": ProgramOutcome.objects.count(),
        "grades": Grade.objects.count(),
        "po_scores": StudentPOScore.objects.count(),
    }


class SeedDemoTests(TestCase):
    def test_seed_is_idempotent(self):
        call_command("seed_demo", verbosity=0)
        first = snapshot()
        call_command("seed_demo", verbosity=0)
        self.assertEqual(first, snapshot())
        self.assertEqual(first["pos"], 11)
        self.assertEqual(first["users"], 5)

    def test_elif_cse311_example_with_2_to_1_weights(self):
        call_command("seed_demo", verbosity=0)
        elif_ = User.objects.get(username="Batuhan")
        # PO1 is fed only by CSE311, PO2 only by CSE311 as well.
        po1 = StudentPOScore.objects.get(student=elif_, program_outcome__number=1)
        po2 = StudentPOScore.objects.get(student=elif_, program_outcome__number=2)
        self.assertEqual(round(po1.score, 1), Decimal("85.0"))
        self.assertEqual(round(po2.score, 1), Decimal("82.9"))

    def test_po5_aggregates_two_courses(self):
        call_command("seed_demo", verbosity=0)
        elif_ = User.objects.get(username="Batuhan")
        po5 = StudentPOScore.objects.get(student=elif_, program_outcome__number=5)
        # CSE321 LO2 = 90 (weight 4), MAT241 LO1 = 78 (weight 3)
        self.assertEqual(round(po5.score, 1), round((Decimal("90") * 4 + Decimal("78") * 3) / 7, 1))


class AdminPasswordTests(TestCase):
    """seed_demo gives the admin login DEMO_ADMIN_PASSWORD; production must set it."""

    def admin_can_log_in_with(self, password):
        return self.client.login(username="admin", password=password)

    @override_settings(DEMO_ADMIN_PASSWORD="", DEMO_ADMIN_PASSWORD_REQUIRED=False)
    def test_development_uses_the_demo_password(self):
        call_command("seed_demo", verbosity=0)
        self.assertTrue(self.admin_can_log_in_with("1234"))

    @override_settings(DEMO_ADMIN_PASSWORD="", DEMO_ADMIN_PASSWORD_REQUIRED=True)
    def test_production_refuses_without_an_admin_password_and_writes_nothing(self):
        with self.assertRaisesMessage(CommandError, "set DEMO_ADMIN_PASSWORD"):
            call_command("seed_demo", verbosity=0)
        self.assertFalse(User.objects.exists())

    @override_settings(DEMO_ADMIN_PASSWORD=STRONG, DEMO_ADMIN_PASSWORD_REQUIRED=True)
    def test_admin_gets_the_strong_password_and_the_others_keep_1234(self):
        call_command("seed_showcase", verbosity=0)
        self.assertTrue(self.admin_can_log_in_with(STRONG))
        self.assertFalse(self.admin_can_log_in_with("1234"))
        for username in ["head", "instructor", "instructor2", "Batuhan"]:
            self.assertTrue(self.client.login(username=username, password="1234"), username)

    @override_settings(DEMO_ADMIN_PASSWORD="admin123", DEMO_ADMIN_PASSWORD_REQUIRED=True)
    def test_a_weak_admin_password_is_refused(self):
        with self.assertRaisesMessage(CommandError, "too weak"):
            call_command("seed_demo", verbosity=0)
