"""Приглашение представителя в Кабинет (BL-36).

Механика та же, что у `organizations.Invitation` (токен в базе — только SHA-256, срок, отзыв), но приглашение
адресовано конкретному человеку из семьи: принявший его пользователь связывается с этим человеком без ручного
сопоставления. Отдельная таблица, а не поле в `Invitation`: приглашения сотрудников (роль) и представителей
(человек) не смешиваются, существующая таблица не меняется.
"""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.utils import timezone

from organizations.scoping import OrgOwned


class RepresentativeInvitation(OrgOwned):
    class State(models.TextChoices):
        OPEN = "open", "Действует"
        ACCEPTED = "accepted", "Принято"
        EXPIRED = "expired", "Истекло"
        REVOKED = "revoked", "Отменено"

    person = models.ForeignKey(
        "school.Person", on_delete=models.CASCADE, related_name="+", verbose_name="Представитель"
    )
    family = models.ForeignKey(
        "school.Family", on_delete=models.SET_NULL, null=True, blank=True, related_name="+", verbose_name="Семья"
    )
    token_hash = models.CharField("Хеш токена", max_length=64, unique=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+", verbose_name="Создал"
    )
    created_at = models.DateTimeField("Создано", auto_now_add=True)
    expires_at = models.DateTimeField("Действует до")
    accepted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        verbose_name="Принял",
    )
    accepted_at = models.DateTimeField("Принято", null=True, blank=True)
    revoked_at = models.DateTimeField("Отменено", null=True, blank=True)
    revoked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        verbose_name="Отменил",
    )
    revoke_reason = models.CharField("Причина отмены", max_length=64, blank=True)
    needs_approval = models.BooleanField(
        "Нужно одобрение менеджера",
        default=False,
        db_default=False,  # старый код во время выката вставляет строки без этого поля
        help_text="Пригласил представитель из Кабинета (BL-68): «Да, это я» — заявка в «Доступ», а не доступ сразу",
    )

    class Meta:
        verbose_name = "Приглашение представителя"
        verbose_name_plural = "Приглашения представителей"
        ordering = ("-created_at",)
        indexes = [models.Index(fields=["person", "created_at"])]

    def __str__(self) -> str:
        return f"Приглашение #{self.pk} ({self.get_state_display()})"

    @property
    def state(self) -> str:
        if self.accepted_at:
            return self.State.ACCEPTED
        if self.revoked_at:
            return self.State.REVOKED
        if self.expires_at <= timezone.now():
            return self.State.EXPIRED
        return self.State.OPEN

    def get_state_display(self) -> str:
        return self.State(self.state).label

    @property
    def is_open(self) -> bool:
        return self.state == self.State.OPEN
