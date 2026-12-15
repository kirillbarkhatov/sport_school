"""B13: репетиция — прошлая трансляция заново в копию, с паузами оригинала, публикацией и остановкой из пульта."""

from datetime import timedelta
from io import StringIO
from unittest.mock import patch

import pytest
from django.core.management import CommandError, call_command
from django.utils import timezone

from bot.models import TelegramChat
from results import rehearsal, services
from results.models import ResultsEvent

from .test_live_api_replay import _replay_steps

pytestmark = pytest.mark.django_db

T0 = timezone.now().replace(microsecond=0) - timedelta(days=1)


@pytest.fixture
def past_event():
    event = ResultsEvent.objects.create(
        title="Кубок", source_kind=ResultsEvent.SourceKind.MANUAL, highlight_club="СШ Север"
    )
    for n, sheets in enumerate(_replay_steps()):
        services.ingest_snapshot(event.pk, sheets, now=T0 + timedelta(seconds=30 * n))
    services.set_status(event.pk, ResultsEvent.Status.FINISHED)
    event.refresh_from_db()
    return event


def test_copy_runs_through_all_snapshots_with_scaled_pauses(past_event):
    channel = TelegramChat.objects.create(chat_id=-1001, title="Тестовый канал")
    copy = rehearsal.create_copy(past_event, channel=channel)
    assert copy.status == ResultsEvent.Status.RUNNING and copy.source_kind == ResultsEvent.SourceKind.MANUAL
    assert copy.telegram_enabled and copy.telegram_channel == channel
    assert copy.highlight_club == "СШ Север" and copy.public_token != past_event.public_token
    pauses, published = [], []
    with patch("results.rehearsal.enqueue_publication", side_effect=published.append):
        count = rehearsal.run(past_event, copy, speed=10, sleep=pauses.append)
    assert count == past_event.snapshots.count() and len(pauses) == count - 1
    assert pauses and all(p == pytest.approx(3.0) for p in pauses)  # 30 с оригинала ÷ 10
    assert published and set(published) == {copy.pk}
    copy.refresh_from_db()
    past_event.refresh_from_db()
    assert copy.snapshots.count() == count

    def results(event):
        return sorted((e.key, str(e.total)) for e in services.load_protocol(event).entries)

    assert results(copy) == results(past_event)
    assert past_event.status == ResultsEvent.Status.FINISHED  # исходная не тронута


def test_long_break_capped_and_stop_from_pult(past_event):
    first = past_event.snapshots.order_by("taken_at").first()
    past_event.snapshots.exclude(pk=first.pk).update(taken_at=T0 + timedelta(hours=2))
    copy = rehearsal.create_copy(past_event)
    assert not copy.telegram_enabled
    pauses = []

    def sleep(seconds):
        pauses.append(seconds)
        services.set_status(copy.pk, ResultsEvent.Status.PAUSED)

    with patch("results.rehearsal.enqueue_publication"):
        rehearsal.run(past_event, copy, sleep=sleep)
    assert pauses == [rehearsal.MAX_PAUSE_SEC]
    assert copy.snapshots.count() == 1  # после паузы из пульта снимки больше не подаются


def test_command_refuses_live_channel_and_missing_snapshots(past_event):
    channel = TelegramChat.objects.create(chat_id=-1002, title="Боевой канал")
    past_event.telegram_channel = channel
    past_event.save()
    with pytest.raises(CommandError, match="тестовый канал"):
        call_command("results_rehearsal", past_event.pk, "--chat", channel.pk)
    empty = ResultsEvent.objects.create(title="Пусто", source_kind=ResultsEvent.SourceKind.MANUAL)
    with pytest.raises(CommandError, match="нет сохранённых снимков"):
        call_command("results_rehearsal", empty.pk)


def test_command_prints_link_and_runs(past_event):
    out = StringIO()
    with patch("results.rehearsal.enqueue_publication"), patch("results.rehearsal.time.sleep"):
        call_command("results_rehearsal", past_event.pk, "--speed", "100", stdout=out)
    copy = ResultsEvent.objects.exclude(pk=past_event.pk).get(title="Репетиция: Кубок")
    assert f"/live/{copy.public_token}" in out.getvalue()
    assert "Подано снимков" in out.getvalue()
