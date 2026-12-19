"""Загрузка документа представителем и проверка сотрудником (BL-38, экраны К4 и А3).

- Загрузка: файл → `Document` (дубликат по хешу не хранится второй раз), на AI не уходит (BL-20, статус «skipped»).
  Справку можно загрузить только с согласием на сведения о здоровье.
- Проверка: принять (тип можно поправить; для справки и страховки нужен срок) или отклонить с причиной.
  Решение — в `AuditLog`, представителю — сообщение в бот без содержимого документа.
- Просмотр своей загрузки: ссылка на 5 минут, каждая выдача — в журнал.
"""

from __future__ import annotations

import datetime as dt

from django.conf import settings
from django.core import signing
from django.db import transaction
from django.utils import timezone

from access.services import audit
from school import document_status as ds
from school import file_links
from school.document_ingest import DocumentIngestValidationError, ingest_single_document
from school.models import AthleteDocument, Document, DocumentAIAnalysis, DocumentType

from .models import PHOTO, DocumentSubmission, submission_label

SUBMIT_TYPES = ds.SEASON_DOCUMENTS
HEALTH_TYPES = frozenset({DocumentType.MED_CERT})
EXTENSIONS = {"pdf", "jpg", "jpeg", "png", "webp", "heic", "heif"}
MAX_SIZE_MB = 20
MAX_PENDING_PER_USER = 20
FILE_LINK_SECONDS = 300
_SALT = "cabinet.submission.file"

REJECT_REASONS = [
    ("unreadable", "Не читается"),
    ("wrong_child", "Документ другого ребёнка"),
    ("expired", "Срок истёк"),
    ("wrong_document", "Не тот документ"),
]


class SubmissionError(ValueError):
    pass


PHOTO_EXTENSIONS = {"jpg", "jpeg", "png"}
PHOTO_MAX_MB = 10


def submit(*, user, athlete, doc_type: str, uploaded, organization, proposed_valid_until=None) -> DocumentSubmission:
    """Загрузка на проверку: документ сезона или фото спортсмена (`PHOTO`). Срок — подсказка сотруднику."""
    if doc_type not in SUBMIT_TYPES and doc_type != PHOTO:
        raise SubmissionError("Этот тип документа через Кабинет не загружается.")
    photo = doc_type == PHOTO
    pending = DocumentSubmission.objects.filter(submitted_by=user, status=DocumentSubmission.Status.PENDING)
    if pending.count() >= MAX_PENDING_PER_USER:
        raise SubmissionError("Слишком много документов ждут проверки — дождитесь решения по ним.")
    if not photo:
        uploaded = file_links.heic_to_jpeg(uploaded) or uploaded  # BL-63: HEIC → JPEG
    try:
        result = ingest_single_document(
            file_obj=uploaded,
            original_name=getattr(uploaded, "name", "") or "",
            mime_type=getattr(uploaded, "content_type", "") or "",
            size=int(getattr(uploaded, "size", 0) or 0),
            uploaded_by=user,
            source="cabinet",
            source_meta={"athlete_id": athlete.pk},
            enqueue_analysis=False,
            deduplicate=True,
            allowed_extensions=PHOTO_EXTENSIONS if photo else EXTENSIONS,
            max_size_mb=PHOTO_MAX_MB if photo else MAX_SIZE_MB,
        )
    except DocumentIngestValidationError as exc:
        code = str(exc).split(":")[0]
        messages = {
            "unsupported_extension": "Нужно фото JPG или PNG." if photo else "Нужен PDF или фото (JPG, PNG, HEIC).",
            "empty_file": "Файл пустой.",
            "file_too_large": f"Файл больше {PHOTO_MAX_MB if photo else MAX_SIZE_MB} МБ.",
        }
        raise SubmissionError(messages.get(code, "Файл не подходит.")) from exc
    document = Document.objects.get(pk=result.document_id)
    DocumentAIAnalysis.objects.get_or_create(
        document=document,
        defaults={
            "status": DocumentAIAnalysis.Status.SKIPPED,
            "error_message": "Загрузка из Кабинета: без AI (BL-20)",
        },
    )
    existing = DocumentSubmission.objects.filter(
        athlete=athlete, document=document, submitted_by=user, status=DocumentSubmission.Status.PENDING
    ).first()
    if existing:
        return existing
    if doc_type not in ds.DATED:
        proposed_valid_until = None
    submission = DocumentSubmission.objects.create(
        athlete=athlete,
        document=document,
        doc_type=doc_type,
        submitted_by=user,
        proposed_valid_until=proposed_valid_until,
    )
    audit(organization, user, "cabinet_document_submit", "document_submission", submission.pk, doc_type=doc_type)
    return submission


def accept(submission: DocumentSubmission, *, reviewer, doc_type: str, valid_until: dt.date | None, organization):
    if submission.status != DocumentSubmission.Status.PENDING:
        raise SubmissionError("Документ уже проверен.")
    if submission.doc_type == PHOTO:
        return accept_photo(submission, reviewer=reviewer, organization=organization)
    if doc_type not in SUBMIT_TYPES:
        raise SubmissionError("Неизвестный тип документа.")
    if doc_type in ds.DATED and valid_until is None:
        raise SubmissionError("Укажите срок действия.")
    today = timezone.localdate()
    with transaction.atomic():
        link, _ = AthleteDocument.objects.get_or_create(
            athlete=submission.athlete, document=submission.document, defaults={"doc_type": doc_type}
        )
        actual = valid_until is None or valid_until >= today
        if actual:
            AthleteDocument.objects.filter(athlete=submission.athlete, doc_type=doc_type, is_actual=True).exclude(
                pk=link.pk
            ).update(is_actual=False)
        link.doc_type = doc_type
        link.valid_until = valid_until if doc_type in ds.DATED else None
        link.is_actual = actual
        link.needs_valid_until_clarification = False
        link.save(update_fields=["doc_type", "valid_until", "is_actual", "needs_valid_until_clarification"])
        submission.status = DocumentSubmission.Status.ACCEPTED
        submission.doc_type = doc_type
        submission.athlete_document = link
        submission.reviewed_by = reviewer
        submission.reviewed_at = timezone.now()
        submission.save(update_fields=["status", "doc_type", "athlete_document", "reviewed_by", "reviewed_at"])
        audit(organization, reviewer, "document_submission_accept", "document_submission", submission.pk)
        _notify_on_commit(submission)
    return submission


def accept_photo(submission: DocumentSubmission, *, reviewer, organization):
    """Фото спортсмена (BL-54): перекодировать без EXIF и геометки и поставить в карточку человека."""
    from manage_api.files import UploadError, clean_photo

    try:
        with submission.document.file.open("rb") as fh:
            content = clean_photo(_Sized(fh, submission.document.size))
    except (UploadError, OSError) as exc:
        raise SubmissionError("Фото не читается — отклоните с причиной «Не читается».") from exc
    with transaction.atomic():
        person = submission.athlete.person
        person.photo.save(content.name, content, save=False)
        person.save(update_fields=["photo"])
        submission.status = DocumentSubmission.Status.ACCEPTED
        submission.reviewed_by = reviewer
        submission.reviewed_at = timezone.now()
        submission.save(update_fields=["status", "reviewed_by", "reviewed_at"])
        audit(organization, reviewer, "document_submission_accept", "document_submission", submission.pk, photo=True)
        _notify_on_commit(submission)
    return submission


class _Sized:
    """Файл хранилища с размером — как загруженный файл для `clean_photo`."""

    def __init__(self, fh, size: int):
        self._fh, self.size = fh, size

    def read(self, *args):
        return self._fh.read(*args)

    def seek(self, *args):
        return self._fh.seek(*args)

    def tell(self):
        return self._fh.tell()


def reject(submission: DocumentSubmission, *, reviewer, reason: str, organization):
    if submission.status != DocumentSubmission.Status.PENDING:
        raise SubmissionError("Документ уже проверен.")
    reason = dict(REJECT_REASONS).get(reason, reason).strip()[:200]
    if not reason:
        raise SubmissionError("Укажите причину.")
    with transaction.atomic():
        submission.status = DocumentSubmission.Status.REJECTED
        submission.reject_reason = reason
        submission.reviewed_by = reviewer
        submission.reviewed_at = timezone.now()
        submission.save(update_fields=["status", "reject_reason", "reviewed_by", "reviewed_at"])
        audit(organization, reviewer, "document_submission_reject", "document_submission", submission.pk)
        _notify_on_commit(submission)
    return submission


def _notify_on_commit(submission: DocumentSubmission) -> None:
    from .tasks import notify_submission_decision

    organization_id = submission.organization_id
    transaction.on_commit(lambda: notify_submission_decision.delay(submission.pk, organization_id=organization_id))


def decision_text(submission: DocumentSubmission) -> str:
    """Сообщение представителю: тип документа и имя ребёнка, без содержимого и диагнозов."""
    child = submission.athlete.person.name or "ребёнка"
    label = submission_label(submission.doc_type)
    if submission.status == DocumentSubmission.Status.ACCEPTED and submission.doc_type == PHOTO:
        return f"✅ Фото ({child}) принято и появилось в карточке."
    if submission.status == DocumentSubmission.Status.ACCEPTED:
        until = submission.athlete_document.valid_until if submission.athlete_document else None
        tail = f", действует до {until:%d.%m.%Y}" if until else ""
        return f"✅ Документ «{label}» ({child}) принят{tail}."
    return f"❌ Документ «{label}» ({child}) не принят: {submission.reject_reason}. Загрузите новый в Кабинете."


# --- Ссылка на файл своей загрузки ------------------------------------------------------------------------


def file_token(submission: DocumentSubmission, user) -> str:
    return signing.TimestampSigner(salt=_SALT).sign(f"{submission.pk}:{user.pk}")


def read_file_token(token: str) -> tuple[int, int]:
    """(submission_id, user_id); просроченная или поддельная ссылка — PermissionError."""
    try:
        value = signing.TimestampSigner(salt=_SALT).unsign(token, max_age=FILE_LINK_SECONDS)
        submission_id, user_id = value.split(":")
        return int(submission_id), int(user_id)
    except (signing.BadSignature, ValueError) as exc:
        raise PermissionError("Ссылка недействительна или истекла") from exc


def can_view(submission: DocumentSubmission, scope) -> bool:
    return submission.doc_type not in HEALTH_TYPES or bool(scope and scope.health_files)


def staff_notifications_enabled() -> bool:
    return bool(settings.BOT_TOKEN) and not getattr(settings, "STAGING_MODE", False)


# --- Ссылки на действующий документ и фото спортсмена (BL-53, BL-54) -------------------------------------

_DOC_SALT = "cabinet.athlete.document"
_PHOTO_SALT = "cabinet.athlete.photo"
PHOTO_LINK_SECONDS = 3600


def document_token(link_id: int, user) -> str:
    return signing.TimestampSigner(salt=_DOC_SALT).sign(f"{link_id}:{user.pk}")


def read_document_token(token: str) -> tuple[int, int]:
    try:
        link_id, user_id = signing.TimestampSigner(salt=_DOC_SALT).unsign(token, max_age=FILE_LINK_SECONDS).split(":")
        return int(link_id), int(user_id)
    except (signing.BadSignature, ValueError) as exc:
        raise PermissionError("Ссылка недействительна или истекла") from exc


def photo_key(name: str) -> str:
    """Короткий отпечаток имени файла фото: новое фото — новая ссылка (в адресе нет `/` из пути)."""
    import hashlib

    return hashlib.sha256(name.encode()).hexdigest()[:16]


def photo_token(athlete, user) -> str:
    return signing.TimestampSigner(salt=_PHOTO_SALT).sign(
        f"{athlete.pk}:{user.pk}:{photo_key(athlete.person.photo.name)}"
    )


def read_photo_token(token: str) -> tuple[int, int, str]:
    try:
        athlete_id, user_id, name = (
            signing.TimestampSigner(salt=_PHOTO_SALT).unsign(token, max_age=PHOTO_LINK_SECONDS).split(":", 2)
        )
        return int(athlete_id), int(user_id), name
    except (signing.BadSignature, ValueError) as exc:
        raise PermissionError("Ссылка недействительна или истекла") from exc
