"""Кто открыл Кабинет и что ему можно (BL-37, экран К1).

Проверяется на каждом запросе по базе, без кэша:
пользователь по Telegram id → участник организации с действующим доступом → связан с человеком → согласие на
текущую версию текста → спортсмены его семей (взрослый член семьи: мама, папа, опекун, представитель, бабушка,
дедушка) и он сам, если он совершеннолетний спортсмен; из них — только действующие члены клуба организации
(открытый период `ClubMembership`, BL-56). Нет таких — «Доступ закрыт». Позже вместо семей — `Guardianship` (BL-43).
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

from django.db.models import QuerySet
from django.utils import timezone

from access.services import REPRESENTATIVE_RELATIONS
from consents import services as consents
from organizations.auth import person_for
from organizations.models import Membership
from organizations.permissions import has_site_access
from school import clubs
from school.models import Athlete
from users.models import UserPersonLink, UserPersonLinkStatus

# Состояния К1
NO_ACCOUNT = "no_account"  # нет учётной записи с этим Telegram
PENDING = "pending"  # заявка на рассмотрении
REVOKED = "revoked"  # доступ закрыт
CLOSED = "closed"  # клуб ещё не утвердил текст согласия (BL-49)
CONSENT_REQUIRED = "consent_required"
READY = "ready"


@dataclass
class CabinetAccess:
    state: str
    user: object = None
    person: object = None
    scope: consents.ConsentScope | None = None
    athlete_ids: list[int] = field(default_factory=list)

    @property
    def ready(self) -> bool:
        return self.state == READY


def _is_adult(person) -> bool:
    if not person or not person.date_of_birth:
        return False
    today = timezone.localdate()
    try:
        eighteen = person.date_of_birth.replace(year=person.date_of_birth.year + 18)
    except ValueError:  # 29 февраля
        eighteen = person.date_of_birth + dt.timedelta(days=365 * 18 + 5)
    return eighteen <= today


def athletes_for(person) -> QuerySet:
    """Спортсмены, которых видит человек: дети его семей и он сам (18+)."""
    queryset = Athlete.objects.filter(
        family_profiles__family__members__person=person,
        family_profiles__family__members__relation__in=REPRESENTATIVE_RELATIONS,
    )
    if _is_adult(person):
        queryset = queryset | Athlete.objects.filter(person=person)
    return queryset.distinct()


def resolve(user, organization) -> CabinetAccess:
    if user is None:
        return CabinetAccess(NO_ACCOUNT)
    link = UserPersonLink.all_objects.filter(user=user).first()
    person = person_for(user, organization)
    if not has_site_access(user, organization) or person is None:
        membership = Membership.objects.filter(user=user, organization=organization).first()
        closed = membership is not None and membership.status in (
            Membership.Status.SUSPENDED,
            Membership.Status.LEFT,
        )
        if closed or (link is not None and link.status == UserPersonLinkStatus.REJECTED):
            return CabinetAccess(REVOKED, user=user)
        return CabinetAccess(PENDING, user=user)
    scope = consents.scope_for(user, organization)
    if scope.state == "no_text":
        return CabinetAccess(CLOSED, user=user, person=person, scope=scope)
    if scope.state != "given":
        return CabinetAccess(CONSENT_REQUIRED, user=user, person=person, scope=scope)
    ids = visible_athlete_ids(athletes_for(person).values_list("pk", flat=True), organization)
    if not ids:
        # BL-56: Кабинет — только для семей действующих членов клуба; нет таких спортсменов — «Доступ закрыт»
        return CabinetAccess(REVOKED, user=user, person=person, scope=scope)
    return CabinetAccess(READY, user=user, person=person, scope=scope, athlete_ids=ids)


def visible_athlete_ids(candidate_ids, organization) -> list[int]:
    """Спортсмены, открытые в Кабинете: открыт период в клубе организации (BL-56, BL-57)."""
    candidates = list(candidate_ids)
    active = clubs.active_member_ids(candidates, organization)
    return [pk for pk in candidates if pk in active]
