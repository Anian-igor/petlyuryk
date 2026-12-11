#!/usr/bin/env bash
# Встановити нічне автооновлення (systemd) для Петлюрика з теки, де лежить репозиторій.
#
#   sudo ./deploy/install-timer.sh                 # тека — та, звідки запущено скрипт
#   sudo ./deploy/install-timer.sh /media/docker/petlyuryk
#   ./deploy/install-timer.sh --print [ТЕКА]       # лише показати unit-файли, нічого не змінювати
#
# Створює /etc/systemd/system/petlyuryk-update.{service,timer} з правильними шляхами й вмикає таймер.
set -euo pipefail

print_only=0
if [ "${1:-}" = "--print" ]; then
    print_only=1
    shift
fi
DIR="$(cd "${1:-$(dirname "$(readlink -f "$0")")/..}" && pwd)"

if [ ! -f "$DIR/compose.yaml" ] || [ ! -x "$DIR/deploy/update.sh" ]; then
    echo "У $DIR немає compose.yaml або deploy/update.sh — це тека з репозиторієм бота?" >&2
    exit 1
fi

service="[Unit]
Description=Оновлення Петлюрика (docker compose pull + up)
Wants=network-online.target docker.service
After=network-online.target docker.service

[Service]
Type=oneshot
Environment=PETLYURYK_DIR=$DIR
ExecStart=$DIR/deploy/update.sh
"
timer="$(cat "$DIR/deploy/petlyuryk-update.timer")"

if [ "$print_only" = 1 ]; then
    printf '# petlyuryk-update.service\n%s\n# petlyuryk-update.timer\n%s\n' "$service" "$timer"
    exit 0
fi

printf '%s' "$service" > /etc/systemd/system/petlyuryk-update.service
printf '%s\n' "$timer" > /etc/systemd/system/petlyuryk-update.timer
systemctl daemon-reload
systemctl enable --now petlyuryk-update.timer
echo "Автооновлення увімкнено для $DIR"
systemctl list-timers petlyuryk-update.timer --no-pager
