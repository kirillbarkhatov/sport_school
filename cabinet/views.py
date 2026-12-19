"""API Кабинета v1: /api/cabinet/v1/… (BL-37). Чтение данных, согласие, загрузка документов на проверку (BL-38).

Вход: `POST session/` с заголовком `X-Telegram-Init-Data` → токен сессии (30 мин, продление при активности).
Дальше — `Authorization: Cabinet <токен>`. Каждый запрос заново проверяет доступ по базе (`cabinet.access`).
Сессия привязана к организации адреса, на котором открыт Кабинет: с другого адреса она не действует.
Чужой спортсмен — 404, не 403. Все ответы — `Cache-Control: no-store`.
"""

from __future__ import annotations

import logging

from django.conf import settings
from django.contrib.auth import get_user_model
from django.http import FileResponse, Http404
from django.urls import reverse
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import authentication, exceptions
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.permissions import AllowAny, BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView

from access.services import audit
from consents import services as consents
from organizations.auth import user_by_telegram
from organizations.context import organization_context
from organizations.models import Organization
from results.live_api.telegram_auth import InitDataError, verify_init_data
from school import document_status as ds
from school import file_links
from school.models import Athlete, AthleteDocument, DocumentType

from . import access, builders, data_changes, invites, session, starts, submissions
from .models import PHOTO, DocumentSubmission, submission_label
from .serializers import (
    AthleteCardSerializer,
    AthleteDetailSerializer,
    AthleteDocumentsSerializer,
    ConsentRequestSerializer,
    ContactsRequestSerializer,
    DataChangeRequestSerializer,
    ErrorSerializer,
    FileLinkSerializer,
    InviteRequestSerializer,
    InviteResultSerializer,
    InvitesSerializer,
    MeSerializer,
    MyDataSerializer,
    SessionSerializer,
    StartSerializer,
    SubmissionSerializer,
    SubmissionUploadSerializer,
    TrainingSerializer,
)

logger = logging.getLogger(__name__)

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
    except InitDataError as exc:
        logger.warning("cabinet: initData отклонён: %s", exc)  # только причина, без данных пользователя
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


class MyDataView(CabinetView):
    """«Мои данные» (BL-67): свои ФИО и контакты, ФИО и даты рождения детей, свои предложения."""

    @extend_schema(
        operation_id="cabinet_my_data",
        summary="Мои данные",
        responses={200: MyDataSerializer, 401: UNAUTHORIZED, 403: FORBIDDEN},
    )
    def get(self, request):
        result = self.ready_access()
        return Response(data_changes.my_data(result.person, result.user, result.athlete_ids))


class MyContactsView(CabinetView):
    @extend_schema(
        operation_id="cabinet_my_contacts",
        summary="Телефон и e-mail — меняются сразу (журнал карточек детей)",
        request=ContactsRequestSerializer,
        responses={200: MyDataSerializer, 400: ErrorSerializer, 401: UNAUTHORIZED, 403: FORBIDDEN},
    )
    def patch(self, request):
        result = self.ready_access()
        data = ContactsRequestSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        try:
            data_changes.update_contacts(
                result.person,
                actor=result.user,
                athlete_ids=result.athlete_ids,
                organization=request.user.organization,
                **data.validated_data,
            )
        except data_changes.DataChangeError as exc:
            return Response({"detail": str(exc)}, status=400)
        return Response(data_changes.my_data(result.person, result.user, result.athlete_ids))


class MyChangesView(CabinetView):
    @extend_schema(
        operation_id="cabinet_propose_change",
        summary="Исправление ФИО (своих или ребёнка) и даты рождения ребёнка — на проверку менеджеру",
        request=DataChangeRequestSerializer,
        responses={200: MyDataSerializer, 400: ErrorSerializer, 401: UNAUTHORIZED, 403: FORBIDDEN, 404: NOT_FOUND},
    )
    def post(self, request):
        result = self.ready_access()
        data = DataChangeRequestSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        values = dict(data.validated_data)
        athlete_id = values.pop("athlete_id", None)
        comment = values.pop("comment", "")
        athlete = None
        if athlete_id is not None:
            if athlete_id not in result.athlete_ids:
                raise Http404
            athlete = Athlete.objects.select_related("person").get(pk=athlete_id)
        try:
            data_changes.propose(
                result.person,
                user=result.user,
                athlete=athlete,
                values=values,
                comment=comment,
                organization=request.user.organization,
            )
        except data_changes.DataChangeError as exc:
            return Response({"detail": str(exc)}, status=400)
        return Response(data_changes.my_data(result.person, result.user, result.athlete_ids))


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


class AthleteInvitesView(AthleteMixin, CabinetView):
    """«Пригласить представителя» (BL-68): кто с доступом (роли), свои приглашения, новое приглашение."""

    @extend_schema(
        operation_id="cabinet_invites",
        summary="Доступ к спортсмену: роли и свои приглашения",
        responses={200: InvitesSerializer, 401: UNAUTHORIZED, 403: FORBIDDEN, 404: NOT_FOUND},
    )
    def get(self, request, athlete_id: int):
        result = self.ready_access()
        athlete = self.athlete(result, athlete_id)
        return Response(invites.overview(athlete, result.user, request.user.organization))

    @extend_schema(
        operation_id="cabinet_invite_create",
        summary="Пригласить второго представителя: ссылка, после «Старт» — заявка администратору",
        request=InviteRequestSerializer,
        responses={
            200: InviteResultSerializer,
            400: ErrorSerializer,
            401: UNAUTHORIZED,
            403: FORBIDDEN,
            404: NOT_FOUND,
        },
    )
    def post(self, request, athlete_id: int):
        result = self.ready_access()
        athlete = self.athlete(result, athlete_id)
        data = InviteRequestSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        try:
            payload = invites.invite(
                athlete,
                inviter=result.person,
                user=result.user,
                organization=request.user.organization,
                surname=data.validated_data["surname"],
                name=data.validated_data["name"],
                middlename=data.validated_data.get("middlename", ""),
                relation=data.validated_data["relation"],
            )
        except invites.InviteError as exc:
            return Response({"detail": str(exc)}, status=400)
        return Response(payload)


class AthleteInviteCancelView(AthleteMixin, CabinetView):
    @extend_schema(
        operation_id="cabinet_invite_cancel",
        summary="Отменить своё приглашение",
        request=None,
        responses={200: InvitesSerializer, 400: ErrorSerializer, 401: UNAUTHORIZED, 404: NOT_FOUND},
    )
    def post(self, request, athlete_id: int, invitation_id: int):
        result = self.ready_access()
        athlete = self.athlete(result, athlete_id)
        try:
            invites.cancel(invitation_id, user=result.user, athlete=athlete)
        except invites.RepresentativeInvitation.DoesNotExist as exc:
            raise Http404 from exc
        except invites.InviteError as exc:
            return Response({"detail": str(exc)}, status=400)
        return Response(invites.overview(athlete, result.user, request.user.organization))


class AthleteDetailView(AthleteMixin, CabinetView):
    @extend_schema(
        operation_id="cabinet_athlete",
        summary="Спортсмен: профиль (К3)",
        responses={200: AthleteDetailSerializer, 401: UNAUTHORIZED, 403: FORBIDDEN, 404: NOT_FOUND},
    )
    def get(self, request, athlete_id: int):
        result = self.ready_access()
        athlete = self.athlete(result, athlete_id)
        data = builders.athlete_detail(athlete, organization=request.user.organization)
        data["photo_url"] = (
            reverse("cabinet_api:athlete-photo", args=[submissions.photo_token(athlete, result.user)])
            if athlete.person.photo
            else ""
        )
        return Response(AthleteDetailSerializer(data).data)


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


class AthleteStartsView(AthleteMixin, CabinetView):
    @extend_schema(
        operation_id="cabinet_athlete_starts",
        summary="Спортсмен: старты — заявки, документы соревнований, результаты трансляций (BL-39, BL-44)",
        responses={200: StartSerializer(many=True), 401: UNAUTHORIZED, 403: FORBIDDEN, 404: NOT_FOUND},
    )
    def get(self, request, athlete_id: int):
        result = self.ready_access()
        athlete = self.athlete(result, athlete_id)
        return Response(StartSerializer(starts.starts(athlete, today=timezone.localdate()), many=True).data)


class StartDocumentLinkView(AthleteMixin, CabinetView):
    @extend_schema(
        operation_id="cabinet_start_document_link",
        summary="Ссылка на документ соревнования, в которое заявлен спортсмен (5 минут)",
        request=None,
        responses={200: FileLinkSerializer, 401: UNAUTHORIZED, 403: FORBIDDEN, 404: NOT_FOUND},
    )
    def post(self, request, athlete_id: int, doc_id: int):
        result = self.ready_access()
        athlete = self.athlete(result, athlete_id)
        if not starts.visible_documents(athlete).filter(pk=doc_id).exists():
            raise Http404
        token = starts.link_token(doc_id, athlete.pk, result.user)
        url = reverse("cabinet_api:start-file", args=[token])
        document = starts.visible_documents(athlete).select_related("document").get(pk=doc_id).document
        return Response(file_links.link_payload(document, url, starts.LINK_SECONDS))


# --- Документы (BL-38) ---------------------------------------------------------------------------------------


def _submission_data(item, scope) -> dict:
    return {
        "id": item.pk,
        "type": item.doc_type,
        "label": submission_label(item.doc_type),
        "status": item.status,
        "reject_reason": item.reject_reason,
        "created_at": item.created_at,
        "reviewed_at": item.reviewed_at,
        "valid_until": item.athlete_document.valid_until if item.athlete_document_id else None,
        "can_view": submissions.can_view(item, scope),
    }


class AthleteDocumentsView(AthleteMixin, CabinetView):
    parser_classes = [MultiPartParser, FormParser]

    def _payload(self, result, athlete) -> dict:
        health = bool(result.scope and result.scope.health_files)
        items = (
            DocumentSubmission.objects.filter(athlete=athlete, submitted_by=result.user)
            .select_related("athlete_document")
            .order_by("-created_at")[:50]
        )
        return {
            "documents": builders.document_chips(athlete, timezone.localdate()),
            "cards": builders.document_cards(athlete, timezone.localdate(), user=result.user, health_files=health),
            "submissions": [_submission_data(item, result.scope) for item in items],
            "upload_types": [
                {
                    "type": t,
                    "label": DocumentType(t).label,
                    "health": t in submissions.HEALTH_TYPES,
                    "dated": t in ds.DATED,
                }
                for t in submissions.SUBMIT_TYPES
            ],
            "health_allowed": health,
        }

    @extend_schema(
        operation_id="cabinet_athlete_documents",
        summary="Спортсмен: документы — статусы и ваши загрузки (К3, К4)",
        responses={200: AthleteDocumentsSerializer, 401: UNAUTHORIZED, 403: FORBIDDEN, 404: NOT_FOUND},
    )
    def get(self, request, athlete_id: int):
        result = self.ready_access()
        athlete = self.athlete(result, athlete_id)
        return Response(AthleteDocumentsSerializer(self._payload(result, athlete)).data)

    @extend_schema(
        operation_id="cabinet_athlete_document_upload",
        summary="Загрузить документ на проверку (К4)",
        request={"multipart/form-data": SubmissionUploadSerializer},
        responses={
            201: SubmissionSerializer,
            400: OpenApiResponse(ErrorSerializer, description="Файл или тип не подходят"),
            401: UNAUTHORIZED,
            403: FORBIDDEN,
            404: NOT_FOUND,
        },
    )
    def post(self, request, athlete_id: int):
        result = self.ready_access()
        athlete = self.athlete(result, athlete_id)
        form = SubmissionUploadSerializer(data=request.data)
        if not form.is_valid():
            return Response({"detail": "Выберите тип документа и файл."}, status=400)
        doc_type = form.validated_data["doc_type"]
        if doc_type == PHOTO and not result.scope:
            raise exceptions.PermissionDenied("Фото загружается после согласия.")
        if doc_type in submissions.HEALTH_TYPES and not (result.scope and result.scope.health_files):
            raise exceptions.PermissionDenied("Справку можно загрузить с согласием на сведения о здоровье (профиль).")
        try:
            item = submissions.submit(
                user=result.user,
                athlete=athlete,
                doc_type=doc_type,
                uploaded=form.validated_data["file"],
                organization=request.user.organization,
                proposed_valid_until=form.validated_data.get("valid_until"),
            )
        except submissions.SubmissionError as exc:
            return Response({"detail": str(exc)}, status=400)
        return Response(SubmissionSerializer(_submission_data(item, result.scope)).data, status=201)


class SubmissionFileLinkView(CabinetView):
    @extend_schema(
        operation_id="cabinet_submission_file_link",
        summary="Ссылка на файл своей загрузки (5 минут, с журналом)",
        request=None,
        responses={200: FileLinkSerializer, 401: UNAUTHORIZED, 403: FORBIDDEN, 404: NOT_FOUND},
    )
    def post(self, request, submission_id: int):
        result = self.ready_access()
        item = DocumentSubmission.objects.filter(
            pk=submission_id, submitted_by=result.user, athlete_id__in=result.athlete_ids
        ).first()
        if item is None:
            raise Http404
        if not submissions.can_view(item, result.scope):
            raise exceptions.PermissionDenied("Файл справки открывается с согласием на сведения о здоровье.")
        audit(request.user.organization, result.user, "cabinet_document_view", "document_submission", item.pk)
        token = submissions.file_token(item, result.user)
        url = reverse("cabinet_api:submission-file", args=[token])
        return Response(file_links.link_payload(item.document, url, submissions.FILE_LINK_SECONDS))


@extend_schema(exclude=True)
class SubmissionFileView(APIView):
    """Файл по ссылке из SubmissionFileLinkView. Без заголовка сессии (открывается в браузере Telegram),
    но доступ проверяется заново: ссылка на 5 минут, тот же пользователь, ребёнок всё ещё его, согласие на месте."""

    authentication_classes: list = []
    permission_classes = [AllowAny]
    throttle_classes: list = []

    def get(self, request, token: str):
        organization = _request_org(request)
        try:
            submission_id, user_id = submissions.read_file_token(token)
        except PermissionError as exc:
            raise Http404 from exc
        if organization is None:
            raise Http404
        with organization_context(organization):
            item = DocumentSubmission.objects.select_related("document").filter(pk=submission_id).first()
            user = get_user_model().objects.filter(pk=user_id, is_active=True).first()
            if item is None or user is None or item.submitted_by_id != user.pk:
                raise Http404
            result = access.resolve(user, organization)
            if (
                not result.ready
                or item.athlete_id not in result.athlete_ids
                or not submissions.can_view(item, result.scope)
            ):
                raise Http404
            document = item.document
            response = FileResponse(
                document.file.open("rb"),
                as_attachment=False,
                filename=document.original_name or "document",
                content_type=document.mime_type or "application/octet-stream",
            )
        response["Cache-Control"] = "no-store"
        response["Referrer-Policy"] = "no-referrer"
        response["X-Content-Type-Options"] = "nosniff"
        return response


def _private_file(fieldfile, name: str, content_type: str) -> FileResponse:
    inline = content_type in {"application/pdf", "image/jpeg", "image/png"}
    response = FileResponse(
        fieldfile.open("rb"),
        as_attachment=not inline,
        filename=name,
        content_type=content_type if inline else "application/octet-stream",
    )
    response["Cache-Control"] = "no-store"
    response["Referrer-Policy"] = "no-referrer"
    response["X-Content-Type-Options"] = "nosniff"
    response["X-Frame-Options"] = "SAMEORIGIN"  # BL-63: просмотр во фрейме на своей странице
    return response


class AthleteDocumentLinkView(AthleteMixin, CabinetView):
    @extend_schema(
        operation_id="cabinet_athlete_document_link",
        summary="Ссылка на действующий документ своего спортсмена (5 минут, с журналом) — BL-44, BL-53",
        request=None,
        responses={200: FileLinkSerializer, 401: UNAUTHORIZED, 403: FORBIDDEN, 404: NOT_FOUND},
    )
    def post(self, request, athlete_id: int, link_id: int):
        result = self.ready_access()
        athlete = self.athlete(result, athlete_id)
        link = AthleteDocument.objects.filter(pk=link_id, athlete=athlete, document__isnull=False).first()
        if link is None:
            raise Http404
        if link.doc_type in submissions.HEALTH_TYPES and not (result.scope and result.scope.health_files):
            raise exceptions.PermissionDenied("Файл справки открывается с согласием на сведения о здоровье.")
        audit(request.user.organization, result.user, "cabinet_athlete_document_view", "athlete_document", link.pk)
        token = submissions.document_token(link.pk, result.user)
        url = reverse("cabinet_api:document-file", args=[token])
        return Response(file_links.link_payload(link.document, url, submissions.FILE_LINK_SECONDS))


class _TokenFileView(APIView):
    authentication_classes: list = []
    permission_classes = [AllowAny]
    throttle_classes: list = []

    def _access(self, request, user_id: int, athlete_id: int):
        organization = _request_org(request)
        if organization is None:
            raise Http404
        user = get_user_model().objects.filter(pk=user_id, is_active=True).first()
        if user is None:
            raise Http404
        result = access.resolve(user, organization)
        if not result.ready or athlete_id not in result.athlete_ids:
            raise Http404
        return organization, result


@extend_schema(exclude=True)
class AthleteDocumentFileView(_TokenFileView):
    """Файл действующего документа: ссылка на 5 минут, доступ проверяется заново (как SubmissionFileView)."""

    def get(self, request, token: str):
        try:
            link_id, user_id = submissions.read_document_token(token)
        except PermissionError as exc:
            raise Http404 from exc
        organization = _request_org(request)
        if organization is None:
            raise Http404
        with organization_context(organization):
            link = AthleteDocument.objects.select_related("document").filter(pk=link_id).first()
            if link is None or link.document_id is None:
                raise Http404
            _, result = self._access(request, user_id, link.athlete_id)
            if link.doc_type in submissions.HEALTH_TYPES and not (result.scope and result.scope.health_files):
                raise Http404
            document = link.document
            return _private_file(document.file, document.original_name or "document", document.mime_type or "")


@extend_schema(exclude=True)
class StartDocumentFileView(_TokenFileView):
    """Документ соревнования по ссылке на 5 минут: доступ и участие проверяются заново."""

    def get(self, request, token: str):
        try:
            doc_id, athlete_id, user_id = starts.read_link_token(token)
        except PermissionError as exc:
            raise Http404 from exc
        organization = _request_org(request)
        if organization is None:
            raise Http404
        with organization_context(organization):
            self._access(request, user_id, athlete_id)
            athlete = Athlete.objects.filter(pk=athlete_id).first()
            item = (
                starts.visible_documents(athlete).select_related("document").filter(pk=doc_id).first()
                if athlete
                else None
            )
            if item is None:
                raise Http404
            document = item.document
            return _private_file(document.file, document.original_name or "document", document.mime_type or "")


@extend_schema(exclude=True)
class AthletePhotoView(_TokenFileView):
    """Фото спортсмена по подписанной ссылке (час); новое фото — новая ссылка."""

    def get(self, request, token: str):
        try:
            athlete_id, user_id, name = submissions.read_photo_token(token)
        except PermissionError as exc:
            raise Http404 from exc
        organization = _request_org(request)
        if organization is None:
            raise Http404
        with organization_context(organization):
            self._access(request, user_id, athlete_id)
            athlete = Athlete.objects.select_related("person").filter(pk=athlete_id).first()
            if athlete is None or not athlete.person.photo or submissions.photo_key(athlete.person.photo.name) != name:
                raise Http404
            response = _private_file(athlete.person.photo, "photo.jpg", "image/jpeg")
            response["Cache-Control"] = "private, max-age=3600"
            return response
