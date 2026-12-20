"""BL-76: выведенный спортсмен федерации из строки протокола без профиля, вливание при появлении профиля,
однофамильцы-ровесники не сливаются, переразбор старых строк. Протоколы синтетические."""

import datetime as dt
import io

import pytest
from django.core.management import call_command

from federations.importer import import_athletes, import_protocol
from federations.models import Competition, ExternalAthlete, FedSource, Protocol, RaceResult
from federations.parsers.base import AthleteRecord, ProtocolData, ResultRow
from people import services as people
from school.models import AthleteExternalLink

pytestmark = pytest.mark.django_db


@pytest.fixture
def source():
    src = FedSource.objects.get(code="fgsspb")
    Competition.objects.create(
        source=src, external_id="c-syn", title="Синтетический кубок", date_start=dt.date(2026, 2, 1)
    )
    return src


def _row(i, name, year=2013, **kw):
    return ResultRow(row_index=i, name_raw=name, status="FINISHED", place=i, birth_year=year, **kw)


def _protocol(rows, external_id="p-syn"):
    return ProtocolData(
        external_id=external_id,
        url=f"https://example.test/{external_id}",
        title="Протокол",
        competition_external_id="c-syn",
        gender="F",
        rows=tuple(rows),
    )


def _athlete_of(row_index, external_id="p-syn"):
    return RaceResult.objects.get(protocol__external_id=external_id, row_index=row_index).athlete


def test_row_without_profile_creates_inferred_athlete_with_yo(source):
    stats = import_protocol(source, _protocol([_row(1, "СЁМИНА Алёна"), _row(2, "Петрова Ольга", year=None)]))
    athlete = _athlete_of(1)
    assert athlete.is_inferred and athlete.external_id == "inferred:семина алена:2013" and athlete.gender == "F"
    assert _athlete_of(2) is None  # без года — не выводим
    assert stats.inferred == 1
    # та же спортсменка в другом протоколе без «ё» — тот же выведенный
    import_protocol(source, _protocol([_row(1, "Семина Алена")], external_id="p-syn-2"))
    assert _athlete_of(1, "p-syn-2") == athlete
    assert ExternalAthlete.objects.filter(is_inferred=True).count() == 1


def test_namesakes_of_same_year_in_one_protocol_are_not_linked(source):
    import_protocol(source, _protocol([_row(1, "Тезкина Мария"), _row(2, "Тёзкина Мария")]))
    assert _athlete_of(1) is None and _athlete_of(2) is None
    assert not ExternalAthlete.objects.filter(is_inferred=True).exists()


def test_profile_appearing_absorbs_inferred_with_club_link(source):
    import_protocol(source, _protocol([_row(1, "Семина Алёна")]))
    inferred = _athlete_of(1)
    club_athlete = people.ensure_role(
        people.create_person(
            source="t", surname="Семина", name="Алена", gender="female", date_of_birth=dt.date(2013, 5, 5)
        ),
        "athlete",
    )
    AthleteExternalLink.objects.create(athlete=club_athlete, external_athlete=inferred)

    stats = import_athletes(
        source, [AthleteRecord(external_id="777", profile_url="", full_name="Сёмина Алёна", birth_year=2013)]
    )

    profile = ExternalAthlete.objects.get(source=source, external_id="777")
    assert _athlete_of(1) == profile and stats.inferred_merged == 1
    assert not ExternalAthlete.objects.filter(pk=inferred.pk).exists()
    assert AthleteExternalLink.objects.get(athlete=club_athlete).external_athlete == profile


def test_existing_single_profile_is_linked_directly(source):
    import_athletes(
        source, [AthleteRecord(external_id="778", profile_url="", full_name="Профилева Анна", birth_year=2012)]
    )
    import_protocol(source, _protocol([_row(1, "ПРОФИЛЕВА Анна", year=2012)]))
    assert _athlete_of(1).external_id == "778"
    assert not ExternalAthlete.objects.filter(is_inferred=True).exists()


def test_two_profiles_namesakes_do_not_absorb(source):
    import_protocol(source, _protocol([_row(1, "Двоева Анна")]))
    import_athletes(
        source,
        [
            AthleteRecord(external_id="801", profile_url="", full_name="Двоева Анна", birth_year=2013),
            AthleteRecord(external_id="802", profile_url="", full_name="Двоева Анна", birth_year=2013),
        ],
    )
    assert _athlete_of(1).is_inferred  # неоднозначно — остаётся выведенным


def test_rows_with_link_code_are_left_for_identifier_linking(source):
    import_protocol(source, _protocol([_row(1, "Кодова Анна", identifiers=(("spb", "S-1"),))]))
    assert _athlete_of(1) is None


def test_relink_command_dry_run_and_apply(source):
    competition = Competition.objects.get(source=source, external_id="c-syn")
    protocol = Protocol.objects.create(source=source, competition=competition, external_id="p-old", version=1)
    RaceResult.objects.create(protocol=protocol, version=1, row_index=1, name_raw="Старова Яна", birth_year=2011)
    out = io.StringIO()
    call_command("relink_federation_rows", "--dry-run", stdout=out)
    assert "к выведенным 1" in out.getvalue() and RaceResult.objects.get(protocol=protocol).athlete is None
    call_command("relink_federation_rows", stdout=io.StringIO())
    assert RaceResult.objects.get(protocol=protocol).athlete.is_inferred
    call_command("relink_federation_rows", stdout=out)  # повтор — ничего нового
    assert ExternalAthlete.objects.filter(is_inferred=True).count() == 1
