"""Общее для парсеров сайтов федераций (ADR-0002).

Парсер — чистая функция: HTML + URL → записи и предупреждения. Без сети и базы. Если ожидаемой структуры
на странице нет, парсер бросает `ParseError`, а не возвращает пустой результат.
"""

import re
from dataclasses import dataclass, field
from datetime import date

from federations.models import Discipline


class ParseError(Exception):
    """Страница не похожа на ожидаемую: вёрстка изменилась или пришла не та страница."""


@dataclass(frozen=True)
class RaceRecord:
    """Отдельный старт внутри соревнования (день, дисциплина, пол, группа)."""

    external_id: str
    date: date | None
    discipline: str
    discipline_raw: str
    gender: str = ""  # "M", "F" или "" — оба / не указан
    age_group: str = ""
    stage: str = ""
    raw: dict = field(default_factory=dict)


@dataclass(frozen=True)
class CompetitionRecord:
    """Соревнование из календаря."""

    external_id: str
    title: str
    season: str
    date_start: date | None
    date_end: date | None
    venue: str = ""
    region: str = ""
    category: str = ""
    ekp_number: str = ""
    is_official: bool | None = None
    disciplines_raw: str = ""
    age_groups: tuple[str, ...] = ()
    url: str = ""
    races: tuple[RaceRecord, ...] = ()
    raw: dict = field(default_factory=dict)


@dataclass(frozen=True)
class ProtocolRef:
    """Ссылка на протокол из карточки соревнования (сам протокол разбирается отдельно)."""

    external_id: str
    url: str
    title: str
    date: date | None = None
    discipline: str = Discipline.UNKNOWN
    discipline_raw: str = ""
    gender: str = ""
    age_group: str = ""
    rows_count: int | None = None
    pdf_url: str = ""
    raw: dict = field(default_factory=dict)


@dataclass(frozen=True)
class CompetitionCard:
    """Карточка соревнования: уточнённые поля события и список протоколов."""

    competition: CompetitionRecord
    protocols: tuple[ProtocolRef, ...] = ()


@dataclass
class ParseResult[T]:
    items: list[T] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


MONTHS = {
    "январ": 1,
    "феврал": 2,
    "март": 3,
    "апрел": 4,
    "ма": 5,  # май, мая
    "июн": 6,
    "июл": 7,
    "август": 8,
    "сентябр": 9,
    "октябр": 10,
    "ноябр": 11,
    "декабр": 12,
}


def month_number(word: str) -> int | None:
    word = word.lower().strip(" .")
    # «ма» — только май/мая, иначе совпадёт с «март»
    for stem, number in sorted(MONTHS.items(), key=lambda kv: -len(kv[0])):
        if word.startswith(stem) and (stem != "ма" or word in ("май", "мая")):
            return number
    return None


def clean(text: str | None) -> str:
    """Схлопывает пробелы (в том числе неразрывные) и обрезает края."""
    return re.sub(r"\s+", " ", (text or "").replace("\xa0", " ")).strip()


def normalize_key(text: str) -> str:
    """Ключ для сопоставления названий: нижний регистр, только буквы и цифры через дефис."""
    text = clean(text).lower().replace("ё", "е")
    return re.sub(r"[^0-9a-zа-я]+", "-", text).strip("-")


_DISCIPLINE_WORDS = [
    # порядок важен: «параллельный слалом» и «слалом-гигант» раньше «слалома»
    ("комбинац", Discipline.AC),
    ("параллельн", Discipline.PSL),
    ("супергигант", Discipline.SG),
    ("скоростн", Discipline.DH),
    ("слалом-гигант", Discipline.GS),
    ("гигант", Discipline.GS),
    ("слалом", Discipline.SL),
    ("офп", Discipline.OFP),
    ("сфп", Discipline.SFP),
]

_DISCIPLINE_CODES = {
    "SL": Discipline.SL,
    "GS": Discipline.GS,
    "SG": Discipline.SG,
    "DH": Discipline.DH,
    "AC": Discipline.AC,
    "AK": Discipline.AC,
    "PSL": Discipline.PSL,
    "PGS": Discipline.PSL,
}


# латинские буквы, набранные вместо кириллицы («Cлалом» с латинской C)
_LATIN_LOOKALIKES = str.maketrans({"C": "С", "c": "с"})


def discipline_from_text(text: str) -> str:
    """Дисциплина по русскому названию или коду (GS, SL…). Неоднозначное («слалом или гигант») — UNKNOWN."""
    value = clean(text)
    if value.upper() in _DISCIPLINE_CODES:
        return _DISCIPLINE_CODES[value.upper()]
    low = value.translate(_LATIN_LOOKALIKES).lower()
    if not low:
        return Discipline.UNKNOWN
    if " или " in low:
        return Discipline.UNKNOWN
    for word, code in _DISCIPLINE_WORDS:
        if word in low:
            return code
    return Discipline.OTHER


def gender_from_text(text: str) -> str:
    """«Женщины», «девушки», «девочки» → F; «Мужчины», «юноши», «мальчики» → M; иначе пусто."""
    low = clean(text).lower()
    female = any(w in low for w in ("женщин", "девушк", "девоч", "юниорк"))
    male = any(w in low for w in ("мужчин", "юнош", "мальчик", "юниоры"))
    if female and not male:
        return "F"
    if male and not female:
        return "M"
    return ""


def discipline_from_code(code: str) -> str:
    return _DISCIPLINE_CODES.get(clean(code).upper(), Discipline.OTHER)
