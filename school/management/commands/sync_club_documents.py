"""BL-51: сверка документов состава с таблицей клуба. Сначала --dry-run: в выводе только числа.

    python manage.py sync_club_documents --org <slug> --source <таблица.xlsx> --rows 3-44 [--dry-run] \
        [--report .local/<файл>.json]
"""

import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from organizations.context import organization_context
from organizations.models import Organization
from school import document_sync, roster_sync

from .sync_club_roster import parse_rows


class Command(BaseCommand):
    help = "Сверка документов состава с таблицей клуба: сроки, наличие, привязка файлов (BL-51)"

    def add_arguments(self, parser):
        parser.add_argument("--org", required=True)
        parser.add_argument("--source", required=True)
        parser.add_argument("--rows", required=True)
        parser.add_argument("--dry-run", action="store_true")
        parser.add_argument("--report", help="JSON со списком (с именами) — только вне репозитория")

    def handle(self, *args, org, source, rows, dry_run, report, **options):
        organization = Organization.objects.filter(slug=org).first()
        if organization is None:
            raise CommandError("Организация не найдена")
        path = Path(source)
        if not path.is_file():
            raise CommandError("Файл таблицы не найден")
        first, last = parse_rows(rows)
        with organization_context(organization):
            roster = roster_sync.read_roster(path, first, last)
            result = document_sync.sync_documents(organization, roster, dry_run=dry_run)
        self.stdout.write("Документы" + (" (dry-run, ничего не записано)" if dry_run else "") + ":")
        for key in sorted(result.counts):
            self.stdout.write(f"  {key}: {result.counts[key]}")
        if report:
            Path(report).write_text(
                json.dumps(result.rows, ensure_ascii=False, indent=1, default=str), encoding="utf-8"
            )
            self.stdout.write(f"Список: {report}")
