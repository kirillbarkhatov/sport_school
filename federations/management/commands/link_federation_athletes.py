"""BL-77: связать спортсменов клуба со спортсменами федераций при точном совпадении (разово для существующих)."""

from django.core.management.base import BaseCommand, CommandError

from federations import linking


class Command(BaseCommand):
    help = "Автосвязь спортсменов клуба со спортсменами федераций (только точное совпадение)."

    def add_arguments(self, parser):
        parser.add_argument("--org", required=True, help="slug организации")
        parser.add_argument("--dry-run", action="store_true", help="только показать, сколько связей появится")

    def handle(self, *args, org, dry_run, **options):
        from organizations.models import Organization

        organization = Organization.objects.filter(slug=org).first()
        if organization is None:
            raise CommandError(f"Организация {org!r} не найдена")
        result = linking.autolink(organization, dry_run=dry_run)
        prefix = "[пробный прогон] " if dry_run else ""
        self.stdout.write(f"{prefix}проверено спортсменов: {result.checked}, связей: {len(result.linked)}")
        for athlete_id, external_id in result.linked:
            self.stdout.write(f"  athlete={athlete_id} external={external_id}")
