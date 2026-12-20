"""Отчёт по данным людей для менеджера (BL-71, BL-75): только номера карточек и счётчики, без ФИО и контактов.

python manage.py people_report --org ksclub
"""

from django.core.management.base import BaseCommand, CommandError

from organizations.context import organization_context
from organizations.models import Organization


class Command(BaseCommand):
    help = "Спортсмены без даты рождения, спортсмены клуба без периода, дубли Telegram ID — номера карточек"

    def add_arguments(self, parser):
        parser.add_argument("--org", required=True, help="slug организации")

    def handle(self, *args, **options):
        from school import clubs
        from school.models import Athlete, Person

        organization = Organization.objects.filter(slug=options["org"]).first()
        if organization is None:
            raise CommandError("Организация не найдена")
        with organization_context(organization):
            no_birth = list(
                Athlete.objects.filter(person__date_of_birth__isnull=True).order_by("pk").values_list("pk", flat=True)
            )
            club_ids = {c.pk for c in clubs.organization_clubs(organization)}
            without_period = list(
                Athlete.objects.filter(person__club_id__in=club_ids)
                .exclude(club_memberships__isnull=False)
                .order_by("pk")
                .values_list("pk", flat=True)
            )
            external = Person.objects.filter(is_external=True).count()
        self.stdout.write(f"Спортсмены без даты рождения: {len(no_birth)} — карточки {_ids(no_birth)}")
        self.stdout.write(
            f"Спортсмены клуба без периода в клубе: {len(without_period)} — карточки {_ids(without_period)}"
        )
        self.stdout.write(f"«Внешние» люди из старых протоколов: {external}")


def _ids(values: list[int]) -> str:
    return ", ".join(str(v) for v in values[:200]) or "—"
