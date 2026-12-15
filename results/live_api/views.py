"""Публичное API трансляции v1 (ADR-0001, B3): только чтение, доступ по `public_token`.

Опрос: клиент присылает `If-None-Match` с прошлым ETag; пока данные не изменились — 304 без расчёта протокола
(один лёгкий запрос к строке события). ETag — версия события; пока трансляция не завершена, к ней добавляется
30-секундный интервал: прогноз старта и автофинализация зависят от времени, а не только от версии.

Событие ищется по токену без учёта домена (`all_objects`): токен и есть доступ, как у публичной страницы.
Расчёт идёт в контексте организации события, чтобы связанные выборки не зависели от хоста запроса.

Ответ на версию данных считается один раз и кладётся в кэш (B14): после каждого нового результата все зрители
сразу получают 200, и без кэша сервер пересчитывал бы одну и ту же таблицу сотни раз за несколько секунд.
Ключ — событие, ETag (версия и 30-секундный интервал) и адрес запроса, поэтому устаревший ответ не отдаётся.

Ограничение частоты — на входном прокси: за прокси у всех клиентов один адрес, и счётчик DRF по IP
заблокировал бы всех зрителей разом.
"""

from __future__ import annotations

from django.core.cache import cache
from django.http import HttpResponse
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from organizations.context import organization_context
from results.models import ResultsEvent

from . import builders
from .serializers import (
    ErrorSerializer,
    EventSerializer,
    FinalProtocolSerializer,
    GroupTableSerializer,
    StartListSerializer,
)

ETAG_BUCKET_SECONDS = 30
RESPONSE_CACHE_SECONDS = 2 * ETAG_BUCKET_SECONDS
_MISSING = "missing"  # в кэше: группы нет (404)

_COMMON_RESPONSES = {
    304: OpenApiResponse(description="Данные не изменились (ETag совпал с If-None-Match)"),
    404: OpenApiResponse(ErrorSerializer, description="Нет трансляции с таким токеном или группы"),
    410: OpenApiResponse(ErrorSerializer, description="Трансляция закрыта или ещё не опубликована"),
}
_IF_NONE_MATCH = OpenApiParameter(
    "If-None-Match", OpenApiTypes.STR, OpenApiParameter.HEADER, required=False, description="ETag прошлого ответа"
)


def _etag(row: dict, now) -> str:
    if row["status"] == ResultsEvent.Status.FINISHED:
        return f'"{row["version"]}"'
    return f'"{row["version"]}.{int(now.timestamp()) // ETAG_BUCKET_SECONDS}"'


def _with_headers(response, etag: str, version: int):
    response["ETag"] = etag
    response["Cache-Control"] = "no-cache"
    response["X-Results-Version"] = str(version)
    return response


class LiveApiView(APIView):
    authentication_classes: list = []
    permission_classes = [AllowAny]
    throttle_classes: list = []
    http_method_names = ["get", "head", "options"]

    def build(self, snap: builders.Snapshot, **kwargs) -> dict | None:
        raise NotImplementedError

    def get(self, request, token: str, **kwargs):
        now = timezone.now()
        row = (
            ResultsEvent.all_objects.filter(public_token=token)
            .values("id", "organization_id", "public_enabled", "status", "version")
            .first()
        )
        if row is None:
            return Response({"detail": "Трансляция не найдена."}, status=404)
        if not row["public_enabled"] or row["status"] == ResultsEvent.Status.DRAFT:
            return Response({"detail": "Трансляция закрыта."}, status=410)
        etag = _etag(row, now)
        if etag in [tag.strip() for tag in request.headers.get("If-None-Match", "").split(",")]:
            return _with_headers(HttpResponse(status=304), etag, row["version"])
        key = f"results:live_api:{row['id']}:{etag}:{request.get_full_path()}"
        data = cache.get(key)
        if data is None:
            event = ResultsEvent.all_objects.select_related("organization").get(pk=row["id"])
            with organization_context(event.organization):
                data = self.build(builders.Snapshot.load(event, now), **kwargs)
            data = _MISSING if data is None else data
            cache.set(key, data, RESPONSE_CACHE_SECONDS)
        if data == _MISSING:
            return Response({"detail": "Группа не найдена."}, status=404)
        return _with_headers(Response(data), etag, row["version"])


class EventView(LiveApiView):
    @extend_schema(
        operation_id="live_event",
        summary="Трансляция: статус, группы, live-состояние, версия",
        parameters=[_IF_NONE_MATCH],
        responses={200: EventSerializer, **_COMMON_RESPONSES},
    )
    def get(self, request, token: str):
        return super().get(request, token)

    def build(self, snap, **kwargs):
        return EventSerializer(builders.event_detail(snap)).data


class _GroupView(LiveApiView):
    def group(self, snap, group_id: int):
        return snap.group_by_id(group_id)


class GroupTableView(_GroupView):
    @extend_schema(
        operation_id="live_group_table",
        summary="Таблица группы: места, заезды, итог, отставание",
        parameters=[_IF_NONE_MATCH],
        responses={200: GroupTableSerializer, **_COMMON_RESPONSES},
    )
    def get(self, request, token: str, group_id: int):
        return super().get(request, token, group_id=group_id)

    def build(self, snap, group_id: int):
        group = self.group(snap, group_id)
        return GroupTableSerializer(builders.group_table(snap, group)).data if group else None


class StartListView(_GroupView):
    @extend_schema(
        operation_id="live_group_start_list",
        summary="Стартовый порядок заезда с прогнозом старта",
        parameters=[
            _IF_NONE_MATCH,
            OpenApiParameter(
                "run", int, OpenApiParameter.QUERY, required=False, enum=[1, 2], description="По умолчанию — текущий"
            ),
        ],
        responses={200: StartListSerializer, **_COMMON_RESPONSES},
    )
    def get(self, request, token: str, group_id: int):
        return super().get(request, token, group_id=group_id)

    def build(self, snap, group_id: int):
        group = self.group(snap, group_id)
        if group is None:
            return None
        requested = self.request.query_params.get("run")
        run = int(requested) if requested in ("1", "2") else builders.current_run(group)
        if group.is_single_run:
            run = 1
        return StartListSerializer(builders.start_list(snap, group, run)).data


class FinalProtocolView(LiveApiView):
    @extend_schema(
        operation_id="live_final_protocol",
        summary="Итоговый протокол: все группы с местами",
        parameters=[_IF_NONE_MATCH],
        responses={200: FinalProtocolSerializer, **_COMMON_RESPONSES},
    )
    def get(self, request, token: str):
        return super().get(request, token)

    def build(self, snap, **kwargs):
        return FinalProtocolSerializer(builders.final_protocol(snap)).data
