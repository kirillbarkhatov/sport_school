"""BL-66: члены семьи без человека (`FamilyMember.person` пуст после удаления или объединения карточки).

    python manage.py orphan_family_members --org <slug> --dry-run

Только отчёт: числа по отношениям и pk записей и семей (без имён). Удаление — только по решению владельца,
поэтому без `--dry-run` команда отказывается работать.
"""

from collections import Counter

from django.core.management.base import BaseCommand, CommandError

from organizations.context import organization_context
from organizations.models import Organization
from school.models import FamilyMember


class Command(BaseCommand):
    help = "Отчёт о членах семьи без человека (BL-66), только --dry-run"

    def add_arguments(self, parser):
        parser.add_argument("--org", required=True)
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, org, dry_run, **options):
        if not dry_run:
            raise CommandError("Только отчёт: запустите с --dry-run. Удаление — по решению владельца.")
        organization = Organization.objects.filter(slug=org).first()
        if organization is None:
            raise CommandError("Организация не найдена")
        with organization_context(organization):
            rows = list(FamilyMember.objects.filter(person=None).values_list("pk", "family_id", "relation"))
        self.stdout.write(f"Членов семьи без человека: {len(rows)} (dry-run, ничего не изменено)")
        for relation, count in sorted(Counter(r[2] for r in rows).items()):
            self.stdout.write(f"  {relation}: {count}")
        for pk, family_id, relation in rows:
            self.stdout.write(f"  pk={pk} семья={family_id} отношение={relation}")
