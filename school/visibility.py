"""Одна модель видимости семьи для сайта, бота и Кабинета (BL-73).

До `Guardianship` (BL-43): взрослый член семьи (`REPRESENTATIVE_RELATIONS`) видит детей семьи, совершеннолетний
спортсмен — себя. Оба представителя видят ребёнка одинаково (решение владельца 20.12). Только чтение."""

from __future__ import annotations

import datetime as dt

from django.db.models import Q, QuerySet
from django.utils import timezone

REPRESENTATIVE_RELATIONS = ("mother", "father", "guardian", "representative", "grandmother", "grandfather")
CHILD_RELATIONS = ("son", "daughter", "grandson", "granddaughter")


def is_adult(person) -> bool:
    if not person or not person.date_of_birth:
        return False
    born = person.date_of_birth
    try:
        eighteen = born.replace(year=born.year + 18)
    except ValueError:  # 29 февраля
        eighteen = born + dt.timedelta(days=365 * 18 + 5)
    return eighteen <= timezone.localdate()


def representative_family_ids(person) -> list[int]:
    """Семьи, где человек — взрослый член (представитель)."""
    from school.models import FamilyMember

    if person is None:
        return []
    return list(
        FamilyMember.objects.filter(person=person, relation__in=REPRESENTATIVE_RELATIONS).values_list(
            "family_id", flat=True
        )
    )


def visible_family_ids(person) -> list[int]:
    """Семьи, которые видит человек: где он представитель; совершеннолетний — и свои семьи как члена."""
    from school.models import FamilyMember

    ids = set(representative_family_ids(person))
    if person is not None and is_adult(person):
        ids.update(FamilyMember.objects.filter(person=person).values_list("family_id", flat=True))
    return sorted(ids)


def visible_athletes(person) -> QuerySet:
    """Спортсмены, которых видит человек: дети его семей (профиль в семье или член семьи) и он сам (18+).
    Другие взрослые члены семьи (второй представитель, даже если он спортсмен) — не «дети семьи»."""
    from school.models import Athlete, FamilyMember

    if person is None:
        return Athlete.objects.none()
    families = representative_family_ids(person)
    adults = (
        FamilyMember.objects.filter(family_id__in=families, relation__in=REPRESENTATIVE_RELATIONS)
        .exclude(person=None)
        .values("person_id")
    )
    children = Athlete.objects.filter(
        Q(family_profiles__family_id__in=families) | Q(person__familymember__family_id__in=families)
    ).exclude(person_id__in=adults)
    if is_adult(person):
        children = children | Athlete.objects.filter(person=person)
    return Athlete.objects.filter(pk__in=children.values("pk"))
