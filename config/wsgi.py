"""WSGI-приложение для gunicorn.

Прогрев (BL-61): маршруты и все вьюхи загружаются при старте воркера, а не на первом запросе (иначе первый запрос
после перезапуска ждёт ~4 с). `gunicorn --preload` не используется: `school.apps.ready()` открывает соединения
Redis и брокера Celery, которые после fork разделили бы воркеры.
"""

import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

application = get_wsgi_application()


def _warm_up() -> None:
    from django.urls import get_resolver

    get_resolver().url_patterns  # noqa: B018 — импорт urlconf и модулей вьюх


_warm_up()
