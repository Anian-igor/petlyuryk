# Встановлення Петлюрика v4 на сервер

Потрібно: Linux із Docker (Compose v2) і systemd, доступ до `ghcr.io`. Логін у GHCR не потрібен —
пакет публічний.

Бот можна поставити в **будь-яку теку**. Нижче вона позначена `$DIR`; задайте її один раз у сесії:

```sh
DIR=/opt/petlyuryk              # або, наприклад, DIR=/media/docker/petlyuryk
```

Усе, що потрібно боту, лежить у цій теці: код і `compose.yaml`, `.env`, база (`state/`) і виключення
(`config/`). Скрипти самі визначають теку за своїм розташуванням, тож шлях ніде не прописаний жорстко.

1. **Код і налаштування.**
   ```sh
   sudo git clone -b v4 https://github.com/Anian-igor/petlyuryk.git "$DIR"
   cd "$DIR"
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
   cd "$DIR" && sudo ./deploy/update.sh
   docker compose ps          # STATUS: healthy
   docker compose logs -f bot # має бути рядок "ready bot=..."
   ```
5. **Нічне автооновлення** (о 04:00 за Києвом). Скрипт сам пропише в systemd шлях до вашої теки:
   ```sh
   sudo "$DIR/deploy/install-timer.sh"
   ```
   Подивитися, що саме буде встановлено, нічого не змінюючи: `"$DIR/deploy/install-timer.sh" --print`.

### Дані в іншій теці, ніж код

Якщо хочете, щоб код лежав в одному місці, а база й виключення — в іншому (наприклад, на диску з
резервними копіями), додайте в `.env`:

```sh
PETLYURYK_STATE_DIR=/media/docker/petlyuryk/state     # база SQLite (власник — UID 10001)
PETLYURYK_CONFIG_DIR=/media/docker/petlyuryk/config   # тут має лежати exceptions.txt
```

Потім `docker compose up -d`. Ці змінні читає лише `docker compose`; бот у контейнері завжди бачить
`/data` і `/app/config`.

### Перенести вже встановленого бота в іншу теку

```sh
OLD=/opt/petlyuryk NEW=/media/docker/petlyuryk
cd "$OLD" && docker compose down
sudo mv "$OLD" "$NEW"
cd "$NEW" && docker compose up -d && docker compose ps     # healthy
sudo ./deploy/install-timer.sh                              # перепише шляхи в systemd
```

Ім'я проєкту `petlyuryk-v4` задане в `compose.yaml`, тож після переносу це той самий бот.

## Щоденна робота

- **Слова-виключення:** `sudo nano "$DIR/config/exceptions.txt"` — бот підхопить зміни протягом
  хвилини (у `docker compose logs bot` з'явиться `exceptions_reloaded`). Файл має бути читабельним для
  всіх (`chmod 644`), бо контейнер працює не від root.
- **Свої жарти:** `sudo nano "$DIR/config/rules.yaml"` — так само підхоплюються за хвилину
  (`rules_reloaded` у лозі); перевірка: `docker compose exec bot python -m petlyuryk.check_config`.
  Якщо у файлі помилка, бот лишає попередні правила й пише причину в лог.
- **Оновити зараз**, не чекаючи ночі: `sudo "$DIR/deploy/update.sh"`.
- **Журнал оновлень:** `journalctl -u petlyuryk-update.service`.
- **Відкат** робиться сам: якщо новий контейнер за 3 хв не став healthy, скрипт повертає попередній
  образ і завершується з помилкою (видно в журналі).
- **Закріпити версію вручну:** `TAG=sha-abc1234` у `.env`, потім `sudo ./deploy/update.sh`.
  Повернутися на автооновлення — прибрати `TAG` з `.env`.
- **Оновити `compose.yaml` і скрипти** (скрипт оновлення їх не чіпає): `cd "$DIR" && sudo git pull`.
- **Повернутися на старого бота (TypeScript):** `docker compose down` тут, `docker compose up -d` у
  теці старого бота. Його дані Redis лежать окремо і не змінювались.

Без systemd замість кроку 5 можна додати в `crontab -e` (root), підставивши свою теку:
`0 4 * * * /opt/petlyuryk/deploy/update.sh >> /var/log/petlyuryk-update.log 2>&1`
