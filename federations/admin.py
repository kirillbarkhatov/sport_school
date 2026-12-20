"""Админка данных федераций: просмотр, запуск и перезапуск сбора (C7).

Действия над источником ставят запуск в очередь Celery; ход, счётчики и журнал — в «Запусках сбора».
Права — как у остальной админки (персонал платформы): данные федераций общие, не данные организации.
"""

from django.contrib import admin, messages
from django.utils import timezone

from . import sync
from .models import (
    AthleteIdentifier,
    Competition,
    ExternalAthlete,
    FedPage,
    FedSource,
    Protocol,
    Race,
    RaceResult,
    SyncRun,
)
from .tasks import enqueue


def _launch(modeladmin, request, sources, scope, **params):
    started = []
    for source in sources:
        if sync.active_run_exists(source):
            modeladmin.message_user(request, f"{source.code}: уже идёт запуск — дождитесь окончания", messages.WARNING)
            continue
        run = sync.start_run(source, scope, params={k: v for k, v in params.items() if v})
        enqueue(run)
        started.append(f"#{run.pk} {source.code}")
    if started:
        modeladmin.message_user(request, f"Поставлено в очередь: {', '.join(started)}", messages.SUCCESS)


def _season() -> str:
    today = timezone.localdate()
    first = today.year if today.month >= 7 else today.year - 1
    return f"{first}-{first + 1}"


@admin.register(FedSource)
class FedSourceAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "base_url", "is_active", "blocked_until", "blocked_reason")
    list_filter = ("is_active",)
    actions = (
        "run_calendar",
        "run_competitions",
        "run_protocols",
        "run_athletes",
        "run_athlete_cards",
        "run_reparse",
        "unblock",
    )

    @admin.action(description="Запустить: календарь")
    def run_calendar(self, request, queryset):
        _launch(self, request, queryset, SyncRun.Scope.CALENDAR, force=True)

    @admin.action(description="Запустить: карточки соревнований текущего сезона")
    def run_competitions(self, request, queryset):
        _launch(self, request, queryset, SyncRun.Scope.COMPETITIONS, season=_season())

    @admin.action(description="Запустить: новые протоколы текущего сезона")
    def run_protocols(self, request, queryset):
        _launch(self, request, queryset, SyncRun.Scope.PROTOCOLS, season=_season())

    @admin.action(description="Запустить: каталог спортсменов и связь результатов по кодам")
    def run_athletes(self, request, queryset):
        _launch(self, request, queryset, SyncRun.Scope.ATHLETES)

    @admin.action(description="Запустить: каталог и карточки спортсменов (долго: пауза на каждую карточку)")
    def run_athlete_cards(self, request, queryset):
        _launch(self, request, queryset, SyncRun.Scope.ATHLETES, cards=True)

    @admin.action(description="Разобрать заново из сохранённого HTML (без обращения к сайту)")
    def run_reparse(self, request, queryset):
        _launch(self, request, queryset, SyncRun.Scope.REPARSE)

    @admin.action(description="Снять остановку (403/429/CAPTCHA) — только если причина устранена")
    def unblock(self, request, queryset):
        updated = queryset.update(blocked_until=None, blocked_reason="")
        self.message_user(request, f"Остановка снята: {updated}", messages.SUCCESS)


@admin.register(FedPage)
class FedPageAdmin(admin.ModelAdmin):
    list_display = ("url", "source", "kind", "status_code", "fetched_at", "changed_at", "parsed_at", "parse_error")
    list_filter = ("source", "kind", "status_code")
    search_fields = ("url",)
    exclude = ("html_gz",)
    readonly_fields = ("content_hash", "etag", "last_modified", "fetched_at", "changed_at", "parsed_at")


@admin.register(SyncRun)
class SyncRunAdmin(admin.ModelAdmin):
    list_display = ("id", "source", "scope", "status", "dry_run", "counters", "created_at", "finished_at")
    list_filter = ("source", "scope", "status", "dry_run")
    readonly_fields = (
        "source", "scope", "status", "params", "dry_run", "counters", "error", "log", "task_id", "retry_of",
        "created_at", "started_at", "heartbeat_at", "finished_at",
    )  # fmt: skip
    actions = ("restart",)

    def has_add_permission(self, request):
        return False  # запуск — действием над источником

    @admin.action(description="Перезапустить с теми же параметрами")
    def restart(self, request, queryset):
        started = []
        for run in queryset.select_related("source"):
            if sync.active_run_exists(run.source):
                self.message_user(request, f"{run.source.code}: уже идёт запуск", messages.WARNING)
                continue
            new = sync.retry(run)
            enqueue(new)
            started.append(f"#{new.pk}")
        if started:
            self.message_user(request, f"Поставлено в очередь: {', '.join(started)}", messages.SUCCESS)


class RaceInline(admin.TabularInline):
    model = Race
    extra = 0
    fields = ("date", "discipline", "discipline_raw", "gender", "age_group", "stage")


@admin.register(Competition)
class CompetitionAdmin(admin.ModelAdmin):
    list_display = ("date_start", "title", "venue", "source", "season", "is_official", "ekp_number")
    list_filter = ("source", "season", "is_official", "region")
    search_fields = ("title", "venue", "ekp_number")
    date_hierarchy = "date_start"
    inlines = (RaceInline,)


@admin.register(Race)
class RaceAdmin(admin.ModelAdmin):
    list_display = ("date", "discipline", "age_group", "gender", "competition")
    list_filter = ("discipline", "gender", "competition__source")
    search_fields = ("competition__title", "age_group")
    raw_id_fields = ("competition",)


@admin.register(Protocol)
class ProtocolAdmin(admin.ModelAdmin):
    list_display = ("title", "competition", "race", "version", "rows_count", "parsed_at")
    list_filter = ("source", "competition__season", "race__discipline")
    search_fields = ("title", "competition__title")
    raw_id_fields = ("competition", "race", "page")


@admin.register(RaceResult)
class RaceResultAdmin(admin.ModelAdmin):
    list_display = ("protocol", "version", "place", "name_raw", "team", "status", "total_ms", "points")
    # BL-76: «Спортсмен федерации — пусто» — непривязанные строки (однофамильцы-ровесники, без года)
    list_filter = (
        "status",
        ("athlete", admin.EmptyFieldListFilter),
        "protocol__source",
        "protocol__competition__season",
    )
    search_fields = ("name_raw", "team")
    raw_id_fields = ("protocol", "athlete")


class AthleteIdentifierInline(admin.TabularInline):
    model = AthleteIdentifier
    extra = 0


@admin.register(ExternalAthlete)
class ExternalAthleteAdmin(admin.ModelAdmin):
    list_display = ("full_name", "birth_year", "team", "region", "source", "is_inferred")
    list_filter = ("source", "is_inferred", "region")
    search_fields = ("full_name", "team")
    inlines = (AthleteIdentifierInline,)
