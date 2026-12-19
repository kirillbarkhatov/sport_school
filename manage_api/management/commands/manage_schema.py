"""Записать контракт API кабинета менеджера: manage.py manage_schema --file docs/api/manage-v1.openapi.yaml"""

from pathlib import Path

import yaml
from django.core.management.base import BaseCommand

from manage_api.schema import generate


class Command(BaseCommand):
    help = "OpenAPI-схема API кабинета менеджера (manage-v1)"

    def add_arguments(self, parser):
        parser.add_argument("--file", required=True)

    def handle(self, *args, file, **options):
        Path(file).write_text(yaml.safe_dump(generate(), allow_unicode=True, sort_keys=False), encoding="utf-8")
        self.stdout.write(f"Записано: {file}")
