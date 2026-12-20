"""BL-78: отчёт по «внешним» персонам — ссылки и найденный спортсмен федерации. Только номера, без ФИО и контактов.

python manage.py people_external_report --org ksclub [--details]
"""

from collections import Counter

from django.core.management.base import BaseCommand, CommandError

from people.externals import NO_REFS, NO_REFS_FOUND, WITH_REFS, external_rows

LABELS = {
    NO_REFS_FOUND: "без ссылок, найден спортсмен федерации (кандидат на удаление — решение владельца)",
    NO_REFS: "без ссылок, спортсмен федерации не найден",
    WITH_REFS: "со ссылками (оставить)",
}


class Command(BaseCommand):
    help = "«Внешние» персоны: на кого ссылаются заявки, результаты, документы, группы, семьи; найден ли в федерации"

    def add_arguments(self, parser):
        parser.add_argument("--org", required=True, help="slug организации")
        parser.add_argument("--details", action="store_true", help="по каждой карточке: ссылки и спортсмены федерации")

    def handle(self, *args, org, details, **options):
        from organizations.models import Organization

        organization = Organization.objects.filter(slug=org).first()
        if organization is None:
            raise CommandError("Организация не найдена")
        rows = external_rows(organization)
        groups = Counter(row.group for row in rows)
        self.stdout.write(f"«Внешних» персон: {len(rows)}")
        for group in (NO_REFS_FOUND, NO_REFS, WITH_REFS):
            ids = [row.person_id for row in rows if row.group == group]
            self.stdout.write(f"· {LABELS[group]}: {groups[group]} — {', '.join(map(str, ids)) or '—'}")
        refs = Counter()
        for row in rows:
            refs.update(row.refs.keys())
        if refs:
            self.stdout.write("Ссылки по видам (сколько карточек):")
            for key, count in refs.most_common():
                self.stdout.write(f"  {key}: {count}")
        if details:
            for row in rows:
                refs_text = ", ".join(f"{k}={v}" for k, v in sorted(row.refs.items())) or "нет"
                fed = ", ".join(map(str, row.federation_ids)) or "нет"
                self.stdout.write(
                    f"person={row.person_id} athlete={row.athlete_id} ссылки: {refs_text}; федерация: {fed}"
                )
