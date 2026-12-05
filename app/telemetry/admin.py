from adaptation.services import AdaptationEngine
from django.contrib import admin, messages

from .models import EventStatus, LearningEvent


@admin.register(LearningEvent)
class LearningEventAdmin(admin.ModelAdmin):
    list_display = [
        "id",
        "session_id",
        "sequence_number",
        "kind",
        "status",
        "processing_failures",
        "received_at",
    ]
    list_filter = ["status", "kind", "source"]
    search_fields = ["id", "session__id"]
    ordering = ["-received_at"]
    actions = ["requeue_failed_events"]

    def get_readonly_fields(self, request, obj=None):
        return [field.name for field in LearningEvent._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_requeue_permission(self, request):
        return request.user.has_perm("telemetry.change_learningevent")

    @admin.action(
        permissions=["requeue"], description="Requeue the selected failed learning events"
    )
    def requeue_failed_events(self, request, queryset):
        failed_ids = queryset.filter(status=EventStatus.FAILED).values_list("pk", flat=True)
        requeued = sum(AdaptationEngine.requeue_failed(event_id) for event_id in list(failed_ids))
        self.message_user(request, f"Requeued {requeued} failed event(s).", messages.SUCCESS)
