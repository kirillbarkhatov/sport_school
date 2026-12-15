"""Импорт разобранных страниц федераций в базу (C6).

- Идемпотентно: запись обновляется, только если изменилось хотя бы одно поле; повторный импорт тех же данных —
  ноль изменений.
- Ничего не удаляется: событие, пропавшее из календаря, или недоступная страница не трогают сохранённое.
- Протокол версионируется: если разобранные строки отличаются от текущей версии (по хешу), создаётся новая
  версия строк, старые остаются в базе.
- Каждый вызов — одна транзакция.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from federations.models import (
    AthleteIdentifier,
    Competition,
    ExternalAthlete,
    FedPage,
    FedSource,
    Protocol,
    Race,
    RaceResult,
)
from federations.parsers.base import CompetitionCard, CompetitionRecord, ProtocolData, ProtocolRef, RaceRecord

COMPETITION_FIELDS = (
    "url",
    "title",
    "season",
    "date_start",
    "date_end",
    "venue",
    "region",
    "category",
    "ekp_number",
    "is_official",
    "disciplines_raw",
    "raw",
)
RACE_FIELDS = ("date", "discipline", "discipline_raw", "gender", "age_group", "stage", "raw")


class ImportProblem(Exception):
    """Данные нельзя импортировать (например, протокол без известного соревнования)."""


@dataclass
class ImportStats:
    created: int = 0
    updated: int = 0
    unchanged: int = 0
    versions: int = 0  # новые версии протоколов
    rows: int = 0  # строк результатов записано
    warnings: list[str] = field(default_factory=list)

    @property
    def changed(self) -> int:
        return self.created + self.updated + self.versions

    def add(self, other: ImportStats) -> ImportStats:
        for name in ("created", "updated", "unchanged", "versions", "rows"):
            setattr(self, name, getattr(self, name) + getattr(other, name))
        self.warnings.extend(other.warnings)
        return self

    def as_dict(self) -> dict:
        return {k: getattr(self, k) for k in ("created", "updated", "unchanged", "versions", "rows")}


def _jsonable(value):
    return json.loads(json.dumps(value, ensure_ascii=False, default=str))


EMPTY = ("", None, {}, (), [])


def _upsert(
    model, lookup: dict, values: dict, stats: ImportStats, *, keep_nonempty: bool = False, fill_only: bool = False
):
    """Создать или обновить только изменившиеся поля.

    keep_nonempty — пустое значение не затирает заполненное; fill_only — заполнять только пустые поля
    (карточка дополняет календарь, но не спорит с ним). Поле `raw` сливается с сохранённым, а не заменяется.
    """
    obj = model.objects.filter(**lookup).first()
    if obj is None:
        obj = model.objects.create(**lookup, **values)
        stats.created += 1
        return obj
    changed = []
    for name, value in values.items():
        current = getattr(obj, name)
        if name == "raw" and isinstance(current, dict) and isinstance(value, dict):
            value = {**current, **value}
        elif (keep_nonempty or fill_only) and value in EMPTY:
            continue
        elif fill_only and current not in EMPTY:
            continue
        if current != value:
            setattr(obj, name, value)
            changed.append(name)
    if changed:
        obj.save(update_fields=[*changed, *(["last_seen_at"] if hasattr(obj, "last_seen_at") else [])])
        stats.updated += 1
    else:
        stats.unchanged += 1
    return obj


def _competition_values(record: CompetitionRecord) -> dict:
    values = {name: getattr(record, name) for name in COMPETITION_FIELDS}
    values["raw"] = _jsonable(
        {**record.raw, "age_groups": list(record.age_groups)} if record.age_groups else record.raw
    )
    return values


def _race_values(record: RaceRecord) -> dict:
    values = {name: getattr(record, name) for name in RACE_FIELDS}
    values["raw"] = _jsonable(record.raw)
    return values


@transaction.atomic
def import_calendar(source: FedSource, records: list[CompetitionRecord]) -> ImportStats:
    """Соревнования и их старты из календаря. Пропавшие из календаря записи не удаляются."""
    stats = ImportStats()
    for record in records:
        competition = _upsert(
            Competition,
            {"source": source, "external_id": record.external_id},
            _competition_values(record),
            stats,
            keep_nonempty=True,
        )
        for race in record.races:
            _upsert(Race, {"competition": competition, "external_id": race.external_id}, _race_values(race), stats)
    return stats


def _protocol_race(competition: Competition, ref: ProtocolRef | ProtocolData, stats: ImportStats) -> Race:
    group = getattr(ref, "age_group", "") or getattr(ref, "group", "")
    key = ":".join(str(p or "-") for p in (ref.date, ref.discipline, ref.gender, group))
    values = {
        "date": ref.date,
        "discipline": ref.discipline,
        "discipline_raw": ref.discipline_raw,
        "gender": ref.gender,
        "age_group": group[:100],
    }
    return _upsert(Race, {"competition": competition, "external_id": key}, values, stats, keep_nonempty=True)


@transaction.atomic
def import_card(source: FedSource, card: CompetitionCard) -> ImportStats:
    """Карточка уточняет соревнование (пустые поля карточки не затирают данные календаря) и даёт список протоколов."""
    stats = ImportStats()
    values = _competition_values(card.competition)
    values["raw"] = {"card": values["raw"]}
    competition = _upsert(
        Competition,
        {"source": source, "external_id": card.competition.external_id},
        values,
        stats,
        fill_only=True,
    )
    for ref in card.protocols:
        race = _protocol_race(competition, ref, stats)
        _upsert(
            Protocol,
            {"source": source, "external_id": ref.external_id},
            {"competition": competition, "race": race, "url": ref.url, "title": ref.title[:500]},
            stats,
        )
    return stats


def _row_payload(row) -> dict:
    data = asdict(row)
    data.pop("raw", None)
    return _jsonable(data)


def rows_hash(data: ProtocolData) -> str:
    payload = json.dumps([_row_payload(r) for r in data.rows], ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _athlete(source: FedSource, row, gender: str, stats: ImportStats) -> ExternalAthlete | None:
    """Внешний спортсмен — только по устойчивой ссылке на профиль; без неё строка остаётся непривязанной (C8)."""
    if not row.athlete_external_id:
        return None
    athlete = _upsert(
        ExternalAthlete,
        {"source": source, "external_id": row.athlete_external_id},
        {
            "profile_url": row.profile_url,
            "full_name": row.name_raw,
            "birth_year": row.birth_year,
            "gender": gender,
            "team": row.team,
            "region": row.region,
        },
        ImportStats(),  # спортсмены не входят в счётчики протокола
        keep_nonempty=True,
    )
    for kind, value in row.identifiers:
        if kind in AthleteIdentifier.Kind.values:
            AthleteIdentifier.objects.get_or_create(athlete=athlete, kind=kind, value=value[:64])
    return athlete


@transaction.atomic
def import_protocol(source: FedSource, data: ProtocolData, *, page: FedPage | None = None) -> ImportStats:
    """Строки протокола. Те же строки — без изменений; другие — новая версия, прежние версии сохраняются."""
    stats = ImportStats()
    protocol = Protocol.objects.select_for_update().filter(source=source, external_id=data.external_id).first()
    competition = (
        protocol.competition
        if protocol
        else Competition.objects.filter(source=source, external_id=data.competition_external_id).first()
    )
    if competition is None:
        raise ImportProblem(
            f"Протокол {data.external_id}: соревнование {data.competition_external_id or '?'} ещё не импортировано"
        )
    if protocol is None:
        protocol = Protocol.objects.create(
            source=source,
            competition=competition,
            external_id=data.external_id,
            url=data.url,
            title=data.title[:500],
        )
    digest = rows_hash(data)
    now = timezone.now()
    if protocol.version and protocol.content_hash == digest:
        stats.unchanged += 1
        Protocol.objects.filter(pk=protocol.pk).update(parsed_at=now, **({"page": page} if page else {}))
        return stats
    race = protocol.race or _protocol_race(competition, data, ImportStats())
    version = protocol.version + 1
    results = []
    for row in data.rows:
        athlete = _athlete(source, row, data.gender, stats)
        results.append(
            RaceResult(
                protocol=protocol,
                version=version,
                row_index=row.row_index,
                athlete=athlete,
                group=data.group[:200],
                name_raw=row.name_raw[:300],
                birth_year=row.birth_year,
                bib=row.bib,
                team=row.team[:300],
                region=row.region[:100],
                place=row.place,
                status=row.status if row.status in RaceResult.Status.values else RaceResult.Status.UNKNOWN,
                total_ms=row.total_ms,
                gap_ms=row.gap_ms,
                points=row.points if isinstance(row.points, Decimal) else None,
                rank_before=row.rank_before[:32],
                rank_achieved=row.rank_achieved[:32],
                runs=_jsonable([asdict(r) for r in row.runs]),
                raw=_jsonable(
                    {
                        **row.raw,
                        "status_run": row.status_run,
                        "cup_points": row.cup_points,
                        "identifiers": [list(i) for i in row.identifiers],
                    }
                ),
            )
        )
    RaceResult.objects.bulk_create(results)
    protocol.version = version
    protocol.content_hash = digest
    protocol.rows_count = len(results)
    protocol.parsed_at = now
    protocol.race = race
    protocol.title = data.title[:500] or protocol.title
    if page is not None:
        protocol.page = page
    protocol.save()
    stats.versions += 1
    stats.rows += len(results)
    return stats
