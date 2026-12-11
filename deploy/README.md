# Встановлення Петлюрика v4 на сервер

Потрібно: Linux із Docker (Compose v2) і systemd, доступ до `ghcr.io`. Логін у GHCR не потрібен —
пакет публічний.

1. **Код і налаштування.**
   ```sh
   sudo git clone -b v4 https://github.com/Anian-igor/petlyuryk.git /opt/petlyuryk
   cd /opt/petlyuryk
   sudo cp .env.example .env && sudo nano .env      # PETLYURYK_TELEGRAM_TOKEN=...
   sudo chmod 600 .env
   ```
2. **Тека для бази** (контейнер працює від користувача з UID 10001):
   ```sh
   sudo mkdir -p state && sudo chown 10001 state
   ls -ldn state              # власник має бути 10001
   ```
   Контейнери нового бота називаються `petlyuryk-v4-bot-1` (ім'я проєкту задано в `compose.yaml`),
   тож вони не перетинаються з контейнерами старого бота (`petlyuryk-bot-1`, `petlyuryk-redis-1`).
3. **Зупинити старого бота** (той самий токен — двоє ботів одночасно дадуть помилку 409):
   ```sh
   cd <тека старого бота> && docker compose down
   ```
4. **Перший запуск:**
   ```sh
   cd /opt/petlyuryk && sudo ./deploy/update.sh
   docker compose ps          # STATUS: healthy
   docker compose logs -f bot # має бути рядок "ready bot=..."
   ```
5. **Нічне автооновлення:**
   ```sh
   sudo cp deploy/petlyuryk-update.service deploy/petlyuryk-update.timer /etc/systemd/system/
   sudo systemctl daemon-reload
   sudo systemctl enable --now petlyuryk-update.timer
   systemctl list-timers petlyuryk-update.timer   # коли наступний запуск
   ```

## Щоденна робота

- **Слова-виключення:** `sudo nano /opt/petlyuryk/config/exceptions.txt` — бот підхопить зміни
  протягом хвилини (у `docker compose logs bot` з'явиться `exceptions_reloaded`). Файл має бути
  читабельним для всіх (`chmod 644`), бо контейнер працює не від root.

- **Оновити зараз**, не чекаючи ночі: `sudo /opt/petlyuryk/deploy/update.sh`.
- **Журнал оновлень:** `journalctl -u petlyuryk-update.service`.
- **Відкат** робиться сам: якщо новий контейнер за 3 хв не став healthy, скрипт повертає попередній
  образ і завершується з помилкою (видно в журналі).
- **Закріпити версію вручну:** `TAG=sha-abc1234` у `.env`, потім `sudo ./deploy/update.sh`.
  Повернутися на автооновлення — прибрати `TAG` з `.env`.
- **Повернутися на старого бота (TypeScript):** `docker compose down` тут, `docker compose up -d` у
  теці старого бота. Його дані Redis лежать окремо і не змінювались.

Без systemd замість кроку 5 можна додати в `crontab -e` (root):
`0 4 * * * /opt/petlyuryk/deploy/update.sh >> /var/log/petlyuryk-update.log 2>&1`
