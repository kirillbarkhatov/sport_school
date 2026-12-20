from __future__ import annotations

from datetime import datetime

from asgiref.sync import sync_to_async
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes

from bot.models import TelegramParticipant
from members.models import PersonMergeRedirect
from school.models import FamilyMember, Person
from users.models import User, UserPersonLink, UserPersonLinkStatus

ONBOARDING_STATE_KEY = "group_onboarding_state"
ONBOARDING_SKIP_KEY = "group_onboarding_skip"
PARENT_RELATIONS = {"mother", "father", "grandmother", "grandfather", "guardian", "representative"}


def _parse_full_name(value: str) -> tuple[str, str, str]:
    cleaned = " ".join((value or "").strip().split())
    parts = cleaned.split(" ")
    if len(parts) < 2:
        return "", "", ""
    surname = parts[0].strip()
    name = parts[1].strip()
    middlename = parts[2].strip() if len(parts) > 2 else ""
    return surname, name, middlename


def _parse_birth_date(value: str) -> datetime.date | None:
    raw = (value or "").strip()
    if not raw:
        return None
    for fmt in ("%d.%m.%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    return None


def _onboarding_gender_keyboard(prefix: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("Мужской", callback_data=f"onboard:{prefix}:male")],
            [InlineKeyboardButton("Женский", callback_data=f"onboard:{prefix}:female")],
        ]
    )


def _onboarding_role_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("Я спортсмен", callback_data="onboard:role:athlete")],
            [InlineKeyboardButton("Я родитель", callback_data="onboard:role:parent")],
        ]
    )


async def _load_user(tg_id: int) -> User | None:
    return await sync_to_async(
        User.objects.select_related("link", "person").filter(tg_id=tg_id).first,
        thread_sensitive=True,
    )()


async def get_target_group_titles_for_user(tg_id: int | None) -> list[str]:
    if not tg_id:
        return []

    def _query() -> list[str]:
        rows = TelegramParticipant.objects.select_related("chat").filter(
            user_id=tg_id, chat__chat_id__in=settings.TELEGRAM_ONBOARDING_CHAT_IDS
        )
        titles = {row.chat.title or row.chat.username or str(row.chat.chat_id) for row in rows}
        return sorted(titles)

    return await sync_to_async(_query, thread_sensitive=True)()


async def maybe_start_group_onboarding(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    *,
    user: User,
    is_privileged: bool,
    can_auto_bind: bool,
) -> bool:
    if is_privileged or can_auto_bind:
        return False
    if context.user_data.get(ONBOARDING_SKIP_KEY):
        return False
    if context.user_data.get(ONBOARDING_STATE_KEY):
        await update.effective_message.reply_text(
            "Анкета ещё не завершена. Продолжите заполнение по шагам или отправьте /cancel."
        )
        return True

    titles = await get_target_group_titles_for_user(user.tg_id)
    if not titles:
        return False

    context.user_data[ONBOARDING_STATE_KEY] = {
        "step": "user_name",
        "group_titles": titles,
        "data": {},
    }

    title_list = ", ".join(titles)
    await update.effective_message.reply_text(
        "Мы видим, что вы состоите в группе/ах "
        f"{title_list}. Нам нужно чуть больше данных.\n\n"
        "Введите ваши Фамилию и Имя (одной строкой)."
    )
    return True


def _set_step(context: ContextTypes.DEFAULT_TYPE, step: str) -> dict:
    state = context.user_data.get(ONBOARDING_STATE_KEY) or {}
    state["step"] = step
    context.user_data[ONBOARDING_STATE_KEY] = state
    return state


def _drop_state(context: ContextTypes.DEFAULT_TYPE) -> None:
    context.user_data.pop(ONBOARDING_STATE_KEY, None)


ONBOARDING_REASON = "group_onboarding"
REQUEST_SENT_TEXT = (
    "Спасибо, анкета отправлена менеджеру клуба. Доступ откроется после проверки — "
    "или сразу по ссылке-приглашению, если менеджер её пришлёт."
)


def _active_people():
    redirected = PersonMergeRedirect.objects.filter(is_active=True).values_list("source_person_id", flat=True)
    return Person.objects.exclude(id__in=redirected)


def _single(qs) -> Person | None:
    found = list(qs[:2])
    return found[0] if len(found) == 1 else None


def _find_person_for_athlete_payload(
    *, surname: str, name: str, middlename: str, gender: str, date_of_birth
) -> Person | None:
    """D27: кандидат для заявки, не основание для доступа. Без даты рождения кандидата не ищем."""
    if not date_of_birth:
        return None
    qs = _active_people().filter(
        surname__iexact=surname, name__iexact=name, gender=gender, date_of_birth=date_of_birth
    )
    if middlename:
        qs = qs.filter(middlename__iexact=middlename)
    return _single(qs)


def _find_parent_candidate(
    *,
    user_surname: str,
    user_name: str,
    user_gender: str,
    athlete_surname: str,
    athlete_name: str,
    athlete_middlename: str,
    athlete_gender: str,
    athlete_birth_date,
) -> Person | None:
    """D27: представитель ребёнка, чьи фамилия и имя совпали с введёнными, — только кандидат для заявки."""
    athlete_qs = _active_people().filter(
        athlete__isnull=False,
        surname__iexact=athlete_surname,
        name__iexact=athlete_name,
        gender=athlete_gender,
    )
    if athlete_middlename:
        athlete_qs = athlete_qs.filter(middlename__iexact=athlete_middlename)
    if athlete_birth_date:
        athlete_qs = athlete_qs.filter(date_of_birth=athlete_birth_date)
    child = _single(athlete_qs)
    if child is None:
        return None
    family_ids = FamilyMember.objects.filter(person=child).values_list("family_id", flat=True)
    parents = (
        _active_people()
        .filter(familymember__family_id__in=family_ids, familymember__relation__in=PARENT_RELATIONS)
        .exclude(id=child.id)
        .filter(surname__iexact=user_surname, name__iexact=user_name, gender=user_gender)
        .distinct()
    )
    return _single(parents)


def _summary(role: str, data: dict) -> str:
    def value(key):
        raw = data.get(key)
        if isinstance(raw, datetime):
            raw = raw.date()
        return raw.strftime("%d.%m.%Y") if hasattr(raw, "strftime") else (raw or "")

    who = " ".join(filter(None, (value("user_surname"), value("user_name"))))
    if role == "parent":
        child = " ".join(
            filter(
                None,
                (value("parent_athlete_surname"), value("parent_athlete_name"), value("parent_athlete_middlename")),
            )
        )
        return f"Анкета из чата клуба: родитель {who}; ребёнок {child}, {value('parent_athlete_birth_date')}".strip()
    extra = ", ".join(filter(None, (value("athlete_birth_date"), value("athlete_club"))))
    return f"Анкета из чата клуба: спортсмен {who}{', ' + extra if extra else ''}".strip()


@transaction.atomic
def _submit_onboarding_request(user: User, person: Person | None, *, summary: str) -> UserPersonLink:
    """D27: анкета — заявка менеджеру (PENDING) с кандидатом и причиной. Доступ, люди и Telegram-поля не меняются;
    уже принятое решение анкета не трогает."""
    link, _ = UserPersonLink.objects.select_for_update().get_or_create(user=user)
    if link.status == UserPersonLinkStatus.APPROVED:
        return link
    if person is not None:
        link.suggested_person = person
    link.matched_reasons = sorted({*(link.matched_reasons or []), ONBOARDING_REASON})
    link.user_comment = summary[:1000]
    link.user_comment_updated_at = timezone.now()
    link.reset_to_pending()
    link.save()
    return link


async def _finish(update: Update, context: ContextTypes.DEFAULT_TYPE, user: User, person, summary: str) -> None:
    await sync_to_async(_submit_onboarding_request, thread_sensitive=True)(user, person, summary=summary)
    _drop_state(context)
    context.user_data[ONBOARDING_SKIP_KEY] = True
    await update.effective_message.reply_text(REQUEST_SENT_TEXT)


async def _finalize_athlete_onboarding(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    state: dict,
) -> None:
    data = state.get("data") or {}
    user = await _load_user(update.effective_user.id)
    if not user:
        _drop_state(context)
        await update.effective_message.reply_text("Не удалось найти ваш профиль. Выполните /start повторно.")
        return
    person = await sync_to_async(_find_person_for_athlete_payload, thread_sensitive=True)(
        surname=data["user_surname"],
        name=data["user_name"],
        middlename=data.get("athlete_middlename", ""),
        gender=data["user_gender"],
        date_of_birth=data.get("athlete_birth_date"),
    )
    await _finish(update, context, user, person, _summary("athlete", data))


async def _finalize_parent_onboarding(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    state: dict,
) -> None:
    data = state.get("data") or {}
    user = await _load_user(update.effective_user.id)
    if not user:
        _drop_state(context)
        await update.effective_message.reply_text("Не удалось найти ваш профиль. Выполните /start повторно.")
        return
    person = await sync_to_async(_find_parent_candidate, thread_sensitive=True)(
        user_surname=data["user_surname"],
        user_name=data["user_name"],
        user_gender=data["user_gender"],
        athlete_surname=data["parent_athlete_surname"],
        athlete_name=data["parent_athlete_name"],
        athlete_middlename=data.get("parent_athlete_middlename", ""),
        athlete_gender=data["parent_athlete_gender"],
        athlete_birth_date=data["parent_athlete_birth_date"],
    )
    await _finish(update, context, user, person, _summary("parent", data))


async def handle_onboarding_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    query = update.callback_query
    data = (query.data or "").strip()
    if not data.startswith("onboard:"):
        return False

    state = context.user_data.get(ONBOARDING_STATE_KEY)
    if not state:
        await query.answer("Анкета уже завершена. Нажмите /start.")
        return True

    parts = data.split(":")
    action = parts[1] if len(parts) > 1 else ""
    value = parts[2] if len(parts) > 2 else ""
    payload = state.setdefault("data", {})

    if action == "user_gender":
        if value not in {"male", "female"}:
            await query.answer("Некорректный выбор", show_alert=True)
            return True
        payload["user_gender"] = value
        _set_step(context, "role")
        await query.answer("Пол сохранён")
        await query.message.reply_text("Выберите роль:", reply_markup=_onboarding_role_keyboard())
        return True

    if action == "role":
        if value not in {"athlete", "parent"}:
            await query.answer("Некорректный выбор", show_alert=True)
            return True
        payload["role"] = value
        await query.answer("Роль сохранена")
        if value == "athlete":
            _set_step(context, "athlete_middlename")
            await query.message.reply_text("Введите отчество (или '-' если нет).")
        else:
            _set_step(context, "parent_athlete_name")
            await query.message.reply_text("Введите ФИО спортсмена (минимум Фамилия Имя).")
        return True

    if action == "parent_athlete_gender":
        if value not in {"male", "female"}:
            await query.answer("Некорректный выбор", show_alert=True)
            return True
        payload["parent_athlete_gender"] = value
        _set_step(context, "parent_athlete_birth_date")
        await query.answer("Пол сохранён")
        await query.message.reply_text("Введите дату рождения спортсмена в формате ДД.ММ.ГГГГ.")
        return True

    await query.answer("Неизвестное действие", show_alert=True)
    return True


async def handle_onboarding_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    state = context.user_data.get(ONBOARDING_STATE_KEY)
    if not state:
        return False

    text = (update.effective_message.text or "").strip()
    if not text:
        await update.effective_message.reply_text("Пожалуйста, отправьте текстовое сообщение.")
        return True

    if text.lower() in {"/cancel", "отмена", "cancel"}:
        _drop_state(context)
        context.user_data[ONBOARDING_SKIP_KEY] = True
        await update.effective_message.reply_text("Анкета отменена. Продолжаем стандартный сценарий.")
        from tg_bot.handlers.auth import start as start_command

        await start_command(update, context)
        return True

    step = state.get("step")
    data = state.setdefault("data", {})

    if step == "user_name":
        surname, name, _ = _parse_full_name(text)
        if not surname or not name:
            await update.effective_message.reply_text("Введите Фамилию и Имя одной строкой.")
            return True
        data["user_surname"] = surname
        data["user_name"] = name
        _set_step(context, "user_gender")
        await update.effective_message.reply_text(
            "Укажите ваш пол:", reply_markup=_onboarding_gender_keyboard("user_gender")
        )
        return True

    if step == "athlete_middlename":
        data["athlete_middlename"] = "" if text == "-" else text
        _set_step(context, "athlete_birth_date")
        await update.effective_message.reply_text("Введите дату рождения в формате ДД.ММ.ГГГГ.")
        return True

    if step == "athlete_birth_date":
        dob = _parse_birth_date(text)
        if not dob:
            await update.effective_message.reply_text("Не удалось распознать дату. Формат: ДД.ММ.ГГГГ.")
            return True
        data["athlete_birth_date"] = dob
        _set_step(context, "athlete_rank")
        await update.effective_message.reply_text("Введите разряд (или '-' если нет).")
        return True

    if step == "athlete_rank":
        data["athlete_rank"] = "" if text == "-" else text
        _set_step(context, "athlete_club")
        await update.effective_message.reply_text("Введите клуб (или '-' если не важно).")
        return True

    if step == "athlete_club":
        data["athlete_club"] = "" if text == "-" else text
        await _finalize_athlete_onboarding(update, context, state)
        return True

    if step == "parent_athlete_name":
        surname, name, middlename = _parse_full_name(text)
        if not surname or not name:
            await update.effective_message.reply_text("Введите минимум Фамилию и Имя спортсмена.")
            return True
        data["parent_athlete_surname"] = surname
        data["parent_athlete_name"] = name
        data["parent_athlete_middlename"] = middlename
        _set_step(context, "parent_athlete_gender")
        await update.effective_message.reply_text(
            "Укажите пол спортсмена:",
            reply_markup=_onboarding_gender_keyboard("parent_athlete_gender"),
        )
        return True

    if step == "parent_athlete_birth_date":
        dob = _parse_birth_date(text)
        if not dob:
            await update.effective_message.reply_text("Не удалось распознать дату. Формат: ДД.ММ.ГГГГ.")
            return True
        data["parent_athlete_birth_date"] = dob
        await _finalize_parent_onboarding(update, context, state)
        return True

    await update.effective_message.reply_text("Продолжите заполнение анкеты по шагам.")
    return True


async def cancel_onboarding(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    if not context.user_data.get(ONBOARDING_STATE_KEY):
        return False
    _drop_state(context)
    context.user_data[ONBOARDING_SKIP_KEY] = True
    await update.effective_message.reply_text("Анкета отменена.")
    return True
