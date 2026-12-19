"""Уведомление представителя о решении по документу из Кабинета (BL-38). Повтор не шлёт второе сообщение."""

from __future__ import annotations

import logging

from asgiref.sync import async_to_sync
from celery import shared_task
from django.conf import settings
from django.utils import timezone
from telegram import Bot
from telegram.error import TelegramError

from organizations.context import for_each_organization, organization_by_id, organization_context
from tg_bot.services import delivery_stats

from . import submissions
from .models import DocumentSubmission

logger = logging.getLogger(__name__)


@shared_task(acks_late=False)
def notify_submission_decision(submission_id: int, *, organization_id: int | None = None) -> bool:
    organization = organization_by_id(organization_id)
    with organization_context(organization):
        claimed = DocumentSubmission.objects.filter(
            pk=submission_id,
            notified_at__isnull=True,
            status__in=[DocumentSubmission.Status.ACCEPTED, DocumentSubmission.Status.REJECTED],
        ).update(notified_at=timezone.now())
        if not claimed:
            return False
        submission = DocumentSubmission.objects.select_related(
            "athlete__person", "athlete_document", "submitted_by"
        ).get(pk=submission_id)
        user = submission.submitted_by
        if not submissions.staff_notifications_enabled() or user is None or not user.tg_id:
            return False
        try:
            async_to_sync(Bot(token=settings.BOT_TOKEN).send_message)(
                chat_id=user.tg_id, text=submissions.decision_text(submission)
            )
        except TelegramError as exc:
            delivery_stats.record("cabinet_decisions", ok=False)
            logger.warning("cabinet: уведомление о документе не отправлено submission=%s: %s", submission_id, exc)
            return False
        delivery_stats.record("cabinet_decisions", ok=True)
        return True


@shared_task(acks_late=False)
@for_each_organization
def send_document_reminders() -> int:
    """Раз в день: напоминания о сроках справок и страховок (BL-38). Повтор в тот же день ничего не шлёт."""
    from . import reminders

    return reminders.send_due()
