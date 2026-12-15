"""Генерация OpenAPI-схемы публичного API трансляции."""

LIVE_PREFIX = "/api/live/v1/"


def only_live_api(endpoints, **kwargs):
    """В контракт попадает только публичное API трансляции, а не весь /api/ проекта."""
    return [endpoint for endpoint in endpoints if endpoint[0].startswith(LIVE_PREFIX)]
