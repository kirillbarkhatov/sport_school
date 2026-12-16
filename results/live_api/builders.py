"""Данные публичного API трансляции (B3) из протокола и движка: время в мс, статусы, даты ISO.

Строки для показа («1:02.34», «+0.56») формирует фронтенд; здесь — сырые значения и `display` заезда как в
протоколе (на случай нестандартных статусов). Персональные данные — только то, что есть в протоколе
трансляции (ФИО полностью — решение BL-13, клуб, год рождения); связь с учениками школы не отдаётся.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta

from results.core import engine
from results.core.protocol import Entry, Group, Protocol
from results.core.values import RunValue, parse_value
from results.models import EventLog, ResultEntry, ResultsEvent
from results.services import effective_protocol

# Сколько участников показывать «на трассе» и «следующие» в фокусной группе
ON_COURSE = 2
NEXT_COUNT = 5
# Сколько показывать в «Ожидаемых стартах» (B18)
UPCOMING = 5
# Сколько показывать плашку «Результат исправлен судьёй» после правки
CORRECTION_TTL = timedelta(minutes=10)


def run_value(value: RunValue) -> dict:
    return {
        "ms": value.ms if value.is_time else None,
        "status": value.status if value.is_status else None,
        "display": value.display(),
    }


def _norm(text: str) -> str:
    return " ".join(text.lower().replace("ё", "е").split())


@dataclass
class Snapshot:
    """Протокол события на момент запроса и соответствие ключей групп их id в базе."""

    event: ResultsEvent
    protocol: Protocol
    group_ids: dict[str, int]
    now: datetime

    @classmethod
    def load(cls, event: ResultsEvent, now: datetime) -> Snapshot:
        ids = dict(event.groups.filter(removed=False).values_list("key", "id"))
        return cls(event=event, protocol=effective_protocol(event, now), group_ids=ids, now=now)

    def group_by_id(self, group_id: int) -> Group | None:
        key = next((k for k, v in self.group_ids.items() if v == group_id), None)
        return self.protocol.group(key) if key else None

    def seen_at(self, group: Group | None = None) -> dict[tuple[str, int], datetime]:
        rows = self.event.entries.filter(removed=False)
        if group is not None:
            rows = rows.filter(group__key=group.key)
        seen = {}
        for row in rows.only("key", "run1_seen_at", "run2_seen_at"):
            for run in (1, 2):
                if at := getattr(row, f"run{run}_seen_at"):
                    seen[(row.key, run)] = at
        return seen


def _athlete(entry: Entry) -> dict:
    return {
        "start_number": entry.start_number,
        "full_name": entry.full_name,
        "club": entry.club,
        "birth_year": entry.birth_year,
    }


def current_run(group: Group) -> int:
    """Заезд, который идёт или будет следующим: второй — если он начался или первый закрыт."""
    if group.is_single_run:
        return 1
    return 2 if group.run_started(2) or group.run_closed(1) else 1


def group_summary(snap: Snapshot, group: Group) -> dict:
    phase = engine.group_phase(group)
    return {
        "id": snap.group_ids.get(group.key),
        "sheet_name": group.sheet_name,
        "name": group.name,
        "phase": phase.value,
        "single_run": group.is_single_run,
        "current_run": current_run(group),
        "total": len(group.entries),
        "finishers": sum(e.is_finished() and e.effective_total().is_time for e in group.entries),
        "out": sum(e.is_finished() and not e.effective_total().is_time for e in group.entries),
        "waiting": sum(not e.is_finished() for e in group.entries),
        "runs": [run_progress(group, n) for n in ((1,) if group.is_single_run else (1, 2))],
    }


def run_progress(group: Group, run_number: int) -> dict:
    """Прогресс заезда (B16): обработано = финиш + статусы; считается так же, как стартовый порядок и таблица."""
    queue = _queue(group, run_number)
    states = Counter(e.run_state(run_number) for e in queue)
    statuses = Counter(e.run_status(run_number) for e in queue if e.run_state(run_number) == "out")
    return {
        "run": run_number,
        "total": len(queue),
        "processed": states["finished"] + states["out"],
        "finished": states["finished"],
        "out": states["out"],
        "waiting": states["waiting"],
        "statuses": [{"status": code or "—", "count": n} for code, n in sorted(statuses.items())],
    }


def _queue(group: Group, run_number: int) -> list[Entry]:
    """Стартовый порядок заезда: порядок протокола; во 2-й — только допущенные (без статуса в 1-м)."""
    return [e for e in group.entries if run_number == 1 or e.eligible_for_run2()]


def start_list(snap: Snapshot, group: Group, run_number: int) -> dict:
    queue = _queue(group, run_number)
    etas = engine.estimate_starts(
        list(group.entries), run_number=run_number, seen_at=snap.seen_at(group), now=snap.now
    )
    rows = []
    for order, entry in enumerate(queue, start=1):
        value = entry.run(run_number)
        rows.append(
            {
                "order": order,
                **_athlete(entry),
                "state": entry.run_state(run_number),
                "result": run_value(value),
                "eta": etas.get(entry.key),
            }
        )
    return {"group": group_summary(snap, group), "run": run_number, "rows": rows}


def _rows(group: Group, standings: list[engine.Standing], highlight: str, *, analytics: bool) -> list[dict]:
    deltas = engine.place_changes(group) if analytics else {}
    best1 = engine.best_run_keys(group, 1) if analytics else set()
    best2 = engine.best_run_keys(group, 2) if analytics else set()
    rows = []
    for s in standings:
        e = s.entry
        rows.append(
            {
                "place": s.place,
                **_athlete(e),
                "run1": run_value(e.run1),
                "run2": None if group.is_single_run else run_value(e.run2),
                "total": run_value(e.effective_total()),
                "gap_ms": s.gap_ms,
                "waiting": s.waiting,
                "note": e.judge_note,
                "auto_finalized": e.auto_finalized,
                "highlight": bool(highlight) and highlight in _norm(e.club),
                "place_change": deltas.get(e.key),
                "best_run1": e.key in best1,
                "best_run2": e.key in best2,
            }
        )
    return rows


def group_table(snap: Snapshot, group: Group) -> dict:
    highlight = _norm(snap.event.highlight_club)
    phase = engine.group_phase(group)
    after_run1 = []
    if phase is engine.Phase.RUN2 or (phase is engine.Phase.COMPLETED and not group.is_single_run):
        after_run1 = _rows(group, engine.run1_standings(group), highlight, analytics=False)
    return {
        "group": group_summary(snap, group),
        "rows": _rows(group, engine.standings(group), highlight, analytics=True),
        "after_run1": after_run1,
    }


def _last_finisher(snap: Snapshot, seen: dict[tuple[str, int], datetime]) -> dict | None:
    if not seen:
        return None
    (key, run), at = max(seen.items(), key=lambda item: item[1])
    entry = next((e for e in snap.protocol.entries if e.key == key), None)
    if entry is None:
        return None
    group = snap.protocol.group(entry.group_key)
    place = next((s.place for s in engine.standings(group) if s.entry.key == key), None) if group else None
    return {
        **_athlete(entry),
        "group_id": snap.group_ids.get(entry.group_key),
        "run": run,
        "result": run_value(entry.run(run)),
        "place": place,
        "finished_at": at,
    }


def _correction(snap: Snapshot) -> dict | None:
    """Последняя ручная правка результата за CORRECTION_TTL: кто, какой заезд, было → стало.

    Кто правил (оператор) не отдаётся. Записи журнала без значения «было» (до B6) не показываются.
    """
    log = (
        snap.event.log.filter(kind=EventLog.Kind.MANUAL, created_at__gte=snap.now - CORRECTION_TTL)
        .order_by("-seq")
        .values("payload", "created_at")
        .first()
    )
    if not log or "before" not in log["payload"] or "entry_id" not in log["payload"]:
        return None
    payload = log["payload"]
    entry = (
        ResultEntry.objects.filter(pk=payload["entry_id"], event=snap.event, removed=False)
        .values("key", "group_id")
        .first()
    )
    current = next((e for e in snap.protocol.entries if entry and e.key == entry["key"]), None)
    if current is None:
        return None
    group = snap.protocol.group(current.group_key)
    place = next((s.place for s in engine.standings(group) if s.entry.key == current.key), None) if group else None
    return {
        **_athlete(current),
        "group_id": entry["group_id"],
        "run": payload["run"],
        "before": run_value(parse_value(payload["before"])),
        "after": run_value(parse_value(payload.get("after", ""))),
        "place": place,
        "at": log["created_at"],
    }


def live_state(snap: Snapshot) -> dict:
    """Фокус (группа и заезд, которые идут сейчас), последний финиш, на трассе и следующие с прогнозом."""
    focus = engine.Focus.from_dict(snap.event.focus).current
    group = snap.protocol.group(focus.group_key) if focus else None
    seen = snap.seen_at()
    result = {
        "focus": None,
        "last_finisher": _last_finisher(snap, seen),
        "correction": _correction(snap),
        "on_course": [],
        "next": [],
        "upcoming": [],
        "missing": [],
    }
    if group is None:
        return result
    run_number = focus.run_number
    result["focus"] = {"group_id": snap.group_ids.get(group.key), "run": run_number}
    if engine.group_phase(group) not in (engine.Phase.RUN1, engine.Phase.RUN2):
        return result
    group_seen = {k: v for k, v in seen.items() if any(k[0] == e.key for e in group.entries)}
    entries = list(group.entries)
    missing = engine.passed_over(entries, run_number=run_number)
    skip = {e.key for e in missing}
    etas = engine.estimate_starts(entries, run_number=run_number, seen_at=group_seen, now=snap.now, exclude=skip)
    waiting = [
        e
        for e in _queue(group, run_number)
        if e.run(run_number).is_empty and not e.effective_total().is_status and e.key not in skip
    ]
    starts = [{**_athlete(e), "eta": etas.get(e.key)} for e in waiting[: ON_COURSE + NEXT_COUNT]]
    result["on_course"], result["next"] = starts[:ON_COURSE], starts[ON_COURSE:]
    start_at = engine.start_times(etas, entries, run_number=run_number)
    result["upcoming"] = [{**_athlete(e), "eta": start_at.get(e.key)} for e in waiting[:UPCOMING]]
    result["missing"] = [_athlete(e) for e in missing]
    return result


def event_detail(snap: Snapshot) -> dict:
    event, protocol = snap.event, snap.protocol
    completed = bool(protocol.groups) and all(g.completed() for g in protocol.groups)
    return {
        "title": event.title or protocol.title,
        "date": protocol.event_date,
        "status": event.status,
        "started": protocol.has_progress(),
        "finished": completed or event.status == ResultsEvent.Status.FINISHED,
        "version": event.version,
        "generated_at": snap.now,
        "groups": [group_summary(snap, g) for g in protocol.groups],
        "live": live_state(snap),
    }


def final_protocol(snap: Snapshot) -> dict:
    """Итоговый протокол (B4): все группы с местами, как полная таблица каждой."""
    event, protocol = snap.event, snap.protocol
    completed = bool(protocol.groups) and all(g.completed() for g in protocol.groups)
    return {
        "title": event.title or protocol.title,
        "date": protocol.event_date,
        "status": event.status,
        "finished": completed or event.status == ResultsEvent.Status.FINISHED,
        "version": event.version,
        "groups": [group_table(snap, g) for g in protocol.groups],
    }
