"""Помощники тестов API кабинета менеджера (данные синтетические)."""

import datetime as dt

from django.test import Client

from organizations.models import Membership, OrgRole, RoleAssignment
from school.models import Athlete, Person
from tests.factories import make_member
from users.models import User

HOSTS = {"KS": "ksclub.ru", "OT": "other.example"}


def _athlete(surname, org, *, member=True, born=dt.date(2014, 2, 3)):
    athlete = Athlete.objects.create(
        person=Person.objects.create(surname=surname, name="Синтетик", date_of_birth=born, gender="female")
    )
    if member:
        make_member(athlete, org)
    return athlete


def _user(email, org, role=None, *, superuser=False):
    user = User.objects.create(email=email, is_approved=True, is_superuser=superuser, is_staff=superuser)
    membership, _ = Membership.objects.get_or_create(
        user=user, organization=org, defaults={"status": Membership.Status.ACTIVE}
    )
    if role:
        RoleAssignment.objects.get_or_create(membership=membership, role=OrgRole.objects.get(code=role))
    return user


def _client(user, host="KS"):
    client = Client(HTTP_HOST=HOSTS[host])
    if user is not None:
        client.force_login(user)
    return client
