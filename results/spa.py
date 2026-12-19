"""Оболочка фронтенда трансляции (ADR-0001).

Файлы приложения (JS, CSS, шрифты) раздаёт прокси по /static/live/ с долгим кэшем — имена с хешем.
Здесь отдаётся только index.html для любого пути внутри /live/: без кэша, чтобы новая сборка была видна сразу.
Кабинет (BL-37) — вторая страница той же сборки: cabinet.html для любого пути внутри /cabinet/.
"""

from pathlib import Path

from django.conf import settings
from django.http import HttpResponse
from django.utils.html import escape
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

_cache: dict[Path, tuple[float, bytes]] = {}


def _page_html(name: str) -> bytes | None:
    path = Path(settings.LIVE_FRONTEND_DIR) / name
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return None
    cached = _cache.get(path)
    if cached and cached[0] == mtime:
        return cached[1]
    content = path.read_bytes()
    _cache[path] = (mtime, content)
    return content


def telegram_app_url() -> str:
    """Ссылка на Mini App трансляции без токена: https://t.me/<бот>/<app>; пусто, если бот не задан."""
    bot = (settings.BOT_NAME or "").lstrip("@").strip()
    app = (getattr(settings, "LIVE_TELEGRAM_APP", "") or "").strip()
    return f"https://t.me/{bot}/{app}" if bot and app else ""


def _with_config(content: bytes) -> bytes:
    """Адрес Mini App — в meta tg-app-url: фронтенд строит из него «Открыть в Telegram» (экран 15)."""
    url = telegram_app_url()
    if not url:
        return content
    meta = f'<meta name="tg-app-url" content="{escape(url)}" />'.encode()
    return content.replace(b"</head>", meta + b"</head>", 1)


@require_GET
@never_cache
def live_shell(request):
    content = _page_html("index.html")
    if content is None:
        return HttpResponse("Приложение трансляции не собрано.", status=503, content_type="text/plain; charset=utf-8")
    return HttpResponse(_with_config(content), content_type="text/html; charset=utf-8")


@require_GET
@never_cache
def manage_shell(request):
    """Кабинет менеджера (BL-58): третья страница сборки. Только сотрудникам — политику проверяет
    `users.site_access.SiteAccessMiddleware`; анонимный — на вход. CSRF-cookie для запросов API."""
    from django.middleware.csrf import get_token
    from django.shortcuts import redirect

    from users import site_access

    if not request.user.is_authenticated:
        return redirect("/login/?next=/manage/")
    if not site_access.can_use_site(request.user, getattr(request, "organization", None)):
        return site_access.staff_only_response(request)
    content = _page_html("manage.html")
    if content is None:
        return HttpResponse("Кабинет менеджера не собран.", status=503, content_type="text/plain; charset=utf-8")
    get_token(request)
    response = HttpResponse(content, content_type="text/html; charset=utf-8")
    response["Referrer-Policy"] = "no-referrer"
    return response


@require_GET
@never_cache
def cabinet_shell(request):
    content = _page_html("cabinet.html")
    if content is None:
        return HttpResponse("Кабинет не собран.", status=503, content_type="text/plain; charset=utf-8")
    response = HttpResponse(content, content_type="text/html; charset=utf-8")
    response["Referrer-Policy"] = "no-referrer"
    return response
