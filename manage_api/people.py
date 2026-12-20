"""Экраны менеджера по людям (BL-79, концепция person-identity, раздел 10).

- «Готовы к Кабинету»: представители действующих спортсменов с Telegram ID или телефоном, у которых нет учётной
  записи; «Пригласить» — ссылка `inv_` и ссылка WhatsApp с номером представителя (номер — только в ответе API).
- «Почему не видит»: по каждому представителю спортсмена — те же шаги, что `cabinet.access.resolve`.
- «Подсказки»: участник чата Telegram с тем же Telegram ID или ником (решение 4 — только подтверждение сотрудником:
  «Это он» ставит `linked_person`, доступ не выдаёт); данные федерации — разряд, год, другая команда.
- «Кандидаты федерации»: действующие спортсмены без связи и их кандидаты (`federations.linking`).
- «Дубли»: открытые кластеры и однофамильцы без даты рождения; «Объединить» — `people.merge.merge_people`.

В журнал (`AuditLog`) — только pk и вид подсказки, без ФИО, телефонов и Telegram ID.
"""

from __future__ import annotations

from collections import defaultdict
from urllib.parse import quote

from django.db import transaction
from django.db.models import Q
from django.db.models.functions import Lower

from access import services as access_services
from access.services import audit
from people.normalize import name_key, normalize_phone, normalize_username
from school import clubs
from school.models import Athlete, AthleteExternalLink, FamilyMember, Person
from school.visibility import REPRESENTATIVE_RELATIONS

HINT_DISMISSED = "hint_dismissed"
DUPLICATE_DISMISSED = "duplicate_dismissed"


class PeopleScreenError(ValueError):
    pass


def _name(person) -> str:
    return " ".join(x for x in (person.surname, person.name, person.middlename) if x)


def _short(person) -> str:
    return " ".join(x for x in (person.surname, person.name) if x)


def _people(organization):
    from people.services import _people as people_of

    return people_of(organization)


def _active_athlete_ids(organization) -> set[int]:
    ids = Athlete.all_objects.filter(organization=organization).values_list("pk", flat=True)
    return clubs.active_member_ids(ids, organization)


def _account_by_telegram(tg_ids) -> set[int]:
    """Telegram ID, для которых есть учётная запись (вход через бот или привязка)."""
    from django.contrib.auth import get_user_model

    from organizations.models import AuthIdentity

    tg_ids = {int(x) for x in tg_ids if x}
    if not tg_ids:
        return set()
    found = {int(v) for v in get_user_model().objects.filter(tg_id__in=tg_ids).values_list("tg_id", flat=True)}
    values = AuthIdentity.objects.filter(kind=AuthIdentity.Kind.TELEGRAM, value__in=[str(x) for x in tg_ids])
    found |= {int(v) for v in values.values_list("value", flat=True) if str(v).isdigit()}
    return found


def _whatsapp_phones(organization) -> set[str]:
    from whatsapp.models import WhatsAppChatMember

    phones = WhatsAppChatMember.all_objects.filter(organization=organization, is_active=True).exclude(phone="")
    return {normalize_phone(p) for p in phones.values_list("phone", flat=True)} - {""}


# --- «Готовы к Кабинету» -----------------------------------------------------------------------------------------


def ready(organization) -> list[dict]:
    from access.views import STATUS_EXPIRED, STATUS_LABELS, STATUS_NONE, person_statuses

    active = _active_athlete_ids(organization)
    members = (
        FamilyMember.all_objects.filter(
            organization=organization,
            relation__in=REPRESENTATIVE_RELATIONS,
            family__athlete_profiles__athlete_id__in=active,
        )
        .exclude(person=None)
        .filter(person__in=_people(organization))
        .select_related("person", "family")
        .distinct()
    )
    by_person: dict[int, dict] = {}
    for member in members:
        row = by_person.setdefault(
            member.person_id, {"member": member, "families": set(), "relation": member.get_relation_display()}
        )
        row["families"].add(member.family_id)
    if not by_person:
        return []
    children: dict[int, list[dict]] = defaultdict(list)
    from school.models import FamilyAthleteProfile

    families = {f for row in by_person.values() for f in row["families"]}
    for profile in (
        FamilyAthleteProfile.all_objects.filter(family_id__in=families, athlete_id__in=active)
        .select_related("athlete__person")
        .order_by("athlete__person__surname", "athlete__person__name")
    ):
        children[profile.family_id].append({"id": profile.athlete_id, "name": _short(profile.athlete.person)})
    statuses = person_statuses(by_person.keys(), organization)
    accounts = _account_by_telegram(row["member"].person.telegram_id for row in by_person.values())
    wa_phones = _whatsapp_phones(organization)
    out = []
    for person_id, row in by_person.items():
        person = row["member"].person
        status = statuses[person_id][0]
        if status not in (STATUS_NONE, STATUS_EXPIRED):
            continue
        if not (person.telegram_id or person.phone):
            continue
        if person.telegram_id and int(person.telegram_id) in accounts:
            continue  # учётная запись есть, но не связана — это «Почему не видит» / заявка, не приглашение
        family_id = min(row["families"])
        kids, seen = [], set()
        for fid in sorted(row["families"]):
            for child in children[fid]:
                if child["id"] not in seen:
                    seen.add(child["id"])
                    kids.append(child)
        if not kids:
            continue
        out.append(
            {
                "person_id": person_id,
                "name": _name(person),
                "relation": row["relation"],
                "family_id": family_id,
                "children": kids,
                "has_telegram_id": bool(person.telegram_id),
                "has_phone": bool(person.phone),
                "in_whatsapp": bool(person.phone) and normalize_phone(person.phone) in wa_phones,
                "status": status,
                "status_label": STATUS_LABELS[status],
            }
        )
    out.sort(key=lambda r: r["name"])
    return out


def whatsapp_link(phone: str, text: str) -> str:
    digits = "".join(ch for ch in normalize_phone(phone) if ch.isdigit())
    return f"https://wa.me/{digits}?text={quote(text)}" if digits else ""


def invite(organization, person_id: int, *, actor) -> dict:
    """Пригласить представителя: ссылка `inv_` на этого человека и, если есть телефон, ссылка WhatsApp."""
    from access.views import bot_start_link, qr_data_uri

    person = _people(organization).filter(pk=person_id).first()
    if person is None:
        raise PeopleScreenError("Человек не найден")
    member = (
        FamilyMember.all_objects.filter(
            organization=organization, person=person, relation__in=REPRESENTATIVE_RELATIONS
        )
        .order_by("family_id")
        .first()
    )
    if member is None:
        raise PeopleScreenError("Этот человек не представитель спортсмена")
    if not bot_start_link("x"):
        raise PeopleScreenError("Не задано имя бота: ссылку не построить")
    invitation, token = access_services.create_invitation(person, family=member.family, actor=actor)
    link = bot_start_link(token)
    text = f"Приглашение в Кабинет клуба «{organization.name}»: {link}"
    return {
        "person": _short(person),
        "link": link,
        "qr": qr_data_uri(link),
        "expires": invitation.expires_at,
        "whatsapp": whatsapp_link(person.phone or "", text),
    }


# --- «Почему не видит» -------------------------------------------------------------------------------------------


def _step(key: str, label: str, ok: bool, detail: str = "") -> dict:
    return {"key": key, "label": label, "ok": ok, "detail": detail}


def visibility(athlete, organization) -> dict:
    """По каждому представителю: контакт → учётная запись → доступ → согласие → видит ребёнка."""
    from access.views import (
        STATUS_ACTIVE,
        STATUS_CLOSED,
        STATUS_EXPIRED,
        STATUS_INVITED,
        STATUS_REQUEST,
        person_statuses,
    )
    from cabinet import access as cabinet_access
    from organizations.auth import user_by_telegram

    member = clubs.is_active_member(athlete.pk, organization)
    members = list(
        FamilyMember.all_objects.filter(
            organization=organization,
            family__athlete_profiles__athlete=athlete,
            relation__in=REPRESENTATIVE_RELATIONS,
        )
        .exclude(person=None)
        .select_related("person")
        .order_by("person__surname", "person__name", "pk")
        .distinct()
    )
    unique = {}
    for m in members:
        unique.setdefault(m.person_id, m)
    statuses = person_statuses(unique.keys(), organization)
    rows = []
    for person_id, m in unique.items():
        person = m.person
        status, users, invitation, request = statuses[person_id]
        contact = bool(person.telegram_id or person.phone or users)
        user = users[0] if users else (user_by_telegram(person.telegram_id) if person.telegram_id else None)
        steps = [
            _step(
                "contact",
                "Контакт",
                contact,
                "" if contact else "нет Telegram и телефона — пригласить через второго представителя",
            ),
            _step("account", "Учётная запись", user is not None, "" if user else "не входил в бот"),
        ]
        detail = {
            STATUS_INVITED: "приглашён, ещё не открыл ссылку",
            STATUS_REQUEST: "ждёт решения по заявке",
            STATUS_EXPIRED: "приглашение истекло",
            STATUS_CLOSED: "доступ закрыт",
        }.get(status, "" if status == STATUS_ACTIVE else "доступ не выдан")
        steps.append(_step("access", "Доступ", status == STATUS_ACTIVE, detail))
        sees = False
        if status == STATUS_ACTIVE and user is not None:
            state = cabinet_access.resolve(user, organization)
            consent = state.state not in (cabinet_access.CONSENT_REQUIRED, cabinet_access.CLOSED)
            steps.append(
                _step(
                    "consent",
                    "Согласие",
                    consent,
                    ""
                    if consent
                    else (
                        "клуб ещё не утвердил текст согласия"
                        if state.state == cabinet_access.CLOSED
                        else "не дал согласие"
                    ),
                )
            )
            sees = state.ready and athlete.pk in state.athlete_ids
        steps.append(_step("period", "Открытый период в клубе", member, "" if member else "спортсмен не в клубе"))
        steps.append(_step("sees", "Видит ребёнка", sees))
        failed = next((s for s in steps if not s["ok"]), None)
        actions = []
        if status != STATUS_ACTIVE:
            if person.telegram_id or person.phone:
                actions.append("invite")
            actions.append("give_access")
        rows.append(
            {
                "person_id": person_id,
                "name": _name(person),
                "relation": m.get_relation_display(),
                "steps": steps,
                "reason": (failed["detail"] or failed["label"]) if failed else "",
                "actions": actions,
            }
        )
    reachable = [r for r in rows if r["steps"][0]["ok"]]
    for r in rows:
        if not r["steps"][0]["ok"] and reachable:
            r["actions"].append("via_other")
    return {"athlete_id": athlete.pk, "is_member": member, "representatives": rows}


# --- Подсказки ---------------------------------------------------------------------------------------------------


def _dismissed(organization, action: str) -> set[tuple]:
    from organizations.models import AuditLog

    out = set()
    for target_id, payload in AuditLog.objects.filter(organization=organization, action=action).values_list(
        "target_id", "payload"
    ):
        payload = payload or {}
        if action == HINT_DISMISSED:
            out.add((payload.get("kind"), str(payload.get("ref")), str(target_id)))
        else:
            out.add(tuple(payload.get("people") or ()))
    return out


def _telegram_hints(organization, dismissed) -> list[dict]:
    from bot.models import TelegramParticipant

    people = list(
        _people(organization)
        .filter(is_external=False)
        .filter(Q(telegram_id__isnull=False) | (Q(telegram__isnull=False) & ~Q(telegram="")))
    )
    by_id = {int(p.telegram_id): p for p in people if p.telegram_id}
    by_nick = {normalize_username(p.telegram): p for p in people if p.telegram and normalize_username(p.telegram)}
    if not by_id and not by_nick:
        return []
    participants = (
        TelegramParticipant.objects.annotate(nick=Lower("username"))
        .filter(linked_person__isnull=True, is_bot=False)
        .filter(Q(user_id__in=list(by_id)) | Q(nick__in=list(by_nick)))
        .order_by("user_id", "pk")
    )
    out, seen = [], set()
    for part in participants:
        person, matched = by_id.get(part.user_id), "telegram_id"
        if person is None:
            person, matched = by_nick.get((part.username or "").lower()), "username"
        if person is None or (part.user_id, person.pk) in seen:
            continue
        seen.add((part.user_id, person.pk))
        ref = str(part.pk)
        if ("telegram", ref, str(person.pk)) in dismissed:
            continue
        shown = " ".join(x for x in (part.first_name, part.last_name) if x) or "участник без имени"
        out.append(
            {
                "kind": "telegram",
                "ref": ref,
                "person_id": person.pk,
                "person": _name(person),
                "title": f"Участник чата Telegram: {shown}",
                "detail": "совпал Telegram ID" if matched == "telegram_id" else "совпал ник",
                "can_accept": True,
            }
        )
    return out


def _latest_rank(external) -> str:
    from federations.models import RaceResult

    row = (
        RaceResult.objects.filter(athlete=external)
        .filter(~Q(rank_achieved="") | ~Q(rank_before=""))
        .order_by("-protocol__competition__date_start", "-pk")
        .values_list("rank_achieved", "rank_before")
        .first()
    )
    if not row:
        return ""
    return row[0] or row[1]


def _federation_hints(organization, dismissed) -> list[dict]:
    from federations.linking import team_aliases
    from people.normalize import normalize_name

    aliases = team_aliases(organization)
    ranks = {code for code, _label in Athlete.RANK_CHOICES}
    out = []
    links = (
        AthleteExternalLink.all_objects.filter(organization=organization)
        .select_related("athlete__person", "external_athlete__source")
        .order_by("athlete__person__surname", "pk")
    )
    for link in links:
        athlete, ext = link.athlete, link.external_athlete
        person = athlete.person
        candidates = []
        year = person.date_of_birth.year if person.date_of_birth else None
        if ext.birth_year and year != ext.birth_year:
            text = (
                f"В федерации год рождения {ext.birth_year}, в карточке даты нет"
                if year is None
                else f"В федерации год рождения {ext.birth_year}, в карточке {year}"
            )
            candidates.append(("fed_year", f"{ext.pk}:{ext.birth_year}", text, False))
        rank = _latest_rank(ext)
        if rank and rank in ranks and rank != (athlete.rank or ""):
            candidates.append(("fed_rank", f"{ext.pk}:{rank}", f"Разряд по протоколу: {rank}", True))
        if ext.team and normalize_name(ext.team) not in aliases:
            candidates.append(
                (
                    "fed_team",
                    f"{ext.pk}:{normalize_name(ext.team)}",
                    f"Другая команда: {ext.team} — проверить период в клубе",
                    False,
                )
            )
        for kind, ref, text, can_accept in candidates:
            if (kind, ref, str(person.pk)) in dismissed:
                continue
            out.append(
                {
                    "kind": kind,
                    "ref": ref,
                    "person_id": person.pk,
                    "athlete_id": athlete.pk,
                    "person": _name(person),
                    "title": text,
                    "detail": ext.source.name,
                    "can_accept": can_accept,
                }
            )
    return out


def hints(organization) -> list[dict]:
    dismissed = _dismissed(organization, HINT_DISMISSED)
    return _telegram_hints(organization, dismissed) + _federation_hints(organization, dismissed)


def _find_hint(organization, kind: str, ref: str, person_id: int) -> dict:
    for hint in hints(organization):
        if hint["kind"] == kind and hint["ref"] == str(ref) and hint["person_id"] == person_id:
            return hint
    raise PeopleScreenError("Подсказка уже неактуальна")


@transaction.atomic
def accept_hint(organization, kind: str, ref: str, person_id: int, *, actor) -> str:
    hint = _find_hint(organization, kind, ref, person_id)
    if not hint["can_accept"]:
        raise PeopleScreenError("Эту подсказку можно только скрыть")
    person = Person.all_objects.get(pk=person_id, organization=organization)
    if kind == "telegram":
        from bot.models import TelegramParticipant

        participant = TelegramParticipant.objects.get(pk=int(ref))
        TelegramParticipant.objects.filter(user_id=participant.user_id, linked_person__isnull=True).update(
            linked_person=person, linked_by=actor if getattr(actor, "pk", None) else None
        )
        detail = "Участник чата связан с человеком. Доступ — только через «Дать доступ»"
    else:  # fed_rank
        athlete = Athlete.all_objects.get(pk=hint["athlete_id"], organization=organization)
        athlete.rank = ref.split(":", 1)[1]
        athlete.save(update_fields=["rank"])
        detail = "Разряд записан в карточку"
    audit(organization, actor, "hint_accepted", "person", person.pk, kind=kind)
    return detail


def dismiss_hint(organization, kind: str, ref: str, person_id: int, *, actor) -> None:
    _find_hint(organization, kind, ref, person_id)
    audit(organization, actor, HINT_DISMISSED, "person", person_id, kind=kind, ref=str(ref))


# --- «Кандидаты федерации» ---------------------------------------------------------------------------------------


def federation_candidates(organization, *, limit: int = 5) -> list[dict]:
    from federations import linking

    active = _active_athlete_ids(organization)
    linked = set(
        AthleteExternalLink.all_objects.filter(organization=organization).values_list("athlete_id", flat=True)
    )
    aliases = linking.team_aliases(organization)
    athletes = (
        Athlete.all_objects.filter(organization=organization, pk__in=active - linked)
        .filter(person__in=_people(organization).filter(is_external=False))
        .select_related("person")
        .order_by("person__surname", "person__name", "pk")
    )
    out = []
    for athlete in athletes:
        found = linking.candidates(athlete, organization, aliases=aliases)[:limit]
        if found:
            person = athlete.person
            out.append(
                {
                    "athlete_id": athlete.pk,
                    "name": _name(person),
                    "date_of_birth": person.date_of_birth,
                    "candidates": [c.as_dict() for c in found],
                }
            )
    return out


# --- «Дубли» -----------------------------------------------------------------------------------------------------


def _person_row(person, athlete_ids: dict[int, int], suggested: bool = False) -> dict:
    return {
        "person_id": person.pk,
        "name": _name(person),
        "date_of_birth": person.date_of_birth,
        "athlete_id": athlete_ids.get(person.pk),
        "suggested": suggested,
    }


def duplicates(organization) -> dict:
    from members.models import PersonDuplicateCluster

    people = _people(organization)
    alive = set(people.values_list("pk", flat=True))
    athlete_ids = dict(Athlete.all_objects.filter(organization=organization).values_list("person_id", "pk"))
    clusters = []
    for cluster in (
        PersonDuplicateCluster.all_objects.filter(organization=organization, status=PersonDuplicateCluster.STATUS_OPEN)
        .prefetch_related("items__person")
        .order_by("-confidence", "pk")
    ):
        items = [item for item in cluster.items.all() if item.person_id in alive]
        if len(items) < 2:
            continue
        clusters.append(
            {
                "id": cluster.pk,
                "confidence": cluster.confidence,
                "reason": cluster.reason_summary,
                "people": [_person_row(i.person, athlete_ids, i.is_suggested_master) for i in items],
            }
        )
    dismissed = _dismissed(organization, DUPLICATE_DISMISSED)
    groups: dict[str, list] = defaultdict(list)
    for person in people.filter(is_external=False, pk__in=list(athlete_ids)).order_by("pk"):
        key = name_key(person.surname, person.name)
        if key:
            groups[key].append(person)
    namesakes = []
    for members in groups.values():
        if len(members) < 2 or all(p.date_of_birth for p in members):
            continue
        ids = tuple(sorted(p.pk for p in members))
        if ids in dismissed:
            continue
        namesakes.append({"key": "-".join(map(str, ids)), "people": [_person_row(p, athlete_ids) for p in members]})
    namesakes.sort(key=lambda g: g["people"][0]["name"])
    return {"clusters": clusters, "namesakes": namesakes}


def merge(organization, keep_id: int, drop_id: int, *, actor, dry_run: bool, cluster_id: int | None = None) -> dict:
    from members.models import PersonDuplicateCluster
    from people.merge import MergeError, merge_people

    people = _people(organization)
    keep, drop = people.filter(pk=keep_id).first(), people.filter(pk=drop_id).first()
    if keep is None or drop is None:
        raise PeopleScreenError("Человек не найден")
    cluster = None
    if cluster_id:
        cluster = PersonDuplicateCluster.all_objects.filter(pk=cluster_id, organization=organization).first()
        if cluster is None:
            raise PeopleScreenError("Группа дублей не найдена")
    try:
        report = merge_people(
            keep, drop, actor=actor, dry_run=dry_run, cluster=cluster, job=cluster.job if cluster else None
        )
    except MergeError as exc:
        raise PeopleScreenError(str(exc)) from exc
    if cluster is not None and not dry_run:
        left = cluster.items.filter(person__in=_people(organization)).count()
        if left < 2:
            cluster.status = PersonDuplicateCluster.STATUS_MERGED
            cluster.save(update_fields=["status"])
    return report.as_dict()


def dismiss_duplicates(organization, *, actor, cluster_id: int | None = None, person_ids=None) -> None:
    """«Разные люди»: кластер пропускается, группа однофамильцев больше не показывается."""
    from members.models import PersonDuplicateCluster

    if cluster_id:
        cluster = PersonDuplicateCluster.all_objects.filter(pk=cluster_id, organization=organization).first()
        if cluster is None:
            raise PeopleScreenError("Группа дублей не найдена")
        cluster.status = PersonDuplicateCluster.STATUS_SKIPPED
        cluster.save(update_fields=["status"])
        audit(organization, actor, DUPLICATE_DISMISSED, "cluster", cluster.pk)
        return
    ids = sorted({int(x) for x in person_ids or []})
    if len(ids) < 2 or _people(organization).filter(pk__in=ids).count() != len(ids):
        raise PeopleScreenError("Нужны хотя бы два человека этой организации")
    audit(organization, actor, DUPLICATE_DISMISSED, "person", ids[0], people=ids)
