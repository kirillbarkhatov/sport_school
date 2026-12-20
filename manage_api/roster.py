"""Данные экранов кабинета менеджера (BL-58): состав сезона, сводка, карточка спортсмена.

Статусы документов — общее правило `school.document_status` (реестр, Кабинет); здесь — подписи словами и
признаки «отмечено, файла нет», «две карточки». Состав текущего сезона — открытые периоды в клубе организации,
прошлого — периоды, пересекающие сезон (`school.seasons.roster`).
"""

from __future__ import annotations

import datetime as dt
from collections import Counter, defaultdict

from django.db.models import Prefetch, Q
from django.utils import timezone

from organizations.models import AuditLog
from school import clubs, seasons
from school import document_status as ds
from school.club_import import normalize_name
from school.models import Athlete, AthleteDocument, DocumentType, FamilyMember, Group

DOC_TYPES = ds.SEASON_DOCUMENTS
ACTION_LABELS = {
    "cabinet_contacts_changed": "Представитель изменил контакты в Кабинете",
    "data_change_proposed": "Предложено исправление данных из Кабинета",
    "data_change_accepted": "Исправление данных принято",
    "data_change_rejected": "Исправление данных отклонено",
    "athlete_merge": "Объединены карточки",
    "club_membership_open": "Открыт период в клубе",
    "club_membership_close": "Закрыт период в клубе",
    "club_membership_add": "Добавлен период",
    "club_membership_update": "Изменён период",
    "club_membership_delete": "Удалён период",
    "manage_athlete_create": "Карточка создана",
    "manage_athlete_update": "Карточка изменена",
    "manage_document_upload": "Загружен документ",
    "manage_document_update": "Изменён документ",
    "manage_document_make_current": "Документ сделан действующим",
    "access_granted": "Представителю выдан доступ",
    "access_family_created": "Создана семья",
    "manage_external_link": "Связан со спортсменом федерации",
    "external_link_auto": "Связан со спортсменом федерации автоматически (точное совпадение)",
    "manage_external_unlink": "Связь со спортсменом федерации снята",
    "manage_external_reject": "Кандидат федерации отклонён",
    "manage_club_protocol_names": "Изменено «Название в протоколах»",
    "hint_accepted": "Подсказка принята",
    "hint_dismissed": "Подсказка скрыта",
    "manage_document_open": "Открыт файл документа",
    "manage_photo_upload": "Загружено фото",
    "manage_athlete_leave": "Отмечен уход из клуба",
    "manage_athlete_return": "Возвращён в состав",
    "manage_photo_delete": "Фото удалено",
}


def status_text(doc_type: str, doc: AthleteDocument | None, today: dt.date) -> str:
    status = ds.status_for(doc_type, doc, today)
    if doc is None:
        return "нет документа"
    paper = doc.document_id is None
    prefix = "есть у клуба, файла нет" if paper else ""
    if doc_type not in ds.DATED:
        return prefix or "есть"
    until = doc.valid_until
    if status == ds.NO_DATE:
        text = "срок не указан"
    elif status == ds.EXPIRED:
        text = f"истёк {until:%d.%m.%Y}"
    elif status == ds.EXPIRING:
        text = f"истекает {until:%d.%m}"
    else:
        text = f"до {until:%d.%m.%Y}"
    return f"{text} · {prefix}" if prefix else text


def doc_payload(doc_type: str, doc: AthleteDocument | None, today: dt.date) -> dict:
    return {
        "type": doc_type,
        "label": DocumentType(doc_type).label,
        "status": ds.status_for(doc_type, doc, today),
        "text": status_text(doc_type, doc, today),
        "valid_until": doc.valid_until if doc else None,
        "link_id": doc.pk if doc else None,
        "has_file": bool(doc and doc.document_id),
        "paper_original": bool(doc and doc.paper_original),
    }


def age_group(born: dt.date | None) -> str:
    """Возрастная группа — пара лет рождения с нечётного (как группы стартов ФГС: 2013–2014)."""
    if born is None:
        return "Без даты рождения"
    start = born.year if born.year % 2 else born.year - 1
    return f"{start}–{start + 1}"


def _club(organization):
    found = clubs.organization_clubs(organization)
    return found[0] if found else None


def season_athletes(organization, season: str):
    club = _club(organization)
    if club is None:
        return Athlete.objects.none()
    base = Athlete.objects.filter(organization=organization)
    if season == seasons.current_season():
        return base.filter(
            club_memberships__club=club, club_memberships__season_to="", club_memberships__date_to__isnull=True
        ).distinct()
    return seasons.roster(season, club, base)


def duplicate_ids(organization) -> set[int]:
    keys = defaultdict(list)
    for pk, surname, name, born in Athlete.objects.filter(organization=organization).values_list(
        "pk", "person__surname", "person__name", "person__date_of_birth"
    ):
        keys[(normalize_name(surname), normalize_name(name), born)].append(pk)
    return {pk for ids in keys.values() if len(ids) > 1 for pk in ids}


def photo_url(athlete) -> str:
    from .files import photo_url as signed

    return signed(athlete)


def roster(organization, season: str, *, today: dt.date | None = None) -> dict:
    today = today or timezone.localdate()
    athletes = list(
        season_athletes(organization, season)
        .select_related("person")
        .prefetch_related(Prefetch("groups_athletes", queryset=Group.objects.order_by("name")))
        .order_by("person__surname", "person__name", "pk")
    )
    documents = ds.actual_documents(a.pk for a in athletes)
    dupes = duplicate_ids(organization)
    rows = []
    summary = {t: Counter() for t in DOC_TYPES}
    attention_total = no_file_total = 0
    for athlete in athletes:
        person = athlete.person
        docs = [doc_payload(t, documents.get((athlete.pk, t)), today) for t in DOC_TYPES]
        attention = any(d["status"] in ds.ATTENTION for d in docs)
        no_file = any(d["link_id"] and not d["has_file"] for d in docs)
        attention_total += attention
        no_file_total += no_file
        for d in docs:
            summary[d["type"]][d["status"]] += 1
        rows.append(
            {
                "id": athlete.pk,
                "surname": person.surname or "",
                "name": person.name or "",
                "middlename": person.middlename or "",
                "date_of_birth": person.date_of_birth,
                "gender": person.gender or "",
                "age_group": age_group(person.date_of_birth),
                "groups": [g.name for g in athlete.groups_athletes.all()],
                "rank": athlete.rank or "",
                "photo_url": photo_url(athlete),
                "documents": docs,
                "attention": attention,
                "no_file": no_file,
                "duplicate": athlete.pk in dupes,
            }
        )
    return {
        "season": season,
        "season_label": seasons.label(season),
        "read_only": season != seasons.current_season(),
        "rows": rows,
        "summary": {
            "total": len(rows),
            "attention": attention_total,
            "no_file": no_file_total,
            "documents": [
                {"type": t, "label": DocumentType(t).label, **{s: summary[t][s] for s in ds.STATUSES}}
                for t in DOC_TYPES
            ],
        },
    }


def representatives(athlete) -> list[dict]:
    from access.services import REPRESENTATIVE_RELATIONS
    from access.views import STATUS_LABELS, person_statuses

    members = list(
        FamilyMember.objects.filter(family__athlete_profiles__athlete=athlete, relation__in=REPRESENTATIVE_RELATIONS)
        # человека удалили или объединили (SET_NULL) — без имени показывать нечего
        .exclude(person=None)
        .select_related("person")
        .order_by("person__surname", "person__name", "pk")
        .distinct()
    )
    statuses = person_statuses({m.person_id for m in members}, athlete.organization)
    out, seen = [], set()
    for member in members:
        if member.person_id in seen:  # человек в двух семьях спортсмена
            continue
        seen.add(member.person_id)
        p = member.person
        status = statuses[member.person_id][0]
        out.append(
            {
                "person_id": p.pk,
                "name": " ".join(x for x in (p.surname, p.name, p.middlename) if x),
                "relation": member.get_relation_display(),
                "has_telegram": bool(p.telegram_id or p.linked_users.exclude(tg_id=None).exists()),
                "has_telegram_id": bool(p.telegram_id),
                "status": status,
                "status_label": STATUS_LABELS[status],
            }
        )
    return out


def athlete_documents(athlete, today: dt.date) -> list[dict]:
    out = []
    for link in (
        AthleteDocument.objects.filter(athlete=athlete)
        .select_related("document")
        .order_by("doc_type", "-is_actual", "-created_at")
    ):
        out.append(
            {
                "id": link.pk,
                "type": link.doc_type,
                "label": link.get_doc_type_display(),
                "is_actual": link.is_actual,
                "status": ds.status_for(link.doc_type, link, today) if link.is_actual else "history",
                "text": status_text(link.doc_type, link, today) if link.is_actual else "в истории",
                "valid_until": link.valid_until,
                "issued_at": link.issued_at,
                "has_file": link.document_id is not None,
                "file_name": (link.document.original_name if link.document_id else "") or "",
                "paper_original": link.paper_original,
                "comment": link.comment,
                "created_at": link.created_at,
            }
        )
    return out


def journal(athlete, limit: int = 50) -> list[dict]:
    entries = (
        AuditLog.objects.filter(organization_id=athlete.organization_id)
        .filter(Q(target_type="athlete", target_id=str(athlete.pk)) | Q(payload__athlete=athlete.pk))
        .select_related("actor")
        .order_by("-created_at")[:limit]
    )
    out = []
    for entry in entries:
        actor = entry.actor
        out.append(
            {
                "at": entry.created_at,
                "action": entry.action,
                "text": ACTION_LABELS.get(entry.action, entry.action),
                "actor": (actor.get_full_name() or actor.email or "") if actor else "",
            }
        )
    return out


def athlete_card(athlete, organization, *, today: dt.date | None = None) -> dict:
    today = today or timezone.localdate()
    person = athlete.person
    current = clubs.current_club(athlete)
    actual = ds.actual_documents([athlete.pk])
    is_member = clubs.is_active_member(athlete.pk, organization)
    return {
        "id": athlete.pk,
        "surname": person.surname or "",
        "name": person.name or "",
        "middlename": person.middlename or "",
        "date_of_birth": person.date_of_birth,
        "gender": person.gender or "",
        "age_group": age_group(person.date_of_birth),
        "groups": [{"id": g.pk, "name": g.name} for g in athlete.groups_athletes.order_by("name")],
        "rank": athlete.rank or "",
        "first_season": athlete.first_season if athlete.first_season != "unknown" else "",
        "first_season_label": athlete.get_first_season_display()
        if athlete.first_season and athlete.first_season != "unknown"
        else "",
        "club": current.label if current.state != clubs.UNKNOWN else (person.club.name if person.club_id else ""),
        "is_member": is_member,
        "former_clubs": clubs.former_clubs(athlete),
        "photo_url": photo_url(athlete),
        "representatives": representatives(athlete),
        "external": [
            {
                "id": link.external_athlete.pk,
                "source": link.external_athlete.source.name,
                "full_name": link.external_athlete.full_name,
                "birth_year": link.external_athlete.birth_year,
                "profile_url": link.external_athlete.profile_url,
                "auto": link.created_by_id is None,
            }
            for link in athlete.external_links.select_related("external_athlete__source").order_by("pk")
        ],
        "season_documents": [doc_payload(t, actual.get((athlete.pk, t)), today) for t in DOC_TYPES],
        "documents": athlete_documents(athlete, today),
        "periods": [
            {
                **p,
                "season_from_label": seasons.label(p["season_from"]),
                "season_to_label": seasons.label(p["season_to"]),
            }
            for p in clubs.history(athlete)
        ],
        "journal": journal(athlete),
        "duplicate": athlete.pk in duplicate_ids(organization),
    }
