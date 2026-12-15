"""B14: нагрузка на публичное API трансляции — N клиентов опрашивают его, как фронтенд (ETag, раз в 3 с).

Каждый клиент за тик запрашивает событие и таблицу группы в фокусе (как экран Live) с If-None-Match.
Параллельно данные меняются: каждые CHANGE_EVERY секунд появляется новый результат, версия растёт — ETag
сбрасывается и клиенты получают 200, а не только 304.

Запуск (база — отдельная, синтетическая трансляция создаётся заново):
    DJANGO_SETTINGS_MODULE=config.settings_test POSTGRES_DB=loadtest \\
        python scripts/loadtest_live_api.py --base http://web:8000 --clients 300 --duration 60

Только синтетические данные; адрес сервера задаётся аргументом и в репозиторий не попадает.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import random
import statistics
import sys
import time
from collections import Counter
from datetime import timedelta
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings_test")

GROUPS = ["Девушки 2011–2012", "Юноши 2011–2012", "Девушки 2013–2014", "Юноши 2013–2014"]
PER_GROUP = 25


def _protocol(filled_run2: int) -> dict:
    """Протокол формата A: 4 группы по 25 человек; 1-й заезд у всех, 2-й — у первых filled_run2 по порядку."""
    rows = [["ОТКРЫТИЕ СЕЗОНА (НАГРУЗОЧНЫЙ ТЕСТ)"], ["29.12.2026"]]
    rows.append(["Ст. №", "Фамилия, Имя", "Г.р.", "ФСО/клуб", "1 заезд", "2 заезд", "Результат", "Место", "Прим."])
    done = 0
    for g, name in enumerate(GROUPS):
        rows.append([name])
        for i in range(PER_GROUP):
            bib = g * 100 + i + 1
            run1 = 40 + (bib * 37 % 900) / 100
            run2 = ""
            if done < filled_run2:
                run2 = f"{41 + (bib * 53 % 900) / 100:.2f}"
                done += 1
            rows.append([bib, f"Тест{bib} Участник", 2012, f"СШ {bib % 7}", f"{run1:.2f}", run2, "", "", ""])
    return {"Слалом-гигант": rows}


def seed():
    import django

    django.setup()
    from django.core.management import call_command
    from django.utils import timezone

    from results import services
    from results.models import ResultsEvent

    call_command("migrate", verbosity=0)
    ResultsEvent.all_objects.filter(title="Нагрузочный тест").delete()
    event = ResultsEvent.objects.create(title="Нагрузочный тест", source_kind=ResultsEvent.SourceKind.MANUAL)
    services.ingest_snapshot(event.pk, _protocol(0), now=timezone.now() - timedelta(minutes=30))
    services.set_status(event.pk, ResultsEvent.Status.RUNNING)
    event.refresh_from_db()
    return event.pk, event.public_token


def change(event_id: int, step: int) -> None:
    from django.utils import timezone

    from results import services

    services.ingest_snapshot(event_id, _protocol(step), now=timezone.now())


async def client(http, base, token, interval, stop_at, stats, lat):
    etags: dict[str, str] = {}
    await asyncio.sleep(random.uniform(0, interval))
    group_id = None
    while time.monotonic() < stop_at:
        started = time.monotonic()
        paths = [f"/api/live/v1/events/{token}/"]
        if group_id:
            paths.append(f"/api/live/v1/events/{token}/groups/{group_id}/")
        for path in paths:
            headers = {"If-None-Match": etags[path]} if path in etags else {}
            t0 = time.monotonic()
            try:
                r = await http.get(base + path, headers=headers)
            except httpx.HTTPError as exc:
                stats[type(exc).__name__] += 1
                continue
            lat.append((time.monotonic() - t0) * 1000)
            stats[r.status_code] += 1
            if r.status_code == 200:
                if r.headers.get("ETag"):
                    etags[path] = r.headers["ETag"]
                if path.endswith(f"/{token}/"):
                    focus = r.json()["live"]["focus"]
                    group_id = (focus or {}).get("group_id") or r.json()["groups"][0]["id"]
        await asyncio.sleep(max(0.0, interval - (time.monotonic() - started)))


async def main(args):
    event_id, token = await asyncio.to_thread(seed)
    stats: Counter = Counter()
    lat: list[float] = []
    stop_at = time.monotonic() + args.duration
    limits = httpx.Limits(max_connections=args.clients, max_keepalive_connections=args.clients)
    async with httpx.AsyncClient(timeout=10, limits=limits, headers={"Host": "localhost"}) as http:
        tasks = [
            asyncio.create_task(client(http, args.base, token, args.interval, stop_at, stats, lat))
            for _ in range(args.clients)
        ]
        step = 0
        while time.monotonic() < stop_at:
            await asyncio.sleep(args.change_every)
            step += 1
            await asyncio.to_thread(change, event_id, step)
        await asyncio.gather(*tasks)
    lat.sort()

    def pct(p):
        return lat[min(len(lat) - 1, int(len(lat) * p))] if lat else float("nan")

    print(f"клиентов {args.clients}, интервал {args.interval} с, {args.duration} с, изменений данных {step}")
    print(f"запросов {len(lat)} ({len(lat) / args.duration:.0f}/с), ответы {dict(stats)}")
    print(
        f"мс: p50 {pct(0.5):.0f}, p95 {pct(0.95):.0f}, p99 {pct(0.99):.0f}, max {lat[-1]:.0f}, "
        f"среднее {statistics.fmean(lat):.0f}"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base", default="http://127.0.0.1:8000")
    parser.add_argument("--clients", type=int, default=300)
    parser.add_argument("--interval", type=float, default=3.0)
    parser.add_argument("--duration", type=float, default=60.0)
    parser.add_argument("--change-every", type=float, default=10.0)
    asyncio.run(main(parser.parse_args()))
