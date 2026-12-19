---
name: django-verification
description: Проверка sport_school перед PR или выкаткой — ruff, миграции, manage.py check, pytest на PostgreSQL 18, проверка изоляции организаций, ревью диффа на секреты и персональные данные — с отчётом PASS/FAIL по фазам. Использовать перед открытием PR в dev, после изменения моделей, миграций, задач Celery или зависимостей.
metadata:
  origin: адаптировано из ECC django-verification (MIT), см. .claude/skills/THIRD_PARTY.md
---

# Проверка перед PR (sport_school)

Запускать перед PR в `dev`, после изменений моделей, миграций, задач Celery и зависимостей.
CI (`.github/workflows/ci.yml`) запускается только при слиянии в `dev`, на PR — нет: эта проверка и есть проверка PR.
В режиме `[fix]` CI гоняет только затронутые приложения, поэтому полный pytest локально обязателен (CLAUDE.md →
«Выкат в dev»).

## Фаза 1. Линтер и форматирование

```bash
poetry run ruff check .
poetry run ruff format --check .
```

Конфиг ruff в `pyproject.toml`. mypy, black и isort в проекте не используются — не добавлять.

## Фаза 2. Django и миграции

```bash
poetry run python manage.py check
poetry run python manage.py makemigrations --check --dry-run
```

- Изменение модели без миграции — FAIL.
- Новая миграция проверяется по скилу `database-migrations`: совместимость со старым кодом во время выката, данные отдельно от схемы, индексы на больших таблицах конкурентно.

## Фаза 3. Тесты на PostgreSQL 18

Как в CI (README → «Тесты»):

```bash
docker network create ss_test 2>/dev/null || true
docker run -d --name ss_test_pg --network ss_test \
  -e POSTGRES_DB=sport_school -e POSTGRES_USER=sport_school -e POSTGRES_PASSWORD=sport_school postgres:18
docker build --target test -t sport_school:test .
docker run --rm --network ss_test -e POSTGRES_HOST=ss_test_pg sport_school:test pytest
```

Без Docker-образа: Postgres на `localhost:5432` и `poetry run pytest`. Точечно: `poetry run pytest results/tests/`.

- Новая или изменённая страница — она есть в `tests/test_smoke.py` (открывается без 500 под каждой ролью).
- Исправленный дефект (D…) — есть тест, который его воспроизводит.
- Задача Celery — тест на идемпотентность (повторный запуск не дублирует записи и уведомления), см. `django-celery`.

## Фаза 4. Изоляция организаций и внешние каналы

- Новые модели с данными организации наследуют `OrgOwned`; запросы не обходят контекст организации.
- Новая периодическая задача по данным организаций обёрнута в `for_each_organization`.
- Код, который отправляет данные наружу (Telegram, WhatsApp, AI-анализатор, ИИ-помощник), уважает `STAGING_MODE`.
- Для релизов этапа 4: `poetry run python manage.py stage4_check` (см. `docs/stage4-releases.md`).

## Фаза 5. Ревью диффа

```bash
git diff --stat origin/dev...HEAD
git diff origin/dev...HEAD | grep -nE 'print\(|breakpoint\(|import pdb|DEBUG *= *True'
git diff origin/dev...HEAD | grep -nE '([0-9]{1,3}\.){3}[0-9]{1,3}|password|token|secret' -i
```

Репозиторий публичный. FAIL, если в диффе есть:
- секреты, токены, пароли, ключи;
- IP-адреса и внутренние имена хостов (кроме `localhost`, `127.0.0.1` и уже существующих значений по умолчанию в `settings.py`);
- реальные персональные данные в фикстурах, тестах, логах и документации (скил `personal-data`).

Также проверить: новые настройки описаны в документации модуля, внешние вызовы с таймаутом и обработкой ошибок, задача из бэклога отмечена в `docs/backlog/README.md`.

## Фаза 6. Зависимости (если менялись `pyproject.toml` / `poetry.lock`)

```bash
poetry check
poetry run pip-audit   # если установлен; иначе отметить «не проверено»
```

## Отчёт

```
ПРОВЕРКА sport_school
1. ruff:                 PASS / FAIL (n замечаний)
2. check + миграции:     PASS / FAIL
3. pytest (PG 18):       N passed, M failed, K skipped
4. изоляция и каналы:    PASS / FAIL / не применимо
5. дифф:                 PASS / FAIL (что найдено)
6. зависимости:          PASS / не менялись / не проверено

ИТОГ: готово к PR / исправить: ...
```

Фазу, которую не удалось выполнить (нет Docker, нет Postgres), отмечать «не проверено» с причиной, а не PASS.
