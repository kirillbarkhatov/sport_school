"""Каталог для экранов «Расписание», «Прошлые результаты», «Поиск» (B4).

Трансляции и участники — организации, к которой относится сайт (по хосту запроса, как остальные страницы),
только опубликованные: публичная ссылка включена, статус не «черновик». Расписание — календари федераций
(данные платформы, ADR-0002). Ответы короткоживущие и одинаковые для всех — кэш на 30 с.

Поиск по ФИО: не меньше 3 символов и не больше 30 результатов — чтобы список нельзя было выгрузить целиком.
"""

from __future__ import annotations

from django.conf import settings
from django.core.cache import cache
from django.db.models import Count, Q
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from federations.models import Competition
from organizations.context import get_current_organization
from results.models import ResultEntry, ResultsEvent

from .serializers import (
    ErrorSerializer,
    EventListSerializer,
    ScheduleSerializer,
    SearchResultSerializer,
    TelegramMeSerializer,
)
from .telegram_auth import InitDataError, verify_init_data

CACHE_SECONDS = 30
SEARCH_MIN_LENGTH = 3
SEARCH_LIMIT = 30
SCHEDULE_LIMIT = 60


class _CatalogView(APIView):
    authentication_classes: list = []
    permission_classes = [AllowAny]
    throttle_classes: list = []
    http_method_names = ["get", "head", "options"]

    def cached(self, request, build):
        org = get_current_organization()
        key = f"results:live_catalog:{getattr(org, 'pk', 0)}:{request.get_full_path()}"
        data = cache.get(key)
        if data is None:
            data = build()
            cache.set(key, data, CACHE_SECONDS)
        response = Response(data)
        response["Cache-Control"] = f"public, max-age={CACHE_SECONDS}"
        return response


def _published():
    return ResultsEvent.objects.filter(public_enabled=True).exclude(status=ResultsEvent.Status.DRAFT)


class EventListView(_CatalogView):
    @extend_schema(
        operation_id="live_event_list",
        summary="Трансляции организации: идущие и прошедшие",
        responses={200: EventListSerializer},
    )
    def get(self, request):
        return self.cached(request, self.build)

    @staticmethod
    def build() -> dict:
        events = (
            _published()
            .annotate(
                n_groups=Count("groups", filter=Q(groups__removed=False), distinct=True),
                n_entries=Count("entries", filter=Q(entries__removed=False), distinct=True),
            )
            .order_by("-started_at", "-created_at")[:200]
        )
        items = {"live": [], "past": []}
        for e in events:
            item = {
                "token": e.public_token,
                "title": e.title or e.protocol_title,
                "date": e.protocol_date,
                "status": e.status,
                "started_at": e.started_at,
                "finished_at": e.finished_at,
                "groups": e.n_groups,
                "participants": e.n_entries,
            }
            items["past" if e.status == ResultsEvent.Status.FINISHED else "live"].append(item)
        return EventListSerializer(items).data


class SearchView(_CatalogView):
    @extend_schema(
        operation_id="live_search",
        summary="Поиск участника по ФИО в опубликованных трансляциях",
        parameters=[OpenApiParameter("q", str, OpenApiParameter.QUERY, description="Не меньше 3 символов")],
        responses={200: SearchResultSerializer},
    )
    def get(self, request):
        query = " ".join(request.query_params.get("q", "").split())[:100]
        return self.cached(request, lambda: self.build(query))

    @staticmethod
    def build(query: str) -> dict:
        hits = []
        if len(query) >= SEARCH_MIN_LENGTH:
            entries = (
                ResultEntry.objects.filter(
                    removed=False,
                    full_name__icontains=query,
                    event__in=_published(),
                )
                .select_related("event", "group")
                .order_by("-event__started_at", "-event__created_at", "full_name")[:SEARCH_LIMIT]
            )
            hits = [
                {
                    "start_number": e.start_number,
                    "full_name": e.full_name,
                    "club": e.club,
                    "birth_year": e.birth_year,
                    "event": {
                        "token": e.event.public_token,
                        "title": e.event.title or e.event.protocol_title,
                        "date": e.event.protocol_date,
                    },
                    "group": {"id": e.group_id, "name": e.group.name},
                }
                for e in entries
            ]
        return SearchResultSerializer({"query": query, "hits": hits}).data


class ScheduleView(_CatalogView):
    @extend_schema(
        operation_id="live_schedule",
        summary="Расписание: ближайшие соревнования из календарей федераций",
        responses={200: ScheduleSerializer},
    )
    def get(self, request):
        return self.cached(request, self.build)

    @staticmethod
    def build() -> dict:
        today = timezone.localdate()
        competitions = (
            Competition.objects.filter(Q(date_end__gte=today) | Q(date_end__isnull=True, date_start__gte=today))
            .select_related("source")
            .order_by("date_start", "title")[:SCHEDULE_LIMIT]
        )
        items = [
            {
                "title": c.title,
                "date_start": c.date_start,
                "date_end": c.date_end,
                "venue": c.venue,
                "region": c.region,
                "disciplines": c.disciplines_raw,
                "official": c.is_official,
                "source": c.source.name,
                "url": c.url,
            }
            for c in competitions
        ]
        return ScheduleSerializer({"items": items}).data


class TelegramMeView(APIView):
    """B12: кто открыл Mini App — по подписанному initData в заголовке X-Telegram-Init-Data."""

    authentication_classes: list = []
    permission_classes = [AllowAny]
    throttle_classes: list = []
    http_method_names = ["get", "options"]

    @extend_schema(
        operation_id="live_telegram_me",
        summary="Проверка initData Telegram Mini App (подпись бота)",
        parameters=[
            OpenApiParameter(
                "X-Telegram-Init-Data",
                str,
                OpenApiParameter.HEADER,
                required=True,
                description="Telegram.WebApp.initData как есть",
            )
        ],
        responses={200: TelegramMeSerializer, 403: ErrorSerializer},
    )
    def get(self, request):
        try:
            user = verify_init_data(request.headers.get("X-Telegram-Init-Data", ""), settings.BOT_TOKEN or "")
        except InitDataError:
            response = Response({"detail": "Данные Telegram не прошли проверку."}, status=403)
        else:
            response = Response(
                TelegramMeSerializer({"telegram_user_id": user.id, "start_param": user.start_param}).data
            )
        response["Cache-Control"] = "no-store"
        return response
