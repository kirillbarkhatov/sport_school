"""BL-41: импорт папки документов клуба. Сначала всегда --dry-run: отчёт — только числа, без имён и путей.

    python manage.py import_club_documents --org <slug> --source <папка> --dry-run
    python manage.py import_club_documents --org <slug> --source <папка>

Запуск на проде — только после «да» владельца по отчёту --dry-run.
"""

from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from organizations.context import organization_context
from organizations.models import AuditLog, Organization
from school import club_import


class Command(BaseCommand):
    help = "Импорт папки документов клуба: тип по имени файла, спортсмен по ФИО, без AI-анализа (BL-41)"

    def add_arguments(self, parser):
        parser.add_argument("--org", required=True, help="slug организации")
        parser.add_argument("--source", required=True, help="папка с файлами (архив — подпапка «архив»)")
        parser.add_argument("--dry-run", action="store_true", help="только посчитать, ничего не записывать")

    def handle(self, *args, org, source, dry_run, **options):
        organization = Organization.objects.filter(slug=org).first()
        if organization is None:
            raise CommandError("Организация не найдена")
        folder = Path(source)
        if not folder.is_dir():
            raise CommandError("Папка не найдена")
        with organization_context(organization):
            plan = club_import.build_plan(folder)
            counts = plan.counts()
            self._print("План" + (" (dry-run, ничего не записано)" if dry_run else ""), counts)
            if dry_run:
                return
            result = club_import.apply_plan(plan)
            AuditLog.objects.create(
                organization=organization,
                action="club_documents_import",
                target_type="documents",
                payload={"plan": counts, "result": vars(result)},
            )
            self._print("Готово", vars(result))

    def _print(self, title, data):
        self.stdout.write(title + ":")
        for key, value in data.items():
            self.stdout.write(f"  {key}: {value}")
