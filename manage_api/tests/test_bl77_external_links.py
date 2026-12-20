"""BL-77: мост в клуб — автосвязь при точном совпадении, кандидаты, «Не он», псевдонимы команды. Данные синтетические."""

import datetime as dt

import pytest
from django.core.management import call_command

from federations import linking
from federations.models import ExternalAthlete, FedSource
from organizations.context import organization_context
from organizations.models import AuditLog
from school import clubs
from school.models import AthleteExternalLink, AthleteExternalLinkRejection

from .helpers import _athlete, _client, _user

pytestmark = pytest.mark.django_db


@pytest.fixture
def source():
    return FedSource.objects.get(code="fgsspb")


def _ext(source, key, full_name, year=2014, *, team="", gender="F"):
    return ExternalAthlete.objects.create(
        source=source, external_id=key, full_name=full_name, birth_year=year, team=team, gender=gender
    )


def _club(org):
    return clubs.organization_clubs(org)[0]


def _setup(world, source, *, team=None):
    org = world.orgs["KS"]
    athlete = world.data["KS"].athlete  # «СпортсменKS Синтетик», 2014, женский
    club = _club(org)
    club.protocol_names = ["Синтетик Спорт"]
    club.save()
    ext = _ext(source, "s-1", "СПОРТСМЕНKS Синтетик", team="СИНТЕТИК СПОРТ" if team is None else team)
    return org, athlete, ext


def test_exact_match_links_once_and_audits(world, source):
    org, athlete, ext = _setup(world, source)

    first = linking.autolink(org)
    second = linking.autolink(org)

    assert first.linked == [(athlete.pk, ext.pk)]
    assert second.linked == []  # повторный запуск — 0 изменений
    link = AthleteExternalLink.all_objects.get(athlete=athlete)
    assert link.external_athlete_id == ext.pk and link.created_by_id is None
    entry = AuditLog.objects.get(action="external_link_auto")
    assert entry.actor_id is None and entry.payload == {"external": ext.pk, "rule": "exact"}


def test_no_team_counts_as_club(world, source):
    org, athlete, ext = _setup(world, source, team="")
    assert linking.autolink(org).linked == [(athlete.pk, ext.pk)]


def test_dry_run_writes_nothing(world, source):
    org, athlete, ext = _setup(world, source)
    assert linking.autolink(org, dry_run=True).linked == [(athlete.pk, ext.pk)]
    assert not AthleteExternalLink.all_objects.exists()


def test_namesake_same_year_only_candidates(world, source):
    org, athlete, ext = _setup(world, source)
    twin = _ext(source, "s-2", "Спортсменks Синтетик", team="")

    assert linking.autolink(org).linked == []
    found = linking.candidates(athlete, org)
    assert {c.external_athlete_id for c in found} == {ext.pk, twin.pk}
    assert not any(c.exact for c in found)
    assert all("в федерации несколько таких" in c.reasons for c in found)


def test_other_team_is_candidate(world, source):
    org, athlete, ext = _setup(world, source, team="Чужая команда")

    assert linking.autolink(org).linked == []
    (candidate,) = linking.candidates(athlete, org)
    assert candidate.external_athlete_id == ext.pk and not candidate.exact
    assert "другая команда: Чужая команда" in candidate.reasons


def test_year_gender_middlename_and_birth_date(world, source):
    org, athlete, _ext_ok = _setup(world, source)
    ExternalAthlete.objects.all().delete()
    _ext(source, "y", "СпортсменKS Синтетик", year=2013)
    _ext(source, "g", "СпортсменKS Синтетик", gender="M")
    assert linking.autolink(org).linked == []
    assert [c.birth_year for c in linking.candidates(athlete, org)] == [2013]  # другой пол — не кандидат

    person = athlete.person
    person.middlename = "Тестовна"
    person.save()
    _ext(source, "m", "СпортсменKS Синтетик Пробовна")
    assert linking.autolink(org).linked == []  # другое отчество
    ExternalAthlete.objects.filter(external_id="m").update(full_name="СпортсменKS Синтетик Тестовна")
    assert len(linking.autolink(org).linked) == 1

    AthleteExternalLink.all_objects.all().delete()
    person.date_of_birth = None
    person.save()
    assert linking.autolink(org).linked == []  # без даты рождения — только подсказка


def test_yo_and_hyphen_normalized(world, source):
    org = world.orgs["KS"]
    with organization_context(org):
        athlete = _athlete("Петрова-Водкина", org, born=dt.date(2012, 5, 1))
    ext = _ext(source, "pv", "ПЁТРОВА-ВОДКИНА Синтетик", year=2012)
    assert (athlete.pk, ext.pk) in linking.autolink(org).linked


def test_linked_to_other_athlete_or_same_source_blocks(world, source):
    org, athlete, ext = _setup(world, source)
    other = world.data["KS"].former
    AthleteExternalLink.all_objects.create(organization=org, athlete=other, external_athlete=ext)
    assert linking.autolink(org).linked == []
    assert linking.candidates(athlete, org) == []  # связан с другим спортсменом — не предлагается

    AthleteExternalLink.all_objects.all().delete()
    second = _ext(source, "s-9", "Иной Человек")
    AthleteExternalLink.all_objects.create(organization=org, athlete=athlete, external_athlete=second)
    assert linking.autolink(org).linked == []  # у спортсмена клуба уже есть связь с этим источником


def test_club_twin_blocks(world, source):
    org, athlete, ext = _setup(world, source)
    with organization_context(org):
        _athlete("СпортсменKS", org)  # тёзка-ровесник в клубе
    assert linking.autolink(org).linked == []


def test_rejected_link_not_restored(world, source):
    org, athlete, ext = _setup(world, source)
    linking.autolink(org)
    manager = _user("m@example.test", org, "manager")

    linking.reject(athlete, ext, organization=org, actor=manager)

    assert not AthleteExternalLink.all_objects.exists()
    assert AthleteExternalLinkRejection.all_objects.filter(athlete=athlete, external_athlete=ext).exists()
    assert linking.autolink(org).linked == []
    assert linking.candidates(athlete, org) == []
    assert AuditLog.objects.filter(action="manage_external_unlink", actor=manager).exists()

    linking.link(athlete, ext, organization=org, actor=manager)  # вручную можно — отказ снимается
    assert not AthleteExternalLinkRejection.all_objects.exists()


def test_other_org_not_touched(world, source):
    _setup(world, source)
    ext_ot = _ext(source, "ot", "СпортсменOT Синтетик", team="")
    linking.autolink(world.orgs["KS"])
    assert not AthleteExternalLink.all_objects.filter(external_athlete=ext_ot).exists()
    result = linking.autolink_all()
    assert (world.data["OT"].athlete.pk, ext_ot.pk) in result[world.orgs["OT"].pk].linked


def test_command(world, source, capsys):
    _setup(world, source)
    call_command("link_federation_athletes", "--org", "ksclub", "--dry-run")
    assert "связей: 1" in capsys.readouterr().out
    assert not AthleteExternalLink.all_objects.exists()
    call_command("link_federation_athletes", "--org", "ksclub")
    assert AthleteExternalLink.all_objects.count() == 1


def test_inferred_absorb_keeps_rejection(world, source):
    from federations.inferred import absorb_inferred, inferred_key

    org = world.orgs["KS"]
    athlete = world.data["KS"].athlete
    inferred = ExternalAthlete.objects.create(
        source=source,
        external_id=inferred_key("СпортсменKS Синтетик", 2014),
        full_name="СпортсменKS Синтетик",
        birth_year=2014,
        is_inferred=True,
    )
    AthleteExternalLinkRejection.all_objects.create(organization=org, athlete=athlete, external_athlete=inferred)
    profile = _ext(source, "p-1", "СпортсменKS Синтетик")
    absorb_inferred(profile)
    assert AthleteExternalLinkRejection.all_objects.get().external_athlete_id == profile.pk


# --- API ---------------------------------------------------------------------------------------------------------


def test_api_candidates_link_reject(world, source):
    org, athlete, ext = _setup(world, source, team="Чужая команда")
    client = _client(_user("m@example.test", org, "manager"))
    base = f"/api/manage/v1/athletes/{athlete.pk}"

    data = client.get(f"{base}/external-candidates/").json()
    assert [c["external_athlete_id"] for c in data["candidates"]] == [ext.pk]

    card = client.post(f"{base}/external-links/", {"external_athlete_id": ext.pk}, content_type="application/json")
    assert card.status_code == 200
    assert card.json()["external"][0]["id"] == ext.pk and card.json()["external"][0]["auto"] is False

    card = client.post(f"{base}/external-links/{ext.pk}/reject/", content_type="application/json")
    assert card.status_code == 200 and card.json()["external"] == []
    assert client.get(f"{base}/external-candidates/").json()["candidates"] == []

    missing = client.post(f"{base}/external-links/", {"external_athlete_id": 999999}, content_type="application/json")
    assert missing.status_code == 400


def test_api_permissions_and_isolation(world, source):
    org, athlete, _ext_row = _setup(world, source)
    parent = _client(_user("p@example.test", org))
    assert parent.get(f"/api/manage/v1/athletes/{athlete.pk}/external-candidates/").status_code == 403
    other_manager = _client(_user("o@example.test", world.orgs["OT"], "manager"), host="OT")
    response = other_manager.get(f"/api/manage/v1/athletes/{athlete.pk}/external-candidates/")
    assert response.status_code == 404  # спортсмен другой организации


def test_api_club_protocol_names(world):
    org = world.orgs["KS"]
    client = _client(_user("m@example.test", org, "manager"))
    response = client.patch(
        "/api/manage/v1/club/",
        {"protocol_names": [" Синтетик  Спорт ", "синтетик спорт", "", "СШ Пробная"]},
        content_type="application/json",
    )
    assert response.status_code == 200
    assert response.json()["protocol_names"] == ["Синтетик Спорт", "СШ Пробная"]
    assert client.get("/api/manage/v1/club/").json()["protocol_names"] == ["Синтетик Спорт", "СШ Пробная"]
    assert linking.team_aliases(org) >= {"синтетик спорт", "сш пробная"}
    entry = AuditLog.objects.get(action="manage_club_protocol_names")
    assert entry.payload == {}


def test_task_after_sync(world, source, monkeypatch):
    from types import SimpleNamespace

    from federations import tasks
    from federations.models import SyncRun

    org, athlete, ext = _setup(world, source)
    queued = []
    monkeypatch.setattr(tasks.autolink_task, "delay", lambda: queued.append(1))
    for status, expected in ((SyncRun.Status.SUCCESS, 1), (SyncRun.Status.FAILED, 1)):
        monkeypatch.setattr(
            tasks.sync, "execute_run", lambda _pk, s=status: SimpleNamespace(status=s, Status=SyncRun.Status)
        )
        tasks.sync_run_task(1)
        assert len(queued) == expected

    tasks.autolink_task()
    assert AthleteExternalLink.all_objects.filter(athlete=athlete, external_athlete=ext).exists()
