"""API кабинета менеджера v1: /api/manage/v1/… (BL-58). Сессия Django + CSRF; права — `IsClubStaff`;
данные — только текущей организации, чужой спортсмен — 404. Ответы не кэшируются."""

from __future__ import annotations

from django.http import FileResponse, Http404
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework.authentication import SessionAuthentication
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from organizations.context import organization_context
from organizations.permissions import roles_for
from school import clubs, seasons
from school import document_status as ds
from school.merge import similar_athletes
from school.models import Athlete, AthleteDocument, Club, ClubMembership, DocumentType, Group
from users import site_access

from . import actions, files
from . import roster as builders
from . import serializers as s
from .permissions import IsClubStaff, organization_of

SEASONS_BACK = 6


class ManageView(APIView):
    authentication_classes = [SessionAuthentication]
    permission_classes = [IsClubStaff]
    throttle_classes: list = []

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "no-store"
        return response

    def dispatch(self, request, *args, **kwargs):
        organization = organization_of(request)
        if organization is None:
            return super().dispatch(request, *args, **kwargs)
        with organization_context(organization):
            return super().dispatch(request, *args, **kwargs)

    @property
    def organization(self):
        return organization_of(self.request)

    def athlete(self, athlete_id: int) -> Athlete:
        athlete = (
            Athlete.objects.select_related("person", "person__club")
            .filter(pk=athlete_id, organization=self.organization)
            .first()
        )
        if athlete is None:
            raise Http404
        return athlete


def _season_param(request) -> str:
    value = request.query_params.get("season") or seasons.current_season()
    if seasons.parse(value) is None or value > seasons.current_season():
        return seasons.current_season()
    return value


def _season(value: str) -> dict:
    return {"value": value, "label": seasons.label(value)}


class MeView(ManageView):
    @extend_schema(operation_id="me", responses={200: s.MeSerializer, 403: s.ErrorSerializer})
    def get(self, request):
        user, organization = request.user, self.organization
        today = timezone.localdate()
        return Response(
            {
                "user": {
                    "name": user.get_full_name() or user.email or "",
                    "is_superuser": site_access.is_superuser(user),
                    "roles": sorted(roles_for(user, organization)),
                    "has_password": user.has_usable_password(),
                    "has_telegram": bool(user.tg_id),
                },
                "organization": {
                    "name": organization.name if organization else "",
                    "slug": getattr(organization, "slug", ""),
                },
                "current_season": _season(seasons.current_season()),
                "seasons": [_season(v) for v in seasons.seasons_back(SEASONS_BACK)],
                "features": {
                    "legacy_site": site_access.is_superuser(user),
                    "coach_view": site_access.coach_enabled(organization),
                    "roster_transfer": today.month in (9, 10),
                    "file_delete": bool(getattr(organization, "manage_file_delete_enabled", False)),
                },
            }
        )


class RosterView(ManageView):
    @extend_schema(
        operation_id="roster",
        parameters=[OpenApiParameter("season", str, description="2026-2027; по умолчанию — текущий")],
        responses={200: s.RosterSerializer, 403: s.ErrorSerializer},
    )
    def get(self, request):
        return Response(builders.roster(self.organization, _season_param(request)))


class AthleteView(ManageView):
    @extend_schema(
        operation_id="athlete",
        responses={200: s.AthleteCardSerializer, 404: OpenApiResponse(s.ErrorSerializer, description="Не найден")},
    )
    def get(self, request, athlete_id: int):
        return Response(builders.athlete_card(self.athlete(athlete_id), self.organization))


# --- C3: справочники и действия ---------------------------------------------------------------------------


def _bad(exc) -> Response:
    return Response({"detail": str(exc)}, status=400)


class WriteView(ManageView):
    """Запись — только в текущем сезоне; прошлые сезоны на клиенте — только просмотр."""

    def card(self, athlete) -> dict:
        athlete = self.athlete(athlete.pk)
        return builders.athlete_card(athlete, self.organization)

    def input(self, serializer_class):
        serializer = serializer_class(data=self.request.data, partial=self.request.method == "PATCH")
        serializer.is_valid(raise_exception=True)
        return serializer.validated_data

    def link(self, link_id: int) -> AthleteDocument:
        link = (
            AthleteDocument.objects.select_related("athlete", "athlete__person", "document")
            .filter(pk=link_id, organization=self.organization)
            .first()
        )
        if link is None:
            raise Http404
        return link

    def period(self, period_id: int) -> ClubMembership:
        period = (
            ClubMembership.objects.select_related("athlete", "athlete__person")
            .filter(pk=period_id, organization=self.organization)
            .first()
        )
        if period is None:
            raise Http404
        return period


class OptionsView(ManageView):
    @extend_schema(operation_id="options", responses={200: s.OptionsSerializer})
    def get(self, request):
        organization = self.organization
        own = clubs.organization_clubs(organization)
        return Response(
            {
                "clubs": [{"id": c.pk, "name": c.name} for c in Club.objects.order_by("name")],
                "own_club_id": own[0].pk if own else None,
                "groups": [
                    {"id": g.pk, "name": g.name}
                    for g in Group.objects.filter(organization=organization).order_by("name")
                ],
                "ranks": [{"value": v, "label": label} for v, label in Athlete.RANK_CHOICES],
                "first_seasons": [{"value": v, "label": label} for v, label in seasons.first_season_choices()],
                "seasons": [{"value": v, "label": seasons.label(v)} for v in seasons.seasons_back(30)],
                "doc_types": [{"value": t.value, "label": t.label, "dated": t in ds.DATED} for t in DocumentType],
                "max_document_mb": files.MAX_DOCUMENT_MB,
            }
        )


class SimilarView(ManageView):
    @extend_schema(
        operation_id="similar_athletes",
        parameters=[
            OpenApiParameter("surname", str, required=True),
            OpenApiParameter("name", str),
            OpenApiParameter("date_of_birth", str, description="ГГГГ-ММ-ДД"),
            OpenApiParameter("exclude", int),
        ],
        responses={200: s.SimilarAthleteSerializer(many=True)},
    )
    def get(self, request):
        q = request.query_params
        surname = (q.get("surname") or "").strip()
        if len(surname) < 2:
            return Response([])
        born = parse_date(q.get("date_of_birth") or "") if q.get("date_of_birth") else None
        exclude = int(q["exclude"]) if (q.get("exclude") or "").isdigit() else None
        found = similar_athletes(surname, q.get("name") or "", born, exclude_id=exclude)
        member_ids = clubs.active_member_ids([a.pk for a in found], self.organization)
        return Response(
            [
                {
                    "id": a.pk,
                    "name": " ".join(x for x in (a.person.surname, a.person.name, a.person.middlename) if x),
                    "date_of_birth": a.person.date_of_birth,
                    "club": clubs.current_club(a).label,
                    "is_member": a.pk in member_ids,
                    "same_birth": bool(born and a.person.date_of_birth == born),
                }
                for a in found
            ]
        )


class AthleteCreateView(WriteView):
    @extend_schema(
        operation_id="create_athlete",
        request=s.AthleteWriteSerializer,
        responses={201: s.AthleteCardSerializer, 400: s.ErrorSerializer},
    )
    def post(self, request):
        data = self.input(s.AthleteWriteSerializer)
        try:
            athlete = actions.create_athlete(data, organization=self.organization, actor=request.user)
        except actions.ActionError as exc:
            return _bad(exc)
        return Response(self.card(athlete), status=201)


class AthleteUpdateView(WriteView):
    @extend_schema(
        operation_id="update_athlete",
        request=s.AthleteWriteSerializer,
        responses={200: s.AthleteUpdateResultSerializer, 400: s.ErrorSerializer, 404: s.ErrorSerializer},
    )
    def patch(self, request, athlete_id: int):
        athlete = self.athlete(athlete_id)
        data = self.input(s.AthleteWriteSerializer)
        try:
            before = actions.update_athlete(athlete, data, organization=self.organization, actor=request.user)
        except actions.ActionError as exc:
            return _bad(exc)
        return Response({"card": self.card(athlete), "before": before})


class LeaveView(WriteView):
    @extend_schema(
        operation_id="leave_club", request=None, responses={200: s.LeaveResultSerializer, 400: s.ErrorSerializer}
    )
    def post(self, request, athlete_id: int):
        athlete = self.athlete(athlete_id)
        try:
            undo = actions.leave_club(athlete, organization=self.organization, actor=request.user)
        except actions.ActionError as exc:
            return _bad(exc)
        return Response({"card": self.card(athlete), **undo})


class ReturnView(WriteView):
    @extend_schema(
        operation_id="return_to_club",
        request=s.ReturnSerializer,
        responses={200: s.AthleteCardSerializer, 400: s.ErrorSerializer},
    )
    def post(self, request, athlete_id: int):
        athlete = self.athlete(athlete_id)
        data = self.input(s.ReturnSerializer)
        try:
            actions.return_to_club(
                athlete,
                organization=self.organization,
                actor=request.user,
                period_id=data.get("period_id"),
                group_ids=data.get("group_ids"),
            )
        except actions.ActionError as exc:
            return _bad(exc)
        return Response(self.card(athlete))


class MergeView(WriteView):
    @extend_schema(
        operation_id="merge_athletes",
        request=s.MergeRequestSerializer,
        responses={200: s.MergeResultSerializer, 400: s.ErrorSerializer},
    )
    def post(self, request, athlete_id: int):
        athlete = self.athlete(athlete_id)
        data = self.input(s.MergeRequestSerializer)
        try:
            report = actions.merge(
                athlete, data["drop_id"], organization=self.organization, actor=request.user, dry_run=data["dry_run"]
            )
        except actions.ActionError as exc:
            return _bad(exc)
        return Response(report)


class DocumentUploadView(WriteView):
    parser_classes = [MultiPartParser, FormParser]

    @extend_schema(
        operation_id="upload_document",
        request={"multipart/form-data": s.DocumentUploadSerializer},
        responses={201: s.AthleteCardSerializer, 400: s.ErrorSerializer},
    )
    def post(self, request, athlete_id: int):
        athlete = self.athlete(athlete_id)
        data = self.input(s.DocumentUploadSerializer)
        try:
            actions.upload_document(
                athlete, data, data.get("file"), organization=self.organization, actor=request.user
            )
        except (actions.ActionError, files.UploadError) as exc:
            return _bad(exc)
        return Response(self.card(athlete), status=201)


class DocumentView(WriteView):
    @extend_schema(
        operation_id="update_document",
        request=s.DocumentUpdateSerializer,
        responses={200: s.DocumentUpdateResultSerializer, 400: s.ErrorSerializer, 404: s.ErrorSerializer},
    )
    def patch(self, request, link_id: int):
        link = self.link(link_id)
        data = self.input(s.DocumentUpdateSerializer)
        try:
            before = actions.update_document(link, data, organization=self.organization, actor=request.user)
        except actions.ActionError as exc:
            return _bad(exc)
        return Response({"card": self.card(link.athlete), "before": before})


class DocumentLinkView(WriteView):
    @extend_schema(
        operation_id="document_link",
        request=None,
        responses={200: s.DocumentLinkSerializer, 400: s.ErrorSerializer, 404: s.ErrorSerializer},
    )
    def post(self, request, link_id: int):
        link = self.link(link_id)
        try:
            token = actions.document_link(link, organization=self.organization, actor=request.user)
        except actions.ActionError as exc:
            return _bad(exc)
        url = reverse("manage_api:document-file", args=[token])
        return Response({"url": url, "expires_in": files.DOCUMENT_LINK_SECONDS})


INLINE_TYPES = frozenset(files.MIME.values()) - {"image/heic"}


def _file_response(fieldfile, name: str, content_type: str) -> FileResponse:
    """PDF и картинки — в браузере; остальное (старые загрузки с неизвестным типом) — скачиванием."""
    inline = content_type in INLINE_TYPES
    response = FileResponse(
        fieldfile.open("rb"),
        as_attachment=not inline,
        filename=name,
        content_type=content_type if inline else "application/octet-stream",
    )
    response["Cache-Control"] = "no-store"
    response["Referrer-Policy"] = "no-referrer"
    response["X-Content-Type-Options"] = "nosniff"
    return response


class DocumentFileView(WriteView):
    """Файл по подписанной ссылке: ссылка выдана этому же пользователю не раньше 5 минут назад."""

    @extend_schema(exclude=True)
    def get(self, request, token: str):
        try:
            link_id, user_id = files.read_document_token(token)
        except PermissionError as exc:
            raise Http404 from exc
        if user_id != request.user.pk:
            raise Http404
        link = self.link(link_id)
        if link.document_id is None:
            raise Http404
        document = link.document
        return _file_response(document.file, document.original_name or "document", document.mime_type or "")


class PeriodCreateView(WriteView):
    @extend_schema(
        operation_id="add_period",
        request=s.PeriodWriteSerializer,
        responses={201: s.AthleteCardSerializer, 400: s.ErrorSerializer},
    )
    def post(self, request, athlete_id: int):
        athlete = self.athlete(athlete_id)
        data = self.input(s.PeriodWriteSerializer)
        try:
            actions.add_period(athlete, data, organization=self.organization, actor=request.user)
        except actions.ActionError as exc:
            return _bad(exc)
        return Response(self.card(athlete), status=201)


class PeriodView(WriteView):
    @extend_schema(
        operation_id="update_period",
        request=s.PeriodWriteSerializer,
        responses={200: s.PeriodResultSerializer, 400: s.ErrorSerializer, 404: s.ErrorSerializer},
    )
    def patch(self, request, period_id: int):
        period = self.period(period_id)
        data = self.input(s.PeriodWriteSerializer)
        try:
            before = actions.update_period(period, data, organization=self.organization, actor=request.user)
        except actions.ActionError as exc:
            return _bad(exc)
        return Response({"card": self.card(period.athlete), "before": before})

    @extend_schema(operation_id="delete_period", responses={200: s.PeriodResultSerializer, 404: s.ErrorSerializer})
    def delete(self, request, period_id: int):
        period = self.period(period_id)
        athlete = period.athlete
        before = actions.delete_period(period, organization=self.organization, actor=request.user)
        return Response({"card": self.card(athlete), "before": before})


class PhotoView(WriteView):
    parser_classes = [MultiPartParser, FormParser]

    @extend_schema(exclude=True)
    def get(self, request, athlete_id: int):
        athlete = self.athlete(athlete_id)
        person = athlete.person
        if not (person.photo and person.photo.name) or not files.read_photo_token(
            request.query_params.get("t", ""), athlete
        ):
            raise Http404
        response = _file_response(person.photo, "photo.jpg", "image/jpeg")
        response["Cache-Control"] = "private, max-age=3600"
        return response

    @extend_schema(
        operation_id="upload_photo",
        request={"multipart/form-data": s.PhotoUploadSerializer},
        responses={200: s.AthleteCardSerializer, 400: s.ErrorSerializer},
    )
    def post(self, request, athlete_id: int):
        athlete = self.athlete(athlete_id)
        data = self.input(s.PhotoUploadSerializer)
        try:
            actions.set_photo(athlete, data["photo"], organization=self.organization, actor=request.user)
        except files.UploadError as exc:
            return _bad(exc)
        return Response(self.card(athlete))

    @extend_schema(operation_id="delete_photo", responses={200: s.AthleteCardSerializer})
    def delete(self, request, athlete_id: int):
        athlete = self.athlete(athlete_id)
        actions.delete_photo(athlete, organization=self.organization, actor=request.user)
        return Response(self.card(athlete))
