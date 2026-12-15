"""Админка данных федераций: просмотр. Запуск и перезапуск сбора — C7."""

from django.contrib import admin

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


@admin.register(FedSource)
class FedSourceAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "base_url", "is_active", "blocked_until")
    list_filter = ("is_active",)


@admin.register(FedPage)
class FedPageAdmin(admin.ModelAdmin):
    list_display = ("url", "source", "kind", "status_code", "fetched_at", "changed_at", "parsed_at")
    list_filter = ("source", "kind", "status_code")
    search_fields = ("url",)
    exclude = ("html_gz",)
    readonly_fields = ("content_hash", "etag", "last_modified", "fetched_at", "changed_at", "parsed_at")


@admin.register(SyncRun)
class SyncRunAdmin(admin.ModelAdmin):
    list_display = ("id", "source", "scope", "status", "dry_run", "created_at", "started_at", "finished_at")
    list_filter = ("source", "scope", "status", "dry_run")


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
    list_filter = ("source",)
    search_fields = ("title", "competition__title")
    raw_id_fields = ("competition", "race", "page")


@admin.register(RaceResult)
class RaceResultAdmin(admin.ModelAdmin):
    list_display = ("protocol", "version", "place", "name_raw", "team", "status", "total_ms", "points")
    list_filter = ("status", "protocol__source")
    search_fields = ("name_raw", "team")
    raw_id_fields = ("protocol", "athlete")


class AthleteIdentifierInline(admin.TabularInline):
    model = AthleteIdentifier
    extra = 0


@admin.register(ExternalAthlete)
class ExternalAthleteAdmin(admin.ModelAdmin):
    list_display = ("full_name", "birth_year", "team", "region", "source")
    list_filter = ("source", "region")
    search_fields = ("full_name", "team")
    inlines = (AthleteIdentifierInline,)
