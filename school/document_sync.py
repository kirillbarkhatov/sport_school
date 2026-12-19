"""Сверка документов состава с таблицей клуба на сезон (BL-51).

Таблица: D — срок справки, E — срок страховки, F — свидетельство о рождении («да»), G — полис ОМС («да»).
Работает по составу из BL-56: строка таблицы → действующий член клуба с тем же ФИО и датой рождения.

- Срок из таблицы → `valid_until` действующего документа этого типа. Не дата («б/о» и т. п.) — в отчёт, не пишется.
- Отмечено (дата или «да»), а действующего документа нет → поиск файла среди непривязанных документов организации
  (`club-import/`, `documents/`): фамилия и имя в имени файла (NFC, «ё» = «е»; если в организации фамилия одна —
  достаточно фамилии) и тип по имени файла. Однозначно — привязка, документ становится действующим. Нет файла и нет
  ни одного документа этого типа — строка без файла «бумажный оригинал у клуба» (`paper_original`) и строка отчёта
  «отмечено, файла нет»; есть только архивные — в отчёт, без отметки.
- На AI ничего не уходит: у привязанных файлов анализ «Не отправлялся» (`skipped`, BL-20).
- Повторный запуск ничего не меняет. Отчёт — числа; список с именами — только в локальный файл.
"""

from __future__ import annotations

import datetime as dt
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from django.db import transaction

from organizations.models import AuditLog

from . import clubs
from .club_import import detect_type, normalize, normalize_name
from .models import Athlete, AthleteDocument, Document, DocumentAIAnalysis, DocumentType
from .roster_sync import RosterRow, _date

COLUMNS = {
    "med": DocumentType.MED_CERT,
    "insurance": DocumentType.INSURANCE,
    "birth_certificate": DocumentType.BIRTH_CERTIFICATE,
    "oms": DocumentType.OMS,
}
DATED_COLUMNS = ("med", "insurance")
UNBOUND_PREFIXES = ("club-import/", "documents/")


@dataclass
class DocSyncResult:
    counts: Counter = field(default_factory=Counter)
    rows: list[dict] = field(default_factory=list)
    dry_run: bool = False


class _DryRun(Exception):
    pass


def cell_value(value) -> tuple[bool, dt.date | None, bool]:
    """(отмечено, дата, «не дата»): дата или «да» — отмечено; другая непустая строка — «не дата», в отчёт."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return False, None, False
    if isinstance(value, dt.datetime | dt.date):
        return True, _date(value), False
    text = str(value).strip().lower()
    if text in ("да", "есть", "+", "yes"):
        return True, None, False
    parsed = _date(text)
    if parsed:
        return True, parsed, False
    return False, None, True


def unbound_documents() -> list[Document]:
    return list(
        Document.objects.filter(athlete_links__isnull=True, competition_links__isnull=True).filter(
            file__regex=r"^(club-import|documents)/"
        )
    )


def _skip_ai(document: Document, counts: Counter) -> None:
    analysis, created = DocumentAIAnalysis.objects.get_or_create(
        document=document,
        defaults={
            "status": DocumentAIAnalysis.Status.SKIPPED,
            "error_message": "Сверка с таблицей клуба: без AI (BL-20)",
        },
    )
    if not created and analysis.status == DocumentAIAnalysis.Status.PENDING:
        analysis.status = DocumentAIAnalysis.Status.SKIPPED
        analysis.save(update_fields=["status"])
    counts["ai_skipped"] += int(created)


def find_file(athlete: Athlete, doc_type: str, pool: list[Document], unique_surnames: set[str]) -> list[Document]:
    person = athlete.person
    surname, name = normalize_name(person.surname), normalize_name(person.name)
    out = []
    for document in pool:
        filename = Path(document.original_name or document.file.name).name
        if detect_type(filename) != doc_type:
            continue
        tokens = set(normalize(Path(filename).stem).split())
        if surname in tokens and (name in tokens or surname in unique_surnames):
            out.append(document)
    return out


def sync_documents(organization, roster: list[RosterRow], *, dry_run: bool = False, actor=None) -> DocSyncResult:
    result = DocSyncResult(dry_run=dry_run)
    try:
        with transaction.atomic():
            _sync(organization, roster, result, actor)
            if dry_run:
                raise _DryRun
    except _DryRun:
        pass
    return result


def _members(organization) -> dict[tuple[str, str, dt.date | None], Athlete]:
    club_ids = [c.pk for c in clubs.organization_clubs(organization)]
    athletes = Athlete.objects.select_related("person").filter(
        club_memberships__club_id__in=club_ids, club_memberships__season_to="", club_memberships__date_to__isnull=True
    )
    return {
        (normalize_name(a.person.surname), normalize_name(a.person.name), a.person.date_of_birth): a for a in athletes
    }


def _sync(organization, roster: list[RosterRow], result: DocSyncResult, actor) -> None:
    counts = result.counts
    members = _members(organization)
    pool = unbound_documents()
    counts["unbound_before"] = len(pool)
    surnames = Counter(normalize_name(a.person.surname) for a in Athlete.objects.select_related("person"))
    unique_surnames = {s for s, n in surnames.items() if n == 1}
    used: set[int] = set()

    for row in roster:
        athlete = members.get((*row.key, row.date_of_birth))
        line = {"row": row.row, "fio": f"{row.surname} {row.name}"}
        if athlete is None:
            counts["not_in_roster"] += 1
            result.rows.append({**line, "action": "нет в составе (BL-56)"})
            continue
        line["athlete"] = athlete.pk
        actual = defaultdict(list)
        for link in AthleteDocument.objects.filter(athlete=athlete, doc_type__in=COLUMNS.values()):
            actual[(link.doc_type, link.is_actual)].append(link)
        for column, doc_type in COLUMNS.items():
            marked, date, not_date = cell_value(row.cells.get(column))
            if not_date:
                counts[f"{column}_not_date"] += 1
                result.rows.append({**line, "type": doc_type, "action": "в таблице не дата — не записано"})
                continue
            if not marked:
                if actual[(doc_type, True)]:
                    counts[f"{column}_db_only"] += 1
                continue
            counts[f"{column}_marked"] += 1
            current = actual[(doc_type, True)]
            if current:
                link = sorted(current, key=lambda d: (d.valid_until or dt.date.min, d.created_at))[-1]
                if column in DATED_COLUMNS and date and link.valid_until != date:
                    link.valid_until = date
                    link.needs_valid_until_clarification = False
                    link.save(update_fields=["valid_until", "needs_valid_until_clarification"])
                    counts[f"{column}_valid_until_set"] += 1
                continue
            found = [d for d in find_file(athlete, doc_type, pool, unique_surnames) if d.pk not in used]
            if len(found) == 1:
                document = found[0]
                used.add(document.pk)
                AthleteDocument.objects.create(
                    athlete=athlete,
                    document=document,
                    doc_type=doc_type,
                    is_actual=True,
                    valid_until=date if column in DATED_COLUMNS else None,
                )
                _skip_ai(document, counts)
                counts[f"{column}_bound"] += 1
                counts["bound_total"] += 1
                result.rows.append({**line, "type": doc_type, "action": "привязан файл", "document": document.pk})
                continue
            if len(found) > 1:
                counts[f"{column}_file_ambiguous"] += 1
                result.rows.append({**line, "type": doc_type, "action": "несколько файлов — не привязано"})
            if actual[(doc_type, False)]:
                counts[f"{column}_history_only"] += 1
                result.rows.append({**line, "type": doc_type, "action": "есть только в истории — не отмечено"})
                continue
            AthleteDocument.objects.create(
                athlete=athlete,
                document=None,
                doc_type=doc_type,
                is_actual=True,
                paper_original=True,
                valid_until=date if column in DATED_COLUMNS else None,
                comment="Отмечено в таблице клуба, файла нет",
            )
            counts[f"{column}_paper"] += 1
            result.rows.append({**line, "type": doc_type, "action": "отмечено, файла нет"})

    AuditLog.objects.create(
        organization=organization,
        actor=actor if getattr(actor, "pk", None) else None,
        action="club_documents_sync",
        target_type="documents",
        payload={"counts": dict(counts), "dry_run": result.dry_run},
    )
