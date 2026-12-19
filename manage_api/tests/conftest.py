"""Общие данные тестов API кабинета менеджера: две организации, у каждой спортсмен в составе и бывший."""

from types import SimpleNamespace

import pytest
from django.core.cache import cache

from organizations.context import organization_context
from organizations.models import Organization, OrgDomain
from school import clubs, seasons

from .helpers import HOSTS, _athlete


@pytest.fixture
def world(settings):
    settings.ALLOWED_HOSTS = ["*"]
    settings.ORGS_ENFORCE_SCOPING = True
    settings.ORGS_ROLES_SOURCE = "memberships"
    settings.SITE_STAFF_ONLY = True
    cache.clear()
    ks = Organization.objects.get(slug="ksclub")
    other = Organization.objects.create(slug="otherclub", name="Другой клуб")
    OrgDomain.objects.create(organization=other, host=HOSTS["OT"])
    data = {}
    for org, tag in ((ks, "KS"), (other, "OT")):
        with organization_context(org):
            athlete = _athlete(f"Спортсмен{tag}", org)
            former = _athlete(f"Бывший{tag}", org)
            clubs.close_period(clubs.open_membership(former), season_to=seasons.shift(seasons.current_season(), -1))
            data[tag] = SimpleNamespace(athlete=athlete, former=former)
    yield SimpleNamespace(orgs={"KS": ks, "OT": other}, data=data)
    cache.clear()
