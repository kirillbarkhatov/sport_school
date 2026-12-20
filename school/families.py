"""Профиль спортсмена в семье создаётся вместе с членом семьи (BL-73), а не при открытии страницы.

Сигналы на `FamilyMember` и `Athlete` вызывают `ensure_profile` сразу после фиксации транзакции, в которой
записан член семьи или роль спортсмена, — какой бы путь их ни создал. После фиксации — чтобы путь, который
сам создаёт профиль в той же транзакции, не получил конфликт уникальности; `get_or_create` идемпотентен."""

from __future__ import annotations

from decimal import Decimal

from django.db import transaction
from django.db.models.signals import post_save
from django.dispatch import receiver


def ensure_profile(family, athlete):
    from school.models import DiscountType, FamilyAthleteProfile

    profile, _ = FamilyAthleteProfile.objects.get_or_create(
        family=family,
        athlete=athlete,
        defaults={
            "monthly_fee": Decimal("0.00"),
            "discount_type": DiscountType.NONE,
            "discount_value": Decimal("0.00"),
        },
    )
    return profile


def ensure_profile_ids(family_id: int, athlete) -> None:
    from school.models import Family

    family = Family.all_objects.filter(pk=family_id).first()
    if family is not None:
        from organizations.context import organization_context

        with organization_context(family.organization):
            ensure_profile(family, athlete)


def connect() -> None:
    from school.models import Athlete, FamilyMember

    @receiver(post_save, sender=FamilyMember, dispatch_uid="bl73_member_profile", weak=False)
    def _member_saved(sender, instance, raw=False, **kwargs):
        if raw or not instance.person_id or not instance.family_id:
            return
        family_id, person_id = instance.family_id, instance.person_id

        def run():
            athlete = Athlete.objects.filter(person_id=person_id).first()
            if athlete is not None:
                ensure_profile_ids(family_id, athlete)

        transaction.on_commit(run)

    @receiver(post_save, sender=Athlete, dispatch_uid="bl73_athlete_profile", weak=False)
    def _athlete_saved(sender, instance, created=False, raw=False, **kwargs):
        if raw or not created:
            return
        athlete_id, person_id = instance.pk, instance.person_id

        def run():
            athlete = Athlete.objects.filter(pk=athlete_id).first()
            if athlete is None:
                return
            for family_id in FamilyMember.objects.filter(person_id=person_id).values_list("family_id", flat=True):
                ensure_profile_ids(family_id, athlete)

        transaction.on_commit(run)
