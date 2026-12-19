"""Объединение карточек спортсмена (BL-57, BL-56, BL-58).

Все связи карточки переносятся на оставляемую: документы, семьи, группы, заявки, результаты, записи на занятия,
периоды в клубах, ссылки пользователей. Список связей берётся из `_meta` моделей `Athlete` и `Person`, поэтому
новая связь не потеряется (тест `test_merge_relations_snapshot` заставит её осознанно проверить).

Конфликты уникальности (тот же документ у обеих карточек, вторая действующая справка, второй открытый период):
у строки с `is_actual` сначала снимается «действующий» (уходит в историю), иначе дубль удаляется. Карточка
человека-дубля удаляется после переноса; файлы в хранилище не удаляются. Журнал — `AuditLog` `athlete_merge`
(только pk и числа). `dry_run` выполняет всё в транзакции и откатывает её — числа те же, что при записи.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from django.db import IntegrityError, transaction

from organizations.models import AuditLog

from .models import Athlete, Person

# Поля человека, которые дополняются из дубля, если у оставляемой карточки они пусты
PERSON_FILL_FIELDS = (
    "middlename",
    "date_of_birth",
    "email",
    "phone",
    "telegram",
    "telegram_id",
    "photo",
    "club",
    "comment",
    "gender",
)
ATHLETE_FILL_FIELDS = ("rank", "medical_certificate", "comment")


class MergeError(ValueError):
    pass


class _DryRun(Exception):
    pass


@dataclass
class MergeReport:
    keep_id: int
    drop_id: int
    moved: Counter = field(default_factory=Counter)
    dropped: Counter = field(default_factory=Counter)
    dry_run: bool = False

    def as_dict(self) -> dict:
        return {
            "keep": self.keep_id,
            "drop": self.drop_id,
            "moved": dict(self.moved),
            "dropped": dict(self.dropped),
            "dry_run": self.dry_run,
        }


def reverse_relations(model) -> list:
    """Обратные связи модели (FK, O2O, M2M с других моделей) — то, что надо перенести."""
    return [f for f in model._meta.get_fields() if f.auto_created and not f.concrete and f.is_relation]


def forward_m2m(model) -> list:
    return [f for f in model._meta.get_fields() if f.many_to_many and f.concrete]


def _key(rel) -> str:
    return f"{rel.related_model._meta.label_lower}.{rel.field.name}"


def _move_row(obj, fk_name: str, target, report: MergeReport, key: str) -> None:
    setattr(obj, fk_name, target)
    try:
        with transaction.atomic():
            obj.save(update_fields=[fk_name])
        report.moved[key] += 1
        return
    except IntegrityError:
        pass
    if getattr(obj, "is_actual", False):
        obj.is_actual = False
        try:
            with transaction.atomic():
                obj.save(update_fields=[fk_name, "is_actual"])
            report.moved[key] += 1
            report.dropped[f"{key}:to_history"] += 1
            return
        except IntegrityError:
            pass
    type(obj)._base_manager.filter(pk=obj.pk).delete()
    report.dropped[key] += 1


def _move_relations(model, keep, drop, report: MergeReport, skip: set[str]) -> None:
    for rel in reverse_relations(model):
        key = _key(rel)
        if key in skip:
            continue
        related = rel.related_model
        if rel.many_to_many:
            accessor = rel.get_accessor_name()
            for obj in list(getattr(drop, accessor).all()):
                manager = getattr(obj, rel.field.name)
                if not manager.filter(pk=keep.pk).exists():
                    manager.add(keep)
                    report.moved[key] += 1
                else:
                    report.dropped[key] += 1
                manager.remove(drop)
            continue
        fk_name = rel.field.name
        rows = list(related._base_manager.filter(**{fk_name: drop}))
        if rel.one_to_one:
            for obj in rows:
                if related._base_manager.filter(**{fk_name: keep}).exists():
                    related._base_manager.filter(pk=obj.pk).delete()
                    report.dropped[key] += 1
                else:
                    _move_row(obj, fk_name, keep, report, key)
            continue
        for obj in rows:
            _move_row(obj, fk_name, keep, report, key)
    for m2m in forward_m2m(model):
        key = f"{model._meta.label_lower}.{m2m.name}"
        if key in skip:
            continue
        for obj in list(getattr(drop, m2m.name).all()):
            getattr(keep, m2m.name).add(obj)
            report.moved[key] += 1


def _fill(target, source, names) -> list[str]:
    changed = []
    for name in names:
        current = getattr(target, name)
        value = getattr(source, name)
        if (current in (None, "") or (hasattr(current, "name") and not current)) and value not in (None, ""):
            if hasattr(value, "name") and not value:
                continue
            setattr(target, name, value)
            changed.append(name)
    return changed


def suggest_keep(athletes: list[Athlete]) -> Athlete:
    """Какую карточку оставить: с документами, с семьёй, затем старшую (меньший pk)."""

    def weight(a: Athlete):
        return (
            -a.documents.count(),
            -a.family_profiles.count(),
            a.pk,
        )

    return sorted(athletes, key=weight)[0]


def merge_athletes(keep: Athlete, drop: Athlete, *, actor=None, dry_run: bool = False) -> MergeReport:
    if keep.pk == drop.pk:
        raise MergeError("same athlete")
    if keep.organization_id != drop.organization_id:
        raise MergeError("different organizations")
    report = MergeReport(keep.pk, drop.pk, dry_run=dry_run)
    try:
        with transaction.atomic():
            _merge(keep, drop, report, actor)
            if dry_run:
                raise _DryRun
    except _DryRun:
        pass
    return report


def _merge(keep: Athlete, drop: Athlete, report: MergeReport, actor) -> None:
    keep = Athlete.objects.select_for_update().select_related("person").get(pk=keep.pk)
    drop = Athlete.objects.select_for_update().select_related("person").get(pk=drop.pk)
    keep_person, drop_person = keep.person, drop.person

    _move_relations(Athlete, keep, drop, report, skip=set())
    athlete_fields = _fill(keep, drop, ATHLETE_FILL_FIELDS)
    if keep.first_season in ("", "unknown") and drop.first_season not in ("", "unknown"):
        keep.first_season = drop.first_season
        athlete_fields.append("first_season")
    if athlete_fields:
        keep.save(update_fields=athlete_fields)
    drop_person_id = drop_person.pk
    Athlete._base_manager.filter(pk=drop.pk).delete()

    if drop_person_id != keep_person.pk:
        drop_person = Person._base_manager.get(pk=drop_person_id)
        # связь athlete уже удалена вместе с карточкой спортсмена
        _move_relations(Person, keep_person, drop_person, report, skip={"school.athlete.person"})
        person_fields = _fill(keep_person, drop_person, PERSON_FILL_FIELDS)
        if person_fields:
            keep_person.save(update_fields=person_fields)
        Person._base_manager.filter(pk=drop_person_id).delete()

    from . import clubs

    clubs._sync_person_club(keep)
    AuditLog.objects.create(
        organization_id=keep.organization_id,
        actor=actor if getattr(actor, "pk", None) else None,
        action="athlete_merge",
        target_type="athlete",
        target_id=str(keep.pk),
        payload={**report.as_dict(), "drop_person": drop_person_id, "keep_person": keep_person.pk},
    )


def similar_athletes(surname: str, name: str, date_of_birth=None, *, exclude_id: int | None = None, limit: int = 5):
    """Похожие карточки для подсказки при создании (BL-58): фамилия и имя без учёта регистра и «ё», дата рождения."""
    from .club_import import normalize_name

    target = (normalize_name(surname), normalize_name(name))
    import re

    pattern = "^" + "".join("[её]" if ch in "её" else re.escape(ch) for ch in normalize_name(surname)) + "$"
    queryset = Athlete.objects.select_related("person").filter(person__surname__iregex=pattern)
    if exclude_id:
        queryset = queryset.exclude(pk=exclude_id)
    out = []
    for athlete in queryset[:50]:
        p = athlete.person
        same_name = (normalize_name(p.surname), normalize_name(p.name)) == target
        same_birth = bool(date_of_birth and p.date_of_birth == date_of_birth)
        if same_name or same_birth:
            out.append((not (same_name and same_birth), athlete))
    out.sort(key=lambda item: (item[0], item[1].pk))
    return [athlete for _, athlete in out[:limit]]
