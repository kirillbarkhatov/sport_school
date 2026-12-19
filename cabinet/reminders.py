"""Напоминания представителям об истечении документов (BL-38): справка и страховка за 30 и 7 дней и в день срока.

Получатели — только представители, у которых Кабинет открыт (доступ и согласие на текущую версию текста) и ребёнок
среди их спортсменов. Текст — тип документа, имя ребёнка и дата, без содержимого и диагнозов. Каждое напоминание —
один раз (`DocumentReminder`), при `STAGING_MODE` и без токена бота ничего не отправляется.
"""

from __future__ import annotations

import datetime as dt
import logging

from asgiref.sync import async_to_sync
from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone
from telegram import Bot
from telegram.error import TelegramError

from access.services import REPRESENTATIVE_RELATIONS
from organizations.scoping import scope_organization
from school import clubs
from school import document_status as ds
from school.models import AthleteDocument, DocumentType, FamilyMember
from tg_bot.services import delivery_stats
from users.models import User

from . import access
from .models import DocumentReminder

logger = logging.getLogger(__name__)
THRESHOLDS = (30, 7, 0)


def due_documents(today: dt.date):
    """Действующие справки и страховки, у которых срок ровно через 30, 7 или 0 дней."""
    dates = {today + dt.timedelta(days=d): d for d in THRESHOLDS}
    links = AthleteDocument.objects.filter(
        is_actual=True, doc_type__in=ds.DATED, valid_until__in=list(dates)
    ).select_related("athlete__person")
    links = list(links)
    # BL-56: только действующий состав клуба (открытый период); остальным доступ к Кабинету закрыт
    active = clubs.active_member_ids({link.athlete_id for link in links}, scope_organization())
    return [(link, dates[link.valid_until]) for link in links if link.athlete_id in active]


def recipients(link: AthleteDocument, organization) -> list[User]:
    person_ids = FamilyMember.objects.filter(
        family__athlete_profiles__athlete=link.athlete, relation__in=REPRESENTATIVE_RELATIONS
    ).values_list("person_id", flat=True)
    users = User.objects.filter(person_id__in=list(person_ids), is_active=True, tg_id__isnull=False).distinct()
    out = []
    for user in users:
        result = access.resolve(user, organization)
        if result.ready and link.athlete_id in result.athlete_ids:
            out.append(user)
    return out


def text(link: AthleteDocument, days: int) -> str:
    label = DocumentType(link.doc_type).label
    child = link.athlete.person.name or "ребёнка"
    when = "сегодня" if days == 0 else f"{link.valid_until:%d.%m.%Y}"
    return f"⏰ Срок документа «{label}» ({child}) истекает {when}. Загрузите новый в Кабинете — вкладка «Документы»."


def enabled() -> bool:
    return bool(settings.BOT_TOKEN) and not getattr(settings, "STAGING_MODE", False)


def send_due(today: dt.date | None = None) -> int:
    if not enabled():
        return 0
    today = today or timezone.localdate()
    organization = scope_organization()
    bot = Bot(token=settings.BOT_TOKEN)
    sent = 0
    for link, days in due_documents(today):
        for user in recipients(link, organization):
            try:
                with transaction.atomic():
                    DocumentReminder.objects.create(athlete_document=link, user=user, days_before=days)
            except IntegrityError:
                continue  # уже напоминали
            try:
                async_to_sync(bot.send_message)(chat_id=user.tg_id, text=text(link, days))
                sent += 1
                delivery_stats.record("cabinet_reminders", ok=True)
            except TelegramError as exc:
                delivery_stats.record("cabinet_reminders", ok=False)
                logger.warning("cabinet: напоминание не отправлено link=%s user=%s: %s", link.pk, user.pk, exc)
    return sent
