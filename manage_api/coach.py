"""Вид тренера в кабинете менеджера (BL-60, C5). Под флагом организации `settings["manage_coach_enabled"]`,
по умолчанию выключен: пока он выключен, тренер на сайт не попадает, эндпоинты отвечают 403.

Тренер видит свои группы (`Group.coaches` → `Coach.person` — человек пользователя), занятия на сегодня с отметкой
посещаемости (та же `ClassEnrollment`, что у бота: `confirmed` и `assistant_status`), статусы документов сезона
своих спортсменов и ближайшие старты, на которые они заявлены. Сотрудник видит все группы организации.
"""

from __future__ import annotations

import datetime as dt

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from access.services import audit
from organizations.models import Membership
from school import document_status as ds
from school.models import Class, ClassEnrollment, CompetitionEntry, Group
from users import site_access

from .roster import doc_payload

STATUSES = {
    "confirmed": ClassEnrollment.ASSISTANT_STATUS_CONFIRMED,
    "declined": ClassEnrollment.ASSISTANT_STATUS_DECLINED,
    "unknown": ClassEnrollment.ASSISTANT_STATUS_UNKNOWN,
}


def _person_ids(user, organization) -> set[int]:
    ids = {user.person_id} if getattr(user, "person_id", None) else set()
    ids |= set(
        Membership.objects.filter(user=user, organization=organization)
        .exclude(person_id=None)
        .values_list("person_id", flat=True)
    )
    return ids


def groups_for(user, organization):
    base = Group.objects.filter(organization=organization)
    if site_access.is_superuser(user) or site_access.staff_roles(user, organization):
        return base
    return base.filter(coaches__person_id__in=_person_ids(user, organization)).distinct()


def _status(enrollment: ClassEnrollment | None) -> str:
    if enrollment is None:
        return "unknown"
    if enrollment.assistant_status == ClassEnrollment.ASSISTANT_STATUS_DECLINED:
        return "declined"
    if enrollment.assistant_status == ClassEnrollment.ASSISTANT_STATUS_CONFIRMED or enrollment.confirmed:
        return "confirmed"
    return "unknown"


def _name(person) -> str:
    return f"{person.surname} {person.name}".strip()


def overview(user, organization, *, today: dt.date | None = None) -> dict:
    today = today or timezone.localdate()
    groups = list(groups_for(user, organization).prefetch_related("athletes__person").order_by("name"))
    athlete_ids = {a.pk for g in groups for a in g.athletes.all()}
    documents = ds.actual_documents(athlete_ids)
    start = timezone.make_aware(dt.datetime.combine(today, dt.time.min))
    classes = list(
        Class.objects.filter(group__in=groups, date__gte=start, date__lt=start + dt.timedelta(days=1))
        .select_related("group")
        .prefetch_related("group__athletes__person", "enrollments")
        .order_by("date")
    )
    entries = (
        CompetitionEntry.objects.filter(athlete_id__in=athlete_ids)
        .filter(Q(competition__start_date__gte=today) | Q(competition__start_date=None, competition__date__gte=today))
        .select_related("competition", "athlete__person")
        .order_by("competition__start_date", "competition__date")
    )
    starts: dict[int, dict] = {}
    for entry in entries:
        c = entry.competition
        item = starts.setdefault(c.pk, {"id": c.pk, "name": c.name, "date": c.start_date or c.date, "athletes": []})
        item["athletes"].append(_name(entry.athlete.person))
    return {
        "groups": [
            {
                "id": g.pk,
                "name": g.name,
                "athletes": [
                    {
                        "id": a.pk,
                        "name": _name(a.person),
                        "documents": [doc_payload(t, documents.get((a.pk, t)), today) for t in ds.SEASON_DOCUMENTS],
                    }
                    for a in sorted(g.athletes.all(), key=lambda a: (a.person.surname, a.person.name))
                ],
            }
            for g in groups
        ],
        "today": [
            {
                "id": c.pk,
                "start": c.date,
                "duration": c.duration,
                "group": c.group.name if c.group_id else "",
                "location": c.get_location_display() if c.location else "",
                "attendees": [
                    {
                        "athlete_id": a.pk,
                        "name": _name(a.person),
                        "status": _status(next((e for e in c.enrollments.all() if e.athlete_id == a.pk), None)),
                    }
                    for a in sorted(c.group.athletes.all(), key=lambda a: (a.person.surname, a.person.name))
                ]
                if c.group_id
                else [],
            }
            for c in classes
        ],
        "starts": list(starts.values())[:10],
    }


class CoachError(ValueError):
    pass


@transaction.atomic
def mark(user, organization, class_id: int, athlete_id: int, status: str) -> str:
    if status not in STATUSES:
        raise CoachError("Неизвестная отметка.")
    lesson = (
        Class.objects.filter(pk=class_id, group__in=groups_for(user, organization)).select_related("group").first()
    )
    if lesson is None or not lesson.group.athletes.filter(pk=athlete_id).exists():
        raise LookupError
    enrollment, _ = ClassEnrollment.objects.select_for_update().get_or_create(
        class_instance=lesson, athlete_id=athlete_id
    )
    enrollment.assistant_status = STATUSES[status]
    enrollment.confirmed = status == "confirmed"
    enrollment.save(update_fields=["assistant_status", "confirmed"])
    audit(organization, user, "coach_attendance", "class", lesson.pk, athlete=athlete_id, status=status)
    return status
