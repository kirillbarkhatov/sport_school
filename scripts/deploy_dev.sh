#!/usr/bin/env bash
# Скрипт подаётся в `bash -s` через stdin (deploy.yml). Тело — в фигурных скобках: bash читает его целиком до
# выполнения, и команда, читающая stdin, не «съест» остаток скрипта (D26: так пропустились статика и перезапуск).
{
set -euo pipefail
umask 077

expected="${1:-}"
mode="${2:-full}"
if [[ ! "$expected" =~ ^[0-9a-f]{40}$ ]] || [[ ! "$mode" =~ ^(full|nomigrate)$ ]]; then
  echo "Usage: deploy_dev.sh <tested-commit-sha> [full|nomigrate]" >&2
  exit 1
fi

cd /srv/projects/sport_school
exec 9>"$HOME/.sport-school-deploy.lock"
flock -w 300 9

export GIT_TERMINAL_PROMPT=0
export GIT_SSH_COMMAND='ssh -o BatchMode=yes'
git fetch --quiet origin dev
target="$(git rev-parse origin/dev)"
if [ "$expected" != "$target" ]; then
  printf 'Skipping %s because dev is now %s\n' "$expected" "$target"
  exit 0
fi
state_dir="${XDG_STATE_HOME:-$HOME/.local/state}/sport-school"
state_file="$state_dir/deployed-dev"
if [ -f "$state_file" ] && [ "$target" = "$(cat "$state_file")" ]; then
  exit 0
fi

if ! docker exec sport_school-postgres-1 sh -ec '
  psql -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc \
    "SELECT current_setting('\''server_version_num'\'')::int >= 180000 AND EXISTS (SELECT 1 FROM django_migrations)" |
  grep -qx t
'; then
  echo "Production requires an initialized PostgreSQL 18 database." >&2
  exit 1
fi

git diff --quiet
git diff --cached --quiet
# Что меняется относительно последнего выкаченного коммита (не HEAD: прерванный выкат мог уже обновить код):
# статику собираем, только если менялись статика, фронтенд или зависимости (BL-61)
collect_static=0
deployed="$(cat "$state_file" 2>/dev/null || true)"
if [ -z "$deployed" ] || ! changed="$(git diff --name-only "$deployed" "$target")" ||
  grep -Eq '(^|/)static/|^frontend/|^poetry\.lock$|^config/settings' <<<"$changed"; then
  collect_static=1
fi
git merge --ff-only "$target"
test "$(git rev-parse HEAD)" = "$target"
docker compose config --quiet
docker compose build web
started=$SECONDS

# Подготовка — одним контейнером (запуск Django один раз): миграции только если `migrate --check` их нашёл
manage="/opt/venv/bin/python manage.py"
prepare="$manage check_db_initialized"
if [ "$mode" = "full" ]; then
  docker compose up -d --no-build --wait --wait-timeout 120 postgres redis
  prepare="$prepare && { $manage migrate --check --noinput >/dev/null || $manage migrate --noinput; }"
  prepare="$prepare && $manage orgs_import_legacy"
else
  # Без миграций: новый код не должен требовать неприменённых миграций, иначе — только полный выкат
  prepare="$prepare && { $manage migrate --check --noinput >/dev/null ||
    { echo 'Есть неприменённые миграции: нужен полный выкат (без метки [fix]/[quick]).' >&2; exit 3; }; }"
fi
if [ "$collect_static" = 1 ]; then
  prepare="$prepare && $manage collectstatic --noinput -v 0"
fi
docker compose run --rm --no-deps -T migrate sh -ec "$prepare" </dev/null
echo "Подготовка: $((SECONDS - started)) с (статика: $collect_static)"

mapfile -t app_services < <(docker compose config --services | grep -vx -e migrate -e postgres -e redis)
if [ "$mode" = "full" ]; then
  docker compose up -d --no-build --no-deps --remove-orphans --wait --wait-timeout 180 "${app_services[@]}"
else
  docker compose up -d --no-build --no-deps --wait --wait-timeout 180 "${app_services[@]}"
fi
echo "Сервисы готовы: $((SECONDS - started)) с"
# Прогрев: по запросу на каждый воркер gunicorn (соединения с БД и кэшем открываются заранее)
for _ in 1 2 3 4; do
  curl --fail --silent --show-error --max-time 10 \
    --resolve ksclub.ru:443:127.0.0.1 https://ksclub.ru/healthz/ >/dev/null
done
docker compose ps

mkdir -p "$state_dir"
printf '%s\n' "$target" > "$state_file.tmp"
mv "$state_file.tmp" "$state_file"
printf 'Deployment verified: %s (%s)\n' "$target" "$mode"
exit 0
}
