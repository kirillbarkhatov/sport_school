"""Статус документа спортсмена по сроку — одно правило для реестра сезона (BL-40) и Кабинета (BL-37).

Документы сезона — то, что клуб собирает на каждого спортсмена: медицинская справка, страховка, свидетельство о
рождении, полис ОМС. Сроки есть у справки и страховки; свидетельство и ОМС бессрочные — для них важно наличие.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable

from django.db.models import F

from .models import AthleteDocument, DocumentType

EXPIRING_DAYS = 30
SEASON_DOCUMENTS = (DocumentType.MED_CERT, DocumentType.INSURANCE, DocumentType.BIRTH_CERTIFICATE, DocumentType.OMS)
DATED = frozenset({DocumentType.MED_CERT, DocumentType.INSURANCE})

OK, EXPIRING, EXPIRED, MISSING, NO_DATE = "ok", "expiring", "expired", "missing", "no_date"
STATUSES = (OK, EXPIRING, EXPIRED, MISSING, NO_DATE)
ATTENTION = frozenset({EXPIRING, EXPIRED, MISSING, NO_DATE})


def status_for(doc_type: str, doc: AthleteDocument | None, today: dt.date) -> str:
    if doc is None:
        return MISSING
    if doc_type not in DATED:
        return OK
    if doc.valid_until is None:
        return NO_DATE
    if doc.valid_until < today:
        return EXPIRED
    if doc.valid_until <= today + dt.timedelta(days=EXPIRING_DAYS):
        return EXPIRING
    return OK


def actual_documents(athlete_ids: Iterable[int], doc_types=SEASON_DOCUMENTS) -> dict[tuple[int, str], AthleteDocument]:
    """Действующий документ каждого типа по спортсменам одним запросом: самый поздний срок, затем самый новый."""
    result: dict[tuple[int, str], AthleteDocument] = {}
    queryset = AthleteDocument.objects.filter(
        athlete_id__in=list(athlete_ids), is_actual=True, doc_type__in=doc_types
    ).order_by("athlete_id", "doc_type", F("valid_until").desc(nulls_last=True), "-created_at")
    for doc in queryset:
        result.setdefault((doc.athlete_id, doc.doc_type), doc)
    return result


def chips(athlete_id: int, documents: dict, today: dt.date, doc_types=SEASON_DOCUMENTS) -> list[dict]:
    out = []
    for doc_type in doc_types:
        doc = documents.get((athlete_id, doc_type))
        out.append(
            {
                "type": doc_type,
                "label": DocumentType(doc_type).label,
                "status": status_for(doc_type, doc, today),
                "valid_until": doc.valid_until if doc else None,
            }
        )
    return out
