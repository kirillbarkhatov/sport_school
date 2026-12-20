"""Импорт папки документов клуба (BL-41): тип по имени файла, спортсмен по ФИО в имени, хеш — без повторной загрузки.

Файлы кладутся в хранилище под отдельный префикс `club-import/` — синхронизация `documents/` при старте их не
трогает. На AI-анализ импортированные документы не уходят: у каждого запись анализа со статусом «skipped»
(решение BL-20 по умолчанию; отправить вручную можно с `force`). Сроки не угадываются — их вводит сотрудник
в реестре сезона (BL-40). Отчёты — только числа, без имён и путей: папка с реальными документами.
"""

from __future__ import annotations

import hashlib
import mimetypes
import re
import unicodedata
import uuid
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import transaction
from django.utils import timezone

from .models import Athlete, AthleteDocument, Document, DocumentAIAnalysis, DocumentType

STORAGE_PREFIX = "club-import"
RETYPE_TO_OMS = (DocumentType.MED_CERT, DocumentType.INSURANCE)
ARCHIVE_MARKERS = ("архив", "archive", "old", "стар")
EXTENSIONS = {".pdf", ".jpg", ".jpeg", ".png", ".heic", ".rtf", ".doc", ".docx"}

# Порядок важен: «полис ОМС» раньше «страх», «свидетельство» раньше «справ».
TYPE_RULES: list[tuple[str, re.Pattern]] = [
    (DocumentType.OMS, re.compile(r"\b(омс|oms|omc)\b|полис\s*о|мед\w*\s*полис")),
    (DocumentType.RUSADA_CERTIFICATE, re.compile(r"русада|rusada")),
    (
        DocumentType.BIRTH_CERTIFICATE,
        re.compile(r"свид|\bсв\s*во\b|\bсор\b|рожд|birth"),
    ),  # «св-во»: дефис уже заменён пробелом
    (DocumentType.PASSPORT, re.compile(r"паспорт|passport")),
    (DocumentType.RANK_BOOK, re.compile(r"книж|разряд")),
    (DocumentType.INSURANCE, re.compile(r"страх|insur|\bнс\b")),
    (DocumentType.MED_CERT, re.compile(r"справ|допуск|мед|med")),
]


def normalize(text: str) -> str:
    # NFC: имена файлов из macOS приходят в NFD («й» — «и» + кратка), сравнение без этого не совпадает (BL-51)
    text = unicodedata.normalize("NFC", text or "").lower().replace("ё", "е")
    return re.sub(r"[_\-.,()\[\]]+", " ", text)


def normalize_name(text: str | None) -> str:
    """Фамилия или имя для сравнения — общий хелпер `people.normalize` (BL-69)."""
    from people.normalize import normalize_name as _normalize_name

    return _normalize_name(text)


def detect_type(filename: str) -> str | None:
    name = normalize(Path(filename).stem)
    for doc_type, pattern in TYPE_RULES:
        if pattern.search(name):
            return doc_type
    return None


def is_archive(relative: Path) -> bool:
    return any(marker in normalize(part) for part in relative.parts[:-1] for marker in ARCHIVE_MARKERS)


@dataclass(frozen=True)
class Candidate:
    athlete_id: int
    surname: str
    name: str


def match_athletes(filename: str, candidates: list[Candidate]) -> list[int]:
    """Спортсмены, чья фамилия есть в имени файла; при однофамильцах — уточнение по имени."""
    tokens = set(normalize(Path(filename).stem).split())
    by_surname = [c for c in candidates if c.surname and normalize(c.surname).strip() in tokens]
    if len(by_surname) <= 1:
        return [c.athlete_id for c in by_surname]
    by_name = [c for c in by_surname if c.name and normalize(c.name).strip() in tokens]
    return [c.athlete_id for c in (by_name or by_surname)]


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


SIGNATURES = ((b"\xff\xd8\xff", ".jpg"), (b"\x89PNG", ".png"), (b"%PDF", ".pdf"))


def sniff_suffix(path: Path) -> str:
    """Расширение по содержимому — для файлов без расширения в имени (в папке клуба такие встречаются)."""
    with path.open("rb") as handle:
        head = handle.read(8)
    return next((suffix for magic, suffix in SIGNATURES if head.startswith(magic)), "")


@dataclass
class Item:
    path: Path
    relative: Path
    sha256: str
    doc_type: str | None
    archive: bool
    athlete_ids: list[int]
    existing_document_id: int | None = None
    duplicate_of: Path | None = None
    actual: bool = False
    suffix: str = ""


@dataclass
class Plan:
    items: list[Item] = field(default_factory=list)
    skipped_extensions: int = 0
    retype_oms: int = 0

    def counts(self) -> dict[str, object]:
        unique = [i for i in self.items if i.duplicate_of is None]
        athletes = {i.athlete_ids[0] for i in unique if len(i.athlete_ids) == 1}
        return {
            "files": len(self.items),
            "root": sum(1 for i in self.items if not i.archive),
            "archive": sum(1 for i in self.items if i.archive),
            "skipped_extensions": self.skipped_extensions,
            "exact_duplicates": len(self.items) - len(unique),
            "already_stored": sum(1 for i in unique if i.existing_document_id),
            "new_files": sum(1 for i in unique if not i.existing_document_id),
            "types": dict(Counter(i.doc_type or "unknown" for i in unique)),
            "athlete_one": sum(1 for i in unique if len(i.athlete_ids) == 1),
            "athlete_ambiguous": sum(1 for i in unique if len(i.athlete_ids) > 1),
            "athlete_not_found": sum(1 for i in unique if not i.athlete_ids),
            "athletes_with_files": len(athletes),
            "will_be_actual": sum(1 for i in unique if i.actual),
            "will_retype_oms": self.retype_oms,
        }


def build_plan(source: Path, *, today=None) -> Plan:
    """Только чтение: файлы, хеши, совпадения с хранилищем и спортсменами текущей организации."""
    plan = Plan()
    candidates = [
        Candidate(a.pk, a.person.surname or "", a.person.name or "") for a in Athlete.objects.select_related("person")
    ]
    known = dict(Document.objects.exclude(content_hash="").order_by("pk").values_list("content_hash", "pk").distinct())
    seen: dict[str, Path] = {}
    for path in sorted(p for p in source.rglob("*") if p.is_file()):
        relative = path.relative_to(source)
        suffix = path.suffix.lower() or sniff_suffix(path)
        if suffix not in EXTENSIONS:
            plan.skipped_extensions += 1
            continue
        digest = sha256_of(path)
        item = Item(
            path=path,
            relative=relative,
            sha256=digest,
            doc_type=detect_type(path.name),
            archive=is_archive(relative),
            athlete_ids=match_athletes(path.name, candidates),
            existing_document_id=known.get(digest),
            suffix=suffix,
            duplicate_of=seen.get(digest),
        )
        seen.setdefault(digest, relative)
        plan.items.append(item)
    _choose_actual(plan)
    plan.retype_oms = len(_oms_links_to_retype(plan))
    return plan


def _oms_links_to_retype(plan: Plan):
    """Связи, где файл по имени — полис ОМС, а привязан справкой или страховкой (до BL-40 типа «ОМС» не было)."""
    pairs = {
        (item.sha256, item.athlete_ids[0])
        for item in plan.items
        if item.doc_type == DocumentType.OMS and len(item.athlete_ids) == 1
    }
    if not pairs:
        return AthleteDocument.objects.none()
    links = AthleteDocument.objects.filter(
        doc_type__in=RETYPE_TO_OMS,
        athlete_id__in={a for _, a in pairs},
        document__content_hash__in={h for h, _ in pairs},
    ).select_related("document")
    return [link for link in links if (link.document.content_hash, link.athlete_id) in pairs]


def _choose_actual(plan: Plan) -> None:
    """Действующий — один файл из корня на спортсмена и тип, если у спортсмена ещё нет действующего такого типа.
    Из нескольких версий в корне — последний по имени (обычно имя с более поздним годом); архив — история."""
    groups: dict[tuple[int, str], list[Item]] = defaultdict(list)
    for item in plan.items:
        if item.duplicate_of is None and not item.archive and item.doc_type and len(item.athlete_ids) == 1:
            groups[(item.athlete_ids[0], item.doc_type)].append(item)
    if not groups:
        return
    retyped = {link.pk for link in _oms_links_to_retype(plan)}
    has_actual = set(
        AthleteDocument.objects.filter(
            athlete_id__in={a for a, _ in groups}, doc_type__in={t for _, t in groups}, is_actual=True
        )
        .exclude(pk__in=retyped)
        .values_list("athlete_id", "doc_type")
    )
    for key, items in groups.items():
        if key not in has_actual:
            max(items, key=lambda i: normalize(i.path.name)).actual = True


@dataclass
class Result:
    stored: int = 0
    reused: int = 0
    linked: int = 0
    already_linked: int = 0
    made_actual: int = 0
    retyped_oms: int = 0
    unlinked: int = 0
    ai_skipped: int = 0


def _skip_ai(document: Document) -> bool:
    _, created = DocumentAIAnalysis.objects.get_or_create(
        document=document,
        defaults={"status": DocumentAIAnalysis.Status.SKIPPED, "error_message": "Импорт папки клуба: без AI (BL-20)"},
    )
    return created


def apply_plan(plan: Plan, *, uploaded_by=None) -> Result:
    """Запись: новые файлы — в хранилище под club-import/, связи со спортсменами, отметка «без AI».
    Повторный запуск ничего не дублирует: файл узнаётся по хешу, связь — по паре документ + спортсмен."""
    result = Result()
    with transaction.atomic():
        for link in _oms_links_to_retype(plan):
            link.doc_type = DocumentType.OMS
            link.is_actual = False
            link.save(update_fields=["doc_type", "is_actual"])
            result.retyped_oms += 1
    by_hash: dict[str, Document] = {}
    # Архив — первым, выбранная действующая версия — последней: сверка справок (reconcile_athlete_certificate_validity)
    # среди справок без срока считает действующей самую новую по created_at — она должна совпасть с выбором импорта.
    for item in sorted(plan.items, key=lambda i: (not i.archive, i.actual)):
        with transaction.atomic():
            document = by_hash.get(item.sha256)
            if document is None and item.existing_document_id:
                document = Document.objects.get(pk=item.existing_document_id)
                result.reused += 1
            if document is None:
                document = Document.objects.filter(content_hash=item.sha256).order_by("pk").first()
                if document is not None:
                    result.reused += 1
            if document is None:
                document = _store(item, uploaded_by)
                result.stored += 1
            by_hash[item.sha256] = document
            if _skip_ai(document):
                result.ai_skipped += 1
            if item.duplicate_of is not None:
                continue  # точный дубль: документ общий, связь создаёт оригинал
            if len(item.athlete_ids) != 1 or not item.doc_type:
                result.unlinked += 1
                continue
            athlete_id = item.athlete_ids[0]
            actual = (
                item.actual
                and not AthleteDocument.objects.filter(
                    athlete_id=athlete_id, doc_type=item.doc_type, is_actual=True
                ).exists()
            )
            existing = AthleteDocument.objects.filter(document=document, athlete_id=athlete_id).first()
            if existing is not None:
                result.already_linked += 1
                if actual and existing.doc_type == item.doc_type and not existing.is_actual:
                    # файл был привязан раньше недействующим, а действующего этого типа нет — им станет он
                    existing.is_actual = True
                    existing.save(update_fields=["is_actual"])
                    result.made_actual += 1
                continue
            AthleteDocument.objects.create(
                athlete_id=athlete_id, document=document, doc_type=item.doc_type, is_actual=actual
            )
            result.linked += 1
    return result


def _store(item: Item, uploaded_by) -> Document:
    suffix = item.suffix or item.path.suffix.lower()
    name = f"{STORAGE_PREFIX}/{timezone.localdate():%Y/%m}/{uuid.uuid4().hex}{suffix}"
    stored_name = default_storage.save(name, ContentFile(item.path.read_bytes()))
    document = Document(
        original_name=item.path.name[:255],
        mime_type=mimetypes.guess_type(f"x{suffix}")[0] or "",
        content_hash=item.sha256,
        uploaded_by=uploaded_by,
        description="Импорт папки клуба (BL-41)" + (", архив" if item.archive else ""),
    )
    document.file.name = stored_name
    document.save()
    return document
