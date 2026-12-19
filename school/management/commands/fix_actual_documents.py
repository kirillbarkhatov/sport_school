"""BL-62 (D25): назначить действующие документы там, где файл есть, а действующего нет. Сначала --dry-run.

    python manage.py fix_actual_documents --org <slug> [--dry-run]

В выводе только числа по типам: нет действующего, назначено, только истёкшие (не назначаются).
"""

from django.core.management.base import BaseCommand, CommandError

from organizations.context import organization_context
from organizations.models import Organization
from school.document_actual import fix_actual_documents


class Command(BaseCommand):
    help = "Действующий документ там, где файл есть, а действующего нет (BL-62, D25)"

    def add_arguments(self, parser):
        parser.add_argument("--org", required=True)
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, org, dry_run, **options):
        organization = Organization.objects.filter(slug=org).first()
        if organization is None:
            raise CommandError("Организация не найдена")
        with organization_context(organization):
            result = fix_actual_documents(dry_run=dry_run)
        self.stdout.write("Действующие документы" + (" (dry-run, ничего не записано)" if dry_run else "") + ":")
        for key in sorted(result.counts):
            self.stdout.write(f"  {key}: {result.counts[key]}")
        if not result.counts:
            self.stdout.write("  нечего исправлять")
