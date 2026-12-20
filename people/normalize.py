"""Нормализация имён людей — один хелпер для клуба, федераций, трансляций и поиска (BL-69, шаг 0).

Правило: NFC, нижний регистр, «ё» = «е», дефисы и знаки препинания — пробел, лишние пробелы убраны. Порядок в
протоколах и карточках — «Фамилия Имя Отчество»."""

from __future__ import annotations

import re
import unicodedata

from users.telegram_identity import normalize_phone, normalize_username

__all__ = [
    "full_name_key",
    "name_key",
    "normalize_name",
    "normalize_phone",
    "normalize_username",
    "split_full_name",
]

_SEPARATORS = re.compile(r"[_\-‐-―.,()\[\]]+")


def normalize_name(text: str | None) -> str:
    """Фамилия, имя или ФИО для сравнения. «Петрова-Водкина  Алёна» → «петрова водкина алена»."""
    # NFC: имена из macOS и части протоколов приходят в NFD («й» — «и» + кратка)
    text = unicodedata.normalize("NFC", text or "").lower().replace("ё", "е")
    return " ".join(_SEPARATORS.sub(" ", text).split())


def split_full_name(full_name: str | None) -> tuple[str, str, str]:
    """«ИВАНОВ Иван Петрович» → ("ИВАНОВ", "Иван", "Петрович"): порядок как в протоколах, регистр не меняется.

    Двойная фамилия через дефис — одно слово. Слов больше трёх — остаток уходит в отчество."""
    words = (full_name or "").replace(",", " ").split()
    if not words:
        return "", "", ""
    surname = words[0]
    name = words[1] if len(words) > 1 else ""
    middlename = " ".join(words[2:])
    return surname, name, middlename


def name_key(surname: str | None, name: str | None, middlename: str | None = None) -> str:
    """Ключ сравнения: нормализованные фамилия и имя, отчество — только если передано."""
    parts = [normalize_name(surname), normalize_name(name)]
    if middlename:
        parts.append(normalize_name(middlename))
    return " ".join(part for part in parts if part)


def full_name_key(full_name: str | None) -> str:
    """Ключ по полному имени без отчества: «Иванов Иван Петрович» → «иванов иван»."""
    surname, name, _middlename = split_full_name(full_name)
    return name_key(surname, name)
