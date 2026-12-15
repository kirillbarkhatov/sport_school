"""Оболочка фронтенда трансляции (ADR-0001).

Файлы приложения (JS, CSS, шрифты) раздаёт прокси по /static/live/ с долгим кэшем — имена с хешем.
Здесь отдаётся только index.html для любого пути внутри /live/: без кэша, чтобы новая сборка была видна сразу.
"""

from pathlib import Path

from django.conf import settings
from django.http import HttpResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

_cache: dict[Path, tuple[float, bytes]] = {}


def _index_html() -> bytes | None:
    path = Path(settings.LIVE_FRONTEND_DIR) / "index.html"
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


@require_GET
@never_cache
def live_shell(request):
    content = _index_html()
    if content is None:
        return HttpResponse("Приложение трансляции не собрано.", status=503, content_type="text/plain; charset=utf-8")
    return HttpResponse(content, content_type="text/html; charset=utf-8")
