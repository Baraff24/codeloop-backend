from django.contrib import admin

from .models import Exercise, Hint, StudentProfile


@admin.register(Exercise)
class ExerciseAdmin(admin.ModelAdmin):
    list_display = ["title", "topic", "kind", "difficulty", "is_active", "published_at"]
    list_filter = ["is_active", "difficulty", "kind", "topic"]
    search_fields = ["title", "topic"]
    actions = None

    def get_readonly_fields(self, request, obj=None):
        if obj and obj.published_at:
            return ("published_at", *Exercise.CONTENT_FIELDS)
        return ("published_at",)

    def has_delete_permission(self, request, obj=None):
        return bool(
            obj and obj.published_at is None and super().has_delete_permission(request, obj)
        )


@admin.register(Hint)
class HintAdmin(admin.ModelAdmin):
    list_display = ["exercise", "order"]
    list_select_related = ["exercise"]
    search_fields = ["exercise__title"]
    actions = None

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "exercise":
            kwargs["queryset"] = Exercise.objects.filter(published_at__isnull=True)
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def has_change_permission(self, request, obj=None):
        return (obj is None or obj.exercise.published_at is None) and super().has_change_permission(
            request, obj
        )

    def has_delete_permission(self, request, obj=None):
        return bool(
            obj
            and obj.exercise.published_at is None
            and super().has_delete_permission(request, obj)
        )


@admin.register(StudentProfile)
class StudentProfileAdmin(admin.ModelAdmin):
    list_display = ["user", "initial_difficulty", "created_at"]
    raw_id_fields = ["user"]
    readonly_fields = ["created_at"]
    search_fields = ["user__username"]
