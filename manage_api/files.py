"""Файлы кабинета менеджера (BL-58): проверка загрузки по сигнатуре, фото без EXIF, подписанные ссылки.

- Документ: PDF, JPG, PNG, HEIC до 20 МБ. Тип определяется по первым байтам, расширение и MIME клиента не
  учитываются (переименованный файл не пройдёт). На AI-анализатор не отправляется (BL-20).
- Фото: клиент присылает уже обрезанный кадр; сервер перекодирует его Pillow в JPEG — EXIF и геометка не
  переносятся — и кладёт в хранилище под случайным именем. Отдаётся только по подписанной ссылке.
- Ссылка на документ живёт 5 минут, каждая выдача — в `AuditLog` (как в Кабинете).
"""

from __future__ import annotations

import io
import uuid

from django.core import signing
from django.core.files.base import ContentFile
from django.urls import reverse

MAX_DOCUMENT_MB = 20
MAX_PHOTO_MB = 10
DOCUMENT_LINK_SECONDS = 300
PHOTO_LINK_SECONDS = 3600
PHOTO_SIZE = 800
_DOC_SALT = "manage.document.file"
_PHOTO_SALT = "manage.athlete.photo"

MIME = {"pdf": "application/pdf", "jpg": "image/jpeg", "png": "image/png", "heic": "image/heic"}
EXTENSIONS = {"pdf": ("pdf",), "jpg": ("jpg", "jpeg"), "png": ("png",), "heic": ("heic", "heif")}
_HEIC_BRANDS = {b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"mif1", b"msf1", b"heif"}


class UploadError(ValueError):
    pass


def sniff(head: bytes) -> str | None:
    """Тип файла по сигнатуре: pdf / jpg / png / heic, иначе None."""
    if head.startswith(b"%PDF-"):
        return "pdf"
    if head.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if len(head) >= 12 and head[4:8] == b"ftyp" and head[8:12] in _HEIC_BRANDS:
        return "heic"
    return None


def check_document(uploaded) -> str:
    """Проверить загруженный документ; вернуть тип по сигнатуре."""
    size = int(getattr(uploaded, "size", 0) or 0)
    if size <= 0:
        raise UploadError("Файл пустой.")
    if size > MAX_DOCUMENT_MB * 1024 * 1024:
        raise UploadError(f"Файл больше {MAX_DOCUMENT_MB} МБ.")
    uploaded.seek(0)
    kind = sniff(uploaded.read(16))
    uploaded.seek(0)
    if kind is None:
        raise UploadError("Нужен PDF или фото (JPG, PNG, HEIC).")
    return kind


def clean_photo(uploaded) -> ContentFile:
    """Перекодировать фото в JPEG без метаданных, не больше PHOTO_SIZE по стороне."""
    from PIL import Image, ImageOps, UnidentifiedImageError

    size = int(getattr(uploaded, "size", 0) or 0)
    if size <= 0 or size > MAX_PHOTO_MB * 1024 * 1024:
        raise UploadError(f"Фото пустое или больше {MAX_PHOTO_MB} МБ.")
    uploaded.seek(0)
    if sniff(uploaded.read(16)) not in ("jpg", "png"):
        raise UploadError("Нужно фото JPG или PNG.")
    uploaded.seek(0)
    try:
        with Image.open(uploaded) as image:
            image = ImageOps.exif_transpose(image)
            image = image.convert("RGB")
            image.thumbnail((PHOTO_SIZE, PHOTO_SIZE))
            out = io.BytesIO()
            image.save(out, format="JPEG", quality=85, optimize=True)  # без exif=: метаданные не пишутся
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise UploadError("Фото не читается.") from exc
    return ContentFile(out.getvalue(), name=f"{uuid.uuid4().hex}.jpg")


# --- Подписанные ссылки -----------------------------------------------------------------------------------


def document_token(link_id: int, user_id: int) -> str:
    return signing.TimestampSigner(salt=_DOC_SALT).sign(f"{link_id}:{user_id}")


def read_document_token(token: str) -> tuple[int, int]:
    try:
        link_id, user_id = (
            signing.TimestampSigner(salt=_DOC_SALT).unsign(token, max_age=DOCUMENT_LINK_SECONDS).split(":")
        )
        return int(link_id), int(user_id)
    except (signing.BadSignature, ValueError) as exc:
        raise PermissionError("Ссылка недействительна или истекла") from exc


_FILE_SALT = "manage.unbound.file"


def unbound_token(document_id: int, user_id: int) -> str:
    return signing.TimestampSigner(salt=_FILE_SALT).sign(f"{document_id}:{user_id}")


def read_unbound_token(token: str) -> tuple[int, int]:
    try:
        doc_id, user_id = (
            signing.TimestampSigner(salt=_FILE_SALT).unsign(token, max_age=DOCUMENT_LINK_SECONDS).split(":")
        )
        return int(doc_id), int(user_id)
    except (signing.BadSignature, ValueError) as exc:
        raise PermissionError("Ссылка недействительна или истекла") from exc


_SUBMISSION_SALT = "manage.submission.file"


def submission_token(pk: int, user_id: int) -> str:
    return signing.TimestampSigner(salt=_SUBMISSION_SALT).sign(f"{pk}:{user_id}")


def read_submission_token(token: str) -> tuple[int, int]:
    try:
        pk, user_id = (
            signing.TimestampSigner(salt=_SUBMISSION_SALT).unsign(token, max_age=DOCUMENT_LINK_SECONDS).split(":")
        )
        return int(pk), int(user_id)
    except (signing.BadSignature, ValueError) as exc:
        raise PermissionError("Ссылка недействительна или истекла") from exc


def photo_url(athlete) -> str:
    person = athlete.person
    if not (person.photo and person.photo.name):
        return ""
    # имя файла в подписи: новое фото — новая ссылка, старая перестаёт подходить
    token = signing.TimestampSigner(salt=_PHOTO_SALT).sign(f"{athlete.pk}:{person.photo.name}")
    return reverse("manage_api:athlete-photo", args=[athlete.pk]) + f"?t={token}"


def read_photo_token(token: str, athlete) -> bool:
    try:
        value = signing.TimestampSigner(salt=_PHOTO_SALT).unsign(token, max_age=PHOTO_LINK_SECONDS)
    except signing.BadSignature:
        return False
    return value == f"{athlete.pk}:{athlete.person.photo.name}"
