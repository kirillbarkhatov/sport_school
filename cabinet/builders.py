"""Данные экранов Кабинета (К2, К3, К6) — только поля экранов (минимизация, раздел 6 концепции).

Не отдаются: контакты других родителей, финансы, комментарии тренера, файлы документов (файлы — BL-38).
Сроки медицинских справок видны и без согласия на сведения о здоровье — так решено в BL-48.
"""

from __future__ import annotations

import datetime as dt

from django.utils import timezone

from access.services import REPRESENTATIVE_RELATIONS
from organizations.models import Membership
from school import clubs, document_status
from school.models import Class, ClassEnrollment, DocumentType, FamilyMember

TRAINING_DAYS = 14
# Документы в карточке спортсмена — документы сезона (school.document_status), с BL-40 и ОМС
CARD_DOCUMENTS = document_status.SEASON_DOCUMENTS


def _age(born: dt.date | None, today: dt.date) -> int | None:
    if not born:
        return None
    return today.year - born.year - ((today.month, today.day) < (born.month, born.day))


def _club_label(athlete) -> str:
    """Клуб сейчас по истории клубов (BL-57); без истории — как раньше, по `Person.club`."""
    current = clubs.current_club(athlete)
    if current.state != clubs.UNKNOWN:
        return current.label
    person = athlete.person
    return person.club.name if person.club_id else ""


def short_name(person) -> str:
    """«Петров П.» — для тренера в профиле."""
    if person is None:
        return ""
    initial = f" {person.name[0]}." if person.name else ""
    return f"{person.surname or ''}{initial}".strip()


def document_chips(athlete, today: dt.date) -> list[dict]:
    documents = document_status.actual_documents([athlete.pk], CARD_DOCUMENTS)
    return document_status.chips(athlete.pk, documents, today, CARD_DOCUMENTS)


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
        "first_season": athlete.get_first_season_display()
        if athlete.first_season and athlete.first_season != "unknown"
        else "",
        "club": _club_label(athlete),
        "former_clubs": clubs.former_clubs(athlete),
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


# --- Карточки документов (BL-53, макет К3) -----------------------------------------------------------------


def status_words(status: str, link, today: dt.date) -> str:
    """Статус словами для родителя — без значков и «?»."""
    if link is None:
        return "нет документа — загрузите"
    paper = link.document_id is None
    until = link.valid_until
    if link.doc_type not in document_status.DATED:
        return "есть у клуба (бумажный оригинал)" if paper else "есть"
    if status == document_status.NO_DATE:
        text = "срок не указан — уточняем у клуба"
    elif status == document_status.EXPIRED:
        text = f"истёк {until:%d.%m.%Y} — загрузите новый"
    elif status == document_status.EXPIRING:
        text = f"истекает {until:%d.%m.%Y} — пора обновить"
    else:
        text = f"действует до {until:%d.%m.%Y}"
    return f"{text} · есть у клуба (бумажный оригинал)" if paper else text


def document_cards(athlete, today: dt.date, *, user, health_files: bool) -> list[dict]:
    from cabinet.models import DocumentSubmission

    from .submissions import HEALTH_TYPES

    links = list(
        athlete.documents.filter(doc_type__in=CARD_DOCUMENTS).select_related("document").order_by("-created_at")
    )
    actual = document_status.actual_documents([athlete.pk], CARD_DOCUMENTS)
    pending = set(
        DocumentSubmission.objects.filter(
            athlete=athlete, submitted_by=user, status=DocumentSubmission.Status.PENDING
        ).values_list("doc_type", flat=True)
    )
    cards = []
    for doc_type in CARD_DOCUMENTS:
        link = actual.get((athlete.pk, doc_type))
        status = document_status.status_for(doc_type, link, today)
        viewable = doc_type not in HEALTH_TYPES or health_files
        cards.append(
            {
                "type": doc_type,
                "label": DocumentType(doc_type).label,
                "status": status,
                "text": status_words(status, link, today),
                "valid_until": link.valid_until if link else None,
                "has_file": bool(link and link.document_id),
                "paper_original": bool(link and link.paper_original),
                "link_id": link.pk if link else None,
                "can_open": bool(link and link.document_id and viewable),
                "pending": doc_type in pending,
                "history": [
                    {
                        "id": h.pk,
                        "created_at": h.created_at,
                        "valid_until": h.valid_until,
                        "has_file": h.document_id is not None,
                        "can_open": bool(h.document_id and viewable),
                    }
                    for h in links
                    if h.doc_type == doc_type and (link is None or h.pk != link.pk)
                ][:10],
            }
        )
    return cards
