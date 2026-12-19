"""OpenAPI-контракт API Кабинета: docs/api/cabinet-v1.openapi.yaml (скил contract-first).

Генерация: `manage.py cabinet_schema --file docs/api/cabinet-v1.openapi.yaml`, типы фронтенда —
`npm run gen:api:cabinet`. Общие настройки drf-spectacular отданы контракту трансляции, поэтому здесь
они подменяются на время генерации.
"""

from __future__ import annotations

from drf_spectacular.extensions import OpenApiAuthenticationExtension

CABINET_PREFIX = "/api/cabinet/v1/"

SETTINGS = {
    "TITLE": "Кабинет — API для Telegram Mini App",
    "VERSION": "1.0.0",
    "DESCRIPTION": (
        "Вход по initData Telegram → сессия 30 минут (Authorization: Cabinet <токен>). "
        "Чужой спортсмен — 404. Ответы не кэшируются (no-store)."
    ),
    "PREPROCESSING_HOOKS": ["cabinet.schema.only_cabinet_api"],
    "ENUM_NAME_OVERRIDES": {
        "DocumentChipStatusEnum": "cabinet.serializers.DOC_STATUSES",
        "SubmissionStatusEnum": "cabinet.serializers.SUBMISSION_STATUSES",
        "InvitationStateEnum": "cabinet.serializers.INVITATION_STATES",
        "StateEnum": "cabinet.serializers.STATES",
    },
}


def only_cabinet_api(endpoints, **kwargs):
    return [endpoint for endpoint in endpoints if endpoint[0].startswith(CABINET_PREFIX)]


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


class CabinetAuthScheme(OpenApiAuthenticationExtension):
    target_class = "cabinet.views.CabinetAuthentication"
    name = "cabinetSession"

    def get_security_definition(self, auto_schema):
        return {
            "type": "apiKey",
            "in": "header",
            "name": "Authorization",
            "description": "Cabinet <токен из POST /session/>",
        }
