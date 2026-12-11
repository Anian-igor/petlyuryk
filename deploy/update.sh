#!/usr/bin/env bash
# Оновлення Петлюрика на сервері: підтягнути свіжий образ і перезапустити, якщо він змінився.
# Якщо новий контейнер не став healthy за HEALTH_TIMEOUT секунд — відкат на попередній образ.
# Запускається systemd-таймером раз на ніч (deploy/petlyuryk-update.timer) або вручну.
# Тека встановлення — та, де лежить цей скрипт (на рівень вище за deploy/), або PETLYURYK_DIR.
set -euo pipefail

DIR="${PETLYURYK_DIR:-$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)}"
SERVICE=bot
HEALTH_TIMEOUT="${HEALTH_TIMEOUT:-180}"

cd "$DIR"
log() { echo "$(date -Is) petlyuryk-update: $*"; }

image="$(docker compose config --images "$SERVICE" | head -n1)"
container="$(docker compose ps -q "$SERVICE" || true)"
old_id=""
if [ -n "$container" ]; then
    old_id="$(docker inspect -f '{{.Image}}' "$container")"
fi

docker compose pull -q "$SERVICE"
new_id="$(docker image inspect -f '{{.Id}}' "$image")"

if [ -n "$old_id" ] && [ "$old_id" = "$new_id" ]; then
    log "образ $image актуальний, нічого не робимо"
    exit 0
fi

log "новий образ $image (${new_id:7:12}), перезапуск"
docker compose up -d "$SERVICE"

container="$(docker compose ps -q "$SERVICE")"
status="starting"
for _ in $(seq "$HEALTH_TIMEOUT"); do
    status="$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$container")"
    [ "$status" = "healthy" ] && break
    [ "$(docker inspect -f '{{.State.Running}}' "$container")" = "true" ] || { status="stopped"; break; }
    sleep 1
done

if [ "$status" != "healthy" ]; then
    log "новий контейнер не healthy (стан: $status)"
    docker compose logs --tail 50 "$SERVICE" || true
    if [ -n "$old_id" ]; then
        log "відкат на попередній образ ${old_id:7:12}"
        docker tag "$old_id" "$image"
        docker compose up -d "$SERVICE"
    fi
    exit 1
fi

log "оновлено, контейнер healthy"
docker image prune -f >/dev/null
