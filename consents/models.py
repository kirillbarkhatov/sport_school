"""Согласия представителей на обработку данных (BL-48) и на распространение (BL-50).

Текст согласия в коде не зашит: версия текста — строка `ConsentText` организации, её загружает владелец
(админка или `manage.py load_consent_text`) и меняет без релиза. В репозитории текстов нет — только структура.
`Consent` хранит, какую версию (номер и SHA-256 текста) и какие галочки принял пользователь, когда и чем
подтверждено (`initData` Telegram), и дату отзыва. Строки не удаляются: это и есть журнал согласий.
"""

from __future__ import annotations

import hashlib

from django.conf import settings
from django.db import models

from organizations.scoping import OrgOwned


def text_sha256(body: str) -> str:
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


class ConsentText(OrgOwned):
    version = models.CharField("Версия", max_length=32, help_text="Например, 2026-12-20 или 2.0")
    title = models.CharField("Заголовок", max_length=200, default="Согласие законного представителя")
    body = models.TextField("Текст", help_text="Текст, утверждённый клубом. Показывается в Кабинете как есть")
    policy_url = models.URLField("Ссылка на политику обработки ПДн", blank=True)
    sha256 = models.CharField("SHA-256 текста", max_length=64, editable=False)
    is_published = models.BooleanField(
        "Действует", default=False, help_text="Действует одна версия организации; новая версия требует нового согласия"
    )
    published_at = models.DateTimeField("Введена в действие", null=True, blank=True)
    created_at = models.DateTimeField("Загружена", auto_now_add=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )

    class Meta:
        verbose_name = "Текст согласия"
        verbose_name_plural = "Тексты согласия"
        ordering = ("-created_at",)
        constraints = [
            models.UniqueConstraint(fields=["organization", "version"], name="consent_text_unique_version"),
            models.UniqueConstraint(
                fields=["organization"],
                condition=models.Q(is_published=True),
                name="consent_text_one_published",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.title}, версия {self.version}"

    def save(self, *args, **kwargs):
        self.sha256 = text_sha256(self.body)
        update_fields = kwargs.get("update_fields")
        if update_fields is not None and "body" in update_fields:
            kwargs["update_fields"] = {*update_fields, "sha256"}
        super().save(*args, **kwargs)


class Consent(OrgOwned):
    class Via(models.TextChoices):
        TELEGRAM = "telegram_init_data", "Mini App, подпись initData Telegram"
        PAPER = "paper", "Бумажное согласие (внесено сотрудником)"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="consents", verbose_name="Пользователь"
    )
    text = models.ForeignKey(ConsentText, on_delete=models.PROTECT, related_name="consents", verbose_name="Текст")
    text_version = models.CharField("Версия текста", max_length=32)
    text_sha256 = models.CharField("SHA-256 текста", max_length=64)
    personal_data = models.BooleanField("Обработка данных ребёнка и представителя")
    health = models.BooleanField("Сведения о здоровье (ст. 10)", default=False)
    distribution = models.BooleanField("Распространение: ФИО и результаты (ст. 10.1)", default=False)
    photo = models.BooleanField("Фото", default=False)
    given_at = models.DateTimeField("Дано", auto_now_add=True)
    via = models.CharField("Подтверждение", max_length=32, choices=Via.choices, default=Via.TELEGRAM)
    tg_id = models.BigIntegerField("Telegram id", null=True, blank=True)
    tg_auth_date = models.DateTimeField("auth_date initData", null=True, blank=True)
    init_data_hash = models.CharField("hash initData", max_length=64, blank=True)
    revoked_at = models.DateTimeField("Отозвано", null=True, blank=True)

    class Meta:
        verbose_name = "Согласие"
        verbose_name_plural = "Согласия (журнал)"
        ordering = ("-given_at",)
        indexes = [models.Index(fields=["user", "given_at"])]
        constraints = [
            models.CheckConstraint(condition=models.Q(personal_data=True), name="consent_personal_data_required"),
        ]

    def __str__(self) -> str:
        state = "отозвано" if self.revoked_at else "действует"
        return f"Согласие #{self.pk} ({self.text_version}, {state})"
