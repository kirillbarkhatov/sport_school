# ruff: noqa: F811 — фикстура world импортируется из test_cabinet_api
"""BL-38: напоминания о сроках справок и страховок — пороги 30/7/0, только открытый Кабинет, один раз,
без фамилии, staging и чужая организация — без отправки. Данные синтетические."""

import datetime as dt
from unittest import mock

import pytest
from django.utils import timezone

from access import services as access_services
from cabinet import reminders
from cabinet.models import DocumentReminder
from consents import services as consents
from organizations.context import organization_context
from school.models import AthleteDocument, DocumentType

from .test_cabinet_api import _publish, world  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture
def bot(settings):
    settings.STAGING_MODE = False
    with mock.patch("cabinet.reminders.Bot") as patched:
        patched.return_value.send_message = mock.AsyncMock()
        yield patched.return_value.send_message


def _ready(world, tag="KS"):
    d = world.data[tag]
    access_services.accept_invitation(d.token, d.user)
    text = consents.current_text(world.orgs[tag]) or _publish(world.orgs[tag])
    consents.give_consent(d.user, world.orgs[tag], text_id=text.pk, text_sha256=text.sha256, personal_data=True)
    return d


def _set_until(world, days, tag="KS"):
    with organization_context(world.orgs[tag]):
        link = AthleteDocument.objects.get(athlete=world.data[tag].athlete, doc_type=DocumentType.MED_CERT)
        link.valid_until = timezone.localdate() + dt.timedelta(days=days)
        link.save(update_fields=["valid_until"])
    return link


def _send(world, tag="KS"):
    with organization_context(world.orgs[tag]):
        return reminders.send_due()


def test_reminder_sent_once_without_surname(world, bot):
    d = _ready(world)
    link = _set_until(world, 7)
    assert _send(world) == 1
    kwargs = bot.call_args.kwargs
    assert kwargs["chat_id"] == d.user.tg_id
    assert "Медицинская справка" in kwargs["text"] and f"{link.valid_until:%d.%m.%Y}" in kwargs["text"]
    assert d.child.surname not in kwargs["text"]
    assert _send(world) == 0  # повтор в тот же день — без сообщения
    with organization_context(world.orgs["KS"]):
        assert DocumentReminder.objects.filter(athlete_document=link, days_before=7).count() == 1


@pytest.mark.parametrize("days,expected", [(30, 1), (0, 1), (10, 0), (-1, 0)])
def test_thresholds(world, bot, days, expected):
    _ready(world)
    _set_until(world, days)
    assert _send(world) == expected


def test_no_reminder_without_open_cabinet(world, bot):
    access_services.accept_invitation(world.data["KS"].token, world.data["KS"].user)  # доступ есть, согласия нет
    _set_until(world, 7)
    assert _send(world) == 0
    bot.assert_not_called()


def test_other_organization_is_not_touched(world, bot):
    _ready(world, "OT")
    _set_until(world, 7, "OT")
    assert _send(world, "KS") == 0
    assert _send(world, "OT") == 1


def test_staging_sends_nothing(world, bot, settings):
    settings.STAGING_MODE = True
    _ready(world)
    _set_until(world, 7)
    assert _send(world) == 0
    bot.assert_not_called()


def test_no_reminder_for_former_club_member(world, bot):
    """BL-56: напоминания — только по действующему составу клуба (открытый период)."""
    from school import clubs

    _ready(world)
    _set_until(world, 7)
    with organization_context(world.orgs["KS"]):
        clubs.close_period(clubs.open_membership(world.data["KS"].athlete), season_to="2025-2026")
    assert _send(world) == 0
    bot.assert_not_called()
