from django.contrib.auth.models import AbstractUser
from django.contrib.auth.models import UserManager as DjangoUserManager
from django.core.exceptions import ValidationError
from django.db import models


class UserManager(DjangoUserManager):
    def create_superuser(self, username, email=None, password=None, **extra_fields):
        # `manage.py createsuperuser` makes an Admin, not a user with the default role (student).
        extra_fields.setdefault("role", User.Role.ADMIN)
        return super().create_superuser(username, email, password, **extra_fields)


class User(AbstractUser):
    class Role(models.TextChoices):
        ADMIN = "ADMIN", "Admin"
        HEAD = "HEAD", "Department Head"
        INSTRUCTOR = "INSTRUCTOR", "Instructor"
        STUDENT = "STUDENT", "Student"

    role = models.CharField(max_length=12, choices=Role.choices, default=Role.STUDENT)
    student_number = models.CharField(
        max_length=20,
        unique=True,
        null=True,
        blank=True,
        help_text="Required for students; empty for every other role.",
    )

    objects = UserManager()

    def save(self, *args, **kwargs):
        # Access to the admin site follows the role: only the Admin role is staff and superuser.
        # Taking the Admin role away therefore also takes the admin site away.
        self.is_staff = self.is_superuser = self.role == self.Role.ADMIN
        super().save(*args, **kwargs)

    def clean(self):
        # Checked by every form, including the admin site. Not a database CHECK, so that code and tests
        # can still create users directly without a form.
        super().clean()
        if self.student_number == "":
            self.student_number = None
        if self.role == self.Role.STUDENT and not self.student_number:
            raise ValidationError({"student_number": "Students need a student number."})
        if self.role != self.Role.STUDENT and self.student_number:
            raise ValidationError({"student_number": "Only students have a student number; leave it empty."})

    @property
    def is_admin_or_head(self):
        return self.role in (self.Role.ADMIN, self.Role.HEAD)

    @property
    def is_instructor(self):
        return self.role == self.Role.INSTRUCTOR

    @property
    def is_student(self):
        return self.role == self.Role.STUDENT

    def __str__(self):
        return self.get_full_name() or self.username
