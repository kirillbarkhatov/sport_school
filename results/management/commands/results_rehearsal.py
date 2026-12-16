"""Репетиция: python manage.py results_rehearsal <id прошлой трансляции> [--chat <id чата>] [--speed 10]."""

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from bot.models import TelegramChat
from results import rehearsal
from results.models import ResultsEvent


class Command(BaseCommand):
    help = "Прогнать прошлую трансляцию в реальном времени в новую (копию): сайт, Mini App и тестовый канал."

    def add_arguments(self, parser):
        parser.add_argument("event_id", type=int, help="Прошлая трансляция со снимками источника")
        parser.add_argument("--chat", type=int, help="ID записи TelegramChat тестового канала (не боевого!)")
        parser.add_argument("--speed", type=float, default=1.0, help="Ускорение пауз между снимками")
        parser.add_argument("--title", default="", help="Название копии (по умолчанию «Репетиция: …»)")

    def handle(self, *args, event_id: int, chat: int | None, speed: float, title: str, **options):
        source = ResultsEvent.all_objects.select_related("organization").filter(pk=event_id).first()
        if source is None:
            raise CommandError(f"Трансляция {event_id} не найдена")
        if not source.snapshots.exists():
            raise CommandError(f"У трансляции {event_id} нет сохранённых снимков")
        channel = None
        if chat is not None:
            channel = TelegramChat.objects.filter(pk=chat).first()
            if channel is None:
                raise CommandError(f"Чат {chat} не найден")
            if source.telegram_channel_id == channel.pk:
                raise CommandError("Это канал исходной трансляции — для репетиции нужен тестовый канал")
        copy = rehearsal.create_copy(source, channel=channel, title=title)
        base = getattr(settings, "SITE_BASE_URL", "").rstrip("/")
        self.stdout.write(f"Копия #{copy.pk}: {base}/live/{copy.public_token}")
        self.stdout.write(f"Канал: {channel or 'нет — только сайт и Mini App'}; ускорение ×{speed:g}")

        def step(s):
            self.stdout.write(f"снимок {s.index}/{s.total}{' — изменения' if s.changed else ''}")

        count = rehearsal.run(source, copy, speed=speed, on_step=step)
        self.stdout.write(self.style.SUCCESS(f"Подано снимков: {count}. Завершит воркер (автофинализация) или пульт."))
