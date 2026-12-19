"""Прямые подписанные ссылки на файлы в хранилище (BL-63).

Доступ и журнал проверяет сервер в момент выдачи ссылки; сам файл браузер берёт напрямую из S3, без прокси через
Django (раньше файл шёл через gunicorn 2–3,5 с и занимал синхронный воркер).

- Ссылка действительна не меньше 5 минут. Для кэша браузера она одна и та же внутри пятиминутного окна: подпись
  делается один раз на окно со сроком 10 минут и хранится в кэше до конца окна.
- `inline` и правильный `Content-Type` — для PDF и картинок, которые показывает браузер; остальное (HEIC, старые
  загрузки неизвестного типа) — скачиванием.
- Локальное хранилище (разработка, staging) — `None`: вызывающий отдаёт файл как раньше, через свою ссылку с токеном.
"""

from __future__ import annotations

import hashlib
import mimetypes
import time
from urllib.parse import quote

from django.core.cache import cache

WINDOW_SECONDS = 300
EXPIRE_SECONDS = 2 * WINDOW_SECONDS
INLINE_TYPES = frozenset({"application/pdf", "image/jpeg", "image/png", "image/webp", "image/gif"})


def content_type_for(name: str, content_type: str = "") -> str:
    content_type = (content_type or "").split(";")[0].strip().lower()
    if content_type and content_type != "application/octet-stream":
        return content_type
    guessed, _ = mimetypes.guess_type(name or "")
    return guessed or "application/octet-stream"


def is_inline(content_type: str) -> bool:
    return content_type in INLINE_TYPES


def _is_s3(storage) -> bool:
    try:
        from storages.backends.s3 import S3Storage
    except ImportError:  # pragma: no cover — без django-storages S3 не бывает
        return False
    return isinstance(storage, S3Storage)


def direct_url(fieldfile, *, name: str, content_type: str = "", now: float | None = None) -> str | None:
    """Подписанная ссылка S3 или None для локального хранилища."""
    if not fieldfile or not getattr(fieldfile, "name", ""):
        return None
    storage = fieldfile.storage
    if not _is_s3(storage):
        return None
    content_type = content_type_for(name or fieldfile.name, content_type)
    inline = is_inline(content_type)
    filename = (name or "document").replace('"', "")
    params = {
        "ResponseContentDisposition": f"{'inline' if inline else 'attachment'}; filename*=UTF-8''{quote(filename)}",
        "ResponseContentType": content_type if inline else "application/octet-stream",
        "ResponseCacheControl": f"private, max-age={WINDOW_SECONDS}",
    }
    now = time.time() if now is None else now
    window = int(now // WINDOW_SECONDS)
    digest = hashlib.sha256(repr((fieldfile.name, sorted(params.items()))).encode()).hexdigest()[:32]
    key = f"file_links:{digest}:{window}"
    url = cache.get(key)
    if url is None:
        url = storage.url(fieldfile.name, parameters=params, expire=EXPIRE_SECONDS)
        cache.set(key, url, timeout=max(1, int((window + 1) * WINDOW_SECONDS - now)))
    return url


def link_payload(document, fallback_url: str, expires_in: int) -> dict:
    """Ответ «ссылка на файл»: прямая ссылка S3 или ссылка с токеном через сервер (локальное хранилище).

    `content_type` и `file_name` — для просмотрщика (картинка, PDF или «Скачать»)."""
    name = document.original_name or "document"
    content_type = content_type_for(name, document.mime_type or "")
    url = direct_url(document.file, name=name, content_type=content_type)
    return {
        "url": url or fallback_url,
        "expires_in": WINDOW_SECONDS if url else expires_in,
        "content_type": content_type if is_inline(content_type) else "application/octet-stream",
        "file_name": name,
        "direct": url is not None,
        # та же ссылка через сервер: для pdf.js, если бакет не отдаёт CORS-заголовки
        "fallback_url": fallback_url,
    }


# --- HEIC → JPEG при загрузке -------------------------------------------------------------------------------

HEIC_BRANDS = {b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"mif1", b"msf1", b"heif"}


def is_heic(uploaded) -> bool:
    uploaded.seek(0)
    head = uploaded.read(16)
    uploaded.seek(0)
    return len(head) >= 12 and head[4:8] == b"ftyp" and head[8:12] in HEIC_BRANDS


def heic_to_jpeg(uploaded):
    """HEIC/HEIF (фото с iPhone) → JPEG: браузеры, кроме Safari, HEIC не показывают. Поворот по EXIF применяется,
    метаданные (в том числе геометка) не переносятся. Не HEIC или не читается — None (файл остаётся как есть)."""
    import io

    from django.core.files.uploadedfile import SimpleUploadedFile

    if not is_heic(uploaded):
        return None
    try:
        from PIL import Image, ImageOps
        from pillow_heif import register_heif_opener

        register_heif_opener()
        with Image.open(uploaded) as image:
            image = ImageOps.exif_transpose(image).convert("RGB")
            out = io.BytesIO()
            image.save(out, format="JPEG", quality=90, optimize=True)
    except Exception:  # noqa: BLE001 — повреждённый или неподдерживаемый HEIC: сохраняем исходный файл
        uploaded.seek(0)
        return None
    stem = (getattr(uploaded, "name", "") or "photo").rsplit("/", 1)[-1].rsplit(".", 1)[0] or "photo"
    return SimpleUploadedFile(f"{stem}.jpg", out.getvalue(), content_type="image/jpeg")
