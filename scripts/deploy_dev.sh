#!/usr/bin/env bash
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
git merge --ff-only "$target"
test "$(git rev-parse HEAD)" = "$target"
docker compose config --quiet
docker compose build web
if [ "$mode" = "full" ]; then
  # migrate (проверка БД, миграции, роли, статика) — зависимость сервисов приложения
  docker compose up -d --no-build --remove-orphans --wait --wait-timeout 180
else
  # Без миграций: новый код не должен требовать неприменённых миграций, иначе — только полный выкат
  if ! docker compose run --rm --no-deps -T migrate /opt/venv/bin/python manage.py migrate --check --noinput; then
    echo "Есть неприменённые миграции: нужен полный выкат (без метки [fix]/[quick])." >&2
    exit 1
  fi
  docker compose run --rm --no-deps -T migrate /opt/venv/bin/python manage.py collectstatic --noinput
  mapfile -t app_services < <(docker compose config --services | grep -vx -e migrate -e postgres -e redis)
  docker compose up -d --no-build --no-deps --wait --wait-timeout 180 "${app_services[@]}"
fi
curl --fail --silent --show-error --max-time 10 \
  --resolve ksclub.ru:443:127.0.0.1 https://ksclub.ru/healthz/
docker compose ps

mkdir -p "$state_dir"
printf '%s\n' "$target" > "$state_file.tmp"
mv "$state_file.tmp" "$state_file"
printf 'Deployment verified: %s (%s)\n' "$target" "$mode"
