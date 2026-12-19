from django.apps import AppConfig


class ManageApiConfig(AppConfig):
    """Кабинет менеджера клуба (BL-58): API /api/manage/v1/ для фронтенда /manage/."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "manage_api"
    verbose_name = "Кабинет менеджера"
