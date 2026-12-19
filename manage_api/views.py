"""API кабинета менеджера v1: /api/manage/v1/… (BL-58). Сессия Django + CSRF; права — `IsClubStaff`;
данные — только текущей организации, чужой спортсмен — 404. Ответы не кэшируются."""

from __future__ import annotations

from django.http import Http404
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework.authentication import SessionAuthentication
from rest_framework.response import Response
from rest_framework.views import APIView

from organizations.context import organization_context
from organizations.permissions import roles_for
from school import seasons
from school.models import Athlete
from users import site_access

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
