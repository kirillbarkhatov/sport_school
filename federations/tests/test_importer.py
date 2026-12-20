"""C6: импорт разобранных страниц — идемпотентность, версии протоколов, ничего не удаляется."""

from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from federations import importer
from federations.models import (
    AthleteIdentifier,
    Competition,
    ExternalAthlete,
    FedSource,
    Protocol,
    Race,
    RaceResult,
)
from federations.parsers import fgsspb, ski47

pytestmark = pytest.mark.django_db

SAMPLES = Path(__file__).parent / "samples"
CAL_URL = "https://fgsspb.example/kalendar-i-rezultaty/"
CARD_URL = "https://fgsspb.example/kalendar-i-rezultaty/9101/"
PROT_URL = "https://fgsspb.example/kalendar-i-rezultaty/protokoli/?pr_id=1901&compt=9101"


@pytest.fixture
def fgs():
    return FedSource.objects.get(code="fgsspb")


@pytest.fixture
def ski():
    return FedSource.objects.get(code="ski47")


def _calendar():
    return fgsspb.parse_calendar((SAMPLES / "fgsspb_calendar.html").read_bytes(), CAL_URL).items


def _card():
    return fgsspb.parse_card((SAMPLES / "fgsspb_card.html").read_bytes(), CARD_URL)


def _protocol():
    return fgsspb.parse_protocol((SAMPLES / "fgsspb_protocol.html").read_bytes(), PROT_URL).items[0]


def _counts():
    return tuple(m.objects.count() for m in (Competition, Race, Protocol, RaceResult, ExternalAthlete))


def test_calendar_import_is_idempotent(fgs):
    first = importer.import_calendar(fgs, _calendar())
    assert first.created == 5 and first.changed == 5
    again = importer.import_calendar(fgs, _calendar())
    assert again.changed == 0 and again.unchanged == 5
    opening = Competition.objects.get(source=fgs, external_id="9102")
    assert opening.date_start == date(2026, 12, 28) and opening.is_official is True
    assert opening.raw["age_groups"] == ["U12", "U14", "U16", "JUN"]


def test_ski47_calendar_with_races_is_idempotent(ski):
    records = ski47.parse_calendar((SAMPLES / "ski47_calendar.html").read_bytes(), "https://ski47.example/").items
    first = importer.import_calendar(ski, records)
    races = sum(len(r.races) for r in records)
    assert first.created == len(records) + races
    assert Race.objects.filter(competition__source=ski).count() == races
    assert importer.import_calendar(ski, records).changed == 0


def test_changed_field_updates_only_that_record(fgs):
    records = _calendar()
    importer.import_calendar(fgs, records)
    moved = [
        replace(r, date_start=date(2026, 12, 29), date_end=date(2026, 12, 29)) if r.external_id == "9102" else r
        for r in records
    ]
    stats = importer.import_calendar(fgs, moved)
    assert (stats.updated, stats.unchanged, stats.created) == (1, 4, 0)
    assert Competition.objects.get(external_id="9102").date_start == date(2026, 12, 29)


def test_nothing_deleted_when_event_disappears_or_value_is_empty(fgs):
    records = _calendar()
    importer.import_calendar(fgs, records)
    before = _counts()
    # из календаря пропали события, а у оставшегося пропало место (сайт отдал неполную страницу)
    partial = [replace(records[0], venue="")]
    stats = importer.import_calendar(fgs, partial)
    assert stats.changed == 0
    assert _counts() == before
    assert Competition.objects.get(external_id="9101").venue == "Тестовск"


def test_card_fills_gaps_without_fighting_calendar(fgs):
    importer.import_calendar(fgs, _calendar())
    card_stats = importer.import_card(fgs, _card())
    competition = Competition.objects.get(source=fgs, external_id="9101")
    assert competition.ekp_number == "000000000000001"  # было пусто — заполнено из карточки
    assert competition.region == "Тестовая область"
    assert competition.category == "Всероссийские · KR"  # из календаря, карточка не перезаписывает
    assert competition.raw["lvl"] == "vs" and competition.raw["card"]["status"] == "Всероссийские"
    assert Protocol.objects.filter(competition=competition).count() == 4
    assert card_stats.created >= 4
    # цикл календарь → карточка → календарь → карточка ничего не меняет
    assert importer.import_calendar(fgs, _calendar()).changed == 0
    assert importer.import_card(fgs, _card()).changed == 0


def test_protocol_versions(fgs):
    importer.import_calendar(fgs, _calendar())
    importer.import_card(fgs, _card())
    data = _protocol()
    first = importer.import_protocol(fgs, data)
    assert (first.versions, first.rows) == (1, 9)
    protocol = Protocol.objects.get(source=fgs, external_id="9101:1901")
    assert protocol.version == 1 and protocol.rows_count == 9 and protocol.parsed_at
    # тот же протокол — без изменений
    again = importer.import_protocol(fgs, _protocol())
    assert again.changed == 0 and again.unchanged == 1
    assert RaceResult.objects.filter(protocol=protocol).count() == 9
    # судьи исправили время — новая версия, старая остаётся
    fixed = replace(data, rows=(replace(data.rows[4], total_ms=101000), *data.rows[5:]))
    stats = importer.import_protocol(fgs, fixed)
    assert stats.versions == 1
    protocol.refresh_from_db()
    assert protocol.version == 2 and protocol.rows_count == 5
    assert RaceResult.objects.filter(protocol=protocol, version=1).count() == 9
    assert RaceResult.objects.filter(protocol=protocol, version=2).count() == 5


def test_protocol_rows_and_athletes(fgs):
    importer.import_calendar(fgs, _calendar())
    importer.import_card(fgs, _card())
    importer.import_protocol(fgs, _protocol())
    rows = RaceResult.objects.filter(protocol__external_id="9101:1901", version=1).order_by("row_index")
    first, dns = rows[0], rows[8]
    assert (first.place, first.status, first.total_ms, first.bib) == (1, "FINISHED", 96030, 7)
    assert first.runs[0] == {"run": 1, "ms": 48250, "place": 1, "raw": "48.25"}
    assert str(first.points) == "0.00" and first.raw["cup_points"] == "100"
    assert (dns.status, dns.place, dns.total_ms) == ("DNS", None, None)
    assert rows[5].raw["status_run"] == 1
    # профили — только по ссылке на профиль; коды сохранены, полной даты рождения нет
    assert ExternalAthlete.objects.filter(source=fgs, is_inferred=False).count() == 2
    athlete = first.athlete
    assert athlete.external_id == "9001" and athlete.birth_year == 2010 and athlete.gender == "M"
    assert set(AthleteIdentifier.objects.filter(athlete=athlete).values_list("kind", "value")) == {
        ("ruscode", "0000001"),
        ("spb", "СПБ-00001"),
    }
    # BL-76: строка без профиля и кода — выведенный спортсмен федерации (ФИО + год), не профиль
    assert rows[1].athlete is None or rows[1].athlete.is_inferred


def test_protocol_without_competition_is_problem(fgs):
    with pytest.raises(importer.ImportProblem):
        importer.import_protocol(fgs, _protocol())
    assert Protocol.objects.count() == 0


def test_protocol_import_without_card_creates_protocol(fgs):
    importer.import_calendar(fgs, _calendar())
    stats = importer.import_protocol(fgs, _protocol())
    assert stats.versions == 1
    protocol = Protocol.objects.get(external_id="9101:1901")
    assert protocol.race.discipline == "GS" and protocol.race.gender == "M"
