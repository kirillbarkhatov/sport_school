"""Загрузить утверждённый клубом текст согласия и сделать его действующим (BL-48).

    manage.py load_consent_text --org ksclub --text-version 2026-12-20 --file /путь/к/согласию.txt \
        [--title "..."] [--policy-url https://...] [--dry-run]

Файл — обычный текст (UTF-8), как он будет показан родителю. Новая версия требует нового согласия у всех.
"""

from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from consents import services
from consents.models import ConsentText, text_sha256
from organizations.models import Organization


class Command(BaseCommand):
    help = "Загрузить текст согласия организации и сделать его действующим"

    def add_arguments(self, parser):
        parser.add_argument("--org", required=True, help="slug организации")
        parser.add_argument("--text-version", dest="text_version", required=True)
        parser.add_argument("--file", required=True)
        parser.add_argument("--title", default="")
        parser.add_argument("--policy-url", default="")
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, org, text_version, file, title, policy_url, dry_run, **options):
        organization = Organization.objects.filter(slug=org).first()
        if organization is None:
            raise CommandError(f"Нет организации {org}")
        path = Path(file)
        if not path.is_file():
            raise CommandError(f"Нет файла {file}")
        body = path.read_text(encoding="utf-8").strip()
        if not body:
            raise CommandError("Файл пуст")
        if ConsentText.all_objects.filter(organization=organization, version=text_version).exists():
            raise CommandError(f"Версия {text_version} уже есть — новая версия нужна под новым номером")
        self.stdout.write(f"Версия {text_version}: {len(body)} символов, SHA-256 {text_sha256(body)}")
        if dry_run:
            self.stdout.write("--dry-run: ничего не записано")
            return
        text = services.publish_text(organization, version=text_version, body=body, title=title, policy_url=policy_url)
        self.stdout.write(self.style.SUCCESS(f"Действует версия {text.version} (#{text.pk})"))
