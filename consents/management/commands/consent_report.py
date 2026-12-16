"""Отчёт по согласиям (BL-50): сколько спортсменов без согласия на распространение. Только числа, без ФИО."""

from django.core.management.base import BaseCommand, CommandError

from consents import services
from organizations.models import Organization


class Command(BaseCommand):
    help = "Сколько спортсменов школы без согласия представителя и без согласия на распространение"

    def add_arguments(self, parser):
        parser.add_argument("--org", default="ksclub", help="slug организации")

    def handle(self, *args, org, **options):
        organization = Organization.objects.filter(slug=org).first()
        if organization is None:
            raise CommandError(f"Нет организации {org}")
        text = services.current_text(organization)
        self.stdout.write(f"Текст согласия: {f'версия {text.version}' if text else 'не загружен'}")
        report = services.distribution_report(organization)
        self.stdout.write(f"Спортсменов школы: {report.athletes}")
        self.stdout.write(f"С согласием на распространение: {report.with_distribution}")
        self.stdout.write(f"Без согласия на распространение: {report.without_distribution}")
        self.stdout.write(f"  из них без согласия вообще: {report.without_consent}")
