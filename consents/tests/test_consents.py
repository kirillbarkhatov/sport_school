"""BL-48, BL-50: версии текста, согласие и его объём, отзыв, журнал, отчёт по распространению. Данные синтетические."""

import pytest
from django.core.management import CommandError, call_command
from django.db import IntegrityError

from consents import services
from consents.models import Consent, ConsentText, text_sha256
from organizations.context import organization_context
from organizations.models import AuditLog, Organization
from school.models import Athlete, Family, FamilyAthleteProfile, FamilyMember, Person
from users.models import User

pytestmark = pytest.mark.django_db

SYNTHETIC_TEXT = "Синтетический текст согласия для тестов. Версия {}."


@pytest.fixture
def ks():
    return Organization.objects.get(slug="ksclub")


@pytest.fixture
def other():
    return Organization.objects.create(slug="otherclub", name="Другой клуб")


@pytest.fixture
def user():
    return User.objects.create(email="9001@autogen.local", tg_id=9001)


def _publish(org, version="1"):
    return services.publish_text(org, version=version, body=SYNTHETIC_TEXT.format(version))


def _give(user, org, text, **flags):
    return services.give_consent(
        user,
        org,
        text_id=text.pk,
        text_sha256=text.sha256,
        personal_data=flags.pop("personal_data", True),
        tg_id=user.tg_id,
        tg_auth_date=1_800_000_000,
        init_data_hash="a" * 64,
        **flags,
    )


def test_no_text_means_cabinet_closed(ks, user):
    assert services.scope_for(user, ks).state == "no_text"
    with pytest.raises(services.ConsentError, match="не утверждён"):
        services.give_consent(user, ks, text_id=1, text_sha256="x", personal_data=True)


def test_consent_required_then_given_with_scope(ks, user):
    text = _publish(ks)
    assert text.sha256 == text_sha256(text.body)
    scope = services.scope_for(user, ks)
    assert scope.state == "required" and not scope.children_data

    consent = _give(user, ks, text, health=False, distribution=True)
    scope = services.scope_for(user, ks)
    assert scope.state == "given" and scope.children_data
    assert not scope.health_files  # без «здоровья» — только сроки справок
    assert scope.distribution and not scope.photo
    assert consent.text_version == "1" and consent.text_sha256 == text.sha256
    assert consent.tg_id == 9001 and consent.tg_auth_date and consent.init_data_hash == "a" * 64
    entry = AuditLog.objects.get(action="consent_given")
    assert entry.payload["version"] == "1" and entry.payload["distribution"] is True


def test_personal_data_is_mandatory(ks, user):
    text = _publish(ks)
    with pytest.raises(services.ConsentError):
        _give(user, ks, text, personal_data=False)
    with organization_context(ks), pytest.raises(IntegrityError):
        Consent.objects.create(user=user, text=text, text_version="1", text_sha256=text.sha256, personal_data=False)


def test_stale_screen_cannot_consent_to_new_text(ks, user):
    old = _publish(ks, "1")
    _publish(ks, "2")
    with pytest.raises(services.ConsentError, match="изменился"):
        _give(user, ks, old)


def test_new_version_requires_new_consent(ks, user):
    first = _publish(ks, "1")
    _give(user, ks, first, health=True)
    assert services.scope_for(user, ks).health_files
    second = _publish(ks, "2")
    assert services.scope_for(user, ks).state == "required"
    _give(user, ks, second)
    assert services.scope_for(user, ks).state == "given"
    assert ConsentText.all_objects.filter(organization=ks, is_published=True).get() == second


def test_revoke_closes_immediately_and_journal_kept(ks, user):
    text = _publish(ks)
    _give(user, ks, text, health=True)
    _give(user, ks, text, health=True, photo=True)  # повторное — заменяет прежнее
    assert Consent.all_objects.filter(user=user, revoked_at=None).count() == 1
    assert services.revoke_consent(user, ks) == 1
    assert services.scope_for(user, ks).state == "required"
    assert Consent.all_objects.filter(user=user).count() == 2  # журнал не удаляется
    assert AuditLog.objects.filter(action="consent_revoked").exists()


def test_organizations_isolated(ks, other, user):
    text = _publish(ks)
    _give(user, ks, text)
    assert services.scope_for(user, ks).state == "given"
    assert services.scope_for(user, other).state == "no_text"
    other_text = _publish(other)
    assert services.scope_for(user, other).state == "required"
    with pytest.raises(services.ConsentError):
        _give(user, other, text)  # текст чужой организации
    _give(user, other, other_text)
    services.revoke_consent(user, other)
    assert services.scope_for(user, ks).state == "given"  # отзыв в одной не трогает другую


def test_published_text_unique_per_org(ks):
    _publish(ks, "1")
    with organization_context(ks), pytest.raises(IntegrityError):
        ConsentText.objects.create(version="x", body="y", is_published=True)


def test_distribution_report_counts_only(ks, capsys):
    text = _publish(ks)
    base = services.distribution_report(ks)
    with organization_context(ks):
        parents, athletes = [], []
        for i in range(3):
            parent = Person.objects.create(surname=f"Родитель{i}", name="Тест")
            child = Person.objects.create(surname=f"Ребёнок{i}", name="Тест")
            athlete = Athlete.objects.create(person=child)
            family = Family.objects.create(family_name=f"Семья{i}", contact_person=parent)
            FamilyMember.objects.create(family=family, person=parent, relation="father")
            FamilyAthleteProfile.objects.create(family=family, athlete=athlete)
            parents.append(parent)
            athletes.append(athlete)
    users = []
    for i, parent in enumerate(parents[:2]):
        u = User.objects.create(email=f"{100 + i}@autogen.local", tg_id=100 + i, person=parent)
        users.append(u)
    _give(users[0], ks, text, distribution=True)
    _give(users[1], ks, text, distribution=False)

    report = services.distribution_report(ks)
    assert report.athletes == base.athletes + 3
    assert report.with_distribution == base.with_distribution + 1
    assert report.without_distribution == base.without_distribution + 2
    assert report.without_consent == base.without_consent + 1

    call_command("consent_report", "--org", "ksclub")
    out = capsys.readouterr().out
    assert f"Без согласия на распространение: {base.without_distribution + 2}" in out
    assert "Ребёнок" not in out and "Родитель" not in out


def test_load_consent_text_command(ks, tmp_path, capsys):
    path = tmp_path / "consent.txt"
    path.write_text(SYNTHETIC_TEXT.format("A"), encoding="utf-8")
    call_command("load_consent_text", "--org", "ksclub", "--text-version", "A", "--file", str(path), "--dry-run")
    assert not ConsentText.all_objects.exists()
    call_command("load_consent_text", "--org", "ksclub", "--text-version", "A", "--file", str(path))
    assert services.current_text(ks).version == "A"
    with pytest.raises(CommandError, match="уже есть"):
        call_command("load_consent_text", "--org", "ksclub", "--text-version", "A", "--file", str(path))


def test_admin_draft_publish(ks):
    with organization_context(ks):
        draft = ConsentText.objects.create(version="draft", body="Черновик")
    assert services.current_text(ks) is None
    services.publish_draft(draft)
    assert services.current_text(ks) == draft
