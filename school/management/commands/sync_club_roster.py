"""BL-56: состав клуба по таблице клуба на сезон. Сначала --dry-run: в выводе только числа.

    python manage.py sync_club_roster --org <slug> --source <таблица.xlsx> --rows 3-44 \
        [--application <заявка.docx>] [--dry-run] [--report .local/<файл>.json]

Список с именами пишется только в файл --report (держать вне репозитория, удалить после проверки).
"""

import json
import re
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from organizations.context import organization_context
from organizations.models import Organization
from school import roster_sync


def parse_rows(value: str) -> tuple[int, int]:
    match = re.fullmatch(r"(\d+)-(\d+)", value or "")
    if not match or int(match.group(1)) > int(match.group(2)):
        raise CommandError("--rows в виде 3-44")
    return int(match.group(1)), int(match.group(2))


class Command(BaseCommand):
    help = "Актуализация состава клуба по таблице клуба на сезон (BL-56)"

    def add_arguments(self, parser):
        parser.add_argument("--org", required=True)
        parser.add_argument("--source", required=True, help="XLSX таблицы клуба")
        parser.add_argument("--rows", required=True, help="строки состава, например 3-44")
        parser.add_argument("--application", help="DOCX именной заявки (разряды, пол)")
        parser.add_argument("--previous-season", help="сезон, которым закрываются бывшие (по умолчанию прошлый)")
        parser.add_argument("--dry-run", action="store_true")
        parser.add_argument("--report", help="JSON со списком (с именами) — только вне репозитория")

    def handle(self, *args, org, source, rows, application, previous_season, dry_run, report, **options):
        organization = Organization.objects.filter(slug=org).first()
        if organization is None:
            raise CommandError("Организация не найдена")
        path = Path(source)
        if not path.is_file():
            raise CommandError("Файл таблицы не найден")
        first, last = parse_rows(rows)
        with organization_context(organization):
            roster = roster_sync.read_roster(path, first, last)
            entries = roster_sync.read_application(Path(application) if application else None)
            result = roster_sync.sync(organization, roster, entries, previous_season=previous_season, dry_run=dry_run)
        self.stdout.write("Состав" + (" (dry-run, ничего не записано)" if dry_run else "") + ":")
        for key in sorted(result.counts):
            self.stdout.write(f"  {key}: {result.counts[key]}")
        if report:
            Path(report).write_text(
                json.dumps(result.rows, ensure_ascii=False, indent=1, default=str), encoding="utf-8"
            )
            self.stdout.write(f"Список: {report}")
