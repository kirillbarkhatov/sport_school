"""Схемы ответов API кабинета менеджера — источник контракта docs/api/manage-v1.openapi.yaml (contract-first)."""

from rest_framework import serializers

DOC_STATUSES = ["ok", "expiring", "expired", "missing", "no_date"]


class ErrorSerializer(serializers.Serializer):
    detail = serializers.CharField()


class SeasonSerializer(serializers.Serializer):
    value = serializers.CharField(help_text="2026-2027")
    label = serializers.CharField(help_text="2026/27")


class MeUserSerializer(serializers.Serializer):
    name = serializers.CharField()
    is_superuser = serializers.BooleanField()
    roles = serializers.ListField(child=serializers.CharField())
    has_password = serializers.BooleanField()
    has_telegram = serializers.BooleanField()


class MeOrganizationSerializer(serializers.Serializer):
    name = serializers.CharField()
    slug = serializers.CharField()


class FeaturesSerializer(serializers.Serializer):
    legacy_site = serializers.BooleanField(help_text="Ссылка «Прежний интерфейс сайта» — только суперпользователю")
    coach_view = serializers.BooleanField()
    roster_transfer = serializers.BooleanField(help_text="«Перенос состава» — 1 сентября – 31 октября")
    file_delete = serializers.BooleanField(help_text="Удаление файлов включает владелец")


class MeSerializer(serializers.Serializer):
    user = MeUserSerializer()
    organization = MeOrganizationSerializer()
    current_season = SeasonSerializer()
    seasons = SeasonSerializer(many=True)
    features = FeaturesSerializer()


class DocCellSerializer(serializers.Serializer):
    type = serializers.CharField()
    label = serializers.CharField()
    status = serializers.ChoiceField(choices=DOC_STATUSES)
    text = serializers.CharField(help_text="Статус словами")
    valid_until = serializers.DateField(allow_null=True)
    link_id = serializers.IntegerField(allow_null=True, help_text="Действующий документ (строка AthleteDocument)")
    has_file = serializers.BooleanField()
    paper_original = serializers.BooleanField()


class RosterRowSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    surname = serializers.CharField()
    name = serializers.CharField()
    middlename = serializers.CharField()
    date_of_birth = serializers.DateField(allow_null=True)
    gender = serializers.CharField()
    age_group = serializers.CharField()
    groups = serializers.ListField(child=serializers.CharField())
    rank = serializers.CharField()
    photo_url = serializers.CharField()
    documents = DocCellSerializer(many=True)
    attention = serializers.BooleanField()
    no_file = serializers.BooleanField(help_text="Есть отметка без файла")
    duplicate = serializers.BooleanField(help_text="Есть вторая карточка с тем же ФИО и датой рождения")


class DocSummarySerializer(serializers.Serializer):
    type = serializers.CharField()
    label = serializers.CharField()
    ok = serializers.IntegerField()
    expiring = serializers.IntegerField()
    expired = serializers.IntegerField()
    missing = serializers.IntegerField()
    no_date = serializers.IntegerField()


class RosterSummarySerializer(serializers.Serializer):
    total = serializers.IntegerField()
    attention = serializers.IntegerField()
    no_file = serializers.IntegerField()
    documents = DocSummarySerializer(many=True)


class RosterSerializer(serializers.Serializer):
    season = serializers.CharField()
    season_label = serializers.CharField()
    read_only = serializers.BooleanField(help_text="Прошлые сезоны — только просмотр")
    rows = RosterRowSerializer(many=True)
    summary = RosterSummarySerializer()


class GroupRefSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()


class RepresentativeSerializer(serializers.Serializer):
    name = serializers.CharField()
    relation = serializers.CharField()
    has_telegram = serializers.BooleanField()


class AthleteDocumentSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    type = serializers.CharField()
    label = serializers.CharField()
    is_actual = serializers.BooleanField()
    status = serializers.CharField()
    text = serializers.CharField()
    valid_until = serializers.DateField(allow_null=True)
    issued_at = serializers.DateField(allow_null=True)
    has_file = serializers.BooleanField()
    file_name = serializers.CharField()
    paper_original = serializers.BooleanField()
    comment = serializers.CharField()
    created_at = serializers.DateTimeField()


class PeriodSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    club = serializers.CharField()
    club_id = serializers.IntegerField(allow_null=True)
    season_from = serializers.CharField()
    season_to = serializers.CharField()
    season_from_label = serializers.CharField()
    season_to_label = serializers.CharField()
    date_from = serializers.DateField(allow_null=True)
    date_to = serializers.DateField(allow_null=True)
    is_open = serializers.BooleanField()
    source = serializers.CharField()
    confirmed = serializers.BooleanField()
    note = serializers.CharField()


class JournalEntrySerializer(serializers.Serializer):
    at = serializers.DateTimeField()
    action = serializers.CharField()
    text = serializers.CharField()
    actor = serializers.CharField()


class AthleteCardSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    surname = serializers.CharField()
    name = serializers.CharField()
    middlename = serializers.CharField()
    date_of_birth = serializers.DateField(allow_null=True)
    gender = serializers.CharField()
    age_group = serializers.CharField()
    groups = GroupRefSerializer(many=True)
    rank = serializers.CharField()
    first_season = serializers.CharField()
    first_season_label = serializers.CharField()
    club = serializers.CharField()
    is_member = serializers.BooleanField()
    former_clubs = serializers.ListField(child=serializers.CharField())
    photo_url = serializers.CharField()
    representatives = RepresentativeSerializer(many=True)
    season_documents = DocCellSerializer(many=True)
    documents = AthleteDocumentSerializer(many=True)
    periods = PeriodSerializer(many=True)
    journal = JournalEntrySerializer(many=True)
    duplicate = serializers.BooleanField()
