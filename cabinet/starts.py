"""«Старты» спортсмена в Кабинете (BL-39, BL-44): заявки, документы соревнований, результаты трансляций школы.

Источники:
- заявки — `CompetitionEntry` спортсмена;
- документы — `CompetitionDocument` этих соревнований с `is_public=True` (регламент, расписание, стартовые
  листы, протоколы); личные документы участников сюда не попадают;
- результаты — `ResultEntry`, связанные со спортсменом, в опубликованных трансляциях (не черновик); место
  считается тем же движком, что у страницы трансляции.

Протоколы федераций (C11) — после 29.12, пока не показываются.
"""

from __future__ import annotations

import datetime as dt

from django.core import signing

from results.core import engine
from results.models import ResultEntry, ResultsEvent
from results.services import effective_protocol
from school.models import CompetitionDocument, CompetitionEntry, DocumentType

# Типы документов соревнования, которые видит участник; личные (справка, паспорт и т. п.) — никогда
PUBLIC_TYPES = frozenset(
    {
        DocumentType.REGULATION,
        DocumentType.SCHEDULE,
        DocumentType.START_LIST,
        DocumentType.START_LIST_SECOND,
        DocumentType.INTERMEDIATE_RESULTS,
        DocumentType.PRELIM_RESULTS,
        DocumentType.OFFICIAL_RESULTS,
        DocumentType.APPLICATION_FORM,
        DocumentType.PARENT_CONSENT,
    }
)
LINK_SECONDS = 300
_SALT = "cabinet.competition.document"


def visible_documents(athlete):
    """Документы соревнований, в которые заявлен спортсмен, открытые участникам."""
    return CompetitionDocument.objects.filter(
        competition__entries__athlete=athlete,
        is_public=True,
        doc_type__in=PUBLIC_TYPES,
        document__isnull=False,
    ).distinct()


def link_token(doc_id: int, athlete_id: int, user) -> str:
    return signing.TimestampSigner(salt=_SALT).sign(f"{doc_id}:{athlete_id}:{user.pk}")


def read_link_token(token: str) -> tuple[int, int, int]:
    try:
        doc_id, athlete_id, user_id = (
            signing.TimestampSigner(salt=_SALT).unsign(token, max_age=LINK_SECONDS).split(":")
        )
        return int(doc_id), int(athlete_id), int(user_id)
    except (signing.BadSignature, ValueError) as exc:
        raise PermissionError("Ссылка недействительна или истекла") from exc


def _dates(competition) -> tuple[dt.date | None, dt.date | None]:
    start = competition.start_date or competition.date
    return start, competition.end_date or start


def _results(athlete) -> dict[int, list[dict]]:
    """Результаты по трансляциям: {event_id: [строки]}, место — по движку трансляции."""
    entries = list(
        ResultEntry.objects.filter(athlete=athlete, removed=False, event__public_enabled=True)
        .exclude(event__status=ResultsEvent.Status.DRAFT)
        .select_related("event", "group")
    )
    by_event: dict[int, list[ResultEntry]] = {}
    for item in entries:
        by_event.setdefault(item.event_id, []).append(item)
    out: dict[int, list[dict]] = {}
    for event_id, items in by_event.items():
        event = items[0].event
        protocol = effective_protocol(event)
        standings = {g.key: engine.standings(g) for g in protocol.groups}
        rows = []
        for item in items:
            table = standings.get(item.group.key, [])
            mine = next((s for s in table if s.entry.key == item.key), None)
            rows.append(
                {
                    "event_id": event.pk,
                    "title": event.title,
                    "status": event.status,
                    "group": item.group.name,
                    "place": mine.place if mine and not mine.waiting and mine.value.is_time else None,
                    "of": len(table) or None,
                    "run1": mine.entry.run1.display() if mine else item.run1_raw,
                    "run2": mine.entry.run2.display() if mine else item.run2_raw,
                    "total": mine.value.display() if mine else item.total_raw,
                    "live_url": f"/live/{event.public_token}",
                }
            )
        out[event_id] = rows
    return out


def starts(athlete, *, today: dt.date) -> list[dict]:
    """Старты спортсмена: ближайшие сверху, прошедшие ниже; у каждого документы и результаты."""
    docs: dict[int, list[dict]] = {}
    for d in visible_documents(athlete).order_by("doc_type", "created_at"):
        docs.setdefault(d.competition_id, []).append({"id": d.pk, "label": str(d), "type": d.doc_type})
    results = _results(athlete)
    event_competition = dict(
        ResultsEvent.objects.filter(pk__in=results).exclude(competition=None).values_list("pk", "competition_id")
    )
    by_competition: dict[int, list[dict]] = {}
    for event_id, rows in results.items():
        if event_id in event_competition:
            by_competition.setdefault(event_competition[event_id], []).extend(rows)

    items = []
    seen = set()
    entries = CompetitionEntry.objects.filter(athlete=athlete).select_related("competition", "competition__location")
    for entry in entries:
        c = entry.competition
        if c.pk in seen:
            continue
        seen.add(c.pk)
        start, end = _dates(c)
        items.append(
            {
                "competition_id": c.pk,
                "name": c.name,
                "start": start,
                "end": end,
                "location": c.location.short_name if c.location else "",
                "upcoming": bool(end and end >= today),
                "entered": True,
                "result_note": entry.result or "",
                "documents": docs.get(c.pk, []),
                "results": by_competition.get(c.pk, []),
            }
        )
    # трансляции, где спортсмен есть в протоколе, а заявки в системе нет (или соревнование не связано)
    linked = {r["event_id"] for item in items for r in item["results"]}
    for event_id, rows in results.items():
        if event_id in linked:
            continue
        event = rows and ResultsEvent.objects.filter(pk=event_id).select_related("competition").first()
        c = event.competition if event else None
        start, end = _dates(c) if c else (None, None)
        items.append(
            {
                "competition_id": c.pk if c else None,
                "name": c.name if c else rows[0]["title"],
                "start": start,
                "end": end,
                "location": "",
                "upcoming": False,
                "entered": False,
                "result_note": "",
                "documents": docs.get(c.pk, []) if c else [],
                "results": rows,
            }
        )
    upcoming = sorted((i for i in items if i["upcoming"]), key=lambda i: i["start"] or today)
    past = sorted((i for i in items if not i["upcoming"]), key=lambda i: i["start"] or dt.date.min, reverse=True)
    return upcoming + past
