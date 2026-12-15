"""C3: разбор календарей ski47 на синтетическом образце (структура как на сайте, данные выдуманы)."""

from datetime import date
from pathlib import Path

import pytest

from federations.models import Discipline
from federations.parsers.base import ParseError
from federations.parsers.ski47 import _Context, parse_calendar, parse_dates

SAMPLE = Path(__file__).parent / "samples" / "ski47_calendar.html"
URL = "https://ski47.example/calendar/"


@pytest.fixture(scope="module")
def parsed():
    return parse_calendar(SAMPLE.read_bytes(), URL)


def _regional(parsed):
    return [c for c in parsed.items if c.region == "Ленинградская область"]


def test_season_opening_dec_29(parsed):
    opening = next(c for c in parsed.items if c.date_start == date(2026, 12, 29))
    assert opening.title == "Открытие сезона 2026/27"
    assert opening.date_end == date(2026, 12, 29)
    assert opening.venue.startswith("ГК «Снежный»")
    assert opening.season == "2026-2027"
    assert opening.category == "НФ"
    assert opening.is_official is False  # «Неофициальные»
    assert opening.age_groups == ("2011–2012", "2013–2014", "2015–2016")
    (race,) = opening.races
    assert race.discipline == Discipline.GS
    assert race.date == date(2026, 12, 29)
    assert opening.url == URL


def test_regional_season_17_starts_10_official_7_unofficial(parsed):
    regional = _regional(parsed)
    assert len(regional) == 17
    assert sum(c.is_official is True for c in regional) == 10
    assert sum(c.is_official is False for c in regional) == 7


def test_grids_totals_and_duplicate_cards_are_not_events(parsed):
    # сетка месяца (дни 01–31), фильтры и сводка «Итого стартов» не становятся событиями;
    # мобильная копия карточки отсеивается с предупреждением
    titles = [c.title for c in parsed.items]
    assert titles.count("Старты Новичков") == 1
    assert not any(t.startswith(("Итого", "Стартов")) or t.isdigit() for t in titles)
    assert any("дубль" in w for w in parsed.warnings)
    assert len(parsed.items) == 17 + 3 + 2


def test_keys_unique_and_independent_of_date(parsed):
    keys = [c.external_id for c in parsed.items]
    assert len(keys) == len(set(keys))
    # одинаковое название в разные дни различается дисциплиной или порядковым номером
    first = [c for c in parsed.items if c.title == "Первенство области"]
    assert len({c.external_id for c in first}) == 3
    # перенос даты не меняет ключ
    moved = parse_calendar(SAMPLE.read_text().replace("29.12.2026", "30.12.2026"), URL)
    assert {c.external_id for c in moved.items} == set(keys)


def test_disciplines_mapping(parsed):
    by_title = {}
    for c in _regional(parsed):
        by_title.setdefault(c.title, c.races[0])  # первый старт с таким названием
    assert by_title["Кубок Тестового района"].discipline == Discipline.UNKNOWN  # «слалом или слалом-гигант»
    assert by_title["Кубок Федерации"].discipline == Discipline.AC
    assert by_title["Первенство округа"].discipline == Discipline.SL
    assert by_title["Первенство области"].discipline == Discipline.SL
    assert by_title["Кубок Оттепели ФИНАЛ"].discipline == Discipline.PSL
    assert by_title["Летний сбор по ОФП и СФП"].discipline == Discipline.OTHER


def test_nested_starts_in_all_russian_calendar(parsed):
    cup = next(c for c in parsed.items if c.title.startswith("Кубок страны"))
    assert cup.venue == "Тестовск"
    assert (cup.date_start, cup.date_end) == (date(2026, 12, 4), date(2026, 12, 6))
    assert cup.season == "2026-2027"
    races = [(r.date, r.discipline, r.gender, r.stage) for r in cup.races]
    assert races == [
        (date(2026, 12, 4), Discipline.GS, "M", "КР · 1 этап"),
        (date(2026, 12, 5), Discipline.GS, "F", "КР · 1 этап"),
        (date(2026, 12, 6), Discipline.SL, "M", "КР · 1 этап"),
        (date(2026, 12, 6), Discipline.SL, "F", "КР · 1 этап"),
    ]
    assert len({r.external_id for r in cup.races}) == 4


def test_event_across_new_year(parsed):
    ny = next(c for c in parsed.items if c.title == "Новогодний кубок")
    assert (ny.date_start, ny.date_end) == (date(2026, 12, 30), date(2027, 1, 2))
    assert [r.date for r in ny.races] == [date(2026, 12, 30), date(2027, 1, 2)]


def test_age_group_calendar(parsed):
    u16 = next(c for c in parsed.items if "U16" in c.title)
    assert u16.age_groups == ("U16",)
    assert {r.age_group for r in u16.races} == {"U16"}
    assert [r.gender for r in u16.races] == ["M", "F", "M", "F"]  # TP · M,W — два старта
    assert u16.races[-1].discipline == Discipline.OTHER


def test_psl_qualification_and_final(parsed):
    psl = next(c for c in parsed.items if c.title == "Чемпионат страны PSL")
    assert [(r.discipline, r.gender) for r in psl.races] == [
        (Discipline.OTHER, "M"),
        (Discipline.OTHER, "F"),
        (Discipline.PSL, "M"),
        (Discipline.PSL, "F"),
    ]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("29.12.2026", (date(2026, 12, 29), date(2026, 12, 29))),
        ("18–19.09.2027", (date(2027, 9, 18), date(2027, 9, 19))),
        ("28.02–02.03.2027", (date(2027, 2, 28), date(2027, 3, 2))),
        ("04–09 декабря", (date(2026, 12, 4), date(2026, 12, 9))),
        ("26 декабря", (date(2026, 12, 26), date(2026, 12, 26))),
        ("3 мая", (date(2027, 5, 3), date(2027, 5, 3))),
        ("без даты", (None, None)),
    ],
)
def test_parse_dates(text, expected):
    assert parse_dates(text, _Context(2026, 2027)) == expected


def test_unrelated_page_is_error():
    with pytest.raises(ParseError):
        parse_calendar("<html><body><h1>Новости</h1></body></html>", URL)


def test_calendar_without_events_is_error():
    page = '<section class="cal"><header class="cal-head"><h1>Календарь 2026–2027</h1></header></section>'
    with pytest.raises(ParseError):
        parse_calendar(page, URL)
