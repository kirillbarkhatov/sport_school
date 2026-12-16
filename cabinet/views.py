"""API Кабинета v1: /api/cabinet/v1/… (BL-37). Только чтение данных, плюс согласие.

Вход: `POST session/` с заголовком `X-Telegram-Init-Data` → токен сессии (30 мин, продление при активности).
Дальше — `Authorization: Cabinet <токен>`. Каждый запрос заново проверяет доступ по базе (`cabinet.access`).
Сессия привязана к организации адреса, на котором открыт Кабинет: с другого адреса она не действует.
Чужой спортсмен — 404, не 403. Все ответы — `Cache-Control: no-store`.
"""

from __future__ import annotations

from django.conf import settings
from django.contrib.auth import get_user_model
from django.http import Http404
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import authentication, exceptions
from rest_framework.permissions import AllowAny, BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView

from consents import services as consents
from organizations.auth import user_by_telegram
from organizations.context import organization_context
from organizations.models import Organization
from results.live_api.telegram_auth import InitDataError, verify_init_data
from school.models import Athlete

from . import access, builders, session
from .serializers import (
    AthleteCardSerializer,
    AthleteDetailSerializer,
    ConsentRequestSerializer,
    ErrorSerializer,
    MeSerializer,
    SessionSerializer,
    TrainingSerializer,
)

INIT_DATA_HEADER = OpenApiParameter(
    "X-Telegram-Init-Data",
    str,
    OpenApiParameter.HEADER,
    required=True,
    description="Telegram.WebApp.initData как есть",
)
UNAUTHORIZED = OpenApiResponse(ErrorSerializer, description="Нет сессии или она истекла: войти заново по initData")
NOT_FOUND = OpenApiResponse(ErrorSerializer, description="Нет такого спортсмена среди ваших")
FORBIDDEN = OpenApiResponse(ErrorSerializer, description="Нет доступа к данным (state ≠ ready)")


def _request_org(request):
    return getattr(request, "organization", None)


class CabinetUser:
    """Пользователь сессии Кабинета (не сессия Django)."""

    is_authenticated = True

    def __init__(self, user, cabinet_session: session.CabinetSession, organization):
        self.user = user
        self.session = cabinet_session
        self.organization = organization


class CabinetAuthentication(authentication.BaseAuthentication):
    keyword = "Cabinet"

    def authenticate(self, request):
        header = authentication.get_authorization_header(request).decode(errors="ignore").split()
        if len(header) != 2 or header[0] != self.keyword:
            return None
        found = session.lookup(header[1])
        organization = _request_org(request)
        if found is None or organization is None or found.organization_id != organization.pk:
            raise exceptions.AuthenticationFailed("Сессия истекла — откройте Кабинет заново.")
        user = get_user_model().objects.filter(pk=found.user_id, is_active=True).first()
        if user is None:
            raise exceptions.AuthenticationFailed("Сессия истекла — откройте Кабинет заново.")
        return CabinetUser(user, found, organization), header[1]

    def authenticate_header(self, request):
        return self.keyword


class HasCabinetSession(BasePermission):
    def has_permission(self, request, view):
        return isinstance(request.user, CabinetUser)


class CabinetView(APIView):
    authentication_classes = [CabinetAuthentication]
    permission_classes = [HasCabinetSession]
    throttle_classes: list = []  # ограничение частоты — на входном прокси, как у API трансляции

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "no-store"
        response["Pragma"] = "no-cache"
        return response

    def dispatch(self, request, *args, **kwargs):
        organization = _request_org(request)
        if organization is None:
            return super().dispatch(request, *args, **kwargs)
        with organization_context(organization):
            return super().dispatch(request, *args, **kwargs)

    def access(self) -> access.CabinetAccess:
        cabinet_user = self.request.user
        return access.resolve(cabinet_user.user, cabinet_user.organization)

    def ready_access(self) -> access.CabinetAccess:
        result = self.access()
        if not result.ready:
            raise exceptions.PermissionDenied("Нет доступа к данным спортсменов.")
        return result


def _me(result: access.CabinetAccess, organization) -> dict:
    consent = consents.active_consent(result.user, organization) if result.user else None
    text = consents.current_text(organization) if result.state == access.CONSENT_REQUIRED else None
    return {
        "state": result.state,
        "profile": builders.profile(result.person, result.user) if result.person or result.user else None,
        "consent": {
            "version": consent.text_version,
            "given_at": consent.given_at,
            "health": consent.health,
            "distribution": consent.distribution,
            "photo": consent.photo,
        }
        if consent
        else None,
        "consent_text": {
            "id": text.pk,
            "version": text.version,
            "title": text.title,
            "body": text.body,
            "policy_url": text.policy_url,
            "sha256": text.sha256,
        }
        if text
        else None,
    }


def _verified_telegram(request):
    try:
        return verify_init_data(request.headers.get("X-Telegram-Init-Data", ""), settings.BOT_TOKEN or "")
    except InitDataError:
        return None


def _init_data_hash(request) -> str:
    from urllib.parse import parse_qsl

    return dict(parse_qsl(request.headers.get("X-Telegram-Init-Data", ""))).get("hash", "")


class SessionView(CabinetView):
    authentication_classes: list = []
    permission_classes = [AllowAny]

    @extend_schema(
        operation_id="cabinet_session_create",
        summary="Вход: initData → сессия Кабинета",
        parameters=[INIT_DATA_HEADER],
        request=None,
        responses={200: SessionSerializer, 403: ErrorSerializer},
    )
    def post(self, request):
        organization = _request_org(request)
        tg = _verified_telegram(request)
        if tg is None or organization is None or organization.status != Organization.Status.ACTIVE:
            return Response({"detail": "Данные Telegram не прошли проверку."}, status=403)
        user = user_by_telegram(tg.id)
        result = access.resolve(user, organization)
        if user is None:
            # учётной записи нет — сессию не заводим, состояние отдаём (К1: «Запросить доступ» в боте)
            return Response({"token": "", "expires_in": 0, "state": result.state})
        token = session.create(user_id=user.pk, tg_id=tg.id, organization_id=organization.pk)
        return Response({"token": token, "expires_in": session.TTL_SECONDS, "state": result.state})


class SessionEndView(CabinetView):
    @extend_schema(operation_id="cabinet_session_end", summary="Выход", request=None, responses={204: None})
    def post(self, request):
        session.drop(request.auth)
        return Response(status=204)


class MeView(CabinetView):
    @extend_schema(
        operation_id="cabinet_me",
        summary="Состояние входа, профиль, согласие",
        responses={200: MeSerializer, 401: UNAUTHORIZED},
    )
    def get(self, request):
        return Response(MeSerializer(_me(self.access(), request.user.organization)).data)


class ConsentView(CabinetView):
    @extend_schema(
        operation_id="cabinet_consent_give",
        summary="Согласие (К7): подтверждается свежим initData",
        parameters=[INIT_DATA_HEADER],
        request=ConsentRequestSerializer,
        responses={200: MeSerializer, 400: ErrorSerializer, 401: UNAUTHORIZED, 403: ErrorSerializer},
    )
    def post(self, request):
        result = self.access()
        if result.state not in (access.CONSENT_REQUIRED, access.READY):
            raise exceptions.PermissionDenied("Согласие сейчас дать нельзя.")
        tg = _verified_telegram(request)
        if tg is None or tg.id != request.user.session.tg_id:
            raise exceptions.PermissionDenied("Подтвердите согласие из Telegram.")
        data = ConsentRequestSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        try:
            consents.give_consent(
                result.user,
                request.user.organization,
                tg_id=tg.id,
                tg_auth_date=tg.auth_date,
                init_data_hash=_init_data_hash(request),
                **data.validated_data,
            )
        except consents.ConsentError as exc:
            return Response({"detail": str(exc)}, status=400)
        return Response(MeSerializer(_me(self.access(), request.user.organization)).data)


class ConsentRevokeView(CabinetView):
    @extend_schema(
        operation_id="cabinet_consent_revoke",
        summary="Отозвать согласие: данные закрываются сразу",
        request=None,
        responses={200: MeSerializer, 401: UNAUTHORIZED},
    )
    def post(self, request):
        consents.revoke_consent(request.user.user, request.user.organization)
        return Response(MeSerializer(_me(self.access(), request.user.organization)).data)


class AthleteListView(CabinetView):
    @extend_schema(
        operation_id="cabinet_athletes",
        summary="Мои спортсмены (К2)",
        responses={200: AthleteCardSerializer(many=True), 401: UNAUTHORIZED, 403: FORBIDDEN},
    )
    def get(self, request):
        result = self.ready_access()
        athletes = (
            Athlete.objects.filter(pk__in=result.athlete_ids)
            .select_related("person")
            .order_by("person__date_of_birth", "person__name")
        )
        return Response(AthleteCardSerializer([builders.athlete_card(a) for a in athletes], many=True).data)


class AthleteMixin:
    def athlete(self, result: access.CabinetAccess, athlete_id: int) -> Athlete:
        if athlete_id not in result.athlete_ids:
            raise Http404  # чужой спортсмен — 404, не 403: не подтверждаем, что такой есть
        return Athlete.objects.select_related("person__club").get(pk=athlete_id)


class AthleteDetailView(AthleteMixin, CabinetView):
    @extend_schema(
        operation_id="cabinet_athlete",
        summary="Спортсмен: профиль (К3)",
        responses={200: AthleteDetailSerializer, 401: UNAUTHORIZED, 403: FORBIDDEN, 404: NOT_FOUND},
    )
    def get(self, request, athlete_id: int):
        result = self.ready_access()
        athlete = self.athlete(result, athlete_id)
        return Response(
            AthleteDetailSerializer(builders.athlete_detail(athlete, organization=request.user.organization)).data
        )


class AthleteTrainingsView(AthleteMixin, CabinetView):
    @extend_schema(
        operation_id="cabinet_athlete_trainings",
        summary="Спортсмен: тренировки на 2 недели (К3)",
        responses={200: TrainingSerializer(many=True), 401: UNAUTHORIZED, 403: FORBIDDEN, 404: NOT_FOUND},
    )
    def get(self, request, athlete_id: int):
        result = self.ready_access()
        athlete = self.athlete(result, athlete_id)
        return Response(TrainingSerializer(builders.trainings(athlete), many=True).data)
