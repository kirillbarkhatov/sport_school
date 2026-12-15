"""Сбор данных с сайтов федераций: python manage.py sync_federations --source fgsspb --scope calendar."""

from django.core.management.base import BaseCommand, CommandError

from federations import sync
from federations.models import FedSource, SyncRun


class Command(BaseCommand):
    help = "Собрать календарь, карточки или протоколы федерации (или разобрать сохранённые страницы)."

    def add_arguments(self, parser):
        parser.add_argument("--source", required=True, help="Код источника: fgsspb, ski47")
        parser.add_argument("--scope", required=True, choices=SyncRun.Scope.values)
        parser.add_argument("--limit", type=int, help="Не больше N страниц (карточки, протоколы, разбор)")
        parser.add_argument("--season", help="Только сезон, например 2026-2027")
        parser.add_argument("--dry-run", action="store_true", help="Скачать и разобрать, но не записывать в базу")
        parser.add_argument("--reparse", action="store_true", help="Разобрать заново сохранённый HTML без сети")
        parser.add_argument("--all", action="store_true", help="Протоколы: и уже разобранные (проверить версии)")
        parser.add_argument("--force", action="store_true", help="Импортировать, даже если страница не изменилась")
        parser.add_argument("--cards", action="store_true", help="Спортсмены: ещё и карточки (не больше --limit)")
        parser.add_argument("--async", dest="run_async", action="store_true", help="Поставить в очередь Celery")

    def handle(self, *args, **opts):
        source = FedSource.objects.filter(code=opts["source"]).first()
        if source is None:
            raise CommandError(
                f"Нет источника {opts['source']}: {', '.join(FedSource.objects.values_list('code', flat=True))}"
            )
        scope = SyncRun.Scope.REPARSE if opts["reparse"] else opts["scope"]
        params = {k: opts[k] for k in ("limit", "season", "all", "force", "cards") if opts[k]}
        if opts["reparse"] and opts["scope"] != SyncRun.Scope.REPARSE:
            params["kinds"] = [
                {
                    "calendar": "calendar",
                    "competitions": "competition",
                    "protocols": "protocol",
                    "athletes": "athlete",
                }.get(opts["scope"], "")
            ]
        run = sync.start_run(source, scope, params=params, dry_run=opts["dry_run"])
        if opts["run_async"]:
            from federations.tasks import enqueue

            enqueue(run)
            self.stdout.write(f"Запуск #{run.pk} поставлен в очередь")
            return
        run = sync.execute_run(run.pk)
        self.stdout.write(f"Запуск #{run.pk}: {run.get_status_display()} {run.counters}")
        if run.error:
            self.stderr.write(run.error.splitlines()[0])
        if run.status in (SyncRun.Status.FAILED, SyncRun.Status.STOPPED):
            raise CommandError(f"Запуск #{run.pk} не выполнен: {run.get_status_display()}")
