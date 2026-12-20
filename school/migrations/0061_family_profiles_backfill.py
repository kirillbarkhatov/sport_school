"""BL-73: одна модель семьи — профиль спортсмена в семье есть у каждого спортсмена-члена семьи, член семьи —
у каждого профиля. Раньше профили дописывались при открытии страницы семьи. Только данные; обратная — noop
(созданные записи — валидное состояние)."""

from decimal import Decimal

from django.db import migrations


def forwards(apps, schema_editor):
    Athlete = apps.get_model("school", "Athlete")
    FamilyMember = apps.get_model("school", "FamilyMember")
    FamilyAthleteProfile = apps.get_model("school", "FamilyAthleteProfile")

    athlete_by_person = dict(Athlete._base_manager.values_list("person_id", "id"))
    existing = set(FamilyAthleteProfile._base_manager.values_list("family_id", "athlete_id"))
    members = FamilyMember._base_manager.exclude(person_id=None).values_list(
        "family_id", "person_id", "organization_id"
    )
    for family_id, person_id, organization_id in members:
        athlete_id = athlete_by_person.get(person_id)
        if athlete_id and (family_id, athlete_id) not in existing:
            FamilyAthleteProfile._base_manager.create(
                family_id=family_id,
                athlete_id=athlete_id,
                organization_id=organization_id,
                monthly_fee=Decimal("0.00"),
                discount_type="none",
                discount_value=Decimal("0.00"),
            )
            existing.add((family_id, athlete_id))

    member_pairs = set(FamilyMember._base_manager.exclude(person_id=None).values_list("family_id", "person_id"))
    profiles = FamilyAthleteProfile._base_manager.values_list(
        "family_id", "athlete__person_id", "athlete__person__gender", "organization_id"
    )
    for family_id, person_id, gender, organization_id in profiles:
        if (family_id, person_id) not in member_pairs:
            FamilyMember._base_manager.create(
                family_id=family_id,
                person_id=person_id,
                relation="daughter" if gender == "female" else "son",
                organization_id=organization_id,
            )
            member_pairs.add((family_id, person_id))


class Migration(migrations.Migration):
    dependencies = [("school", "0060_athlete_external_link")]

    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
