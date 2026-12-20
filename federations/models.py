"""Данные сайтов горнолыжных федераций (ADR-0002).

Данные платформенные, не организации: модели не наследуют OrgOwned, доступ — через админку.
Ключи внешних записей — в контексте источника: (source, external_id). Время — целые миллисекунды,
пустое значение — NULL, а не ноль.
"""

import gzip
import hashlib

from django.db import models


class FedSource(models.Model):
    """Сайт федерации: откуда и в каких рамках разрешено собирать."""

    code = models.SlugField("Код", max_length=32, unique=True)
    name = models.CharField("Название", max_length=200)
    base_url = models.URLField("Базовый URL")
    allowed_domains = models.JSONField("Разрешённые домены", default=list, blank=True)
    allowed_paths = models.JSONField(
        "Разрешённые разделы (префиксы путей)",
        default=list,
        blank=True,
        help_text="Пусто — весь сайт, кроме robots.txt",
    )
    min_delay = models.FloatField("Пауза между запросами, от (с)", default=2.0)
    max_delay = models.FloatField("Пауза между запросами, до (с)", default=5.0)
    is_active = models.BooleanField("Сбор включён", default=True)
    blocked_until = models.DateTimeField(
        "Сбор остановлен до", null=True, blank=True, help_text="Ставится при 403/429/CAPTCHA"
    )
    blocked_reason = models.CharField("Причина остановки", max_length=255, blank=True)

    class Meta:
        verbose_name = "Источник (сайт федерации)"
        verbose_name_plural = "Источники (сайты федераций)"
        ordering = ("code",)

    def __str__(self) -> str:
        return self.name


class FedPage(models.Model):
    """Загруженная страница: ответ сервера и сжатый HTML для повторного разбора без нового обхода."""

    class Kind(models.TextChoices):
        CALENDAR = "calendar", "Календарь"
        COMPETITION = "competition", "Карточка соревнования"
        PROTOCOL = "protocol", "Протокол"
        ATHLETE_LIST = "athlete_list", "Список спортсменов"
        ATHLETE = "athlete", "Карточка спортсмена"
        OTHER = "other", "Другое"

    source = models.ForeignKey(FedSource, on_delete=models.CASCADE, related_name="pages", verbose_name="Источник")
    url = models.URLField("URL", max_length=1000)
    kind = models.CharField("Тип", max_length=16, choices=Kind.choices, default=Kind.OTHER)
    status_code = models.PositiveSmallIntegerField("Код ответа", null=True, blank=True)
    etag = models.CharField("ETag", max_length=255, blank=True)
    last_modified = models.CharField("Last-Modified", max_length=64, blank=True)
    content_hash = models.CharField("SHA-256 содержимого", max_length=64, blank=True)
    html_gz = models.BinaryField("HTML (gzip)", null=True, blank=True, editable=False)
    fetched_at = models.DateTimeField("Загружена", null=True, blank=True)
    changed_at = models.DateTimeField("Содержимое изменилось", null=True, blank=True)
    parsed_at = models.DateTimeField("Разобрана", null=True, blank=True)
    parse_error = models.TextField("Ошибка разбора", blank=True)

    class Meta:
        verbose_name = "Страница"
        verbose_name_plural = "Страницы"
        constraints = [models.UniqueConstraint(fields=("source", "url"), name="fed_page_source_url_uniq")]
        indexes = [models.Index(fields=("source", "kind"), name="fed_page_source_kind_idx")]

    def __str__(self) -> str:
        return self.url

    @staticmethod
    def hash_html(html: str) -> str:
        return hashlib.sha256(html.encode("utf-8")).hexdigest()

    def set_html(self, html: str) -> bool:
        """Сохранить HTML; вернуть True, если содержимое изменилось."""
        digest = self.hash_html(html)
        changed = digest != self.content_hash
        self.html_gz = gzip.compress(html.encode("utf-8"))
        self.content_hash = digest
        return changed

    def get_html(self) -> str:
        return gzip.decompress(bytes(self.html_gz)).decode("utf-8") if self.html_gz else ""


class SyncRun(models.Model):
    """Один запуск сбора: что, как прошло, сколько записей, какие ошибки."""

    class Scope(models.TextChoices):
        CALENDAR = "calendar", "Календарь"
        COMPETITIONS = "competitions", "Карточки соревнований"
        PROTOCOLS = "protocols", "Протоколы"
        ATHLETES = "athletes", "Спортсмены"
        REPARSE = "reparse", "Разбор сохранённых страниц"

    class Status(models.TextChoices):
        PENDING = "pending", "В очереди"
        RUNNING = "running", "Идёт"
        SUCCESS = "success", "Успешно"
        PARTIAL = "partial", "С ошибками"
        FAILED = "failed", "Ошибка"
        STOPPED = "stopped", "Остановлен (403/429/CAPTCHA)"

    source = models.ForeignKey(FedSource, on_delete=models.PROTECT, related_name="runs", verbose_name="Источник")
    scope = models.CharField("Область", max_length=16, choices=Scope.choices)
    status = models.CharField("Статус", max_length=16, choices=Status.choices, default=Status.PENDING, db_index=True)
    params = models.JSONField("Параметры", default=dict, blank=True)
    dry_run = models.BooleanField("Без записи в базу", default=False)
    counters = models.JSONField("Счётчики", default=dict, blank=True)
    error = models.TextField("Ошибка", blank=True)
    log = models.TextField("Журнал", blank=True)
    task_id = models.CharField("ID задачи Celery", max_length=64, blank=True)
    retry_of = models.ForeignKey(
        "self", on_delete=models.SET_NULL, null=True, blank=True, related_name="retries", verbose_name="Повтор запуска"
    )
    created_at = models.DateTimeField("Создан", auto_now_add=True)
    started_at = models.DateTimeField("Начат", null=True, blank=True)
    heartbeat_at = models.DateTimeField(
        "Последняя отметка",
        null=True,
        blank=True,
        help_text="Обновляется по ходу сбора; запуск «Идёт» без свежей отметки считается прерванным (C12)",
    )
    finished_at = models.DateTimeField("Закончен", null=True, blank=True)

    class Meta:
        verbose_name = "Запуск сбора"
        verbose_name_plural = "Запуски сбора"
        ordering = ("-created_at",)

    def __str__(self) -> str:
        return f"{self.source.code}:{self.scope} #{self.pk} ({self.get_status_display()})"


class Discipline(models.TextChoices):
    SL = "SL", "Слалом"
    GS = "GS", "Слалом-гигант"
    SG = "SG", "Супергигант"
    DH = "DH", "Скоростной спуск"
    AC = "AC", "Комбинация"
    PSL = "PSL", "Параллельный слалом"
    OFP = "OFP", "ОФП"
    SFP = "SFP", "СФП"
    OTHER = "OTHER", "Другое"
    UNKNOWN = "UNKNOWN", "Не определено"


class Competition(models.Model):
    """Соревнование из календаря или карточки на сайте федерации."""

    source = models.ForeignKey(
        FedSource, on_delete=models.PROTECT, related_name="competitions", verbose_name="Источник"
    )
    external_id = models.CharField("Ключ в источнике", max_length=255)
    url = models.URLField("URL", max_length=1000, blank=True)
    title = models.CharField("Название", max_length=500)
    season = models.CharField("Сезон", max_length=9, blank=True, help_text="Например, 2026-2027")
    date_start = models.DateField("Начало", null=True, blank=True)
    date_end = models.DateField("Окончание", null=True, blank=True)
    venue = models.CharField("Место", max_length=300, blank=True)
    region = models.CharField("Регион", max_length=100, blank=True)
    category = models.CharField("Категория / раздел", max_length=200, blank=True)
    ekp_number = models.CharField("Номер ЕКП", max_length=64, blank=True)
    is_official = models.BooleanField("Официальное", null=True, blank=True)
    disciplines_raw = models.CharField("Дисциплины (как в источнике)", max_length=200, blank=True)
    raw = models.JSONField("Исходные поля", default=dict, blank=True)
    first_seen_at = models.DateTimeField("Впервые найдено", auto_now_add=True)
    last_seen_at = models.DateTimeField("Последний раз найдено", auto_now=True)

    class Meta:
        verbose_name = "Соревнование федерации"
        verbose_name_plural = "Соревнования федераций"
        ordering = ("-date_start", "title")
        constraints = [
            models.UniqueConstraint(fields=("source", "external_id"), name="fed_competition_source_key_uniq")
        ]
        indexes = [models.Index(fields=("date_start",), name="fed_competition_date_idx")]

    def __str__(self) -> str:
        return f"{self.date_start or '—'} {self.title}"


class Race(models.Model):
    """Старт внутри соревнования: дата, дисциплина, группа."""

    competition = models.ForeignKey(
        Competition, on_delete=models.CASCADE, related_name="races", verbose_name="Соревнование"
    )
    external_id = models.CharField("Ключ в источнике", max_length=255)
    date = models.DateField("Дата старта", null=True, blank=True)
    discipline = models.CharField("Дисциплина", max_length=8, choices=Discipline.choices, default=Discipline.UNKNOWN)
    discipline_raw = models.CharField("Дисциплина (как в источнике)", max_length=100, blank=True)
    gender = models.CharField("Пол", max_length=1, blank=True, choices=(("M", "Мужчины"), ("F", "Женщины")))
    age_group = models.CharField("Возрастная группа", max_length=100, blank=True)
    stage = models.CharField("Этап", max_length=200, blank=True)
    raw = models.JSONField("Исходные поля", default=dict, blank=True)

    class Meta:
        verbose_name = "Старт"
        verbose_name_plural = "Старты"
        ordering = ("date", "discipline", "age_group")
        constraints = [
            models.UniqueConstraint(fields=("competition", "external_id"), name="fed_race_competition_key_uniq")
        ]

    def __str__(self) -> str:
        return f"{self.date or '—'} {self.discipline} {self.age_group}".strip()


class Protocol(models.Model):
    """Протокол результатов. Изменился на сайте — новая версия, строки старой версии остаются."""

    source = models.ForeignKey(FedSource, on_delete=models.PROTECT, related_name="protocols", verbose_name="Источник")
    competition = models.ForeignKey(
        Competition, on_delete=models.CASCADE, related_name="protocols", verbose_name="Соревнование"
    )
    race = models.ForeignKey(
        Race, on_delete=models.SET_NULL, null=True, blank=True, related_name="protocols", verbose_name="Старт"
    )
    external_id = models.CharField("Ключ в источнике", max_length=255)
    url = models.URLField("URL", max_length=1000, blank=True)
    title = models.CharField("Название", max_length=500, blank=True)
    page = models.ForeignKey(
        FedPage, on_delete=models.SET_NULL, null=True, blank=True, related_name="protocols", verbose_name="Страница"
    )
    version = models.PositiveIntegerField("Версия", default=0, help_text="0 — ещё не разобран")
    content_hash = models.CharField("Хеш разобранных данных", max_length=64, blank=True)
    rows_count = models.PositiveIntegerField("Строк в текущей версии", default=0)
    parsed_at = models.DateTimeField("Разобран", null=True, blank=True)

    class Meta:
        verbose_name = "Протокол"
        verbose_name_plural = "Протоколы"
        constraints = [models.UniqueConstraint(fields=("source", "external_id"), name="fed_protocol_source_key_uniq")]

    def __str__(self) -> str:
        return self.title or self.external_id


class ExternalAthlete(models.Model):
    """Спортсмен по данным сайта федерации. Связь со спортсменами школы — после 29.12 (C11)."""

    source = models.ForeignKey(FedSource, on_delete=models.PROTECT, related_name="athletes", verbose_name="Источник")
    external_id = models.CharField("Ключ в источнике", max_length=255)
    profile_url = models.URLField("Профиль", max_length=1000, blank=True)
    full_name = models.CharField("ФИО (как в источнике)", max_length=300)
    birth_year = models.PositiveSmallIntegerField("Год рождения", null=True, blank=True)
    gender = models.CharField("Пол", max_length=1, blank=True, choices=(("M", "М"), ("F", "Ж")))
    team = models.CharField("Команда", max_length=300, blank=True)
    region = models.CharField("Регион", max_length=100, blank=True)
    is_inferred = models.BooleanField(
        "Выведен из протокола",
        default=False,
        db_default=False,
        help_text="Строки протокола без профиля: ключ inferred:<ФИО>:<год>; вливается в профиль из каталога (BL-76)",
    )
    first_seen_at = models.DateTimeField("Впервые найден", auto_now_add=True)
    last_seen_at = models.DateTimeField("Последний раз найден", auto_now=True)

    class Meta:
        verbose_name = "Спортсмен федерации"
        verbose_name_plural = "Спортсмены федераций"
        ordering = ("full_name",)
        constraints = [models.UniqueConstraint(fields=("source", "external_id"), name="fed_athlete_source_key_uniq")]

    def __str__(self) -> str:
        return self.full_name


class AthleteIdentifier(models.Model):
    """Идентификатор спортсмена во внешних системах (FIS, Рускод, код СПб…)."""

    class Kind(models.TextChoices):
        FIS = "fis", "FIS"
        RUSCODE = "ruscode", "Рускод"
        SPB = "spb", "Код СПб"
        LO = "lo", "Код ЛО"
        OTHER = "other", "Другой"

    athlete = models.ForeignKey(
        ExternalAthlete, on_delete=models.CASCADE, related_name="identifiers", verbose_name="Спортсмен"
    )
    kind = models.CharField("Тип", max_length=16, choices=Kind.choices)
    value = models.CharField("Значение", max_length=64)

    class Meta:
        verbose_name = "Идентификатор спортсмена"
        verbose_name_plural = "Идентификаторы спортсменов"
        constraints = [models.UniqueConstraint(fields=("athlete", "kind", "value"), name="fed_athlete_ident_uniq")]
        indexes = [models.Index(fields=("kind", "value"), name="fed_athlete_ident_lookup_idx")]

    def __str__(self) -> str:
        return f"{self.get_kind_display()} {self.value}"


class RaceResult(models.Model):
    """Строка протокола в конкретной версии. Попытки — JSON: [{"run": 1, "ms": 48250, "status": "FINISHED", …}]."""

    class Status(models.TextChoices):
        FINISHED = "FINISHED", "Финишировал"
        DNS = "DNS", "Не стартовал"
        DNF = "DNF", "Не финишировал"
        DSQ = "DSQ", "Дисквалифицирован"
        UNKNOWN = "UNKNOWN", "Не определено"

    protocol = models.ForeignKey(Protocol, on_delete=models.CASCADE, related_name="results", verbose_name="Протокол")
    version = models.PositiveIntegerField("Версия протокола")
    row_index = models.PositiveIntegerField("Номер строки")
    athlete = models.ForeignKey(
        ExternalAthlete,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="results",
        verbose_name="Спортсмен",
    )
    group = models.CharField("Группа в протоколе", max_length=200, blank=True)
    name_raw = models.CharField("ФИО (как в протоколе)", max_length=300)
    birth_year = models.PositiveSmallIntegerField("Год рождения", null=True, blank=True)
    bib = models.PositiveIntegerField("Стартовый номер", null=True, blank=True)
    team = models.CharField("Команда", max_length=300, blank=True)
    region = models.CharField("Регион", max_length=100, blank=True)
    place = models.PositiveIntegerField("Место", null=True, blank=True)
    status = models.CharField("Статус", max_length=8, choices=Status.choices, default=Status.UNKNOWN)
    total_ms = models.PositiveBigIntegerField("Итоговое время (мс)", null=True, blank=True)
    gap_ms = models.PositiveBigIntegerField("Отставание (мс)", null=True, blank=True)
    points = models.DecimalField("Очки", max_digits=9, decimal_places=2, null=True, blank=True)
    rank_before = models.CharField("Разряд до старта", max_length=32, blank=True)
    rank_achieved = models.CharField("Выполненный разряд", max_length=32, blank=True)
    runs = models.JSONField("Попытки", default=list, blank=True)
    raw = models.JSONField("Исходные поля", default=dict, blank=True)

    class Meta:
        verbose_name = "Результат"
        verbose_name_plural = "Результаты"
        ordering = ("protocol", "version", "row_index")
        constraints = [
            models.UniqueConstraint(fields=("protocol", "version", "row_index"), name="fed_result_row_uniq")
        ]

    def __str__(self) -> str:
        return f"{self.place or self.status} {self.name_raw}"
