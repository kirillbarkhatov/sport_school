"""Публикация трансляции в Telegram-канал.

В канале поддерживается «хвост» из трёх постов:
  1. таблица текущей группы и заезда — редактируется на месте;
  2. последний финишировавший — редактируется;
  3. ссылка на live-страницу (с кнопкой «Открыть трансляцию» в Mini App, если включена в настройках).
При смене группы/заезда старая таблица остаётся в истории канала, а новая таблица, финиш и ссылка
публикуются заново (финиш и ссылка удаляются и пересоздаются, чтобы оставаться внизу).
"""

from __future__ import annotations

import hashlib
import html
import logging
from dataclasses import dataclass

from asgiref.sync import async_to_sync
from django.conf import settings
from django.urls import reverse
from telegram import Bot, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode
from telegram.error import BadRequest, TelegramError

from .models import LiveFrontendSettings, ResultsEvent, TelegramPublication
from .spa import telegram_app_url
from .state import GroupView, LiveState, build_state

logger = logging.getLogger(__name__)

COLUMNS = (("Мс", 2, "r"), ("Ст№", 3, "r"), ("ФамИ", 6, "l"), ("1 з.", 6, "r"), ("2 з.", 6, "r"), ("Итог", 7, "r"))


@dataclass(frozen=True)
class Post:
    text: str
    button: tuple[str, str] | None = None  # (текст, url) — кнопка под постом

    @property
    def hash(self) -> str:
        extra = f"\n[{self.button[0]}]({self.button[1]})" if self.button else ""
        return hashlib.sha256((self.text + extra).encode()).hexdigest()

    @property
    def reply_markup(self) -> InlineKeyboardMarkup | None:
        if not self.button:
            return None
        return InlineKeyboardMarkup([[InlineKeyboardButton(self.button[0], url=self.button[1])]])


def short_name(full_name: str) -> str:
    parts = full_name.split()
    if not parts:
        return "—"
    return f"{parts[0][:5]}{parts[1][0] if len(parts) > 1 else ''}"


def _cell(value: str, width: int, align: str) -> str:
    value = (value or "—")[:width]
    return value.rjust(width) if align == "r" else value.ljust(width)


def render_table(group: GroupView, run_number: int) -> Post:
    columns = [c for c in COLUMNS if not (group.is_single_run and c[0] == "2 з.")]
    lines = [f"{group.name} | {'заезд ' + str(run_number) if not group.is_single_run else 'один заезд'}"]
    lines.append("|".join(_cell(title, width, "l") for title, width, _ in columns))
    lines.append("|".join("-" * width for _, width, _ in columns))
    for row in group.rows:
        values = {
            "Мс": "" if row.waiting else str(row.place),
            "Ст№": str(row.start_number),
            "ФамИ": short_name(row.full_name),
            "1 з.": row.run1,
            "2 з.": row.run2,
            "Итог": "" if row.waiting else (row.total if row.total != "—" else row.run1),
        }
        lines.append("|".join(_cell(values[title], width, align) for title, width, align in columns))
    return Post(f"<pre>{html.escape(chr(10).join(lines))}</pre>")


def render_finisher(state: LiveState) -> Post:
    finisher = state.finisher
    if finisher is None:
        return Post("<pre>Финиш: —</pre>")
    place = f" | место {finisher.place}" if finisher.place else ""
    lines = [
        f"Финиш: №{finisher.start_number} {finisher.full_name}",
        f"Клуб: {finisher.club or '—'}",
        f"{finisher.run_number} заезд: {finisher.value}{place}",
    ]
    return Post(f"<pre>{html.escape(chr(10).join(lines))}</pre>")


def public_url(event: ResultsEvent) -> str:
    base = str(getattr(settings, "SITE_BASE_URL", "")).rstrip("/")
    return f"{base}{reverse('results:public_live', kwargs={'token': event.public_token})}"


def mini_app_url(event: ResultsEvent) -> str:
    """Прямая ссылка на Mini App с трансляцией: t.me/<бот>/<app>?startapp=<токен>; пусто, если бот не задан."""
    app = telegram_app_url()
    return f"{app}?startapp={event.public_token}" if app else ""


def render_link(event: ResultsEvent) -> Post:
    text = f'<a href="{html.escape(public_url(event), quote=True)}">Онлайн-результаты: открыть протокол</a>'
    url = mini_app_url(event) if LiveFrontendSettings.load().telegram_button else ""
    return Post(text, ("Открыть трансляцию", url) if url else None)


# --- Вызовы Bot API (python-telegram-bot асинхронный) ---------------------------------------------


async def _call(method: str, **kwargs):
    async with Bot(token=settings.BOT_TOKEN) as bot:
        return await getattr(bot, method)(**kwargs)


def _send(chat_id: int, post: Post) -> int:
    message = async_to_sync(_call)(
        "send_message",
        chat_id=chat_id,
        text=post.text,
        parse_mode=ParseMode.HTML,
        disable_web_page_preview=True,
        reply_markup=post.reply_markup,
    )
    return int(message.message_id)


def _edit(chat_id: int, message_id: int, post: Post) -> int:
    """Возвращает id сообщения (новый, если старое удалили из канала)."""
    try:
        async_to_sync(_call)(
            "edit_message_text",
            chat_id=chat_id,
            message_id=message_id,
            text=post.text,
            parse_mode=ParseMode.HTML,
            disable_web_page_preview=True,
            reply_markup=post.reply_markup,
        )
    except BadRequest as exc:
        text = str(exc).lower()
        if "not modified" in text:
            return message_id
        if "not found" in text:
            return _send(chat_id, post)
        raise
    return message_id


def _delete(chat_id: int, message_id: int | None) -> None:
    if not message_id:
        return
    try:
        async_to_sync(_call)("delete_message", chat_id=chat_id, message_id=message_id)
    except TelegramError as exc:
        logger.info("results: не удалось удалить сообщение %s: %s", message_id, exc)


# --- Публикация ------------------------------------------------------------------------------------


def publish(event_id: int) -> bool:
    """Синхронизировать посты канала с текущим состоянием. True — что-то отправлено/отредактировано."""
    event = ResultsEvent.objects.select_related("telegram_channel").get(pk=event_id)
    if not (event.telegram_enabled and event.telegram_channel_id and settings.BOT_TOKEN):
        return False
    pub, _ = TelegramPublication.objects.get_or_create(event=event)
    if pub.published_version == event.version and pub.table_message_id:
        return False
    state = build_state(event)
    if state.focus_group is None:
        return False
    chat_id = event.telegram_channel.chat_id
    posts = {"table": render_table(state.focus_group, state.focus_run), "finisher": render_finisher(state)}
    posts["link"] = render_link(event)
    table_key = f"{state.focus_group.key}|{state.focus_run}"
    changed = False

    def reset_tail(*names: str) -> None:
        # финиш и ссылка удаляются, чтобы новые встали под таблицей; id обнуляются и сохраняются сразу
        for name in names:
            _delete(chat_id, getattr(pub, f"{name}_message_id"))
            setattr(pub, f"{name}_message_id", None)
            setattr(pub, f"{name}_hash", "")
        pub.save()

    try:
        if table_key != pub.table_key:
            # новая группа или заезд: старая таблица остаётся в истории канала, хвост публикуется заново
            pub.table_key = table_key
            pub.table_message_id, pub.table_hash = None, ""
            reset_tail("finisher", "link")
        elif not pub.table_message_id and (pub.finisher_message_id or pub.link_message_id):
            reset_tail("finisher", "link")
        # Каждый шаг сохраняется сразу: если воркер упадёт посреди публикации, повтор задачи (acks_late)
        # досылает только недостающие посты и не дублирует уже отправленные (B15).
        for name, post in posts.items():
            message_id = getattr(pub, f"{name}_message_id")
            if not message_id:
                message_id = _send(chat_id, post)
            elif post.hash != getattr(pub, f"{name}_hash"):
                message_id = _edit(chat_id, message_id, post)
            else:
                continue
            setattr(pub, f"{name}_message_id", message_id)
            setattr(pub, f"{name}_hash", post.hash)
            pub.save(update_fields=[f"{name}_message_id", f"{name}_hash", "updated_at"])
            changed = True
        pub.published_version = event.version
        pub.last_error = ""
    except TelegramError as exc:
        pub.last_error = str(exc)[:1000]
        logger.warning("results: ошибка публикации в Telegram event=%s: %s", event_id, exc)
        raise
    finally:
        pub.save()
    return changed
