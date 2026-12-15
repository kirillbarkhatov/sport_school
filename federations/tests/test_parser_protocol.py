"""C5: разбор протокола fgsspb на синтетическом образце (структура как на сайте, люди и коды выдуманы)."""

import re
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from federations.models import Discipline
from federations.parsers import fgsspb
from federations.parsers.base import ParseError, RunResult, parse_ru_date, parse_time_ms

SAMPLE = Path(__file__).parent / "samples" / "fgsspb_protocol.html"
URL = "https://fgsspb.example/kalendar-i-rezultaty/protokoli/?pr_id=1901&compt=9101"


@pytest.fixture(scope="module")
def parsed():
    return fgsspb.parse_protocol(SAMPLE.read_bytes(), URL)


@pytest.fixture(scope="module")
def protocol(parsed):
    (item,) = parsed.items
    return item


def test_header(parsed, protocol):
    assert parsed.warnings == []
    assert protocol.external_id == "9101:1901" and protocol.competition_external_id == "9101"
    assert protocol.title == "Кубок страны Тестовск, 1 этап / Мужчины / Слалом-гигант"
    assert protocol.date == date(2026, 12, 5)
    assert protocol.discipline == Discipline.GS
    assert protocol.group == "Мужчины(FIS)" and protocol.gender == "M"


def test_all_rows_including_unclassified(protocol):
    statuses = [(r.status, r.status_run) for r in protocol.rows]
    assert statuses == [
        *[("FINISHED", None)] * 5,
        ("DNF", 1),
        ("DNF", 2),
        ("DSQ", 1),
        ("DNS", None),
    ]
    assert [r.row_index for r in protocol.rows] == list(range(9))


def test_places_times_in_ms_and_points(protocol):
    first, second, third_a, third_b = protocol.rows[:4]
    assert (first.place, first.bib, first.name_raw) == (1, 7, "Альфа Антон Тестович")
    assert first.total_ms == 96030 and first.gap_ms is None
    assert first.runs == (RunResult(1, 48250, 1, "48.25"), RunResult(2, 47780, 1, "47.78"))
    assert first.points == Decimal("0.00") and first.cup_points == Decimal("100")
    assert first.rank_before == "КМС" and first.rank_achieved == "КМС"
    assert (first.team, first.region) == ("СШ Север", "СПБ")
    assert second.place == 2 and second.total_ms == 96850 and second.gap_ms == 820
    assert second.points == Decimal("8.62") and second.rank_achieved == "I р."
    # одинаковое время — одинаковое место
    assert (third_a.place, third_b.place) == (3, 3) and third_a.total_ms == third_b.total_ms == 97230
    assert protocol.rows[4].place == 5


def test_unclassified_rows_have_no_place_or_total(protocol):
    dnf1, dnf2, dsq, dns = protocol.rows[5:]
    for row in (dnf1, dnf2, dsq, dns):
        assert row.place is None and row.total_ms is None and row.gap_ms is None
    assert dnf1.runs == () and dns.name_raw == "Йота Илья Тестович" and dns.bib == 30
    assert dnf2.runs == (RunResult(1, 49900, 6, "49.90"),)  # 1-я попытка есть, сход во 2-й


def test_personal_data_only_birth_year(protocol):
    """Из даты рождения — только год (ADR-0002); полная дата нигде не сохраняется."""
    assert [r.birth_year for r in protocol.rows[:2]] == [2010, 2011]
    assert not re.search(r"\d{2}\.\d{2}\.(19|20)\d\d", repr(protocol))


def test_identifiers_and_profile_links(protocol):
    first, second = protocol.rows[:2]
    assert first.identifiers == (("ruscode", "0000001"), ("spb", "СПБ-00001"))
    assert first.athlete_external_id == "9001"
    assert first.profile_url == "https://fgsspb.example/sportsmeny/9001/"
    assert second.identifiers == () and second.athlete_external_id == ""  # прочерк — кода нет
    dnf2 = protocol.rows[6]
    assert dnf2.identifiers == (("ruscode", "0000002"), ("spb", "СПБ-00002"))
    assert dnf2.raw == {"spb_code_inactive": True}


def test_judges_and_podium_not_extracted(protocol):
    assert "СУДЬИН" not in repr(protocol)


def test_declared_count_mismatch_is_warning():
    page = SAMPLE.read_text(encoding="utf-8").replace("<b>9</b><span>участников", "<b>10</b><span>участников")
    result = fgsspb.parse_protocol(page, URL)
    assert any("заявлено 10" in w for w in result.warnings)


def test_columns_found_by_header_not_position():
    page = SAMPLE.read_text(encoding="utf-8")
    # убрать колонку «Разряд» целиком: остальные поля разбираются по заголовкам
    page = page.replace("<th>Разряд</th>", "")
    page = re.sub(r'<td class="c-range c-dup">[^<]*</td>', "", page)
    row = fgsspb.parse_protocol(page, URL).items[0].rows[1]
    assert row.rank_before == "" and row.team == "СШ Юг" and row.total_ms == 96850


def test_errors():
    with pytest.raises(ParseError):
        fgsspb.parse_protocol(SAMPLE.read_bytes(), "https://fgsspb.example/kalendar-i-rezultaty/protokoli/")
    with pytest.raises(ParseError):
        fgsspb.parse_protocol("<html><body><table><thead><tr><th>Новости</th></tr></thead></table>", URL)
    empty = re.sub(r"<tbody>.*</tbody>", "<tbody></tbody>", SAMPLE.read_text(encoding="utf-8"), flags=re.S)
    with pytest.raises(ParseError):
        fgsspb.parse_protocol(empty, URL)


@pytest.mark.parametrize(
    ("text", "ms"),
    [("1:36.03", 96030), ("48.25", 48250), ("+0:00.82", 820), ("1:02:03.4", 3723400), ("DNF", None), ("", None)],
)
def test_parse_time_ms(text, ms):
    assert parse_time_ms(text) == ms


def test_parse_ru_date():
    assert parse_ru_date("6 декабря 2026") == date(2026, 12, 6)
    assert parse_ru_date("06.12.2026") == date(2026, 12, 6)
    assert parse_ru_date("Сезон 2026-2027") is None
