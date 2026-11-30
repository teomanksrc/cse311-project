from django.contrib import admin

from reporting.models import PerformanceReport


@admin.register(PerformanceReport)
class PerformanceReportAdmin(admin.ModelAdmin):
    """Reports are generated, not written: no adding or editing here. Deleting one is fine (it can be regenerated)."""

    list_display = ("student", "created_by", "created_at", "ai_model")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
