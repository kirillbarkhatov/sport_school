"""Страница «Доступ» (BL-35): семьи → спортсмены → представители, заявки, приглашения, отзыв.

Только суперпользователь (решение BL-45 по умолчанию). Данные — текущей организации (OrgOwned, контекст адреса).
"""

from __future__ import annotations

import base64
from dataclasses import dataclass, field

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.db.models import Prefetch, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.cache import never_cache
from django.views.generic import TemplateView

from organizations.models import AuditLog, Membership
from organizations.scoping import scope_organization
from school.models import Family, FamilyAthleteProfile, FamilyMember, Person
from users.models import UserPersonLink, UserPersonLinkStatus

from . import services
from .models import RepresentativeInvitation

STATUS_ACTIVE = "active"
STATUS_INVITED = "invited"
STATUS_REQUEST = "request"
STATUS_EXPIRED = "expired"
STATUS_NONE = "none"
STATUS_CLOSED = "closed"
STATUS_LABELS = {
    STATUS_ACTIVE: "есть доступ",
    STATUS_INVITED: "приглашён",
    STATUS_REQUEST: "заявка",
    STATUS_EXPIRED: "приглашение истекло",
    STATUS_NONE: "нет учётной записи",
    STATUS_CLOSED: "доступ закрыт",
}


class SuperuserRequiredMixin(LoginRequiredMixin):
    """Только суперпользователь. Кто ещё выдаёт доступ — решение владельца BL-45."""

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and not request.user.is_superuser:
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)


def bot_start_link(token: str) -> str:
    bot = (getattr(settings, "BOT_NAME", "") or "").lstrip("@")
    return f"https://t.me/{bot}?start={services.START_PREFIX}{token}" if bot else ""


def qr_data_uri(text: str) -> str:
    """QR ссылки картинкой SVG в data: URI — без внешних сервисов (ссылка содержит токен)."""
    import segno

    svg = segno.make(text, error="m").svg_inline(scale=4, border=2)
    return "data:image/svg+xml;base64," + base64.b64encode(svg.encode()).decode()


@dataclass
class Representative:
    member: FamilyMember
    status: str
    users: list = field(default_factory=list)
    invitation: RepresentativeInvitation | None = None
    request: UserPersonLink | None = None

    @property
    def status_label(self) -> str:
        return STATUS_LABELS[self.status]


@dataclass
class FamilyRow:
    family: Family
    athletes: list
    representatives: list


def _person_users(person_ids, organization) -> dict[int, list]:
    """Учётные записи, связанные с людьми: Membership.person этой организации или User.person."""
    User = get_user_model()
    by_person: dict[int, list] = {}
    memberships = {
        m.user_id: m
        for m in Membership.objects.filter(organization=organization).filter(
            Q(person_id__in=person_ids) | Q(user__person_id__in=person_ids)
        )
    }
    users = User.objects.filter(Q(person_id__in=person_ids) | Q(pk__in=memberships.keys())).distinct()
    for user in users:
        membership = memberships.get(user.pk)
        person_id = (membership.person_id if membership and membership.person_id else None) or user.person_id
        if person_id in person_ids:
            user.access_membership = membership
            by_person.setdefault(person_id, []).append(user)
    return by_person


def _is_active(user) -> bool:
    membership = getattr(user, "access_membership", None)
    if membership is not None:
        return membership.status == Membership.Status.ACTIVE
    return bool(user.is_approved)


def person_statuses(person_ids, organization) -> dict[int, tuple[str, list, RepresentativeInvitation | None, object]]:
    """Статус доступа людей: (статус, учётные записи, последнее приглашение, заявка). Для «Доступа» и карточки."""
    person_ids = set(person_ids)
    users = _person_users(person_ids, organization)
    now = timezone.now()
    invitations: dict[int, RepresentativeInvitation] = {}
    for inv in RepresentativeInvitation.objects.filter(person_id__in=person_ids, accepted_at=None, revoked_at=None):
        invitations.setdefault(inv.person_id, inv)  # ordering -created_at: первая — последняя
    requests = {
        link.suggested_person_id: link
        for link in UserPersonLink.objects.filter(
            suggested_person_id__in=person_ids, status=UserPersonLinkStatus.PENDING
        ).select_related("user")
    }
    out = {}
    for person_id in person_ids:
        linked = users.get(person_id, [])
        invitation = invitations.get(person_id)
        if any(_is_active(u) for u in linked):
            st = STATUS_ACTIVE
        elif invitation is not None and invitation.expires_at > now:
            st = STATUS_INVITED
        elif person_id in requests:
            st = STATUS_REQUEST
        elif invitation is not None:
            st = STATUS_EXPIRED
        elif linked:
            st = STATUS_CLOSED
        else:
            st = STATUS_NONE
        out[person_id] = (st, linked, invitation, requests.get(person_id))
    return out


def build_rows(organization, *, q: str = "", status: str = "") -> list[FamilyRow]:
    families = (
        Family.objects.filter(status=Family.STATUS_ACTIVE)
        .prefetch_related(
            Prefetch(
                "members",
                queryset=FamilyMember.objects.filter(relation__in=services.REPRESENTATIVE_RELATIONS)
                .exclude(person=None)
                .select_related("person"),
                to_attr="representative_members",
            ),
            Prefetch(
                "athlete_profiles",
                queryset=FamilyAthleteProfile.objects.select_related("athlete__person"),
                to_attr="profiles",
            ),
        )
        .order_by("family_name")
    )
    if q:
        families = families.filter(
            Q(family_name__icontains=q)
            | Q(members__person__surname__icontains=q)
            | Q(members__person__name__icontains=q)
        ).distinct()
    families = list(families)
    person_ids = {m.person_id for f in families for m in f.representative_members}
    statuses = person_statuses(person_ids, organization)
    rows = []
    for family in families:
        reps = []
        for member in family.representative_members:
            st, linked, invitation, request = statuses[member.person_id]
            reps.append(Representative(member, st, linked, invitation, request))
        if status and not any(r.status == status for r in reps):
            continue
        athletes = [p.athlete for p in family.profiles]
        rows.append(FamilyRow(family, athletes, reps))
    return rows


def _year(person) -> str:
    return str(person.date_of_birth.year) if person and person.date_of_birth else ""


def request_hints(link: UserPersonLink, limit: int = 5) -> list[Person]:
    """Подсказка для заявки: предложенный человек и взрослые однофамильцы из семей. Доступ сам не выдаётся."""
    hints: list[Person] = []
    if link.suggested_person_id:
        hints.append(link.suggested_person)
    surname = (link.user.last_name or link.user.tg_last_name or "").strip()
    if surname:
        for member in (
            FamilyMember.objects.filter(
                relation__in=services.REPRESENTATIVE_RELATIONS, person__surname__iexact=surname
            )
            .select_related("person")
            .order_by("person__name")[: limit * 2]
        ):
            if member.person not in hints:
                hints.append(member.person)
    return hints[:limit]


@method_decorator(never_cache, name="dispatch")
class AccessPageView(SuperuserRequiredMixin, TemplateView):
    template_name = "access/page.html"

    def get(self, request, *args, **kwargs):
        from users.site_access import manage_app_enabled

        if manage_app_enabled():
            return redirect("/manage/access")  # BL-58: раздел переехал в кабинет менеджера
        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        organization = scope_organization() or getattr(self.request, "organization", None)
        q = (self.request.GET.get("q") or "").strip()
        status = self.request.GET.get("status") or ""
        if status not in STATUS_LABELS:
            status = ""
        rows = build_rows(organization, q=q, status=status)
        links = list(
            UserPersonLink.objects.filter(status=UserPersonLinkStatus.PENDING, user__is_staff=False)
            .exclude(user__is_superuser=True)
            .select_related("user", "suggested_person")
            .order_by("created_at")
        )
        postponed = services.postponed_until([link.user_id for link in links], organization)
        for link in links:
            link.hints = request_hints(link)
            link.postponed_until = postponed.get(link.user_id, "")
            link.age_days = (timezone.now() - link.created_at).days
        links.sort(key=lambda link: (bool(link.postponed_until), link.created_at))
        context.update(
            organization=organization,
            rows=rows,
            requests=links,
            q=q,
            status=status,
            statuses=STATUS_LABELS,
            counts={
                key: sum(1 for r in rows for rep in r.representatives if rep.status == key) for key in STATUS_LABELS
            },
            audit=AuditLog.objects.filter(organization=organization, action__startswith="access_").select_related(
                "actor"
            )[:30],
            new_invite=self.request.session.pop("access_new_invite", None),
            year=_year,
        )
        return context


class AccessActionView(SuperuserRequiredMixin, View):
    """POST-действия страницы. Каждое пишет AuditLog внутри services."""

    def post(self, request, action: str):
        organization = scope_organization() or getattr(request, "organization", None)
        try:
            handler = getattr(self, f"do_{action}", None)
            if handler is None:
                raise Http404
            text = handler(request, organization)
        except services.AccessError as exc:
            messages.error(request, str(exc))
        else:
            if text:
                messages.success(request, text)
        back = request.POST.get("next") or ""
        return redirect(back if back.startswith("/access/") else reverse("access:page"))

    def _person(self, request, key="person_id"):
        return get_object_or_404(Person, pk=request.POST.get(key))

    def _user(self, request):
        """Пользователь этой организации: есть заявка (UserPersonLink в контексте) или членство."""
        user = get_object_or_404(get_user_model(), pk=request.POST.get("user_id"))
        organization = scope_organization() or getattr(request, "organization", None)
        in_org = (
            UserPersonLink.objects.filter(user=user).exists()
            or Membership.objects.filter(user=user, organization=organization).exists()
        )
        if not in_org:
            raise Http404
        return user

    def do_invite(self, request, organization):
        person = self._person(request)
        family = Family.objects.filter(pk=request.POST.get("family_id")).first()
        if family is not None and not FamilyMember.objects.filter(family=family, person=person).exists():
            raise services.AccessError("Этот человек не в выбранной семье")
        invitation, token = services.create_invitation(person, family=family, actor=request.user)
        link = bot_start_link(token)
        if not link:
            raise services.AccessError("Не задано имя бота (BOT_NAME): ссылку не построить")
        # Ссылка показывается один раз: в базе только хеш токена
        request.session["access_new_invite"] = {
            "person": f"{person.surname} {person.name}".strip(),
            "link": link,
            "qr": qr_data_uri(link),
            "expires": invitation.expires_at.strftime("%d.%m.%Y"),
        }
        return ""

    def do_revoke_invitation(self, request, organization):
        invitation = get_object_or_404(RepresentativeInvitation, pk=request.POST.get("invitation_id"))
        services.revoke_invitation(invitation, request.user)
        return "Приглашение отменено"

    def do_link(self, request, organization):
        user = self._user(request)
        person = self._person(request)
        services.link_request(user, person, request.user)
        return "Доступ выдан"

    def do_reject(self, request, organization):
        services.reject_request(self._user(request), request.user, organization)
        return "Заявка отклонена"

    def do_postpone(self, request, organization):
        services.postpone_request(self._user(request), request.user, organization)
        return "Заявка отложена на 3 дня"

    def do_revoke_access(self, request, organization):
        services.revoke_access(self._user(request), request.user, organization)
        return "Доступ закрыт"
