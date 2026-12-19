"""Документы, которые представитель загружает из Кабинета (BL-38). Новая таблица: существующие не меняются.

Загрузка не становится документом спортсмена сразу: её проверяет сотрудник (принять — со сроком, отклонить —
с причиной). Принятая загрузка становится `AthleteDocument` (действующим), прежний документ того же типа — историей.
"""

from django.conf import settings
from django.db import models

from organizations.scoping import OrgOwned
from school.models import Athlete, AthleteDocument, Document, DocumentType

PHOTO = "athlete_photo"  # фото спортсмена на проверку (BL-54): не документ, после приёма — в карточку
SUBMISSION_TYPES = [*DocumentType.choices, (PHOTO, "Фото спортсмена")]


def submission_label(doc_type: str) -> str:
    return dict(SUBMISSION_TYPES).get(doc_type, doc_type)


class DocumentSubmission(OrgOwned):
    class Status(models.TextChoices):
        PENDING = "pending", "На проверке"
        ACCEPTED = "accepted", "Принят"
        REJECTED = "rejected", "Отклонён"

    athlete = models.ForeignKey(Athlete, on_delete=models.CASCADE, related_name="document_submissions")
    document = models.ForeignKey(Document, on_delete=models.PROTECT, related_name="submissions")
    doc_type = models.CharField(max_length=50, choices=SUBMISSION_TYPES, verbose_name="Тип документа")
    proposed_valid_until = models.DateField(
        null=True, blank=True, verbose_name="Срок по словам представителя", help_text="Подсказка сотруднику (BL-53)"
    )
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="document_submissions"
    )
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING, db_index=True)
    reject_reason = models.CharField(max_length=200, blank=True, verbose_name="Причина отклонения")
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    athlete_document = models.ForeignKey(
        AthleteDocument, on_delete=models.SET_NULL, null=True, blank=True, related_name="submissions"
    )
    notified_at = models.DateTimeField(null=True, blank=True, verbose_name="Уведомление о решении отправлено")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Документ из Кабинета"
        verbose_name_plural = "Документы из Кабинета"
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["athlete", "submitted_by"])]

    def __str__(self):
        return f"{self.get_doc_type_display()} — {self.get_status_display()}"


class DocumentReminder(OrgOwned):
    """Отправленное напоминание о сроке документа (BL-38): одно на документ, получателя и порог — без повторов."""

    athlete_document = models.ForeignKey(AthleteDocument, on_delete=models.CASCADE, related_name="reminders")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    days_before = models.SmallIntegerField(verbose_name="За сколько дней до срока")
    sent_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Напоминание о сроке документа"
        verbose_name_plural = "Напоминания о сроках документов"
        constraints = [
            models.UniqueConstraint(
                fields=["athlete_document", "user", "days_before"], name="uniq_document_reminder_per_threshold"
            )
        ]


class DataChangeRequest(OrgOwned):
    """Предложение исправить сведения из Кабинета (BL-67): ФИО представителя, ФИО и дата рождения ребёнка.

    Телефон и e-mail представитель меняет сразу — сюда они не попадают. Менеджер принимает предложение (поля
    человека меняются) или отклоняет с причиной; решение — сообщением в бот без персональных данных.
    """

    class Status(models.TextChoices):
        PENDING = "pending", "На проверке"
        ACCEPTED = "accepted", "Принято"
        REJECTED = "rejected", "Отклонено"

    person = models.ForeignKey("school.Person", on_delete=models.CASCADE, related_name="change_requests")
    athlete = models.ForeignKey(
        Athlete,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="change_requests",
        help_text="Если исправляются сведения о ребёнке",
    )
    changes = models.JSONField(default=dict, verbose_name="Было → стало", help_text='{"поле": {"old": …, "new": …}}')
    comment = models.CharField(max_length=500, blank=True, verbose_name="Комментарий представителя")
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="data_change_requests"
    )
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING, db_index=True)
    reject_reason = models.CharField(max_length=200, blank=True, verbose_name="Причина отклонения")
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    notified_at = models.DateTimeField(null=True, blank=True, verbose_name="Уведомление о решении отправлено")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Изменение данных из Кабинета"
        verbose_name_plural = "Изменения данных из Кабинета"
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["person", "status"])]

    def __str__(self):
        return f"Изменение данных #{self.pk} — {self.get_status_display()}"
