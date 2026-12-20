"""BL-74 (D28): единое слияние переносит все связи — доступ во второй организации, приглашения, участников чатов,
заявки на изменения, связи с федерацией, периоды, группы; Telegram ID переходит без конфликта; журнал;
dry-run ничего не пишет. Данные синтетические."""

import datetime as dt

import pytest
from django.utils import timezone

from access.models import RepresentativeInvitation
from bot.models import TelegramChat, TelegramParticipant
from cabinet.models import DataChangeRequest
from federations.models import ExternalAthlete, FedSource
from members.models import (
    PersonDedupJob,
    PersonDuplicateCluster,
    PersonDuplicateItem,
    PersonMergeLog,
    PersonMergeRedirect,
)
from members.services.dedup import apply_cluster_merge
from organizations.context import organization_context
from organizations.models import AuditLog, Membership, Organization
from people import services as people
from people.merge import MergeError, merge_people
from school.models import (
    AthleteExternalLink,
    Club,
    ClubMembership,
    Family,
    FamilyAthleteProfile,
    FamilyMember,
    Group,
)
from users.models import User, UserPersonLink

pytestmark = pytest.mark.django_db
BORN = dt.date(2012, 2, 2)


def _pair(**drop_kw):
    keep = people.create_person(source="t", surname="Слиянов", name="Ян", gender="male", date_of_birth=BORN)
    drop = people.create_person(source="t", surname="Слиянов", name="Ян", gender="male", date_of_birth=BORN, **drop_kw)
    return keep, drop


def test_d28_second_org_access_and_invitation_survive_merge(settings):
    other = Organization.objects.create(slug="mergeother", name="Другой клуб")
    with organization_context(other):
        keep, drop = _pair()
        user = User.objects.create(email="merge-user@example.test", is_approved=True)
        Membership.objects.create(user=user, organization=other, status=Membership.Status.ACTIVE, person=drop)
        invitation = RepresentativeInvitation.objects.create(
            person=drop, token_hash="h" * 64, expires_at=timezone.now() + dt.timedelta(days=7)
        )
        UserPersonLink.objects.update_or_create(user=user, defaults={"suggested_person": drop})

        merge_people(keep, drop)

        assert Membership.objects.get(user=user, organization=other).person == keep
        invitation.refresh_from_db()
        assert invitation.person == keep
        assert UserPersonLink.objects.get(user=user).suggested_person == keep


def test_telegram_id_moves_to_keep_without_conflict():
    keep, drop = _pair(telegram_id=700000901, phone="+79000000031")
    merge_people(keep, drop)
    keep.refresh_from_db()
    drop.refresh_from_db()
    assert keep.telegram_id == 700000901 and keep.phone == "+79000000031"
    assert drop.telegram_id is None and drop.phone is None
    assert people.find_person(telegram_id=700000901).person == keep


def test_all_athlete_links_move_and_conflicts_resolved():
    keep, drop = _pair()
    ka, da = people.ensure_role(keep, "athlete"), people.ensure_role(drop, "athlete")
    club = Club.objects.create(name="Клуб слияния")
    ClubMembership.objects.create(athlete=ka, club=club, date_from=dt.date(2024, 9, 1))
    ClubMembership.objects.create(athlete=da, club=club, date_from=dt.date(2025, 9, 1))
    family = Family.objects.create(family_name="Слияновы")
    FamilyMember.objects.create(family=family, person=keep, relation="son")
    FamilyMember.objects.create(family=family, person=drop, relation="son")
    FamilyAthleteProfile.objects.get_or_create(family=family, athlete=ka)
    FamilyAthleteProfile.objects.get_or_create(family=family, athlete=da)
    group = Group.objects.create(name="Группа слияния")
    group.athletes.add(da)
    source = FedSource.objects.get(code="fgsspb")
    external = ExternalAthlete.objects.create(source=source, external_id="m1", full_name="Слиянов Ян", birth_year=2012)
    AthleteExternalLink.objects.create(athlete=ka, external_athlete=external)
    AthleteExternalLink.objects.create(athlete=da, external_athlete=external)
    chat = TelegramChat.objects.create(chat_id=-100900, title="Чат")
    participant = TelegramParticipant.objects.create(chat=chat, user_id=700000902, linked_person=drop)
    change = DataChangeRequest.objects.create(person=drop, athlete=da, changes={})

    report = merge_people(keep, drop, actor=None)

    open_periods = ClubMembership.objects.filter(athlete=ka, season_to="", date_to__isnull=True)
    assert open_periods.count() == 1 and open_periods.get().date_from == dt.date(2024, 9, 1)
    assert ClubMembership.objects.filter(athlete=ka).count() == 2
    assert FamilyMember.objects.filter(family=family).count() == 1
    assert FamilyAthleteProfile.objects.filter(family=family).count() == 1
    assert list(group.athletes.all()) == [ka]
    assert AthleteExternalLink.objects.filter(external_athlete=external).count() == 1
    participant.refresh_from_db()
    change.refresh_from_db()
    assert participant.linked_person == keep and change.person == keep and change.athlete == ka
    assert PersonMergeRedirect.objects.get(source_person=drop).target_person == keep
    assert PersonMergeLog.objects.get(master_person=keep).merged_person_ids == [drop.pk]
    entry = AuditLog.objects.get(action="person_merge", target_id=str(keep.pk))
    assert entry.payload["moved"] == dict(report.moved) and "Слиянов" not in str(entry.payload)


def test_dry_run_writes_nothing():
    keep, drop = _pair(telegram_id=700000903)
    report = merge_people(keep, drop, dry_run=True)
    drop.refresh_from_db()
    assert report.dry_run and drop.telegram_id == 700000903
    assert not PersonMergeRedirect.objects.exists() and not AuditLog.objects.filter(action="person_merge").exists()


def test_merged_person_cannot_be_merged_again_and_is_not_found():
    keep, drop = _pair()
    merge_people(keep, drop)
    third = people.create_person(source="t", surname="Третий", name="Ян", gender="male")
    with pytest.raises(MergeError):
        merge_people(third, drop)
    assert people.find_person(surname="Слиянов", name="Ян", born=BORN).person == keep


def test_dedup_cluster_merge_uses_single_merge():
    keep, drop = _pair(telegram_id=700000904)
    user = User.objects.create(email="dedup@example.test", person=drop)
    job = PersonDedupJob.objects.create()
    cluster = PersonDuplicateCluster.objects.create(job=job)
    PersonDuplicateItem.objects.create(cluster=cluster, person=keep, is_suggested_master=True)
    PersonDuplicateItem.objects.create(cluster=cluster, person=drop)

    log = apply_cluster_merge(cluster, keep.pk)

    user.refresh_from_db()
    keep.refresh_from_db()
    assert user.person == keep and keep.telegram_id == 700000904
    assert log.merged_person_ids == [drop.pk] and PersonMergeLog.objects.count() == 1
    cluster.refresh_from_db()
    assert cluster.status == PersonDuplicateCluster.STATUS_MERGED


def test_contact_conflicts_mark_unsafe_pairs():
    from people.merge import contact_conflicts

    keep, drop = _pair(phone="+79000000041")
    assert contact_conflicts(keep, drop) == []
    keep.phone = "8 900 000 00 42"
    assert contact_conflicts(keep, drop) == ["phone"]
