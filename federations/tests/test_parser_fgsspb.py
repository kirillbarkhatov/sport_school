"""C4: разбор календаря и карточки fgsspb на синтетических образцах (структура как на сайте, данные выдуманы)."""

import re
from datetime import date
from pathlib import Path

import pytest

from federations.models import Discipline
from federations.parsers import fgsspb, ski47
from federations.parsers.base import ParseError

SAMPLES = Path(__file__).parent / "samples"
CAL_URL = "https://fgsspb.example/kalendar-i-rezultaty/"
CARD_URL = "https://fgsspb.example/kalendar-i-rezultaty/9101/"


@pytest.fixture(scope="module")
def calendar():
    return fgsspb.parse_calendar((SAMPLES / "fgsspb_calendar.html").read_bytes(), CAL_URL)


@pytest.fixture(scope="module")
def card():
    return fgsspb.parse_card((SAMPLES / "fgsspb_card.html").read_bytes(), CARD_URL)


def test_calendar_all_seasons_from_page_data(calendar):
    assert calendar.warnings == []
    assert [c.external_id for c in calendar.items] == ["9101", "9102", "9103", "9104", "9001"]
    assert {c.season for c in calendar.items} == {"2026-2027", "2025-2026"}


def test_spb_season_opening_dec_28(calendar):
    opening = next(c for c in calendar.items if c.date_start == date(2026, 12, 28))
    assert opening.title == 'Региональные спортивные соревнования "Открытие сезона 2026-2027"'
    assert opening.date_end == date(2026, 12, 28)
    assert opening.venue == "СПб (ГК Тестовая долина)" and opening.region == "Санкт-Петербург"
    assert opening.is_official is True and opening.category == "Региональные"
    assert opening.disciplines_raw == "GS" and opening.age_groups == ("U12", "U14", "U16", "JUN")
    assert opening.url == "https://fgsspb.example/kalendar-i-rezultaty/9102/"  # ссылка со страницы


def test_spb_dec_28_and_lo_dec_29_are_different_events(calendar):
    """Открытия сезона СПб (fgsspb, 28.12) и ЛО (ski47, 29.12) — разные события, а не дубль."""
    spb = next(c for c in calendar.items if c.date_start == date(2026, 12, 28))
    lo_page = (SAMPLES / "ski47_calendar.html").read_bytes()
    lo = next(
        c for c in ski47.parse_calendar(lo_page, "https://ski47.example/").items if c.date_start == date(2026, 12, 29)
    )
    assert "Открытие сезона" in spb.title and "Открытие сезона" in lo.title
    assert spb.date_start != lo.date_start
    assert spb.region != lo.region
    assert spb.external_id != lo.external_id


def test_official_kinds_and_categories(calendar):
    by_id = {c.external_id: c for c in calendar.items}
    assert by_id["9103"].is_official is False  # физкультурные
    assert by_id["9104"].is_official is False and by_id["9104"].category == "Всероссийские · RUSM"
    assert by_id["9101"].is_official is True and by_id["9101"].category == "Всероссийские · KR"
    assert by_id["9101"].region == ""  # вне СПб
    assert (by_id["9104"].date_start, by_id["9104"].date_end) == (date(2027, 1, 16), date(2027, 1, 17))
    assert by_id["9101"].raw["pr"] == 4


def test_calendar_falls_back_to_noscript_list():
    page = (SAMPLES / "fgsspb_calendar.html").read_text(encoding="utf-8")
    page = re.sub(r"<script>window\.H7C=.*?</script>", "", page, flags=re.S)
    result = fgsspb.parse_calendar(page, CAL_URL)
    assert any("noscript" in w for w in result.warnings)
    assert len(result.items) == 5
    first = result.items[0]
    assert first.external_id == "9101" and first.title.startswith("Всероссийские соревнования: Кубок страны")
    assert (first.date_start, first.date_end) == (date(2026, 12, 4), date(2026, 12, 7))
    assert first.venue == "Тестовск" and first.season == "2026-2027" and first.raw["pr"] == 4
    opening = next(c for c in result.items if c.external_id == "9102")
    assert opening.date_start == opening.date_end == date(2026, 12, 28)
    assert opening.title == 'Региональные спортивные соревнования "Открытие сезона 2026-2027"'


def test_card_fields(card):
    c = card.competition
    assert c.external_id == "9101"
    assert c.title == "Всероссийские соревнования: Кубок страны, 1 этап GS, 1–2 этапы SL. Тестовск"
    assert (c.date_start, c.date_end) == (date(2026, 12, 4), date(2026, 12, 7))
    assert c.venue == "Тестовск" and c.region == "Тестовая область"
    assert c.season == "2026-2027" and c.ekp_number == "000000000000001"
    assert c.category == "Всероссийские · Кубок страны"
    assert c.url == CARD_URL


def test_card_protocol_list(card):
    rows = [(p.external_id, p.date, p.discipline, p.gender, p.title, p.rows_count) for p in card.protocols]
    assert rows == [
        ("9101:1901", date(2026, 12, 5), Discipline.GS, "F", "Женщины (FIS)", 42),
        ("9101:1902", date(2026, 12, 5), Discipline.GS, "M", "Мужчины(FIS)", 59),
        ("9101:1903", date(2026, 12, 6), Discipline.SL, "F", "Девушки U16", 31),  # дубль карточки отсеян
        ("9101:1904", date(2026, 12, 6), Discipline.SL, "M", "Юноши U16", 35),
    ]
    first = card.protocols[0]
    assert first.url == "https://fgsspb.example/kalendar-i-rezultaty/protokoli/?pr_id=1901&compt=9101"
    assert first.pdf_url == "https://fgsspb.example/upload/uf/test/1901.pdf"
    assert first.raw["runs"] == ["1-я попытка — 10:30", "2-я попытка — 13:05"]


def test_card_does_not_extract_officials_or_podium_names(card):
    """Имена судей и призёров в карточке не нужны: результаты — из протоколов (C5)."""
    dump = repr(card)
    for name in ("ДЕЛЕГАТОВ", "СУДЬИН", "Альфа Анна", "Бета Вера"):
        assert name not in dump


def test_unrelated_pages_are_errors():
    with pytest.raises(ParseError):
        fgsspb.parse_calendar("<html><body><h1>Новости</h1></body></html>", CAL_URL)
    with pytest.raises(ParseError):
        fgsspb.parse_card("<html><body><h1>Новости</h1></body></html>", CARD_URL)
    with pytest.raises(ParseError):
        fgsspb.parse_card((SAMPLES / "fgsspb_card.html").read_bytes(), CAL_URL)  # не адрес карточки
