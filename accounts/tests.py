from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import TestCase

from accounts.models import User

ADD_URL = "/admin/accounts/user/add/"


class StudentNumberRuleTests(TestCase):
    def check(self, role, number):
        User(username="x", role=role, student_number=number).full_clean(exclude=["password"])

    def test_student_needs_a_number(self):
        with self.assertRaisesMessage(ValidationError, "Students need a student number"):
            self.check(User.Role.STUDENT, "")
        self.check(User.Role.STUDENT, "20269999")

    def test_other_roles_have_no_number(self):
        for role in (User.Role.ADMIN, User.Role.HEAD, User.Role.INSTRUCTOR):
            with self.assertRaisesMessage(ValidationError, "Only students have a student number"):
                self.check(role, "20269999")
            self.check(role, "")


class AdminFlagsFollowRoleTests(TestCase):
    def test_flags_follow_the_role_in_both_directions(self):
        user = User.objects.create_user("u", password="x", role=User.Role.ADMIN)
        self.assertTrue(user.is_staff and user.is_superuser)
        user.role = User.Role.HEAD
        user.save()
        user.refresh_from_db()
        self.assertFalse(user.is_staff or user.is_superuser)

    def test_a_non_admin_cannot_be_made_staff_by_hand(self):
        user = User.objects.create_user("u", password="x", role=User.Role.INSTRUCTOR, is_staff=True)
        self.assertFalse(user.is_staff)

    def test_createsuperuser_makes_an_admin(self):
        call_command("createsuperuser", username="root", email="root@example.com", interactive=False)
        user = User.objects.get(username="root")
        self.assertEqual(user.role, User.Role.ADMIN)
        self.assertTrue(user.is_staff and user.is_superuser)


class AdminAddUserTests(TestCase):
    def setUp(self):
        admin = User.objects.create_superuser("admin", password="x", role=User.Role.ADMIN)
        self.client.force_login(admin)

    def add(self, **fields):
        data = {"username": "new", "password1": "a-Long-pass-123", "password2": "a-Long-pass-123"}
        data.update({"usable_password": "true", "first_name": "", "last_name": "", "email": "", "student_number": ""})
        data.update(fields)
        return self.client.post(ADD_URL, data)

    def test_add_page_asks_for_name_and_email(self):
        page = self.client.get(ADD_URL)
        for field in ("first_name", "last_name", "email", "role", "student_number"):
            self.assertContains(page, f'name="{field}"')

    def test_instructor_is_created_in_one_step_with_a_name(self):
        self.add(role=User.Role.INSTRUCTOR, first_name="Leyla", last_name="Ergin", email="leyla@example.com")
        user = User.objects.get(username="new")
        self.assertEqual(
            (user.get_full_name(), user.email, user.student_number), ("Leyla Ergin", "leyla@example.com", None)
        )

    def test_student_without_number_is_rejected(self):
        response = self.add(role=User.Role.STUDENT, first_name="Ada")
        self.assertContains(response, "Students need a student number")
        self.assertFalse(User.objects.filter(username="new").exists())

    def test_instructor_with_number_is_rejected(self):
        response = self.add(role=User.Role.INSTRUCTOR, student_number="20269999")
        self.assertContains(response, "Only students have a student number")
        self.assertFalse(User.objects.filter(username="new").exists())

    def test_no_password_less_option_and_the_new_user_can_log_in(self):
        self.assertNotContains(self.client.get(ADD_URL), 'name="usable_password"')
        self.add(role=User.Role.INSTRUCTOR, usable_password="false")  # ignored: the field no longer exists
        self.assertTrue(User.objects.get(username="new").has_usable_password())
        self.client.logout()
        self.assertTrue(self.client.login(username="new", password="a-Long-pass-123"))

    def test_admin_role_gets_the_admin_site(self):
        self.add(role=User.Role.ADMIN, first_name="Second")
        user = User.objects.get(username="new")
        self.assertTrue(user.is_staff and user.is_superuser)
        self.client.force_login(user)
        self.assertEqual(self.client.get("/admin/").status_code, 200)

    def test_student_with_number_is_created(self):
        self.add(role=User.Role.STUDENT, first_name="Ada", last_name="Lovelace", student_number="20269999")
        self.assertEqual(User.objects.get(username="new").student_number, "20269999")
