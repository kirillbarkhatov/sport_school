"""Контракт публичного API трансляции v1 (B3). Сериализаторы описывают ответы для OpenAPI-схемы.

Схема: docs/api/live-v1.openapi.yaml, типы фронтенда — frontend/src/api/schema.d.ts. Поле добавляется сюда,
схема и типы перегенерируются (см. docs/api/README.md); тесты проверяют, что они не устарели.
"""

from rest_framework import serializers

PHASES = ["not_started", "run1", "break_after_run1", "run2", "completed"]
STATUSES = ["running", "paused", "finished"]


class RunValueSerializer(serializers.Serializer):
    ms = serializers.IntegerField(allow_null=True, help_text="Время в миллисекундах; null — нет времени")
    status = serializers.CharField(allow_null=True, help_text="DNS, DNF, DSQ, МВ или текст судьи; null — нет")
    display = serializers.CharField(help_text="Как в протоколе: «1:02.34», «DNF» или пусто")


class AthleteSerializer(serializers.Serializer):
    start_number = serializers.IntegerField()
    full_name = serializers.CharField(help_text="ФИО полностью, как в протоколе (BL-13)")
    club = serializers.CharField(allow_blank=True)
    birth_year = serializers.IntegerField(allow_null=True)


class StatusCountSerializer(serializers.Serializer):
    status = serializers.CharField(help_text="Код статуса как в протоколе: DNS, DNF, DSQ…")
    count = serializers.IntegerField()


class RunProgressSerializer(serializers.Serializer):
    run = serializers.IntegerField(min_value=1, max_value=2)
    total = serializers.IntegerField(help_text="Должны пройти заезд: в 1-м — все, во 2-м — без статуса в 1-м")
    processed = serializers.IntegerField(help_text="Исход известен: finished + out")
    finished = serializers.IntegerField(help_text="Со временем заезда")
    out = serializers.IntegerField(help_text="Со статусом (в заезде или итоговым)")
    waiting = serializers.IntegerField(help_text="Исхода ещё нет")
    statuses = StatusCountSerializer(many=True, help_text="Статусы по кодам, по алфавиту")


class GroupSummarySerializer(serializers.Serializer):
    id = serializers.IntegerField()
    sheet_name = serializers.CharField(allow_blank=True, help_text="Лист протокола (дисциплина / день)")
    name = serializers.CharField()
    phase = serializers.ChoiceField(choices=PHASES)
    single_run = serializers.BooleanField()
    current_run = serializers.IntegerField(min_value=1, max_value=2, help_text="Идущий или следующий заезд")
    total = serializers.IntegerField()
    finishers = serializers.IntegerField(help_text="С итоговым временем")
    out = serializers.IntegerField(help_text="Итог — статус (DNS/DNF/DSQ…)")
    waiting = serializers.IntegerField(help_text="Исход ещё не известен")
    runs = RunProgressSerializer(
        many=True, help_text="Прогресс по заездам: один элемент в однозаездной группе, иначе два"
    )


class FocusSerializer(serializers.Serializer):
    group_id = serializers.IntegerField(allow_null=True)
    run = serializers.IntegerField(min_value=1, max_value=2)


class UpcomingSerializer(AthleteSerializer):
    eta = serializers.DateTimeField(allow_null=True, help_text="Ориентировочное время финиша")


class ExpectedStartSerializer(AthleteSerializer):
    eta = serializers.DateTimeField(
        allow_null=True,
        help_text="Ориентировочное время старта (расчёт: прогноз финиша минус типичное время заезда); "
        "в прошлом — вероятно, уже на трассе",
    )


class LastFinisherSerializer(AthleteSerializer):
    group_id = serializers.IntegerField(allow_null=True)
    run = serializers.IntegerField(min_value=1, max_value=2)
    result = RunValueSerializer()
    place = serializers.IntegerField(allow_null=True)
    finished_at = serializers.DateTimeField()


class CorrectionSerializer(AthleteSerializer):
    group_id = serializers.IntegerField(allow_null=True)
    run = serializers.IntegerField(min_value=1, max_value=2)
    before = RunValueSerializer(help_text="Значение заезда до правки")
    after = RunValueSerializer(help_text="Значение после правки")
    place = serializers.IntegerField(allow_null=True, help_text="Место после правки")
    at = serializers.DateTimeField()


class LiveStateSerializer(serializers.Serializer):
    focus = FocusSerializer(allow_null=True, help_text="Группа и заезд, которые идут сейчас")
    last_finisher = LastFinisherSerializer(allow_null=True)
    correction = CorrectionSerializer(
        allow_null=True, help_text="Последняя правка результата судьёй за 10 минут (кто правил — не отдаётся)"
    )
    on_course = UpcomingSerializer(
        many=True, help_text="Устарело (B18), оставлено для открытых старых версий: первые в очереди, eta — финиш"
    )
    next = UpcomingSerializer(many=True, help_text="Устарело (B18): следующие за on_course")
    upcoming = ExpectedStartSerializer(
        many=True,
        help_text="Ожидаемые старты фокусного заезда по стартовому порядку: сигнала старта нет, это расчёт",
    )
    missing = AthleteSerializer(
        many=True,
        help_text="Без результата, хотя следующие по порядку уже финишировали (вероятно, DNS без отметки); "
        "только 1-й заезд",
    )


class EventSerializer(serializers.Serializer):
    title = serializers.CharField(allow_blank=True)
    date = serializers.CharField(allow_blank=True, help_text="Дата из протокола, как в источнике")
    status = serializers.ChoiceField(choices=STATUSES)
    started = serializers.BooleanField(help_text="Есть хотя бы один результат")
    finished = serializers.BooleanField(help_text="Трансляция завершена или все группы закончили")
    version = serializers.IntegerField(help_text="Растёт при каждом изменении данных")
    generated_at = serializers.DateTimeField()
    groups = GroupSummarySerializer(many=True)
    live = LiveStateSerializer()


class TableRowSerializer(AthleteSerializer):
    place = serializers.IntegerField()
    run1 = RunValueSerializer()
    run2 = RunValueSerializer(allow_null=True, help_text="null — однозаездная группа")
    total = RunValueSerializer()
    gap_ms = serializers.IntegerField(allow_null=True, help_text="Отставание от лидера, мс")
    waiting = serializers.BooleanField(help_text="Ещё не прошёл текущий заезд")
    note = serializers.CharField(allow_blank=True, help_text="Пометка судьи")
    auto_finalized = serializers.BooleanField(help_text="DNS поставлен автоматически по таймауту")
    highlight = serializers.BooleanField(help_text="Клуб выделен организатором")
    place_change = serializers.IntegerField(allow_null=True, help_text="Изменение места после 2-го заезда")
    best_run1 = serializers.BooleanField()
    best_run2 = serializers.BooleanField()


class GroupTableSerializer(serializers.Serializer):
    group = GroupSummarySerializer()
    rows = TableRowSerializer(many=True)
    after_run1 = TableRowSerializer(many=True, help_text="Места после 1-го заезда (во время и после 2-го)")


class StartRowSerializer(AthleteSerializer):
    order = serializers.IntegerField(help_text="Номер в стартовом порядке заезда")
    state = serializers.ChoiceField(choices=["waiting", "finished", "out"])
    result = RunValueSerializer()
    eta = serializers.DateTimeField(allow_null=True, help_text="Прогноз финиша для ожидающих")


class StartListSerializer(serializers.Serializer):
    group = GroupSummarySerializer()
    run = serializers.IntegerField(min_value=1, max_value=2)
    rows = StartRowSerializer(many=True)


class ErrorSerializer(serializers.Serializer):
    detail = serializers.CharField()


# --- B4: каталог трансляций, итоговый протокол, поиск, расписание ---------------------------------


class FinalProtocolSerializer(serializers.Serializer):
    title = serializers.CharField(allow_blank=True)
    date = serializers.CharField(allow_blank=True)
    status = serializers.ChoiceField(choices=STATUSES)
    finished = serializers.BooleanField()
    version = serializers.IntegerField()
    groups = GroupTableSerializer(many=True, help_text="Все группы в порядке протокола")


class EventListItemSerializer(serializers.Serializer):
    token = serializers.CharField(help_text="public_token: адрес /live/<token>")
    title = serializers.CharField(allow_blank=True)
    date = serializers.CharField(allow_blank=True, help_text="Дата из протокола, как в источнике")
    status = serializers.ChoiceField(choices=STATUSES)
    started_at = serializers.DateTimeField(allow_null=True)
    finished_at = serializers.DateTimeField(allow_null=True)
    groups = serializers.IntegerField(help_text="Число групп")
    participants = serializers.IntegerField(help_text="Число участников")


class EventListSerializer(serializers.Serializer):
    live = EventListItemSerializer(many=True, help_text="Идут или на паузе")
    past = EventListItemSerializer(many=True, help_text="Завершённые, новые сверху")


class SearchEventSerializer(serializers.Serializer):
    token = serializers.CharField()
    title = serializers.CharField(allow_blank=True)
    date = serializers.CharField(allow_blank=True)


class SearchGroupSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()


class SearchHitSerializer(AthleteSerializer):
    event = SearchEventSerializer()
    group = SearchGroupSerializer()


class SearchResultSerializer(serializers.Serializer):
    query = serializers.CharField(allow_blank=True)
    hits = SearchHitSerializer(many=True, help_text="Не больше 30, новые трансляции сверху")


class ScheduleItemSerializer(serializers.Serializer):
    title = serializers.CharField()
    date_start = serializers.DateField(allow_null=True)
    date_end = serializers.DateField(allow_null=True)
    venue = serializers.CharField(allow_blank=True)
    region = serializers.CharField(allow_blank=True)
    disciplines = serializers.CharField(allow_blank=True, help_text="Как в календаре федерации")
    official = serializers.BooleanField(allow_null=True)
    source = serializers.CharField(help_text="Федерация-источник")
    url = serializers.CharField(allow_blank=True, help_text="Страница соревнования на сайте федерации")


class ScheduleSerializer(serializers.Serializer):
    items = ScheduleItemSerializer(many=True, help_text="С сегодняшнего дня, не больше 60")


class TelegramMeSerializer(serializers.Serializer):
    telegram_user_id = serializers.IntegerField(help_text="id пользователя Telegram из проверенного initData")
    start_param = serializers.CharField(allow_blank=True, help_text="startapp из ссылки (токен трансляции)")
