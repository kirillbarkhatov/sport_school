"""BL-76: привязать существующие непривязанные строки протоколов к выведенным спортсменам (или к единственному
профилю с тем же ФИО и годом). По умолчанию — все источники; `--dry-run` считает и ничего не пишет.

    python manage.py relink_federation_rows [--source fgsspb] [--dry-run]
"""

from types import SimpleNamespace

from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import F


class _DryRun(Exception):
    pass


class Command(BaseCommand):
    help = "Связать непривязанные строки протоколов (текущие версии) с выведенными спортсменами федерации"

    def add_arguments(self, parser):
        parser.add_argument("--source", help="код источника")
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, **options):
        from federations.importer import ImportStats
        from federations.inferred import resolve_rows
        from federations.models import FedSource, Protocol, RaceResult

        sources = FedSource.objects.all()
        if options.get("source"):
            sources = sources.filter(code=options["source"])
        stats = ImportStats()
        try:
            with transaction.atomic():
                for source in sources:
                    protocols = Protocol.objects.filter(source=source, version__gt=0)
                    for protocol in protocols.iterator():
                        current = RaceResult.objects.filter(protocol=protocol, version=F("protocol__version"))
                        free = list(current.filter(athlete__isnull=True))
                        if not free:
                            continue
                        rows = [
                            SimpleNamespace(
                                row_index=r.row_index,
                                name_raw=r.name_raw,
                                birth_year=r.birth_year,
                                team=r.team,
                                region=r.region,
                                athlete_external_id="",
                                identifiers=tuple(tuple(i) for i in (r.raw or {}).get("identifiers") or ()),
                            )
                            for r in free
                        ]
                        # однофамильцы-ровесники ищутся среди непривязанных строк протокола
                        found = resolve_rows(source, rows, _gender(protocol), stats)
                        for row in free:
                            athlete = found.get(row.row_index)
                            if athlete is not None:
                                RaceResult.objects.filter(pk=row.pk, athlete__isnull=True).update(athlete=athlete)
                if options["dry_run"]:
                    raise _DryRun
        except _DryRun:
            pass
        mode = "пробный прогон" if options["dry_run"] else "записано"
        self.stdout.write(f"{mode}: к профилю {stats.linked}, к выведенным {stats.inferred}")


def _gender(protocol) -> str:
    race = getattr(protocol, "race", None)
    return getattr(race, "gender", "") or ""
