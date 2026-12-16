"""Админка согласий: тексты загружает суперпользователь, журнал согласий — только чтение."""

from django.contrib import admin

from . import services
from .models import Consent, ConsentText


class SuperuserOnly:
    def has_module_permission(self, request):
        return request.user.is_superuser

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser


@admin.register(ConsentText)
class ConsentTextAdmin(SuperuserOnly, admin.ModelAdmin):
    list_display = ("version", "title", "is_published", "published_at", "created_at")
    readonly_fields = ("sha256", "is_published", "published_at", "created_at", "created_by")
    fields = ("version", "title", "policy_url", "body", "sha256", "is_published", "published_at", "created_by")
    actions = ("publish",)

    def has_add_permission(self, request):
        return request.user.is_superuser

    def has_change_permission(self, request, obj=None):
        # опубликованный текст не правится: изменение — новой версией (иначе согласия потеряют смысл)
        return request.user.is_superuser and (obj is None or obj.published_at is None)

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser and obj is not None and obj.published_at is None

    def save_model(self, request, obj, form, change):
        if not change:
            obj.created_by = request.user
        super().save_model(request, obj, form, change)

    @admin.action(description="Сделать действующей (нужно новое согласие у всех)")
    def publish(self, request, queryset):
        if queryset.count() != 1:
            self.message_user(request, "Выберите одну версию", level="error")
            return
        draft = queryset.get()
        text = services.publish_draft(draft, actor=request.user)
        self.message_user(request, f"Действует версия {text.version}")


@admin.register(Consent)
class ConsentAdmin(SuperuserOnly, admin.ModelAdmin):
    list_display = ("id", "user", "text_version", "health", "distribution", "photo", "given_at", "revoked_at")
    list_filter = ("text_version", "health", "distribution", "photo", "via")
    readonly_fields = [f.name for f in Consent._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
