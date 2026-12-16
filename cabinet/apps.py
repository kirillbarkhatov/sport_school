from django.apps import AppConfig


class CabinetConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "cabinet"
    verbose_name = "Кабинет (Mini App)"

    def ready(self):
        from . import schema  # noqa: F401 — расширение схемы для аутентификации Кабинета
