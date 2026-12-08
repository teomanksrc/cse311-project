from django.contrib import admin

from grading.models import Enrollment, Grade
from scoring.admin import FixedParentsAdmin


@admin.register(Enrollment)
class EnrollmentAdmin(FixedParentsAdmin):
    fixed_parents = ("student", "offering")
    list_display = ("student", "offering")
    list_filter = ("offering",)
    search_fields = ("student__username", "student__first_name", "student__last_name")


@admin.register(Grade)
class GradeAdmin(FixedParentsAdmin):
    fixed_parents = ("enrollment", "assessment")
    list_display = ("enrollment", "assessment", "score")
    list_filter = ("assessment__offering", "assessment")
