"""Данные экранов Кабинета (К2, К3, К6) — только поля экранов (минимизация, раздел 6 концепции).

Не отдаются: контакты других родителей, финансы, комментарии тренера, файлы документов (файлы — BL-38).
Сроки медицинских справок видны и без согласия на сведения о здоровье — так решено в BL-48.
"""

from __future__ import annotations

import datetime as dt

from django.utils import timezone

from access.services import REPRESENTATIVE_RELATIONS
from organizations.models import Membership
from school.models import AthleteDocument, Class, ClassEnrollment, DocumentType, FamilyMember

EXPIRING_DAYS = 30
TRAINING_DAYS = 14
# Документы в карточке спортсмена (ОМС добавится типом в BL-40)
CARD_DOCUMENTS = (DocumentType.MED_CERT, DocumentType.INSURANCE, DocumentType.BIRTH_CERTIFICATE)
DATED = {DocumentType.MED_CERT, DocumentType.INSURANCE}


def _age(born: dt.date | None, today: dt.date) -> int | None:
    if not born:
        return None
    return today.year - born.year - ((today.month, today.day) < (born.month, born.day))


def short_name(person) -> str:
    """«Петров П.» — для тренера в профиле."""
    if person is None:
        return ""
    initial = f" {person.name[0]}." if person.name else ""
    return f"{person.surname or ''}{initial}".strip()


def document_chips(athlete, today: dt.date) -> list[dict]:
    actual: dict[str, AthleteDocument] = {}
    for doc in AthleteDocument.objects.filter(athlete=athlete, is_actual=True, doc_type__in=CARD_DOCUMENTS).order_by(
        "-valid_until", "-created_at"
    ):
        actual.setdefault(doc.doc_type, doc)
    chips = []
    for doc_type in CARD_DOCUMENTS:
        doc = actual.get(doc_type)
        valid_until = doc.valid_until if doc else None
        if doc is None:
            status = "missing"
        elif doc_type not in DATED:
            status = "ok"
        elif valid_until is None:
            status = "no_date"
        elif valid_until < today:
            status = "expired"
        elif valid_until <= today + dt.timedelta(days=EXPIRING_DAYS):
            status = "expiring"
        else:
            status = "ok"
        chips.append(
            {"type": doc_type, "label": DocumentType(doc_type).label, "status": status, "valid_until": valid_until}
        )
    return chips


def _groups(athlete):
    return list(athlete.groups_athletes.all().prefetch_related("coaches__person").order_by("name"))


def next_training(athlete, now) -> dict | None:
    item = (
        Class.objects.filter(group__athletes=athlete, date__gte=now)
        .exclude(coach_status="cancelled")
        .select_related("group")
        .order_by("date")
        .first()
    )
    return _training(item, None) if item else None


def _training(item: Class, enrollment: ClassEnrollment | None) -> dict:
    return {
        "id": item.pk,
        "starts_at": item.date,
        "duration_min": item.duration,
        "location": item.get_location_display() if item.location else "",
        "group": item.group.name if item.group_id else "",
        "cancelled": item.coach_status == "cancelled",
        "attendance": enrollment.assistant_status if enrollment else "unknown",
    }


def athlete_card(athlete, *, today=None, now=None) -> dict:
    today = today or timezone.localdate()
    now = now or timezone.now()
    person = athlete.person
    return {
        "id": athlete.pk,
        "name": person.name or "",
        "surname": person.surname or "",
        "age": _age(person.date_of_birth, today),
        "groups": [g.name for g in _groups(athlete)],
        "documents": document_chips(athlete, today),
        "next_training": next_training(athlete, now),
    }


def athlete_detail(athlete, *, organization, today=None) -> dict:
    today = today or timezone.localdate()
    person = athlete.person
    groups = _groups(athlete)
    coaches = sorted({short_name(c.person) for g in groups for c in g.coaches.all() if c.person_id})
    return {
        **athlete_card(athlete, today=today),
        "date_of_birth": person.date_of_birth,
        "gender": person.get_gender_display() if getattr(person, "gender", None) else "",
        "coaches": coaches,
        "rank": athlete.get_rank_display() if athlete.rank else "",
        "level": athlete.get_level_display() if getattr(athlete, "level", None) else "",
        "club": person.club.name if person.club_id else "",
        "representatives": representatives(athlete, organization),
    }


def representatives(athlete, organization) -> list[str]:
    """Кто из семьи имеет доступ — только роль («мама», «папа»), без имён и контактов."""
    members = FamilyMember.objects.filter(
        family__athlete_profiles__athlete=athlete, relation__in=REPRESENTATIVE_RELATIONS
    ).exclude(person=None)
    person_ids = {m.person_id: m for m in members}
    with_access = set(
        Membership.objects.filter(
            organization=organization, status=Membership.Status.ACTIVE, person_id__in=person_ids
        ).values_list("person_id", flat=True)
    )
    from users.models import User

    with_access |= set(
        User.objects.filter(person_id__in=person_ids, is_approved=True).values_list("person_id", flat=True)
    )
    return sorted({person_ids[pid].get_relation_display().lower() for pid in with_access if pid in person_ids})


def trainings(athlete, *, now=None, days: int = TRAINING_DAYS) -> list[dict]:
    now = now or timezone.now()
    items = list(
        Class.objects.filter(group__athletes=athlete, date__gte=now, date__lte=now + dt.timedelta(days=days))
        .select_related("group")
        .order_by("date")
    )
    enrollments = {
        e.class_instance_id: e for e in ClassEnrollment.objects.filter(athlete=athlete, class_instance__in=items)
    }
    return [_training(item, enrollments.get(item.pk)) for item in items]


def profile(person, user) -> dict:
    """К6: свои ФИО и контакты (правка — позже)."""
    return {
        "name": (person.name if person else "") or user.first_name or user.tg_first_name or "",
        "surname": (person.surname if person else "") or user.last_name or "",
        "phone": (person.phone if person else "") or "",
        "email": (person.email if person else "") or "",
    }
