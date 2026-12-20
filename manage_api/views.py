"""API кабинета менеджера v1: /api/manage/v1/… (BL-58). Сессия Django + CSRF; права — `IsClubStaff`;
данные — только текущей организации, чужой спортсмен — 404. Ответы не кэшируются."""

from __future__ import annotations

from django.contrib.auth import get_user_model
from django.db import transaction
from django.http import FileResponse, Http404, HttpResponse
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework.authentication import SessionAuthentication
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from access import representatives
from access import services as access_services
from access.models import RepresentativeInvitation
from access.services import audit
from access.views import bot_start_link, qr_data_uri
from cabinet import data_changes, submissions
from cabinet.models import DataChangeRequest, DocumentSubmission
from organizations.context import organization_context
from organizations.models import Membership
from organizations.permissions import roles_for
from school import clubs, file_links, seasons
from school import document_status as ds
from school.merge import similar_athletes
from school.models import (
    Athlete,
    AthleteDocument,
    Club,
    ClubMembership,
    Competition,
    DocumentType,
    Family,
    FamilyMember,
    Group,
    Person,
)
from users import site_access
from users.models import UserPersonLink

from . import actions, coach, exports, files, search, sections, staff
from . import people as people_screens
from . import roster as builders
from . import serializers as s
from .permissions import IsClubStaff, IsCoachView, IsSiteUser, organization_of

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
    permission_classes = [IsSiteUser]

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
                    "coach_only": not (site_access.is_superuser(user) or site_access.staff_roles(user, organization)),
                    "roster_transfer": today.month in (9, 10),
                    "file_delete": site_access.file_delete_enabled(organization),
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
                "relations": [
                    {"value": v, "label": label}
                    for v, label in FamilyMember.FAMILY_RELATION
                    if v in access_services.REPRESENTATIVE_RELATIONS
                ],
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


class AthleteSearchView(ManageView):
    """«Добавить спортсмена» → «Найдено в базе»: карточки, федерации, трансляции (BL-64)."""

    @extend_schema(
        operation_id="search_athletes",
        parameters=[
            OpenApiParameter("surname", str, required=True),
            OpenApiParameter("name", str),
            OpenApiParameter("date_of_birth", str, description="ГГГГ-ММ-ДД"),
        ],
        responses={200: s.AthleteSearchSerializer},
    )
    def get(self, request):
        q = request.query_params
        surname = (q.get("surname") or "").strip()
        if len(surname) < 2:
            return Response({"cards": [], "federation": [], "live": []})
        born = parse_date(q.get("date_of_birth") or "") if q.get("date_of_birth") else None
        return Response(
            search.search(self.organization, surname=surname, name=(q.get("name") or "").strip(), born=born)
        )


class AthleteCreateView(WriteView):
    @extend_schema(
        operation_id="create_athlete",
        request=s.AthleteWriteSerializer,
        responses={201: s.AthleteCardSerializer, 400: s.ErrorSerializer, 409: s.DuplicateErrorSerializer},
    )
    def post(self, request):
        data = self.input(s.AthleteWriteSerializer)
        try:
            athlete = actions.create_athlete(data, organization=self.organization, actor=request.user)
        except actions.DuplicateError as exc:
            return Response({"detail": str(exc), "candidates": exc.candidates}, status=409)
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


class ExternalCandidatesView(WriteView):
    """BL-77: кандидаты федерации для карточки спортсмена — оценка и причины."""

    @extend_schema(operation_id="external_candidates", responses={200: s.ExternalCandidatesSerializer})
    def get(self, request, athlete_id: int):
        from federations import linking

        athlete = self.athlete(athlete_id)
        return Response({"candidates": [c.as_dict() for c in linking.candidates(athlete, self.organization)]})


class ExternalLinksView(WriteView):
    @extend_schema(
        operation_id="link_external",
        request=s.ExternalLinkRequestSerializer,
        responses={200: s.AthleteCardSerializer, 400: s.ErrorSerializer},
    )
    def post(self, request, athlete_id: int):
        athlete = self.athlete(athlete_id)
        data = self.input(s.ExternalLinkRequestSerializer)
        try:
            actions.link_external(
                athlete, data["external_athlete_id"], organization=self.organization, actor=request.user
            )
        except actions.ActionError as exc:
            return _bad(exc)
        return Response(self.card(athlete))


class ExternalRejectView(WriteView):
    """Снять связь или «Не он»: пара запоминается, автосвязь её не восстановит."""

    @extend_schema(
        operation_id="reject_external",
        request=None,
        responses={200: s.AthleteCardSerializer, 400: s.ErrorSerializer},
    )
    def post(self, request, athlete_id: int, external_id: int):
        athlete = self.athlete(athlete_id)
        try:
            actions.reject_external(athlete, external_id, organization=self.organization, actor=request.user)
        except actions.ActionError as exc:
            return _bad(exc)
        return Response(self.card(athlete))


class ClubSettingsView(WriteView):
    """BL-77: «Название в протоколах» у карточки клуба организации."""

    def club(self):
        found = clubs.organization_clubs(self.organization)
        if not found:
            raise Http404
        return found[0]

    @extend_schema(operation_id="club_settings", responses={200: s.ClubSettingsSerializer})
    def get(self, request):
        club = self.club()
        return Response({"name": club.name, "protocol_names": club.protocol_names or []})

    @extend_schema(
        operation_id="update_club_settings",
        request=s.ClubSettingsSerializer,
        responses={200: s.ClubSettingsSerializer, 400: s.ErrorSerializer},
    )
    def patch(self, request):
        from federations import linking

        club = self.club()
        data = self.input(s.ClubSettingsSerializer)
        if "protocol_names" in data:
            club.protocol_names = linking.clean_protocol_names(data["protocol_names"])
            club.save(update_fields=["protocol_names"])
            audit(self.organization, request.user, "manage_club_protocol_names", "club", club.pk)
        return Response({"name": club.name, "protocol_names": club.protocol_names or []})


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


class DocumentMakeCurrentView(WriteView):
    @extend_schema(
        operation_id="make_document_current",
        request=None,
        responses={200: s.MakeCurrentResultSerializer, 400: s.ErrorSerializer, 404: s.ErrorSerializer},
    )
    def post(self, request, link_id: int):
        link = self.link(link_id)
        try:
            previous = actions.make_current(link, organization=self.organization, actor=request.user)
        except actions.ActionError as exc:
            return _bad(exc)
        return Response({"card": self.card(link.athlete), "previous_id": previous})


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
        return Response(file_links.link_payload(link.document, url, files.DOCUMENT_LINK_SECONDS))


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
    response["X-Frame-Options"] = "SAMEORIGIN"  # BL-63: просмотр PDF во фрейме на своей странице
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


# --- C4: разделы ------------------------------------------------------------------------------------------


class FilesView(ManageView):
    @extend_schema(operation_id="unbound_files", responses={200: s.UnboundListSerializer})
    def get(self, request):
        return Response(sections.unbound(self.organization))


class UnboundView(WriteView):
    def document(self, document_id: int):
        document = sections.unbound_document(document_id)
        if document is None:
            raise Http404
        return document


class FileView(UnboundView):
    @extend_schema(
        operation_id="delete_file",
        responses={204: None, 403: OpenApiResponse(s.ErrorSerializer, description="Удаление включит владелец")},
    )
    def delete(self, request, document_id: int):
        document = self.document(document_id)
        if not site_access.file_delete_enabled(self.organization):
            return Response({"detail": "Удаление включит владелец клуба."}, status=403)
        audit(self.organization, request.user, "manage_file_delete", "document", document.pk, size=document.size)
        name = document.file.name
        storage = document.file.storage
        document.delete()
        transaction.on_commit(lambda: storage.delete(name))
        return Response(status=204)


class FileBindView(UnboundView):
    @extend_schema(
        operation_id="bind_file",
        request=s.FileBindSerializer,
        responses={200: s.AthleteCardSerializer, 400: s.ErrorSerializer, 404: s.ErrorSerializer},
    )
    def post(self, request, document_id: int):
        document = self.document(document_id)
        data = self.input(s.FileBindSerializer)
        athlete = self.athlete(data["athlete_id"])
        try:
            sections.bind(document, athlete, data, organization=self.organization, actor=request.user)
        except actions.ActionError as exc:
            return _bad(exc)
        return Response(self.card(athlete))


class FileOpenView(UnboundView):
    @extend_schema(
        operation_id="unbound_file_link",
        request=None,
        responses={200: s.DocumentLinkSerializer, 404: s.ErrorSerializer},
    )
    def post(self, request, document_id: int):
        document = self.document(document_id)
        audit(self.organization, request.user, "manage_file_open", "document", document.pk)
        token = files.unbound_token(document.pk, request.user.pk)
        url = reverse("manage_api:file-content", args=[token])
        return Response(file_links.link_payload(document, url, files.DOCUMENT_LINK_SECONDS))


class FileContentView(UnboundView):
    @extend_schema(exclude=True)
    def get(self, request, token: str):
        try:
            document_id, user_id = files.read_unbound_token(token)
        except PermissionError as exc:
            raise Http404 from exc
        if user_id != request.user.pk:
            raise Http404
        document = self.document(document_id)
        return _file_response(document.file, document.original_name or "document", document.mime_type or "")


class FormerView(ManageView):
    @extend_schema(operation_id="former_athletes", responses={200: s.FormerAthleteSerializer(many=True)})
    def get(self, request):
        return Response(sections.former(self.organization))


class FormerCloseView(WriteView):
    @extend_schema(operation_id="close_former", request=s.AthleteIdsSerializer, responses={200: s.CountSerializer})
    def post(self, request):
        data = self.input(s.AthleteIdsSerializer)
        count = sections.close_former(self.organization, data["athlete_ids"], actor=request.user)
        return Response({"count": count})


class TransferView(WriteView):
    @extend_schema(operation_id="transfer", responses={200: s.TransferSerializer})
    def get(self, request):
        season = sections.ending_season()
        return Response(
            {
                "open": sections.transfer_open(),
                "ending_season": _season(season),
                "rows": builders.roster(self.organization, seasons.current_season())["rows"],
            }
        )

    @extend_schema(
        operation_id="transfer_leave",
        request=s.AthleteIdsSerializer,
        responses={200: s.CountSerializer, 400: s.ErrorSerializer},
    )
    def post(self, request):
        data = self.input(s.AthleteIdsSerializer)
        try:
            count = sections.transfer(self.organization, data["athlete_ids"], actor=request.user)
        except actions.ActionError as exc:
            return _bad(exc)
        return Response({"count": count})


def _download(content: bytes, filename: str, content_type: str) -> HttpResponse:
    response = HttpResponse(content, content_type=content_type)
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    response["Cache-Control"] = "no-store"
    return response


class ExportCompetitionsView(ManageView):
    @extend_schema(operation_id="export_competitions", responses={200: s.ExportCompetitionSerializer(many=True)})
    def get(self, request):
        return Response(exports.competitions(self.organization))


class ExportView(ManageView):
    """Файл выгрузки: roster (XLSX, ?season=), groups (XLSX), application (DOCX, ?season=)."""

    KINDS = {"roster", "groups", "application"}

    @extend_schema(exclude=True)
    def get(self, request, kind: str):
        if kind not in self.KINDS:
            raise Http404
        organization, season = self.organization, _season_param(request)
        if kind == "roster":
            return _download(*exports.roster_xlsx(organization, season, actor=request.user), exports.XLSX)
        if kind == "groups":
            return _download(*exports.groups_xlsx(organization, actor=request.user), exports.XLSX)
        return _download(*exports.application_docx(organization, season, actor=request.user), exports.DOCX)


class ExportCompetitionZipView(ManageView):
    @extend_schema(exclude=True)
    def get(self, request, competition_id: int):
        competition = Competition.objects.filter(pk=competition_id, organization=self.organization).first()
        if competition is None:
            raise Http404
        return _download(*exports.competition_zip(self.organization, competition, actor=request.user), exports.ZIP)


# --- C4: проверка загрузок и доступ -----------------------------------------------------------------------


class ReviewView(ManageView):
    @extend_schema(operation_id="review", responses={200: s.ReviewSerializer})
    def get(self, request):
        return Response(staff.review(self.organization))


class SubmissionView(WriteView):
    def submission(self, pk: int) -> DocumentSubmission:
        item = (
            DocumentSubmission.objects.select_related("document", "athlete")
            .filter(pk=pk, organization=self.organization)
            .first()
        )
        if item is None:
            raise Http404
        return item


class ReviewLinkView(SubmissionView):
    @extend_schema(operation_id="review_link", request=None, responses={200: s.DocumentLinkSerializer})
    def post(self, request, pk: int):
        item = self.submission(pk)
        audit(self.organization, request.user, "document_submission_view", "document_submission", item.pk)
        token = files.submission_token(item.pk, request.user.pk)
        url = reverse("manage_api:review-file", args=[token])
        return Response(file_links.link_payload(item.document, url, files.DOCUMENT_LINK_SECONDS))


class ReviewFileView(SubmissionView):
    @extend_schema(exclude=True)
    def get(self, request, token: str):
        try:
            pk, user_id = files.read_submission_token(token)
        except PermissionError as exc:
            raise Http404 from exc
        if user_id != request.user.pk:
            raise Http404
        document = self.submission(pk).document
        return _file_response(document.file, document.original_name or "document", document.mime_type or "")


class ReviewAcceptView(SubmissionView):
    @extend_schema(
        operation_id="review_accept",
        request=s.ReviewAcceptSerializer,
        responses={200: s.DoneSerializer, 400: s.ErrorSerializer},
    )
    def post(self, request, pk: int):
        item = self.submission(pk)
        data = self.input(s.ReviewAcceptSerializer)
        try:
            submissions.accept(
                item,
                reviewer=request.user,
                doc_type=data["doc_type"],
                valid_until=data.get("valid_until"),
                organization=self.organization,
            )
        except submissions.SubmissionError as exc:
            return _bad(exc)
        return Response({"detail": "Документ принят"})


class ReviewRejectView(SubmissionView):
    @extend_schema(
        operation_id="review_reject",
        request=s.ReviewRejectSerializer,
        responses={200: s.DoneSerializer, 400: s.ErrorSerializer},
    )
    def post(self, request, pk: int):
        item = self.submission(pk)
        data = self.input(s.ReviewRejectSerializer)
        try:
            submissions.reject(item, reviewer=request.user, reason=data["reason"], organization=self.organization)
        except submissions.SubmissionError as exc:
            return _bad(exc)
        return Response({"detail": "Документ отклонён, представителю придёт сообщение"})


class DataChangesView(ManageView):
    """«Изменения данных» (BL-67): исправления из Кабинета на проверку."""

    @extend_schema(operation_id="data_changes", responses={200: s.DataChangesSerializer})
    def get(self, request):
        return Response(data_changes.review(self.organization))


class DataChangeAcceptView(WriteView):
    @extend_schema(
        operation_id="data_change_accept",
        request=None,
        responses={200: s.DoneSerializer, 400: s.ErrorSerializer},
    )
    def post(self, request, pk: int):
        try:
            data_changes.accept(pk, reviewer=request.user, organization=self.organization)
        except DataChangeRequest.DoesNotExist as exc:
            raise Http404 from exc
        except data_changes.DataChangeError as exc:
            return _bad(exc)
        return Response({"detail": "Изменение принято"})


class DataChangeRejectView(WriteView):
    @extend_schema(
        operation_id="data_change_reject",
        request=s.ReviewRejectSerializer,
        responses={200: s.DoneSerializer, 400: s.ErrorSerializer},
    )
    def post(self, request, pk: int):
        data = self.input(s.ReviewRejectSerializer)
        try:
            data_changes.reject(pk, reviewer=request.user, reason=data["reason"], organization=self.organization)
        except DataChangeRequest.DoesNotExist as exc:
            raise Http404 from exc
        except data_changes.DataChangeError as exc:
            return _bad(exc)
        return Response({"detail": "Изменение отклонено, представителю придёт сообщение"})


class AccessView(ManageView):
    @extend_schema(
        operation_id="access",
        parameters=[OpenApiParameter("q", str), OpenApiParameter("status", str)],
        responses={200: s.AccessSerializer},
    )
    def get(self, request):
        q = (request.query_params.get("q") or "").strip()
        return Response(staff.access(self.organization, q=q, status=request.query_params.get("status") or ""))


class AthleteAccessResolveView(WriteView):
    """«Дать доступ»: что ввёл менеджер — ссылка, @ник или ID (BL-66). Ничего не меняет."""

    @extend_schema(
        operation_id="athlete_access_resolve",
        parameters=[OpenApiParameter("q", str, description="Ссылка t.me/…, @ник или Telegram ID")],
        responses={200: s.TelegramResolveSerializer, 404: s.ErrorSerializer},
    )
    def get(self, request, athlete_id: int):
        self.athlete(athlete_id)
        resolved = representatives.resolve_telegram(request.query_params.get("q") or "")
        return Response(
            {
                "kind": resolved.kind,
                "tg_id": resolved.tg_id,
                "candidates": [vars(c) for c in resolved.candidates],
            }
        )


class AthleteAccessView(WriteView):
    """«Дать доступ» представителю по подтверждённому Telegram ID (BL-66)."""

    @extend_schema(
        operation_id="athlete_give_access",
        request=s.GiveAccessSerializer,
        responses={200: s.GiveAccessResultSerializer, 400: s.ErrorSerializer, 404: s.ErrorSerializer},
    )
    def post(self, request, athlete_id: int):
        athlete = self.athlete(athlete_id)
        data = self.input(s.GiveAccessSerializer)
        try:
            result = representatives.give_access(
                athlete,
                tg_id=data["tg_id"],
                actor=request.user,
                person_id=data.get("person_id"),
                new={k: data.get(k, "") for k in ("surname", "name", "middlename", "relation")},
            )
        except access_services.AccessError as exc:
            return _bad(exc)
        link = bot_start_link(result.invitation_token) if result.invitation_token else ""
        return Response(
            {
                "status": result.status,
                "link": link,
                "qr": qr_data_uri(link) if link else "",
                "card": self.card(athlete),
            }
        )


class AccessActionView(WriteView):
    """Действия «Доступа»: invite, revoke-invitation, link, reject, postpone, revoke-access."""

    ACTIONS = {"invite", "revoke-invitation", "link", "reject", "postpone", "revoke-access"}

    def _person(self, person_id) -> Person:
        person = Person.objects.filter(pk=person_id, organization=self.organization).first()
        if person is None:
            raise Http404
        return person

    def _user(self, user_id):
        user = get_user_model().objects.filter(pk=user_id).first()
        in_org = user is not None and (
            UserPersonLink.objects.filter(user=user).exists()
            or Membership.objects.filter(user=user, organization=self.organization).exists()
        )
        if not in_org:
            raise Http404
        return user

    @extend_schema(
        operation_id="access_action",
        request=s.AccessActionSerializer,
        responses={200: s.DoneSerializer, 201: s.InvitationSerializer, 400: s.ErrorSerializer, 404: s.ErrorSerializer},
    )
    def post(self, request, action: str):
        if action not in self.ACTIONS:
            raise Http404
        data = self.input(s.AccessActionSerializer)
        organization, actor = self.organization, request.user
        try:
            if action == "invite":
                person = self._person(data.get("person_id"))
                family = Family.objects.filter(pk=data.get("family_id"), organization=organization).first()
                if family is not None and not FamilyMember.objects.filter(family=family, person=person).exists():
                    raise access_services.AccessError("Этот человек не в выбранной семье")
                link_base = bot_start_link("x")
                if not link_base:
                    raise access_services.AccessError("Не задано имя бота: ссылку не построить")
                invitation, token = access_services.create_invitation(person, family=family, actor=actor)
                link = bot_start_link(token)
                return Response(
                    {
                        "person": f"{person.surname} {person.name}".strip(),
                        "link": link,
                        "qr": qr_data_uri(link),
                        "expires": invitation.expires_at,
                    },
                    status=201,
                )
            if action == "revoke-invitation":
                invitation = RepresentativeInvitation.objects.filter(
                    pk=data.get("invitation_id"), organization=organization
                ).first()
                if invitation is None:
                    raise Http404
                access_services.revoke_invitation(invitation, actor)
                return Response({"detail": "Приглашение отменено"})
            user = self._user(data.get("user_id"))
            if action == "link":
                access_services.link_request(user, self._person(data.get("person_id")), actor)
                return Response({"detail": "Доступ выдан"})
            if action == "reject":
                access_services.reject_request(user, actor, organization)
                return Response({"detail": "Заявка отклонена"})
            if action == "postpone":
                access_services.postpone_request(user, actor, organization)
                return Response({"detail": "Заявка отложена на 3 дня"})
            access_services.revoke_access(user, actor, organization)
            return Response({"detail": "Доступ закрыт"})
        except access_services.AccessError as exc:
            return _bad(exc)


# --- C5: вид тренера --------------------------------------------------------------------------------------


# --- BL-79: люди -------------------------------------------------------------------------------------------------


def _people_error(exc) -> Response:
    return Response({"detail": str(exc)}, status=400)


class ReadyView(ManageView):
    @extend_schema(operation_id="people_ready", responses={200: s.ReadyRowSerializer(many=True)})
    def get(self, request):
        return Response(people_screens.ready(self.organization))


class ReadyInviteView(WriteView):
    @extend_schema(
        operation_id="people_ready_invite",
        request=None,
        responses={201: s.ReadyInvitationSerializer, 400: s.ErrorSerializer},
    )
    def post(self, request, person_id: int):
        try:
            data = people_screens.invite(self.organization, person_id, actor=request.user)
        except (people_screens.PeopleScreenError, access_services.AccessError) as exc:
            return _people_error(exc)
        return Response(data, status=201)


class AthleteVisibilityView(WriteView):
    @extend_schema(operation_id="athlete_visibility", responses={200: s.VisibilitySerializer})
    def get(self, request, athlete_id: int):
        return Response(people_screens.visibility(self.athlete(athlete_id), self.organization))


class HintsView(ManageView):
    @extend_schema(operation_id="people_hints", responses={200: s.HintsSerializer})
    def get(self, request):
        return Response({"hints": people_screens.hints(self.organization)})


class HintActionView(WriteView):
    @extend_schema(
        operation_id="people_hint_action",
        request=s.HintActionSerializer,
        responses={200: s.DoneSerializer, 400: s.ErrorSerializer},
    )
    def post(self, request, action: str):
        if action not in ("accept", "dismiss"):
            raise Http404
        data = self.input(s.HintActionSerializer)
        args = (self.organization, data["kind"], data["ref"], data["person_id"])
        try:
            if action == "accept":
                detail = people_screens.accept_hint(*args, actor=request.user)
            else:
                people_screens.dismiss_hint(*args, actor=request.user)
                detail = "Подсказка скрыта"
        except people_screens.PeopleScreenError as exc:
            return _people_error(exc)
        return Response({"detail": detail})


class FederationCandidatesView(ManageView):
    @extend_schema(operation_id="federation_candidates", responses={200: s.FederationCandidatesSerializer})
    def get(self, request):
        return Response({"rows": people_screens.federation_candidates(self.organization)})


class DuplicatesView(ManageView):
    @extend_schema(operation_id="people_duplicates", responses={200: s.DuplicatesSerializer})
    def get(self, request):
        return Response(people_screens.duplicates(self.organization))


class DuplicatesMergeView(WriteView):
    @extend_schema(
        operation_id="people_merge",
        request=s.PeopleMergeSerializer,
        responses={200: s.PeopleMergeResultSerializer, 400: s.ErrorSerializer},
    )
    def post(self, request):
        data = self.input(s.PeopleMergeSerializer)
        try:
            report = people_screens.merge(
                self.organization,
                data["keep_person_id"],
                data["drop_person_id"],
                actor=request.user,
                dry_run=data["dry_run"],
                cluster_id=data.get("cluster_id"),
            )
        except people_screens.PeopleScreenError as exc:
            return _people_error(exc)
        return Response(report)


class DuplicatesDismissView(WriteView):
    @extend_schema(
        operation_id="people_duplicates_dismiss",
        request=s.DuplicatesDismissSerializer,
        responses={200: s.DoneSerializer, 400: s.ErrorSerializer},
    )
    def post(self, request):
        data = self.input(s.DuplicatesDismissSerializer)
        try:
            people_screens.dismiss_duplicates(
                self.organization,
                actor=request.user,
                cluster_id=data.get("cluster_id"),
                person_ids=data.get("person_ids"),
            )
        except people_screens.PeopleScreenError as exc:
            return _people_error(exc)
        return Response({"detail": "Отмечено: разные люди"})


class CoachView(ManageView):
    permission_classes = [IsCoachView]

    @extend_schema(operation_id="coach", responses={200: s.CoachOverviewSerializer, 403: s.ErrorSerializer})
    def get(self, request):
        return Response(coach.overview(request.user, self.organization))


class AttendanceView(ManageView):
    permission_classes = [IsCoachView]

    @extend_schema(
        operation_id="coach_attendance",
        request=s.AttendanceSerializer,
        responses={200: s.AttendanceSerializer, 400: s.ErrorSerializer, 404: s.ErrorSerializer},
    )
    def post(self, request, class_id: int):
        serializer = s.AttendanceSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            status = coach.mark(request.user, self.organization, class_id, data["athlete_id"], data["status"])
        except LookupError as exc:
            raise Http404 from exc
        except coach.CoachError as exc:
            return _bad(exc)
        return Response({"athlete_id": data["athlete_id"], "status": status})
