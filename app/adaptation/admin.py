from django.contrib import admin

from .models import AdaptationDecision


@admin.register(AdaptationDecision)
class AdaptationDecisionAdmin(admin.ModelAdmin):
    list_display = [
        "event_id",
        "action",
        "response_status",
        "rule_code",
        "policy_version",
        "created_at",
    ]
    list_filter = ["action", "response_status", "rule_code", "policy_version"]
    search_fields = ["event__id"]
    ordering = ["-created_at"]

    def get_readonly_fields(self, request, obj=None):
        return [field.name for field in AdaptationDecision._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
