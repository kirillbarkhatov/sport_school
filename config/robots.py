"""/robots.txt и /favicon.ico (A5): сканеры и браузеры запрашивают их постоянно, 404 засоряли журнал.

Индексировать нечего: сайт школы работает за входом, а публичные страницы трансляций содержат ФИО участников,
среди них несовершеннолетние (152-ФЗ, скил personal-data). Поисковикам открыта только главная.
"""

from pathlib import Path

from django.conf import settings
from django.http import FileResponse, Http404, HttpResponse
from django.views.decorators.cache import cache_control
from django.views.decorators.http import require_GET

ROBOTS_TXT = "User-agent: *\nAllow: /$\nDisallow: /\n"


@require_GET
@cache_control(public=True, max_age=86400)
def robots_txt(request):
    return HttpResponse(ROBOTS_TXT, content_type="text/plain; charset=utf-8")


@require_GET
@cache_control(public=True, max_age=604800)
def favicon(request):
    path = Path(settings.BASE_DIR) / "static" / "img" / "favicon.ico"
    if not path.is_file():
        raise Http404
    return FileResponse(path.open("rb"), content_type="image/x-icon")
