"""«Пригласить представителя» в Кабинете (BL-68).

Представитель вводит ФИО и отношение второго представителя → человек и член семьи создаются через
`create_representative`, ссылка — через `create_invitation(needs_approval=True)`: получатель нажимает «Старт»,
«Да, это я» — и в «Доступ» менеджеру приходит заявка с пометкой, кто пригласил; одобрение — «Связать» (`grant`).
Telegram ID вводить не нужно. Одно действующее приглашение на человека (новое заменяет прежнее), срок 7 дней,
отмена пригласившим, не больше `DAILY_LIMIT` приглашений от одного представителя в сутки.
"""

from __future__ import annotations

import datetime as dt
from urllib.parse import quote

from django.db import transaction
from django.utils import timezone

from access import services as access_services
from access.models import RepresentativeInvitation
from access.representatives import athlete_family, create_representative
from access.services import REPRESENTATIVE_RELATIONS, AccessError
from access.views import STATUS_ACTIVE, bot_start_link, person_statuses
from school.models import Athlete, Family, FamilyMember, Person

from . import builders

DAILY_LIMIT = 5
# Кого можно пригласить из Кабинета — те же взрослые роли, что дают доступ к детям
RELATIONS = [(value, label) for value, label in FamilyMember.FAMILY_RELATION if value in REPRESENTATIVE_RELATIONS]


class InviteError(ValueError):
    pass


def _family(athlete: Athlete, inviter: Person, actor) -> Family:
    """Семья спортсмена, где пригласивший — взрослый член; совершеннолетний спортсмен — своя семья."""
    family = (
        Family.objects.filter(athlete_profiles__athlete=athlete, members__person=inviter)
        .filter(members__relation__in=REPRESENTATIVE_RELATIONS)
        .order_by("pk")
        .first()
    )
    if family is None and athlete.person_id == inviter.pk:
        family = athlete_family(athlete, create=True, actor=actor)
    if family is None:
        raise InviteError("Пригласить можно только в свою семью.")
    return family


def _state(invitation: RepresentativeInvitation) -> str:
    return {
        RepresentativeInvitation.State.OPEN: "open",
        RepresentativeInvitation.State.ACCEPTED: "accepted",
        RepresentativeInvitation.State.EXPIRED: "expired",
        RepresentativeInvitation.State.REVOKED: "revoked",
    }[invitation.state]


def overview(athlete: Athlete, user, organization) -> dict:
    """Кто уже имеет доступ (только роли, как в профиле) и свои приглашения к этому спортсмену."""
    families = Family.objects.filter(athlete_profiles__athlete=athlete).values("pk")
    invitations = list(
        RepresentativeInvitation.objects.filter(created_by=user, needs_approval=True, family_id__in=families)
        .select_related("person")
        .order_by("-created_at")[:10]
    )
    statuses = person_statuses({i.person_id for i in invitations}, organization)
    relations = {
        (m.family_id, m.person_id): m.get_relation_display().lower()
        for m in FamilyMember.objects.filter(family_id__in=families)
    }
    return {
        "with_access": builders.representatives(athlete, organization),
        "invitations": [
            {
                "id": i.pk,
                "name": f"{i.person.name} {i.person.surname}".strip(),
                "relation": relations.get((i.family_id, i.person_id), ""),
                "state": "active" if statuses.get(i.person_id, ("",))[0] == STATUS_ACTIVE else _state(i),
                "expires_at": i.expires_at,
            }
            for i in invitations
        ],
        "relations": [{"value": v, "label": str(label)} for v, label in RELATIONS],
        "limit_left": max(DAILY_LIMIT - _today_count(user), 0),
    }


def _today_count(user) -> int:
    since = timezone.now() - dt.timedelta(days=1)
    return RepresentativeInvitation.objects.filter(created_by=user, needs_approval=True, created_at__gte=since).count()


def share_url(link: str, organization) -> str:
    """Кнопка «Поделиться» Telegram: ссылка и короткий текст без имён детей."""
    text = f"Приглашение в Кабинет «{organization.name}»: откройте ссылку и нажмите «Старт»."
    return f"https://t.me/share/url?url={quote(link, safe='')}&text={quote(text, safe='')}"


def invite(
    athlete: Athlete, *, inviter: Person, user, organization, surname: str, name: str, middlename: str, relation: str
) -> dict:
    if _today_count(user) >= DAILY_LIMIT:
        raise InviteError("Сегодня приглашений уже много — попробуйте завтра.")
    with transaction.atomic():
        family = _family(athlete, inviter, user)
        try:
            created = create_representative(
                family, surname=surname, name=name, middlename=middlename, relation=relation, actor=user
            )
        except AccessError as exc:
            raise InviteError(str(exc)) from exc
        person = created.person
        if person.pk == inviter.pk:
            raise InviteError("Это вы — пригласить можно другого человека.")
        status = person_statuses({person.pk}, organization)[person.pk][0]
        if status == STATUS_ACTIVE:
            raise InviteError("У этого человека уже есть доступ.")
        invitation, token = access_services.create_invitation(person, family=family, actor=user, needs_approval=True)
    link = bot_start_link(token)
    return {
        "id": invitation.pk,
        "link": link,
        "share_url": share_url(link, organization) if link else "",
        "expires_at": invitation.expires_at,
    }


def cancel(invitation_id: int, *, user, athlete: Athlete) -> None:
    families = Family.objects.filter(athlete_profiles__athlete=athlete).values("pk")
    invitation = RepresentativeInvitation.objects.filter(
        pk=invitation_id, created_by=user, needs_approval=True, family_id__in=families
    ).first()
    if invitation is None:
        raise RepresentativeInvitation.DoesNotExist
    try:
        access_services.revoke_invitation(invitation, user)
    except AccessError as exc:
        raise InviteError(str(exc)) from exc
