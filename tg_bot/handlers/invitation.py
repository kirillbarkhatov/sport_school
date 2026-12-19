"""Приглашение представителя по ссылке `t.me/<бот>?start=inv_<токен>` (BL-36, экран К1 «Вы — …?»).

Токен в базе хранится только хешем. Кнопки «Да, это я» / «Нет» несут сам токен (≤ 64 байт callback_data),
сервер снова проверяет его хеш, срок и отзыв — состояния в памяти бота нет. В сообщении — только имена
представителя и детей, без дат рождения и контактов.
"""

from __future__ import annotations

import logging

from asgiref.sync import sync_to_async
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes

from access import services
from tg_bot.services.user_sync import ensure_user_for_start_async

logger = logging.getLogger(__name__)

CALLBACK_PREFIX = "inv:"


def invitation_token(raw: str | None) -> str | None:
    if raw and raw.startswith(services.START_PREFIX):
        return raw[len(services.START_PREFIX) :] or None
    return None


def _question(token: str) -> tuple[str, InlineKeyboardMarkup | None]:
    try:
        invitation = services.check_open(services.invitation_by_token(token))
    except services.AccessError as exc:
        return str(exc), None
    info = services.preview(invitation)
    who = info.representative
    if info.relation and info.children:
        who = f"{who}, {info.relation} — {', '.join(info.children)}"
    text = (
        f"Приглашение в Кабинет «{invitation.organization.name}».\n\n"
        f"Вы — {who}?\n\n"
        "После подтверждения в Кабинете будут видны сведения о ваших детях в клубе."
    )
    markup = InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("Да, это я", callback_data=f"{CALLBACK_PREFIX}y:{token}")],
            [InlineKeyboardButton("Нет, это не я", callback_data=f"{CALLBACK_PREFIX}n:{token}")],
        ]
    )
    return text, markup


async def handle_invitation_start(update: Update, context: ContextTypes.DEFAULT_TYPE, token: str) -> None:
    text, markup = await sync_to_async(_question, thread_sensitive=True)(token)
    await update.effective_message.reply_text(text, reply_markup=markup)


def _accept(token: str, user) -> str:
    try:
        invitation = services.accept_invitation(token, user)
    except services.AccessError as exc:
        return str(exc)
    if invitation.needs_approval:
        return (
            f"Спасибо! Заявка отправлена администратору «{invitation.organization.name}». "
            "Доступ к сведениям о детях откроется после подтверждения."
        )
    return (
        f"Готово: доступ к сведениям о детях в «{invitation.organization.name}» открыт. "
        "Кабинет откроется из меню бота, когда его включат."
    )


def _decline(token: str, user) -> str:
    try:
        services.decline_invitation(token, user)
    except services.AccessError as exc:
        return str(exc)
    return "Хорошо, ссылка отменена. Если приглашение пришло по ошибке — сообщите администратору клуба."


async def invitation_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    data = query.data or ""
    choice, _, token = data[len(CALLBACK_PREFIX) :].partition(":")
    if choice not in ("y", "n") or not token:
        return
    user, _created, _link = await ensure_user_for_start_async(update.effective_user, None)
    action = _accept if choice == "y" else _decline
    text = await sync_to_async(action, thread_sensitive=True)(token, user)
    logger.info("Приглашение представителя: tg_id=%s, ответ %s", update.effective_user.id, choice)
    await query.edit_message_text(text)
