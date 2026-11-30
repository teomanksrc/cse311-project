from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.forms import AdminUserCreationForm

from accounts.models import User


class UserAddForm(AdminUserCreationForm):
    # Django offers "Password-based authentication: Disabled" for users who log in through Single Sign-On or
    # LDAP. This system only has password login, so such a user could never log in: the option is removed.
    usable_password = None


@admin.register(User)
class PoUserAdmin(UserAdmin):
    add_form = UserAddForm
    list_display = ("username", "get_full_name", "role", "student_number", "is_active")
    list_filter = ("role", "is_active")
    search_fields = ("username", "first_name", "last_name", "student_number")
    fieldsets = UserAdmin.fieldsets + (("PO system", {"fields": ("role", "student_number")}),)
    # Set from the role when the user is saved (see User.save), so they are shown but not edited here.
    readonly_fields = ("is_staff", "is_superuser")
    # Name and e-mail on the add page too, so a user is created in one step.
    add_fieldsets = (
        (None, {"classes": ("wide",), "fields": ("username", "password1", "password2")}),
        ("Personal info", {"fields": ("first_name", "last_name", "email")}),
        ("PO system", {"fields": ("role", "student_number")}),
    )
