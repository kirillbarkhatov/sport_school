"""Действующий документ спортсмена (BL-62, дефект D25).

Правило одно для привязки файла (старый сайт, автопривязка по AI) и для исправления данных командой
`fix_actual_documents`: если у спортсмена нет действующего документа этого типа, действующим становится
- бессрочный документ (свидетельство, ОМС, паспорт, …) — самый новый;
- справка и страховка — с неистёкшим сроком (самый поздний срок); если таких нет — без срока (уточняется у клуба);
  истёкшие действующими не становятся.
Уже назначенный действующий документ не трогается. «Прочее» не бывает действующим: это разные документы.
"""

from __future__ import annotations

import datetime as dt
from collections import Counter
from dataclasses import dataclass, field

from django.db import transaction
from django.db.models import F
from django.utils import timezone

from . import document_status as ds
from .models import AthleteDocument, DocumentType

SKIP_TYPES = frozenset({DocumentType.OTHER})

# Причины для отчёта команды (только числа)
MADE_ACTUAL = "made_actual"
ONLY_EXPIRED = "only_expired"


def _ordered(links: list[AthleteDocument]) -> list[AthleteDocument]:
    """Сначала самый поздний срок, затем самая поздняя дата выдачи, затем самый новый файл и запись."""
    far_past = dt.date.min
    epoch = dt.datetime.min.replace(tzinfo=dt.UTC)
    return sorted(
        links,
        key=lambda link: (
            link.valid_until or far_past,
            link.issued_at or far_past,
            (link.document.created_at if link.document_id else None) or epoch,
            link.created_at or epoch,
            link.pk or 0,
        ),
        reverse=True,
    )


def pick_actual(doc_type: str, links: list[AthleteDocument], today: dt.date) -> AthleteDocument | None:
    """Какой документ сделать действующим среди документов одного типа (действующего нет). None — никакой."""
    if doc_type in SKIP_TYPES or not links:
        return None
    if doc_type not in ds.DATED:
        return _ordered(links)[0]
    valid = [link for link in links if link.valid_until and link.valid_until >= today]
    if valid:
        return _ordered(valid)[0]
    no_date = [link for link in links if link.valid_until is None]
    return _ordered(no_date)[0] if no_date else None


def _make_actual(link: AthleteDocument) -> None:
    fields = ["is_actual"]
    link.is_actual = True
    if link.doc_type == DocumentType.MED_CERT and link.valid_until is None:
        link.needs_valid_until_clarification = True
        fields.append("needs_valid_until_clarification")
    link.save(update_fields=fields)


@transaction.atomic
def ensure_actual(athlete, doc_type: str, *, today: dt.date | None = None) -> AthleteDocument | None:
    """Назначить действующий документ типа, если его нет. Возвращает назначенный документ или None."""
    if doc_type in SKIP_TYPES:
        return None
    links = list(
        AthleteDocument.objects.select_for_update(of=("self",))
        .filter(athlete=athlete, doc_type=doc_type)
        .select_related("document")
    )
    if any(link.is_actual for link in links):
        return None
    chosen = pick_actual(doc_type, links, today or timezone.localdate())
    if chosen is not None:
        _make_actual(chosen)
    return chosen


@dataclass
class FixResult:
    counts: Counter = field(default_factory=Counter)
    # (athlete_id, doc_type, link_id) — только pk, без имён
    changes: list[tuple[int, str, int]] = field(default_factory=list)


def fix_actual_documents(*, dry_run: bool, today: dt.date | None = None) -> FixResult:
    """Спортсмены, у которых есть документы типа, но нет действующего: назначить по правилу `pick_actual`.

    Работает в текущем контексте организации (OrgOwned-менеджеры). Отчёт — числа по типам.
    """
    today = today or timezone.localdate()
    result = FixResult()
    groups: dict[tuple[int, str], list[AthleteDocument]] = {}
    for link in (
        AthleteDocument.objects.exclude(doc_type__in=SKIP_TYPES)
        .select_related("document")
        .order_by("athlete_id", "doc_type", F("created_at").desc())
    ):
        groups.setdefault((link.athlete_id, link.doc_type), []).append(link)
    with transaction.atomic():
        for (athlete_id, doc_type), links in sorted(groups.items()):
            if any(link.is_actual for link in links):
                continue
            result.counts[f"{doc_type}.no_actual"] += 1
            chosen = pick_actual(doc_type, links, today)
            if chosen is None:
                result.counts[f"{doc_type}.{ONLY_EXPIRED}"] += 1
                continue
            result.counts[f"{doc_type}.{MADE_ACTUAL}"] += 1
            result.changes.append((athlete_id, doc_type, chosen.pk))
            if not dry_run:
                _make_actual(chosen)
        if dry_run:
            transaction.set_rollback(True)
    return result
