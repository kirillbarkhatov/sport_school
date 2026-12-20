"""BL-57: история клубов, сезоны, «первый сезон», объединение карточек, NFC (A2). Данные синтетические."""

import datetime as dt

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from organizations.models import AuditLog, Organization
from school import clubs, merge, seasons
from school.club_import import Candidate, detect_type, match_athletes, normalize, normalize_name
from school.models import (
    Athlete,
    AthleteDocument,
    Club,
    ClubMembership,
    CompetitionEntry,
    Document,
    DocumentType,
    Family,
    FamilyAthleteProfile,
    FamilyMember,
    Group,
    Person,
)
from tests.factories import AthleteFactory, CompetitionFactory, make_member, org_club

pytestmark = pytest.mark.django_db


@pytest.fixture
def org():
    return Organization.objects.get(slug="ksclub")


@pytest.fixture
def club(org):
    return org_club(org)


# --- сезоны -----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("day", "season"),
    [
        (dt.date(2026, 9, 30), "2025-2026"),
        (dt.date(2026, 10, 1), "2026-2027"),
        (dt.date(2026, 12, 19), "2026-2027"),
        (dt.date(2027, 1, 1), "2026-2027"),
    ],
)
def test_season_boundary_is_october(day, season):
    assert seasons.season_of(day) == season
    assert seasons.current_season(day) == season


def test_season_helpers():
    assert seasons.season_range("2026-2027") == (dt.date(2026, 10, 1), dt.date(2027, 9, 30))
    assert seasons.label("2026-2027") == "2026/27"
    assert seasons.seasons_back(3, dt.date(2026, 12, 19)) == ["2026-2027", "2025-2026", "2024-2025"]
    assert seasons.parse("2026-2028") is None
    with pytest.raises(ValueError):
        seasons.season_range("осень")


def test_first_season_choices_grow_with_current_season(settings, monkeypatch):
    monkeypatch.setattr(seasons.timezone, "localdate", lambda: dt.date(2027, 10, 2))
    values = [v for v, _ in seasons.first_season_choices()]
    assert values[0] == "unknown" and values[1] == "2027-2028" and values[-1] == "2010-2011"


def test_first_season_keeps_db_column_and_values():
    field = Athlete._meta.get_field("first_season")
    assert field.column == "level" and field.verbose_name == "Первый сезон" and field.blank
    athlete = AthleteFactory(first_season="2019-2020")
    athlete.refresh_from_db()
    assert athlete.get_first_season_display() == "2019/20"


# --- модель и сервис ----------------------------------------------------------------------------------------


def test_one_open_period_per_athlete(club):
    athlete = AthleteFactory()
    ClubMembership.objects.create(athlete=athlete, club=club)
    with pytest.raises(IntegrityError), transaction.atomic():
        ClubMembership.objects.create(athlete=athlete, club=None)
    ClubMembership.objects.create(athlete=athlete, club=club, season_from="2020-2021", season_to="2021-2022")


def test_period_end_not_before_start(club):
    athlete = AthleteFactory()
    m = ClubMembership(athlete=athlete, club=club, date_from=dt.date(2026, 1, 1), date_to=dt.date(2025, 1, 1))
    with pytest.raises(ValidationError):
        m.full_clean()
    with pytest.raises(IntegrityError), transaction.atomic():
        m.save()
    with pytest.raises(ValidationError):
        ClubMembership(athlete=athlete, club=club, season_from="2026-2027", season_to="2025-2026").full_clean()


def test_current_club_states_and_person_copy(club):
    other = Club.objects.create(name="Другой клуб")
    athlete = AthleteFactory()
    athlete.person.club = other
    athlete.person.save()
    assert clubs.current_club(athlete).state == clubs.UNKNOWN
    assert clubs.current_club(athlete).label == "Клуб не указан"

    clubs.open_period(athlete, club, actor=None)
    athlete.person.refresh_from_db()
    assert clubs.current_club(athlete).label == club.name and athlete.person.club == club

    clubs.open_period(athlete, None, date_from=dt.date(2026, 11, 1))
    athlete.person.refresh_from_db()
    assert clubs.current_club(athlete).label == "Без клуба" and athlete.person.club is None
    closed = athlete.club_memberships.get(club=club)
    assert closed.date_to == dt.date(2026, 10, 31) and closed.season_to == "2026-2027"
    assert AuditLog.objects.filter(action="club_membership_open").count() == 2


def test_close_period_clears_person_club(club):
    athlete = AthleteFactory()
    membership = clubs.open_period(athlete, club)
    clubs.close_period(membership, season_to="2025-2026")
    athlete.person.refresh_from_db()
    assert athlete.person.club is None and clubs.current_club(athlete).state == clubs.UNKNOWN
    assert clubs.former_clubs(athlete) == [f"{club.name} (2025/26)"]


def test_roster_of_season(club):
    current = AthleteFactory()
    gone = AthleteFactory()
    paused = AthleteFactory()
    ClubMembership.objects.create(athlete=current, club=club)
    ClubMembership.objects.create(athlete=gone, club=club, season_to="2025-2026")
    # перерыв на сезон (травма): два периода в одном клубе
    ClubMembership.objects.create(athlete=paused, club=club, season_from="2023-2024", season_to="2024-2025")
    ClubMembership.objects.create(athlete=paused, club=club, date_from=dt.date(2026, 10, 15))
    assert set(seasons.roster("2026-2027", club)) == {current, paused}
    assert set(seasons.roster("2025-2026", club)) == {current, gone}
    assert set(seasons.roster("2024-2025", club)) == {current, gone, paused}


# --- Кабинет: только действующие члены клуба ---------------------------------------------------------------


def test_active_member_ids(org, club):
    a, b = AthleteFactory(), AthleteFactory()
    make_member(a, org)
    ClubMembership.objects.create(athlete=b, club=club, season_to="2025-2026")
    assert clubs.active_member_ids([a.pk, b.pk], org) == {a.pk}


# --- объединение карточек ----------------------------------------------------------------------------------


EXPECTED_ATHLETE_RELATIONS = {
    "cabinet.datachangerequest.athlete",
    "cabinet.documentsubmission.athlete",
    "school.athletedocument.athlete",
    "school.athleteexternallink.athlete",
    "school.athleteexternallinkrejection.athlete",
    "school.campenrollment.athlete",
    "school.classenrollment.athlete",
    "school.clubmembership.athlete",
    "school.competitionentry.athlete",
    "school.familyathleteprofile.athlete",
    "school.group.athletes",
    "results.resultentry.athlete",
    "users.userathletelink.athlete",
}


def test_merge_relations_snapshot():
    """Новая связь с карточкой спортсмена — проверь, что объединение переносит её правильно, и добавь сюда."""
    found = {merge._key(rel) for rel in merge.reverse_relations(Athlete)}
    assert found - EXPECTED_ATHLETE_RELATIONS == set(), "новая связь Athlete — проверить school/merge.py"
    assert merge.forward_m2m(Athlete) == []


def _doc(athlete, doc_type=DocumentType.MED_CERT, actual=True, name="a.pdf"):
    document = Document.objects.create(file=f"documents/{name}", original_name=name)
    return AthleteDocument.objects.create(athlete=athlete, document=document, doc_type=doc_type, is_actual=actual)


def test_merge_moves_every_relation(org, club):
    keep = AthleteFactory(person__surname="Синтетик", person__name="Иван")
    drop = AthleteFactory(person__surname="Синтетик", person__name="Иван", person__phone="+70000000009")
    _doc(keep, name="keep.pdf")
    second_cert = _doc(drop, name="drop.pdf")  # вторая действующая справка — уходит в историю
    _doc(drop, DocumentType.OMS, name="oms.pdf")
    family = Family.objects.create(family_name="Синтетики")
    FamilyAthleteProfile.objects.create(family=family, athlete=drop)
    FamilyMember.objects.create(family=family, person=drop.person, relation="son")
    group = Group.objects.create(name="Группа слияния")
    group.athletes.add(drop)
    entry = CompetitionEntry.objects.create(athlete=drop, competition=CompetitionFactory())
    make_member(keep, org)
    ClubMembership.objects.create(athlete=drop, club=club)  # второй открытый — закрывается датой слияния (BL-74)
    ClubMembership.objects.create(athlete=drop, club=club, season_from="2020-2021", season_to="2021-2022")
    drop_person_id = drop.person_id

    preview = merge.merge_athletes(keep, drop, dry_run=True)
    assert Athlete.objects.filter(pk=drop.pk).exists()  # dry-run ничего не записал
    report = merge.merge_athletes(keep, drop)
    assert report.moved == preview.moved and report.dropped == preview.dropped

    assert not Athlete.objects.filter(pk=drop.pk).exists()
    # BL-74: человек-дубль скрыт перенаправлением, контакты сняты
    from members.models import PersonMergeRedirect

    assert PersonMergeRedirect.objects.get(source_person_id=drop_person_id).target_person == keep.person
    assert Person.objects.get(pk=drop_person_id).phone is None
    assert keep.documents.count() == 3
    second_cert.refresh_from_db()
    assert second_cert.athlete == keep and not second_cert.is_actual
    assert list(group.athletes.all()) == [keep]
    entry.refresh_from_db()
    assert entry.athlete == keep
    assert FamilyAthleteProfile.objects.get(family=family).athlete == keep
    assert FamilyMember.objects.get(family=family).person == keep.person
    assert keep.club_memberships.count() == 3
    assert keep.club_memberships.filter(season_to="", date_to__isnull=True).count() == 1
    keep.person.refresh_from_db()
    assert keep.person.phone == "+70000000009" and keep.person.club == club
    log = AuditLog.objects.get(action="athlete_merge")
    assert log.payload["drop"] == report.drop_id and "Синтетик" not in str(log.payload)


def test_merge_refuses_same_card():
    athlete = AthleteFactory()
    with pytest.raises(merge.MergeError):
        merge.merge_athletes(athlete, athlete)


def test_suggest_keep_prefers_documents_then_older():
    older, newer = AthleteFactory(), AthleteFactory()
    assert merge.suggest_keep([newer, older]) == older
    _doc(newer)
    assert merge.suggest_keep([older, newer]) == newer


def test_similar_athletes():
    a = AthleteFactory(person__surname="Ёлкина", person__name="Мария", person__date_of_birth=dt.date(2015, 1, 2))
    AthleteFactory(person__surname="Ёлкина", person__name="Анна", person__date_of_birth=dt.date(2012, 1, 2))
    assert merge.similar_athletes("Елкина", "мария") == [a]


# --- A2: NFC -----------------------------------------------------------------------------------------------


def test_nfd_file_names_match():
    nfd = "й"  # «й» двумя символами, как в имени файла из macOS
    assert normalize(f"Ма{nfd}ская") == normalize("Майская")
    assert normalize_name(" Ёжиков ") == "ежиков"
    athlete = AthleteFactory(person__surname="Майская", person__name="Алиса")
    candidates = [Candidate(athlete.pk, athlete.person.surname, athlete.person.name)]
    assert match_athletes(f"Ма{nfd}ская Алиса справка.pdf", candidates) == [athlete.pk]
    assert detect_type(f"Ма{nfd}ская справка.pdf") == DocumentType.MED_CERT
