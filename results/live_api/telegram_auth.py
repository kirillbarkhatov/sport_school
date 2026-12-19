"""Проверка `initData` Telegram Mini App на сервере (B12).

Mini App получает от клиента Telegram строку `initData` (query string) с подписью бота. Сервер проверяет её
по алгоритму Telegram: secret = HMAC-SHA256(key="WebAppData", msg=BOT_TOKEN); hash = HMAC-SHA256(secret,
data_check_string), где data_check_string — все поля, кроме `hash`, отсортированные по ключу, в виде `key=value`
через перевод строки. Поле `signature` (подпись Ed25519 для проверки третьими сторонами, клиенты Telegram с 2024 г.)
в проверку по токену бота входит; принимаем и подпись без него — так подписывают старые клиенты. Устаревшие данные (auth_date старше MAX_AGE) отклоняются.

Это основа для избранного на сервере и уведомлений: подпись подтверждает, что запрос пришёл из Telegram от этого
пользователя. Наружу и в журнал из `initData` уходит только id пользователя.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from urllib.parse import parse_qsl

MAX_AGE_SECONDS = 24 * 3600


class InitDataError(ValueError):
    pass


@dataclass(frozen=True)
class TelegramUser:
    id: int
    auth_date: int
    start_param: str = ""


def _secret(bot_token: str) -> bytes:
    return hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()


def sign(fields: dict[str, str], bot_token: str) -> str:
    """Подпись набора полей так же, как это делает Telegram (для тестов и проверки)."""
    check = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
    return hmac.new(_secret(bot_token), check.encode(), hashlib.sha256).hexdigest()


def verify_init_data(init_data: str, bot_token: str, *, now: float | None = None, max_age: int = MAX_AGE_SECONDS):
    if not bot_token:
        raise InitDataError("бот не настроен")
    if not init_data or len(init_data) > 4096:
        raise InitDataError("нет данных")
    pairs = parse_qsl(init_data, keep_blank_values=True, strict_parsing=False)
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise InitDataError("повторяющиеся поля")
    received = fields.pop("hash", "")
    candidates = [fields]
    if "signature" in fields:
        # по документации Telegram signature входит в строку проверки по токену бота; без него — старые клиенты
        candidates.append({k: v for k, v in fields.items() if k != "signature"})
    if not received or not any(hmac.compare_digest(sign(c, bot_token), received) for c in candidates):
        raise InitDataError("подпись не совпадает")
    fields.pop("signature", None)
    try:
        auth_date = int(fields.get("auth_date", ""))
        user = json.loads(fields.get("user", ""))
        user_id = int(user["id"])
    except (ValueError, KeyError, TypeError) as exc:
        raise InitDataError("нет пользователя или даты") from exc
    now = time.time() if now is None else now
    if now - auth_date > max_age or auth_date - now > 300:
        raise InitDataError("данные устарели")
    return TelegramUser(id=user_id, auth_date=auth_date, start_param=fields.get("start_param", ""))
