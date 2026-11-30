from django.contrib import admin

from alerts.models import POAlert
from scoring.admin import ReadOnlyAdmin


@admin.register(POAlert)
class POAlertAdmin(ReadOnlyAdmin):
    """Alerts are created and removed only by sync_alerts (button or send_alerts command), never by hand."""

    list_display = ("student", "program_outcome", "score", "created_at", "emailed_at")
    list_filter = ("program_outcome",)
