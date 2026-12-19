"""Сериализаторы API Кабинета v1. Контракт — docs/api/cabinet-v1.openapi.yaml, типы фронтенда из него."""

from rest_framework import serializers

from . import access

STATES = [
    (access.NO_ACCOUNT, "Нет учётной записи с этим Telegram"),
    (access.PENDING, "Заявка на рассмотрении"),
    (access.REVOKED, "Доступ закрыт"),
    (access.CLOSED, "Кабинет ещё не открыт: клуб не утвердил текст согласия"),
    (access.CONSENT_REQUIRED, "Нужно согласие"),
    (access.READY, "Доступ есть"),
]
DOC_STATUSES = ["ok", "expiring", "expired", "missing", "no_date"]
ATTENDANCE = ["unknown", "confirmed", "declined", "pending"]


class ErrorSerializer(serializers.Serializer):
    detail = serializers.CharField()


class SessionSerializer(serializers.Serializer):
    token = serializers.CharField(help_text="Токен сессии; хранить только в памяти, слать в Authorization: Cabinet …")
    expires_in = serializers.IntegerField(help_text="Секунд до конца сессии без активности")
    state = serializers.ChoiceField(choices=STATES)


class ProfileSerializer(serializers.Serializer):
    name = serializers.CharField()
    surname = serializers.CharField()
    phone = serializers.CharField()
    email = serializers.CharField()


class ConsentTextSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    version = serializers.CharField()
    title = serializers.CharField()
    body = serializers.CharField()
    policy_url = serializers.CharField()
    sha256 = serializers.CharField()


class ConsentSerializer(serializers.Serializer):
    version = serializers.CharField()
    given_at = serializers.DateTimeField()
    health = serializers.BooleanField()
    distribution = serializers.BooleanField()
    photo = serializers.BooleanField()


class MeSerializer(serializers.Serializer):
    state = serializers.ChoiceField(choices=STATES)
    profile = ProfileSerializer(allow_null=True)
    consent = ConsentSerializer(allow_null=True, help_text="Действующее согласие")
    consent_text = ConsentTextSerializer(allow_null=True, help_text="Текст для экрана согласия (К7)")


class ConsentRequestSerializer(serializers.Serializer):
    text_id = serializers.IntegerField()
    text_sha256 = serializers.CharField(max_length=64)
    personal_data = serializers.BooleanField()
    health = serializers.BooleanField(default=False)
    distribution = serializers.BooleanField(default=False)
    photo = serializers.BooleanField(default=False)


class DocumentChipSerializer(serializers.Serializer):
    type = serializers.CharField()
    label = serializers.CharField()
    status = serializers.ChoiceField(choices=DOC_STATUSES)
    valid_until = serializers.DateField(allow_null=True)


class TrainingSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    starts_at = serializers.DateTimeField()
    duration_min = serializers.IntegerField()
    location = serializers.CharField()
    group = serializers.CharField()
    cancelled = serializers.BooleanField()
    attendance = serializers.ChoiceField(choices=ATTENDANCE)


class StartDocumentSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    label = serializers.CharField()
    type = serializers.CharField()


class StartResultSerializer(serializers.Serializer):
    event_id = serializers.IntegerField()
    title = serializers.CharField()
    status = serializers.CharField(help_text="running / paused / finished")
    group = serializers.CharField()
    place = serializers.IntegerField(allow_null=True, help_text="Место в группе; пусто — ещё не определено")
    of = serializers.IntegerField(allow_null=True, help_text="Участников в группе")
    run1 = serializers.CharField()
    run2 = serializers.CharField()
    total = serializers.CharField()
    live_url = serializers.CharField(help_text="Страница трансляции")


class StartSerializer(serializers.Serializer):
    competition_id = serializers.IntegerField(allow_null=True)
    name = serializers.CharField()
    start = serializers.DateField(allow_null=True)
    end = serializers.DateField(allow_null=True)
    location = serializers.CharField()
    upcoming = serializers.BooleanField()
    entered = serializers.BooleanField(help_text="Есть заявка от клуба")
    result_note = serializers.CharField(help_text="Результат участия, внесённый клубом")
    documents = StartDocumentSerializer(many=True, help_text="Регламент, расписание, стартовые листы, протоколы")
    results = StartResultSerializer(many=True, help_text="Результаты трансляций школы")


class AthleteCardSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    surname = serializers.CharField()
    age = serializers.IntegerField(allow_null=True)
    groups = serializers.ListField(child=serializers.CharField())
    documents = DocumentChipSerializer(many=True)
    next_training = TrainingSerializer(allow_null=True)


class AthleteDetailSerializer(AthleteCardSerializer):
    date_of_birth = serializers.DateField(allow_null=True)
    gender = serializers.CharField()
    coaches = serializers.ListField(child=serializers.CharField())
    rank = serializers.CharField()
    first_season = serializers.CharField()
    club = serializers.CharField(help_text="Клуб сейчас, «Без клуба» или пусто — не указан")
    former_clubs = serializers.ListField(child=serializers.CharField(), help_text="Бывшие клубы и сезоны")
    representatives = serializers.ListField(child=serializers.CharField(), help_text="Роли с доступом, без имён")
    photo_url = serializers.CharField(help_text="Фото по подписанной ссылке на час; пусто — фото нет")


SUBMISSION_STATUSES = ["pending", "accepted", "rejected"]


class SubmissionSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    type = serializers.CharField()
    label = serializers.CharField()
    status = serializers.ChoiceField(choices=SUBMISSION_STATUSES)
    reject_reason = serializers.CharField(help_text="Пусто, если не отклонён")
    created_at = serializers.DateTimeField()
    reviewed_at = serializers.DateTimeField(allow_null=True)
    valid_until = serializers.DateField(allow_null=True, help_text="Срок, который поставил сотрудник при приёме")
    can_view = serializers.BooleanField(help_text="Файл справки — только с согласием на сведения о здоровье")


class UploadTypeSerializer(serializers.Serializer):
    type = serializers.CharField()
    label = serializers.CharField()
    health = serializers.BooleanField(help_text="Сведения о здоровье: загрузка только с таким согласием")
    dated = serializers.BooleanField(help_text="У документа есть срок «действует до»")


class DocumentHistorySerializer(serializers.Serializer):
    id = serializers.IntegerField()
    created_at = serializers.DateTimeField()
    valid_until = serializers.DateField(allow_null=True)
    has_file = serializers.BooleanField()
    can_open = serializers.BooleanField()


class DocumentCardSerializer(serializers.Serializer):
    type = serializers.CharField()
    label = serializers.CharField()
    status = serializers.ChoiceField(choices=DOC_STATUSES)
    text = serializers.CharField(help_text="Статус словами")
    valid_until = serializers.DateField(allow_null=True)
    has_file = serializers.BooleanField()
    paper_original = serializers.BooleanField(help_text="Бумажный оригинал у клуба")
    link_id = serializers.IntegerField(allow_null=True, help_text="Действующий документ — для «Открыть»")
    can_open = serializers.BooleanField(help_text="Есть файл; справка — с согласием на сведения о здоровье")
    pending = serializers.BooleanField(help_text="Ваша загрузка этого типа ждёт проверки")
    history = DocumentHistorySerializer(many=True, help_text="Прежние версии")


class AthleteDocumentsSerializer(serializers.Serializer):
    documents = DocumentChipSerializer(many=True, help_text="Статусы и сроки документов сезона")
    cards = DocumentCardSerializer(many=True, help_text="Карточка на тип документа (макет К3)")
    submissions = SubmissionSerializer(many=True, help_text="Только ваши загрузки (BL-44)")
    upload_types = UploadTypeSerializer(many=True)
    health_allowed = serializers.BooleanField(help_text="Есть согласие на сведения о здоровье")


class SubmissionUploadSerializer(serializers.Serializer):
    doc_type = serializers.CharField(help_text="Тип документа или athlete_photo — фото спортсмена")
    file = serializers.FileField(help_text="PDF или фото, до 20 МБ; фото спортсмена — JPG или PNG до 10 МБ")
    valid_until = serializers.DateField(required=False, allow_null=True, help_text="«Действует до», если известно")


class FileLinkSerializer(serializers.Serializer):
    url = serializers.CharField(help_text="Ссылка на файл, действует expires_in секунд; открыть сразу")
    expires_in = serializers.IntegerField()
    content_type = serializers.CharField(help_text="Тип для просмотра: PDF, картинка или application/octet-stream")
    file_name = serializers.CharField()
    direct = serializers.BooleanField(help_text="Ссылка прямо на хранилище (S3), без сервера")
    fallback_url = serializers.CharField(help_text="Та же ссылка через сервер (для pdf.js без CORS у хранилища)")


# --- «Мои данные» (BL-67) --------------------------------------------------------------------------------------


class SelfDataSerializer(serializers.Serializer):
    surname = serializers.CharField()
    name = serializers.CharField()
    middlename = serializers.CharField()
    phone = serializers.CharField()
    email = serializers.CharField()


class ChildDataSerializer(serializers.Serializer):
    athlete_id = serializers.IntegerField()
    surname = serializers.CharField()
    name = serializers.CharField()
    middlename = serializers.CharField()
    date_of_birth = serializers.CharField(help_text="ГГГГ-ММ-ДД или пусто")


class DataChangeFieldSerializer(serializers.Serializer):
    field = serializers.CharField()
    label = serializers.CharField()
    old = serializers.CharField()
    new = serializers.CharField()


class DataChangeSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    athlete_id = serializers.IntegerField(allow_null=True, help_text="null — сведения о самом представителе")
    changes = DataChangeFieldSerializer(many=True)
    comment = serializers.CharField()
    status = serializers.ChoiceField(choices=SUBMISSION_STATUSES)
    reject_reason = serializers.CharField()
    created_at = serializers.DateTimeField()


class MyDataSerializer(serializers.Serializer):
    self = SelfDataSerializer()
    children = ChildDataSerializer(many=True)
    requests = DataChangeSerializer(many=True, help_text="Свои предложения, последние 20")


class ContactsRequestSerializer(serializers.Serializer):
    phone = serializers.CharField(required=False, allow_blank=True, max_length=40)
    email = serializers.CharField(required=False, allow_blank=True, max_length=254)


class DataChangeRequestSerializer(serializers.Serializer):
    athlete_id = serializers.IntegerField(required=False, allow_null=True, help_text="Пусто — о себе")
    surname = serializers.CharField(required=False, allow_blank=True, max_length=200)
    name = serializers.CharField(required=False, allow_blank=True, max_length=200)
    middlename = serializers.CharField(required=False, allow_blank=True, max_length=200)
    date_of_birth = serializers.CharField(required=False, allow_blank=True, max_length=20)
    comment = serializers.CharField(required=False, allow_blank=True, max_length=500)


# --- «Пригласить представителя» (BL-68) ------------------------------------------------------------------------


INVITATION_STATES = ["open", "accepted", "active", "expired", "revoked"]


class InvitationItemSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    relation = serializers.CharField()
    state = serializers.ChoiceField(
        choices=INVITATION_STATES,
        help_text="accepted — заявка у администратора, active — доступ открыт",
    )
    expires_at = serializers.DateTimeField()


class RelationOptionSerializer(serializers.Serializer):
    value = serializers.CharField()
    label = serializers.CharField()


class InvitesSerializer(serializers.Serializer):
    with_access = serializers.ListField(child=serializers.CharField(), help_text="Роли с доступом, без имён")
    invitations = InvitationItemSerializer(many=True)
    relations = RelationOptionSerializer(many=True)
    limit_left = serializers.IntegerField(help_text="Сколько приглашений ещё можно отправить за сутки")


class InviteRequestSerializer(serializers.Serializer):
    surname = serializers.CharField(max_length=100)
    name = serializers.CharField(max_length=100)
    middlename = serializers.CharField(max_length=100, required=False, allow_blank=True)
    relation = serializers.CharField(max_length=50)


class InviteResultSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    link = serializers.CharField(help_text="Ссылка на бота со «Старт»; пересылается получателю")
    share_url = serializers.CharField(help_text="t.me/share — кнопка «Поделиться»")
    expires_at = serializers.DateTimeField()
