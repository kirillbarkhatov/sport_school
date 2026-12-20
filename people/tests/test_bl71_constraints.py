"""BL-71: нормализация контактов, уникальный Telegram ID в организации, миграции данных и проверка дублей,
дата рождения у нового спортсмена, `Person.club` только из периода. Данные синтетические."""

import importlib
import io

import pytest
from django.apps import apps as django_apps
from django.core.management import call_command
from django.db import connection

from people.services import create_person, ensure_role
from school.models import Family, FamilyMember, Person

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize(
    ("raw", "telegram", "telegram_id"),
    [
        ("https://t.me/Synthetic_Nick", "synthetic_nick", None),
        ("@Synthetic_Nick", "synthetic_nick", None),
        ("synthetic_nick", "synthetic_nick", None),
        ("tg://user?id=700000801", None, 700000801),
    ],
)
def test_telegram_is_stored_as_lowercase_nick(raw, telegram, telegram_id):
    person = create_person(source="t", surname="Ников", name="Ян", gender="male", telegram=raw)
    person.refresh_from_db()
    assert person.telegram == telegram and person.telegram_id == telegram_id
    if telegram:
        assert person.telegram_url == f"https://t.me/{telegram}"


def test_phone_is_normalized():
    person = create_person(source="t", surname="Звонков", name="Ян", gender="male", phone="8 (900) 000-00-21")
    person.refresh_from_db()
    assert person.phone == "+79000000021"


def _raw_update(person, **fields):
    Person.all_objects.filter(pk=person.pk).update(**fields)  # как старые данные: мимо save()


def _migration(name):
    return importlib.import_module(f"school.migrations.{name}")


def test_contacts_migration_forwards_and_backwards():
    person = create_person(source="t", surname="Старов", name="Ян", gender="male", comment="мама")
    family = Family.objects.create(family_name="Старовы")
    FamilyMember.objects.create(family=family, person=person, relation="mother")
    keep = create_person(
        source="t", surname="Комментов", name="Ян", gender="male", comment="мама Яна, звонить вечером"
    )
    _raw_update(person, telegram="https://t.me/Old_Nick", phone="8 900 000 00 22")
    _raw_update(keep, telegram="tg://user?id=700000802")
    migration = _migration("0062_person_contacts_normalize")
    migration.forwards(django_apps, None)
    person.refresh_from_db()
    keep.refresh_from_db()
    assert (person.telegram, person.phone, person.comment) == ("old_nick", "+79000000022", "")
    assert keep.telegram is None and keep.telegram_id == 700000802 and keep.comment.startswith("мама Яна")
    migration.backwards(django_apps, None)
    person.refresh_from_db()
    assert person.telegram == "https://t.me/old_nick"


def test_unique_migration_fails_with_message_on_duplicates():
    a = create_person(source="t", surname="Дубль", name="Один", gender="male", telegram_id=700000803)
    b = create_person(source="t", surname="Дубль", name="Два", gender="male")
    with connection.cursor() as cursor:  # снять ограничение, чтобы воспроизвести старые данные
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cursor.execute("DROP INDEX person_unique_org_telegram_id")
    try:
        _raw_update(b, telegram_id=700000803)
        with pytest.raises(RuntimeError, match="объедините карточки"):
            _migration("0063_person_unique_org_telegram_id").check_duplicates(django_apps, None)
        assert Person.objects.filter(pk__in=[a.pk, b.pk]).count() == 2  # ничего не удалено
        _raw_update(b, telegram_id=None)
        _migration("0063_person_unique_org_telegram_id").check_duplicates(django_apps, None)
    finally:
        _raw_update(b, telegram_id=None)
        with connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
            cursor.execute(
                "CREATE UNIQUE INDEX person_unique_org_telegram_id ON school_person (organization_id, telegram_id) "
                "WHERE telegram_id IS NOT NULL"
            )


def test_person_form_club_is_read_only():
    from school.forms import PersonForm

    assert PersonForm().fields["club"].disabled is True


def test_people_report_prints_only_ids():
    athlete = ensure_role(create_person(source="t", surname="Бездатов", name="Ян", gender="male"), "athlete")
    out = io.StringIO()
    call_command("people_report", "--org", "ksclub", stdout=out)
    text = out.getvalue()
    assert str(athlete.pk) in text and "Бездатов" not in text
