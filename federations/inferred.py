"""Выведенный спортсмен федерации (BL-76, ADR-0004).

Строка протокола без ссылки на профиль и без кода, по которому её свяжет `link_by_identifiers`, находит или
создаёт `ExternalAthlete` с пометкой `is_inferred` и ключом `inferred:<нормализованные фамилия и имя>:<год>`
в том же источнике. Если в источнике ровно один профиль из каталога с тем же ФИО и годом — строка сразу
связывается с ним. Однофамильцы-ровесники в одном протоколе и неоднозначные профили не связываются.

Когда профиль из каталога появляется (`_save_athlete`), выведенный с тем же ключом вливается в него: строки
результатов и связи с клубными спортсменами переходят, выведенный удаляется.
"""

from __future__ import annotations

from collections import Counter

from people.normalize import full_name_key

PREFIX = "inferred:"


def inferred_key(full_name: str, birth_year: int | None) -> str:
    key = full_name_key(full_name)
    if not key or " " not in key or not birth_year:
        return ""
    return f"{PREFIX}{key}:{birth_year}"


class ProfileIndex:
    """Профили источника (не выведенные) по ключу ФИО + год — для однозначной связи строки с профилем."""

    def __init__(self, source, years):
        from federations.models import ExternalAthlete

        self.by_key: dict[str, list[int]] = {}
        rows = ExternalAthlete.objects.filter(source=source, is_inferred=False, birth_year__in=set(years) - {None})
        for pk, name, year in rows.values_list("pk", "full_name", "birth_year"):
            key = inferred_key(name, year)
            if key:
                self.by_key.setdefault(key, []).append(pk)

    def single(self, key: str) -> int | None:
        found = self.by_key.get(key) or []
        return found[0] if len(found) == 1 else None


def rows_needing_inference(rows) -> list:
    """Строки без профиля и без кода связи, у которых есть ФИО и год."""
    from federations.importer import LINK_KINDS

    return [
        row
        for row in rows
        if not row.athlete_external_id
        and not any(kind in LINK_KINDS for kind, _value in row.identifiers)
        and inferred_key(row.name_raw, row.birth_year)
    ]


def resolve_rows(source, rows, gender: str, stats) -> dict[int, object]:
    """row_index → ExternalAthlete для строк без профиля. Ровесники-однофамильцы в протоколе — без связи."""
    from federations.models import ExternalAthlete

    candidates = rows_needing_inference(rows)
    keys = {row.row_index: inferred_key(row.name_raw, row.birth_year) for row in candidates}
    repeated = {key for key, n in Counter(keys.values()).items() if n > 1}
    index = ProfileIndex(source, [row.birth_year for row in candidates])
    out = {}
    for row in candidates:
        key = keys[row.row_index]
        if key in repeated:
            continue
        profile_id = index.single(key)
        if profile_id is not None:
            out[row.row_index] = ExternalAthlete.objects.get(pk=profile_id)
            stats.linked += 1
            continue
        athlete, _created = ExternalAthlete.objects.get_or_create(
            source=source,
            external_id=key,
            defaults={
                "full_name": row.name_raw[:300],
                "birth_year": row.birth_year,
                "gender": gender if gender in ("M", "F") else "",
                "team": row.team[:300],
                "region": row.region[:100],
                "is_inferred": True,
            },
        )
        out[row.row_index] = athlete
        stats.inferred += 1
    return out


def absorb_inferred(profile, stats=None, log: list | None = None) -> int:
    """Влить выведенного с тем же ключом в профиль из каталога — если профиль с таким ключом в источнике один."""
    from django.db import IntegrityError, transaction

    from federations.models import ExternalAthlete, RaceResult
    from school.models import AthleteExternalLink, AthleteExternalLinkRejection

    if profile.is_inferred:
        return 0
    key = inferred_key(profile.full_name, profile.birth_year)
    if not key:
        return 0
    if ProfileIndex(profile.source, [profile.birth_year]).single(key) != profile.pk:
        return 0  # однофамильцы-ровесники среди профилей — решает человек
    inferred = ExternalAthlete.objects.filter(source=profile.source, external_id=key, is_inferred=True).first()
    if inferred is None:
        return 0
    moved = RaceResult.objects.filter(athlete=inferred).update(athlete=profile)
    for link in AthleteExternalLink.all_objects.filter(external_athlete=inferred):
        try:
            with transaction.atomic():
                AthleteExternalLink.all_objects.filter(pk=link.pk).update(external_athlete=profile)
        except IntegrityError:
            AthleteExternalLink.all_objects.filter(pk=link.pk).delete()  # связь с профилем уже есть
    for rejection in AthleteExternalLinkRejection.all_objects.filter(external_athlete=inferred):
        try:  # «не он» относится к человеку, а не к записи: переходит к профилю
            with transaction.atomic():
                AthleteExternalLinkRejection.all_objects.filter(pk=rejection.pk).update(external_athlete=profile)
        except IntegrityError:
            AthleteExternalLinkRejection.all_objects.filter(pk=rejection.pk).delete()
    inferred.delete()
    if stats is not None:
        stats.inferred_merged += 1
    if log is not None:
        log.append(f"inferred_merged athlete={profile.pk} rows={moved}")
    return moved


def drop_orphans(source) -> int:
    """Выведенные без строк результатов и без связей с клубом — удалить (строки ушли к профилю по коду)."""
    from federations.models import ExternalAthlete

    orphans = ExternalAthlete.objects.filter(
        source=source, is_inferred=True, results__isnull=True, club_links__isnull=True, club_rejections__isnull=True
    )
    deleted, _ = orphans.delete()
    return deleted
