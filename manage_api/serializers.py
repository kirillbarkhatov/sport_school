"""Схемы ответов API кабинета менеджера — источник контракта docs/api/manage-v1.openapi.yaml (contract-first)."""

from rest_framework import serializers

DOC_STATUSES = ["ok", "expiring", "expired", "missing", "no_date"]
ATTENDANCE_STATUSES = ["confirmed", "declined", "unknown"]


class ErrorSerializer(serializers.Serializer):
    detail = serializers.CharField()


class PersonCandidateSerializer(serializers.Serializer):
    person_id = serializers.IntegerField()
    surname = serializers.CharField()
    name = serializers.CharField()
    middlename = serializers.CharField()
    date_of_birth = serializers.DateField(allow_null=True)
    is_athlete = serializers.BooleanField()
    reasons = serializers.ListField(child=serializers.CharField())
    score = serializers.IntegerField()


class DuplicateErrorSerializer(serializers.Serializer):
    detail = serializers.CharField()
    candidates = PersonCandidateSerializer(many=True)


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
    coach_view = serializers.BooleanField(help_text="Вид тренера включён владельцем (BL-60)")
    coach_only = serializers.BooleanField(help_text="Пользователь — только тренер: доступен лишь вид тренера")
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


class ExternalLinkSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    source = serializers.CharField()
    full_name = serializers.CharField()
    birth_year = serializers.IntegerField(allow_null=True)
    profile_url = serializers.CharField()
    auto = serializers.BooleanField(help_text="Связано автоматически по точному совпадению (BL-77)")


class ExternalCandidateSerializer(serializers.Serializer):
    """Кандидат федерации для спортсмена клуба (BL-77): оценка и причины; exact — точное совпадение."""

    external_athlete_id = serializers.IntegerField()
    source = serializers.CharField()
    full_name = serializers.CharField()
    birth_year = serializers.IntegerField(allow_null=True)
    team = serializers.CharField()
    region = serializers.CharField()
    profile_url = serializers.CharField()
    score = serializers.IntegerField()
    reasons = serializers.ListField(child=serializers.CharField())
    exact = serializers.BooleanField()


class ExternalCandidatesSerializer(serializers.Serializer):
    candidates = ExternalCandidateSerializer(many=True)


class ExternalLinkRequestSerializer(serializers.Serializer):
    external_athlete_id = serializers.IntegerField()


class ClubSettingsSerializer(serializers.Serializer):
    """Настройки клуба для сопоставления с федерациями (BL-77)."""

    name = serializers.CharField(read_only=True)
    protocol_names = serializers.ListField(
        child=serializers.CharField(max_length=300, allow_blank=True),
        max_length=50,
        help_text="Как команда клуба пишется в протоколах федераций",
    )


class RepresentativeSerializer(serializers.Serializer):
    person_id = serializers.IntegerField()
    name = serializers.CharField()
    relation = serializers.CharField()
    has_telegram = serializers.BooleanField()
    has_telegram_id = serializers.BooleanField()
    status = serializers.ChoiceField(choices=["active", "invited", "request", "expired", "none", "closed"])
    status_label = serializers.CharField()


class TelegramCandidateSerializer(serializers.Serializer):
    tg_id = serializers.IntegerField()
    name = serializers.CharField()
    username = serializers.CharField()
    source = serializers.ChoiceField(choices=["user", "chat"], help_text="user — писал боту; chat — участник чата")
    has_account = serializers.BooleanField()


class TelegramResolveSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=["id", "username", "invalid"])
    tg_id = serializers.IntegerField(allow_null=True)
    candidates = TelegramCandidateSerializer(many=True)


class GiveAccessSerializer(serializers.Serializer):
    tg_id = serializers.IntegerField(min_value=1)
    person_id = serializers.IntegerField(required=False, allow_null=True)
    surname = serializers.CharField(required=False, allow_blank=True, max_length=100)
    name = serializers.CharField(required=False, allow_blank=True, max_length=100)
    middlename = serializers.CharField(required=False, allow_blank=True, max_length=100)
    relation = serializers.CharField(required=False, allow_blank=True, max_length=50)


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
    external = ExternalLinkSerializer(many=True, help_text="Связанные спортсмены федераций (BL-64)")
    season_documents = DocCellSerializer(many=True)
    documents = AthleteDocumentSerializer(many=True)
    periods = PeriodSerializer(many=True)
    journal = JournalEntrySerializer(many=True)
    duplicate = serializers.BooleanField()


# --- C3: справочники и запись -----------------------------------------------------------------------------


class OptionSerializer(serializers.Serializer):
    value = serializers.CharField()
    label = serializers.CharField()


class RefSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()


class DocTypeOptionSerializer(serializers.Serializer):
    value = serializers.CharField()
    label = serializers.CharField()
    dated = serializers.BooleanField(help_text="У документа есть срок действия")


class OptionsSerializer(serializers.Serializer):
    clubs = RefSerializer(many=True)
    own_club_id = serializers.IntegerField(allow_null=True)
    groups = RefSerializer(many=True)
    ranks = OptionSerializer(many=True)
    first_seasons = OptionSerializer(many=True)
    seasons = OptionSerializer(many=True)
    doc_types = DocTypeOptionSerializer(many=True)
    relations = OptionSerializer(many=True, help_text="Кем представитель приходится спортсмену")
    max_document_mb = serializers.IntegerField()


class FoundCardSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    date_of_birth = serializers.DateField(allow_null=True)
    club = serializers.CharField()
    status = serializers.ChoiceField(choices=["member", "former", "external", "no_club"])
    same_birth = serializers.BooleanField()


class FoundFederationSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    source = serializers.CharField()
    full_name = serializers.CharField()
    birth_year = serializers.IntegerField(allow_null=True)
    gender = serializers.CharField()
    team = serializers.CharField()
    region = serializers.CharField()
    profile_url = serializers.CharField()
    starts = serializers.IntegerField()
    last_start = serializers.DateField(allow_null=True)
    linked_athlete_ids = serializers.ListField(child=serializers.IntegerField())


class FoundLiveSerializer(serializers.Serializer):
    event_id = serializers.IntegerField()
    event = serializers.CharField()
    date = serializers.CharField()
    group = serializers.CharField()
    full_name = serializers.CharField()
    birth_year = serializers.IntegerField(allow_null=True)
    club = serializers.CharField()


class AthleteSearchSerializer(serializers.Serializer):
    cards = FoundCardSerializer(many=True)
    federation = FoundFederationSerializer(many=True)
    live = FoundLiveSerializer(many=True)


class SimilarAthleteSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    date_of_birth = serializers.DateField(allow_null=True)
    club = serializers.CharField()
    is_member = serializers.BooleanField()
    same_birth = serializers.BooleanField()


class AthleteWriteSerializer(serializers.Serializer):
    surname = serializers.CharField(max_length=100, required=False)
    name = serializers.CharField(max_length=100, required=False)
    middlename = serializers.CharField(max_length=100, required=False, allow_blank=True)
    date_of_birth = serializers.DateField(required=False, allow_null=True)
    gender = serializers.ChoiceField(choices=["male", "female"], required=False)
    rank = serializers.CharField(max_length=50, required=False, allow_blank=True)
    first_season = serializers.CharField(max_length=9, required=False, allow_blank=True)
    group_ids = serializers.ListField(child=serializers.IntegerField(), required=False)
    external_athlete_id = serializers.IntegerField(
        required=False, allow_null=True, help_text="Спортсмен федерации — связь сохраняется при создании (BL-64)"
    )
    force_new = serializers.BooleanField(
        required=False, help_text="Менеджер подтвердил, что это другой человек, хотя нашлись похожие (BL-70)"
    )


class AthleteStateSerializer(serializers.Serializer):
    surname = serializers.CharField(required=False)
    name = serializers.CharField(required=False)
    middlename = serializers.CharField(required=False)
    date_of_birth = serializers.DateField(required=False, allow_null=True)
    gender = serializers.CharField(required=False)
    rank = serializers.CharField(required=False)
    first_season = serializers.CharField(required=False)
    group_ids = serializers.ListField(child=serializers.IntegerField(), required=False)


class AthleteUpdateResultSerializer(serializers.Serializer):
    card = AthleteCardSerializer()
    before = AthleteStateSerializer(help_text="Прежние значения изменённых полей — для отмены")


class LeaveResultSerializer(serializers.Serializer):
    card = AthleteCardSerializer()
    period_id = serializers.IntegerField()
    group_ids = serializers.ListField(child=serializers.IntegerField())


class ReturnSerializer(serializers.Serializer):
    period_id = serializers.IntegerField(required=False, allow_null=True, help_text="Снова открыть этот период")
    group_ids = serializers.ListField(child=serializers.IntegerField(), required=False)


class MergeRequestSerializer(serializers.Serializer):
    drop_id = serializers.IntegerField(help_text="Карточка, которая вливается в эту и удаляется")
    dry_run = serializers.BooleanField(default=True)


class MergeResultSerializer(serializers.Serializer):
    keep = serializers.IntegerField()
    drop = serializers.IntegerField()
    moved = serializers.DictField(child=serializers.IntegerField())
    dropped = serializers.DictField(child=serializers.IntegerField())
    dry_run = serializers.BooleanField()


class DocumentUploadSerializer(serializers.Serializer):
    doc_type = serializers.CharField()
    file = serializers.FileField(required=False, help_text="PDF, JPG, PNG, HEIC до 20 МБ")
    valid_until = serializers.DateField(required=False, allow_null=True)
    issued_at = serializers.DateField(required=False, allow_null=True)
    comment = serializers.CharField(required=False, allow_blank=True, max_length=500)
    paper_original = serializers.BooleanField(required=False, default=False)


class DocumentUpdateSerializer(serializers.Serializer):
    valid_until = serializers.DateField(required=False, allow_null=True)
    issued_at = serializers.DateField(required=False, allow_null=True)
    comment = serializers.CharField(required=False, allow_blank=True, max_length=500)
    paper_original = serializers.BooleanField(required=False)


class DocumentUpdateResultSerializer(serializers.Serializer):
    card = AthleteCardSerializer()
    before = DocumentUpdateSerializer(help_text="Прежние значения — для отмены")


class GiveAccessResultSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=["granted", "already", "invited"])
    link = serializers.CharField(help_text="Ссылка-приглашение (status=invited)")
    qr = serializers.CharField(help_text="QR ссылки, data: URI (status=invited)")
    card = AthleteCardSerializer()


class MakeCurrentResultSerializer(serializers.Serializer):
    card = AthleteCardSerializer()
    previous_id = serializers.IntegerField(
        allow_null=True, help_text="Прежний действующий документ того же типа — для «Отменить»"
    )


class DocumentLinkSerializer(serializers.Serializer):
    url = serializers.CharField()
    expires_in = serializers.IntegerField()
    content_type = serializers.CharField(help_text="Тип для просмотра: PDF, картинка или application/octet-stream")
    file_name = serializers.CharField()
    direct = serializers.BooleanField(help_text="Ссылка прямо на хранилище (S3), без сервера")
    fallback_url = serializers.CharField(help_text="Та же ссылка через сервер (для pdf.js без CORS у хранилища)")


class PeriodWriteSerializer(serializers.Serializer):
    club_id = serializers.IntegerField(required=False, allow_null=True, help_text="Пусто — «без клуба»")
    season_from = serializers.CharField(required=False, allow_blank=True, max_length=9)
    season_to = serializers.CharField(required=False, allow_blank=True, max_length=9)
    date_from = serializers.DateField(required=False, allow_null=True)
    date_to = serializers.DateField(required=False, allow_null=True)
    note = serializers.CharField(required=False, allow_blank=True, max_length=500)


class PeriodResultSerializer(serializers.Serializer):
    card = AthleteCardSerializer()
    before = PeriodWriteSerializer(help_text="Прежние значения — для отмены")


class PhotoUploadSerializer(serializers.Serializer):
    photo = serializers.FileField(help_text="Обрезанный на клиенте кадр, JPG или PNG")


# --- C4: разделы ------------------------------------------------------------------------------------------


class FileHintSerializer(serializers.Serializer):
    athlete_id = serializers.IntegerField()
    athlete = serializers.CharField()
    doc_type = serializers.CharField(help_text="Догадка по имени файла; пусто — не ясно")


class UnboundFileSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    size = serializers.IntegerField()
    mime_type = serializers.CharField()
    created_at = serializers.DateTimeField()
    hint = FileHintSerializer(allow_null=True)


class UnboundListSerializer(serializers.Serializer):
    total = serializers.IntegerField()
    items = UnboundFileSerializer(many=True)


class FileBindSerializer(serializers.Serializer):
    athlete_id = serializers.IntegerField()
    doc_type = serializers.CharField()
    valid_until = serializers.DateField(required=False, allow_null=True)
    issued_at = serializers.DateField(required=False, allow_null=True)
    comment = serializers.CharField(required=False, allow_blank=True, max_length=500)


class FormerAthleteSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    date_of_birth = serializers.DateField(allow_null=True)
    left = serializers.CharField(help_text="Сезон окончания последнего периода в клубе")
    groups = serializers.ListField(child=serializers.CharField())
    club_mark = serializers.BooleanField(help_text="В карточке человека всё ещё указан клуб")
    needs_close = serializers.BooleanField(help_text="Остались группы или отметка клуба")


class AthleteIdsSerializer(serializers.Serializer):
    athlete_ids = serializers.ListField(child=serializers.IntegerField(), allow_empty=False)


class CountSerializer(serializers.Serializer):
    count = serializers.IntegerField()


class TransferSerializer(serializers.Serializer):
    open = serializers.BooleanField(help_text="1 сентября – 31 октября")
    ending_season = SeasonSerializer()
    rows = RosterRowSerializer(many=True)


class ExportCompetitionSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    date = serializers.DateField(allow_null=True)
    entries = serializers.IntegerField()
    upcoming = serializers.BooleanField()


# --- C4: проверка загрузок и доступ -----------------------------------------------------------------------


class ReviewPendingSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    athlete_id = serializers.IntegerField()
    athlete = serializers.CharField()
    doc_type = serializers.CharField()
    label = serializers.CharField()
    dated = serializers.BooleanField()
    photo = serializers.BooleanField(help_text="Фото спортсмена: принять — без типа и срока")
    proposed_valid_until = serializers.DateField(allow_null=True, help_text="Срок по словам представителя")
    submitted_by = serializers.CharField()
    created_at = serializers.DateTimeField()
    current = serializers.CharField(help_text="Действующий документ этого типа словами")


class ReviewDecidedSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    athlete = serializers.CharField()
    label = serializers.CharField()
    status = serializers.CharField()
    reason = serializers.CharField()
    reviewed_at = serializers.DateTimeField(allow_null=True)
    reviewer = serializers.CharField()


class ReviewSerializer(serializers.Serializer):
    pending = ReviewPendingSerializer(many=True)
    decided = ReviewDecidedSerializer(many=True)
    types = OptionSerializer(many=True)
    reasons = OptionSerializer(many=True)


class ReviewAcceptSerializer(serializers.Serializer):
    doc_type = serializers.CharField()
    valid_until = serializers.DateField(required=False, allow_null=True)


class ReviewRejectSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=200, help_text="Код причины или свой текст")


class AccessHintSerializer(serializers.Serializer):
    person_id = serializers.IntegerField()
    name = serializers.CharField()


class AccessRequestSerializer(serializers.Serializer):
    user_id = serializers.IntegerField()
    name = serializers.CharField()
    tg_username = serializers.CharField()
    age_days = serializers.IntegerField()
    postponed = serializers.BooleanField()
    comment = serializers.CharField()
    suggested_person_id = serializers.IntegerField(allow_null=True)
    hints = AccessHintSerializer(many=True)


class AccessRepresentativeSerializer(serializers.Serializer):
    person_id = serializers.IntegerField()
    name = serializers.CharField()
    relation = serializers.CharField()
    status = serializers.CharField()
    status_label = serializers.CharField()
    invitation_id = serializers.IntegerField(allow_null=True)
    invitation_expires = serializers.DateTimeField(allow_null=True)
    user_ids = serializers.ListField(child=serializers.IntegerField())


class AccessFamilySerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    athletes = serializers.ListField(child=serializers.CharField())
    representatives = AccessRepresentativeSerializer(many=True)


class AccessStatusSerializer(serializers.Serializer):
    value = serializers.CharField()
    label = serializers.CharField()
    count = serializers.IntegerField()


class AccessSerializer(serializers.Serializer):
    requests = AccessRequestSerializer(many=True)
    families = AccessFamilySerializer(many=True)
    statuses = AccessStatusSerializer(many=True)
    journal = JournalEntrySerializer(many=True)


class AccessActionSerializer(serializers.Serializer):
    user_id = serializers.IntegerField(required=False)
    person_id = serializers.IntegerField(required=False)
    family_id = serializers.IntegerField(required=False, allow_null=True)
    invitation_id = serializers.IntegerField(required=False)


class InvitationSerializer(serializers.Serializer):
    person = serializers.CharField()
    link = serializers.CharField(help_text="Показывается один раз: в базе только хеш")
    qr = serializers.CharField(help_text="QR ссылки, data: URI картинки")
    expires = serializers.DateTimeField()


class DoneSerializer(serializers.Serializer):
    detail = serializers.CharField()


# --- BL-67: изменения данных из Кабинета ----------------------------------------------------------------------


class DataChangeFieldSerializer(serializers.Serializer):
    field = serializers.CharField()
    label = serializers.CharField()
    old = serializers.CharField()
    new = serializers.CharField()


class DataChangeItemSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    athlete_id = serializers.IntegerField(allow_null=True)
    person_id = serializers.IntegerField()
    person = serializers.CharField(help_text="Чьи сведения — ФИО сейчас")
    subject = serializers.CharField(help_text="представитель или спортсмен")
    changes = DataChangeFieldSerializer(many=True)
    comment = serializers.CharField()
    status = serializers.ChoiceField(choices=["pending", "accepted", "rejected"])
    reject_reason = serializers.CharField()
    submitted_by = serializers.CharField()
    created_at = serializers.DateTimeField()
    reviewed_at = serializers.DateTimeField(allow_null=True)


class DataChangesSerializer(serializers.Serializer):
    pending = DataChangeItemSerializer(many=True)
    decided = DataChangeItemSerializer(many=True)
    reasons = serializers.ListField(child=serializers.CharField())


# --- C5: вид тренера --------------------------------------------------------------------------------------


class CoachAthleteSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    documents = DocCellSerializer(many=True)


class CoachGroupSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    athletes = CoachAthleteSerializer(many=True)


class AttendeeSerializer(serializers.Serializer):
    athlete_id = serializers.IntegerField()
    name = serializers.CharField()
    status = serializers.ChoiceField(choices=ATTENDANCE_STATUSES)


class CoachClassSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    start = serializers.DateTimeField()
    duration = serializers.IntegerField()
    group = serializers.CharField()
    location = serializers.CharField()
    attendees = AttendeeSerializer(many=True)


class CoachStartSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    date = serializers.DateField(allow_null=True)
    athletes = serializers.ListField(child=serializers.CharField())


class CoachOverviewSerializer(serializers.Serializer):
    groups = CoachGroupSerializer(many=True)
    today = CoachClassSerializer(many=True)
    starts = CoachStartSerializer(many=True)


class AttendanceSerializer(serializers.Serializer):
    athlete_id = serializers.IntegerField()
    status = serializers.ChoiceField(choices=ATTENDANCE_STATUSES)


# --- BL-79: люди — готовы к Кабинету, почему не видит, подсказки, кандидаты федерации, дубли ------------------------


class ChildRefSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()


class ReadyRowSerializer(serializers.Serializer):
    person_id = serializers.IntegerField()
    name = serializers.CharField()
    relation = serializers.CharField()
    family_id = serializers.IntegerField()
    children = ChildRefSerializer(many=True)
    has_telegram_id = serializers.BooleanField()
    has_phone = serializers.BooleanField()
    in_whatsapp = serializers.BooleanField(help_text="Есть в чате WhatsApp клуба с тем же телефоном")
    status = serializers.CharField()
    status_label = serializers.CharField()


class ReadyInvitationSerializer(InvitationSerializer):
    whatsapp = serializers.CharField(
        help_text="Ссылка wa.me с номером представителя и текстом приглашения; пусто — нет телефона"
    )


class VisibilityStepSerializer(serializers.Serializer):
    key = serializers.ChoiceField(choices=["contact", "account", "access", "consent", "period", "sees"])
    label = serializers.CharField()
    ok = serializers.BooleanField()
    detail = serializers.CharField()


class VisibilityRepresentativeSerializer(serializers.Serializer):
    person_id = serializers.IntegerField()
    name = serializers.CharField()
    relation = serializers.CharField()
    steps = VisibilityStepSerializer(many=True)
    reason = serializers.CharField()
    actions = serializers.ListField(child=serializers.ChoiceField(choices=["invite", "give_access", "via_other"]))


class VisibilitySerializer(serializers.Serializer):
    athlete_id = serializers.IntegerField()
    is_member = serializers.BooleanField()
    representatives = VisibilityRepresentativeSerializer(many=True)


class HintSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=["telegram", "fed_year", "fed_rank", "fed_team"])
    ref = serializers.CharField()
    person_id = serializers.IntegerField()
    athlete_id = serializers.IntegerField(required=False)
    person = serializers.CharField()
    title = serializers.CharField()
    detail = serializers.CharField()
    can_accept = serializers.BooleanField()


class HintsSerializer(serializers.Serializer):
    hints = HintSerializer(many=True)


class HintActionSerializer(serializers.Serializer):
    kind = serializers.CharField()
    ref = serializers.CharField()
    person_id = serializers.IntegerField()


class FederationCandidateRowSerializer(serializers.Serializer):
    athlete_id = serializers.IntegerField()
    name = serializers.CharField()
    date_of_birth = serializers.DateField(allow_null=True)
    candidates = ExternalCandidateSerializer(many=True)


class FederationCandidatesSerializer(serializers.Serializer):
    rows = FederationCandidateRowSerializer(many=True)


class DuplicatePersonSerializer(serializers.Serializer):
    person_id = serializers.IntegerField()
    name = serializers.CharField()
    date_of_birth = serializers.DateField(allow_null=True)
    athlete_id = serializers.IntegerField(allow_null=True)
    suggested = serializers.BooleanField()


class DuplicateClusterSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    confidence = serializers.IntegerField()
    reason = serializers.CharField()
    people = DuplicatePersonSerializer(many=True)


class NamesakeGroupSerializer(serializers.Serializer):
    key = serializers.CharField()
    people = DuplicatePersonSerializer(many=True)


class DuplicatesSerializer(serializers.Serializer):
    clusters = DuplicateClusterSerializer(many=True)
    namesakes = NamesakeGroupSerializer(many=True)


class PeopleMergeSerializer(serializers.Serializer):
    keep_person_id = serializers.IntegerField()
    drop_person_id = serializers.IntegerField()
    dry_run = serializers.BooleanField(default=True)
    cluster_id = serializers.IntegerField(required=False, allow_null=True)


class PeopleMergeResultSerializer(serializers.Serializer):
    keep = serializers.IntegerField()
    drop = serializers.IntegerField()
    moved = serializers.DictField(child=serializers.IntegerField())
    dropped = serializers.DictField(child=serializers.IntegerField())
    dry_run = serializers.BooleanField()


class DuplicatesDismissSerializer(serializers.Serializer):
    cluster_id = serializers.IntegerField(required=False, allow_null=True)
    person_ids = serializers.ListField(child=serializers.IntegerField(), required=False)
