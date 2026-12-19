"""OpenAPI-контракт API кабинета менеджера: docs/api/manage-v1.openapi.yaml (скил contract-first).

Генерация: `manage.py manage_schema --file docs/api/manage-v1.openapi.yaml`, типы фронтенда —
`npm run gen:api:manage`. Общие настройки drf-spectacular отданы контракту трансляции, поэтому здесь
они подменяются на время генерации.
"""

from __future__ import annotations

MANAGE_PREFIX = "/api/manage/v1/"

SETTINGS = {
    "TITLE": "Кабинет менеджера клуба — API",
    "VERSION": "1.0.0",
    "DESCRIPTION": (
        "Сессия Django и CSRF (X-CSRFToken). Права — суперпользователь или роль owner/admin/manager. "
        "Данные — только организации адреса; чужой спортсмен — 404. Ответы не кэшируются (no-store)."
    ),
    "PREPROCESSING_HOOKS": ["manage_api.schema.only_manage_api"],
    "ENUM_NAME_OVERRIDES": {
        "DocStatusEnum": "manage_api.serializers.DOC_STATUSES",
        "AttendanceStatusEnum": "manage_api.serializers.ATTENDANCE_STATUSES",
    },
}


def only_manage_api(endpoints, **kwargs):
    return [endpoint for endpoint in endpoints if endpoint[0].startswith(MANAGE_PREFIX)]


def generate() -> dict:
    from drf_spectacular.generators import SchemaGenerator
    from drf_spectacular.plumbing import _load_enum_name_overrides
    from drf_spectacular.settings import patched_settings

    with patched_settings(SETTINGS):
        _load_enum_name_overrides.cache_clear()  # переименования перечислений кэшируются между контрактами
        try:
            return SchemaGenerator().get_schema(request=None, public=True)
        finally:
            _load_enum_name_overrides.cache_clear()
