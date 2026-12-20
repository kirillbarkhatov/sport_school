"""Объединение карточек спортсмена (BL-57, BL-56, BL-58) — обёртка над единым слиянием людей
`people.merge.merge_people` (BL-74): все связи человека и карточки, включая скрытые, переносятся по правилам
оттуда; дубль-человек остаётся скрытым (`PersonMergeRedirect`). Журнал — `AuditLog` `athlete_merge` и
`person_merge` (только pk и числа). `dry_run` выполняет всё в транзакции и откатывает её.
"""

from __future__ import annotations

from organizations.models import AuditLog
from people.merge import MergeError, MergeReport, merge_people
from people.merge import relation_key as _key  # noqa: F401  (снимок связей в тестах)
from people.merge import relations_to as reverse_relations  # noqa: F401

from .models import Athlete

__all__ = ["MergeError", "MergeReport", "merge_athletes", "similar_athletes", "suggest_keep"]


def forward_m2m(model) -> list:
    return [f for f in model._meta.get_fields() if f.many_to_many and f.concrete]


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
    """Слить карточку `drop` в `keep`: это слияние их людей (`merge_people`). Номера в отчёте — карточек."""
    if keep.pk == drop.pk:
        raise MergeError("same athlete")
    if keep.organization_id != drop.organization_id:
        raise MergeError("different organizations")
    keep_person_id, drop_person_id = keep.person_id, drop.person_id
    report = merge_people(keep.person, drop.person, actor=actor, dry_run=dry_run, note="athlete_merge")
    report.keep_id, report.drop_id = keep.pk, drop.pk
    if not dry_run:
        AuditLog.objects.create(
            organization_id=keep.organization_id,
            actor=actor if getattr(actor, "pk", None) else None,
            action="athlete_merge",
            target_type="athlete",
            target_id=str(keep.pk),
            payload={**report.as_dict(), "drop_person": drop_person_id, "keep_person": keep_person_id},
        )
    return report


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
