"""Короткая серверная сессия Кабинета (BL-37, концепция, раздел 6).

Вход — подписанный `initData` Telegram (срок 24 ч). Дальше клиент ходит с токеном сессии: 30 минут, каждое
обращение продлевает. Сессия привязана к Telegram id и пользователю; в кэше лежит только по хешу токена.
Сессия — не право: на каждом запросе доступ заново проверяется по базе (`cabinet.access`), поэтому отзыв
доступа или согласия действует сразу, не дожидаясь конца сессии.
"""

from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass

from django.core.cache import cache

TTL_SECONDS = 30 * 60
_PREFIX = "cabinet:session:"


@dataclass(frozen=True)
class CabinetSession:
    user_id: int
    tg_id: int
    organization_id: int


def _key(token: str) -> str:
    return _PREFIX + hashlib.sha256(token.encode()).hexdigest()


def create(*, user_id: int, tg_id: int, organization_id: int) -> str:
    token = secrets.token_urlsafe(32)
    cache.set(_key(token), {"u": user_id, "t": tg_id, "o": organization_id}, TTL_SECONDS)
    return token


def lookup(token: str) -> CabinetSession | None:
    """Сессия по токену; найденная продлевается ещё на TTL."""
    if not token or len(token) > 128:
        return None
    key = _key(token)
    data = cache.get(key)
    if not data:
        return None
    cache.touch(key, TTL_SECONDS)
    return CabinetSession(user_id=data["u"], tg_id=data["t"], organization_id=data["o"])


def drop(token: str) -> None:
    if token:
        cache.delete(_key(token))
