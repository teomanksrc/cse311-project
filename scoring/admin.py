from django.contrib import admin
from django.urls import reverse

from scoring.models import StudentLOScore, StudentPOScore


class ReadOnlyAdmin(admin.ModelAdmin):
    """Derived data, computed from the grades: shown in the admin site but never added, edited or deleted by hand.

    A hand-edited score would be wrong until the next recompute; to change a score, change the grade.
    """

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        # Not from this model's own pages. But deleting a student or a course in the admin site asks every
        # related row for permission too, and these rows must go with it, so allow it from other pages.
        own_pages = reverse(f"admin:{self.opts.app_label}_{self.opts.model_name}_changelist")
        return not request.path.startswith(own_pages)


class FixedParentsAdmin(admin.ModelAdmin):
    """The links in fixed_parents can be chosen when a row is added, but not changed afterwards.

    The cached scores are recomputed for the student and offering a row belongs to now; moving a grade, an
    enrollment or a weight to another one would leave the old one's scores stale. Delete the row and add a new one.
    """

    fixed_parents = ()

    def get_readonly_fields(self, request, obj=None):
        fields = super().get_readonly_fields(request, obj)
        return (*fields, *self.fixed_parents) if obj else fields


class AllGradesEnteredFilter(admin.SimpleListFilter):
    """Filter on is_incomplete, asked the positive way round (Yes = nothing missing)."""

    title = "all grades entered"
    parameter_name = "all_grades_entered"

    def lookups(self, request, model_admin):
        return [("yes", "Yes"), ("no", "No")]

    def queryset(self, request, queryset):
        if self.value() == "yes":
            return queryset.filter(is_incomplete=False)
        if self.value() == "no":
            return queryset.filter(is_incomplete=True)
        return queryset


class ScoreAdmin(ReadOnlyAdmin):
    """Shared by the two cached score tables."""

    @admin.display(boolean=True, description="All grades entered", ordering="is_incomplete")
    def all_grades_entered(self, obj):
        # Shown the positive way round: a green tick means complete, a red cross means grades are missing.
        return not obj.is_incomplete


@admin.register(StudentLOScore)
class StudentLOScoreAdmin(ScoreAdmin):
    list_display = ("enrollment", "learning_outcome", "score", "all_grades_entered")
    list_filter = (AllGradesEnteredFilter, "learning_outcome__offering")


@admin.register(StudentPOScore)
class StudentPOScoreAdmin(ScoreAdmin):
    list_display = ("student", "program_outcome", "score", "all_grades_entered")
    list_filter = (AllGradesEnteredFilter, "program_outcome")
