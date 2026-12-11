# Петлюрик v4 — план переписування на Python

> Документ для моделей-виконавців. Кожна задача (P..) самодостатня: мета, файли, кроки, критерії приймання.
> Виконуй задачі **строго по одній**, у порядку залежностей (розділ 6). Перед початком прочитай розділи 1–4.
> Ця версія плану **замінює** попередню (модернізація TypeScript-коду) і враховує рішення власника від 2026-12-11.

---

## 1. Призначення бота

**Головна задача:** відучувати учасників групи користуватись російською. Бот розпізнає російськомовні повідомлення і реагує агресивно-жартівливо. Усе інше — другорядне:
- реакції-жарти на регулярних виразах («Слава Україні» → «Героям Слава!», Вінниця, Херсон тощо);
- команди українською, коли до бота звертаються («Петлюрику, курс», «де тривога», «стата», «русня»);
- балачки, любов, образи/похвала, лічильник «струменів».

**Наслідок для архітектури:** найважливіший і найризикованіший компонент — **детектор мови uk/ru** (P13–P14). Хибне спрацювання, тобто звинувачення україномовного учасника в російській, гірше за пропуск. Тому детектор має власний розмічений датасет, метрики й поріг якості в CI.

## 2. Рішення власника (2026-12-11)

| Питання | Рішення |
|---|---|
| Мова | **Переписати з нуля на Python**, не прив'язуючись до старого коду |
| Де працює бот | Локальний сервер власника, Docker |
| Статистика, Redis, вебдашборд | **Прибрати повністю**, старі дані не переносимо |
| Лічильник «струменів» і команда «стата» | **Залишити**, зберігати в SQLite |
| `module-ru-hack` | **Прибрати** (невдала доробка) |
| Одне слово | Реагувати **відразу**, якщо слово російське і його немає в **словнику виключень** |
| Фраза | Реагувати, якщо українських слів **менше ніж 85 %** (власник: «80–90 % має бути українською»; поріг налаштовується) |
| Частота відповідей | Не частіше ніж **раз на 2 хвилини** на людину в чаті |
| Датасет детектора | Розмітку **перевірено** власником; цитата без українських слів навколо — RU; одне «ладно» — не реагувати |
| GHCR | Образ **публічний** (логін на сервері не потрібен) |

## 3. Цільовий стек

| Шар | Вибір | Примітка |
|---|---|---|
| Мова | **Python 3.14** | Зрілий реліз, усі потрібні бібліотеки мають колеса |
| Пакети | **uv** (`pyproject.toml` + `uv.lock`) | |
| Telegram | **aiogram 3.x** (остання стабільна) | Асинхронний, повні типи, long polling |
| Детектор мови | **lingua-language-detector 2.x** (обмежити `UKRAINIAN`, `RUSSIAN`) + власні правила | Rust-ядро, точний на коротких текстах |
| Розпізнавання команд | **rapidfuzz** (нечіткий збіг з прикладами фраз) | Замість NLP.js |
| Регулярки | **regex** (не стандартний `re`) | Потрібні `\p{…}`-властивості для emoji-правила |
| HTTP | **httpx** (async) + таймаути + TTL-кеш | |
| Сховище | **SQLite** через `aiosqlite`, файл на томі `/data` | Лише лічильники по чатах |
| Конфіг | **pydantic-settings** (env / `.env`) | |
| Дані | **YAML** у `src/petlyuryk/data/` (усередині пакета) | Новий жарт чи тригер додається без коду |
| Тести/якість | pytest + pytest-asyncio, ruff (lint + format), mypy | |
| Деплой | Docker (один сервіс, без Redis), образ у GHCR, автооновлення на сервері | |

Ліцензія лишається **GPL-3.0**: нова версія використовує дані й тексти старого проєкту, тож це похідна робота.

## 4. Правила для моделей-виконавців

1. **Одна задача = одна гілка/PR** (`v4/P13-lang-detector` тощо). Не чіпай файли поза списком задачі.
2. Старий код лежить у `legacy/` і є **довідником поведінки**. Не запускай його в проді й не змінюй.
3. Тексти відповідей і тригери переносяться **дослівно**. Нові тексти не вигадуй: їх додає лише власник.
4. Перед завершенням мають проходити `uv run ruff check`, `uv run ruff format --check`, `uv run mypy src`, `uv run pytest`.
5. Секрети (`.env`, токени) не комітити. Нові змінні додавай у `.env.example`.
6. Особисті повідомлення з реальних чатів **ніколи не комітити** (див. P14).
7. Якщо потрібне рішення, якого немає в плані, зупинись і запитай.
8. Складність: **S** — механічна, підійде проста модель; **M** — потрібна уважність; **L** — сильніша модель і/або ревʼю людиною.

---

## 5. Як працює бот (специфікація поведінки)

### 5.1 Обробка одного повідомлення

```
Update ─► [1] фільтр ─► [2] звертання? ─► [3] службові ─► [4] правила-регулярки ─► [5] детектор мови
                                                                                     │
                                         RU ──► [6] російська реакція ◄──────────────┤
                                         UK/невідомо, група, не звертались ──► ігнор ┤
                                         UK/невідомо, звертались або приват ──► [7] команди ─► [8] «не знаю»
```

1. **Фільтр.** Ігнорувати: повідомлення без тексту, без відправника, переслані, від ботів, відредаговані, а також надіслані до старту бота (плюс `drop_pending_updates`).
2. **Звертання.** Регулярка `(Петлюрику?|@<bot_username>),?` (без урахування регістру) вирізається з тексту → `is_bot_trigger`. Окремо `reply_to.is_addressed_to_bot`, якщо це відповідь на повідомлення бота.
3. **Службові.** `/start` у приваті або з тригером у групі → випадкове привітання (`welcome`). Додавання бота в групу (`my_chat_member`) → привітання.
4. **Правила-регулярки** — для **всіх** повідомлень незалежно від мови й звертання, як у старому боті. Перший збіг виграє, з урахуванням `probability`. Кілька правил по суті теж реагують на російську («да», «нет», «привет», «а»).
5. **Детектор мови** (P13) → `RU` / `UK` / `UNKNOWN`.
6. **Російська реакція.** Якщо `RU` — відповісти (reply) випадковим текстом із пулу `russian` навіть без звертання, але не частіше ніж раз на 2 хв для однієї людини в чаті (P15).
7. **Команди** (P16–P17) — лише для `UK/UNKNOWN`, коли до бота звертаються або це приват.
8. **«Не знаю».** Якщо жодна команда не підійшла, а повідомлення — reply на повідомлення бота з текстом із `dunno_end` → `...`; з `dunno_ask` → випадкове з `dunno_end`; на інше повідомлення бота (крім `...`) → випадкове з `dunno_ask`. Без reply — мовчати.

Відповідь завжди йде reply'єм на повідомлення-джерело (якщо хендлер не сказав інакше), з `parse_mode=HTML`, без прев'ю посилань і з `allow_sending_without_reply=True`. Кожне оброблене повідомлення збільшує `processed`, кожна надіслана відповідь — `responded` (P18).

### 5.2 Інвентар функцій для перенесення

| Група | Що | Звідки в `legacy/` |
|---|---|---|
| Правила | 32 правила (31 після злиття дубліката) (glory.*, bandera.*, vinnytsia, kherson (злити дублікат), chornobaivka, belarus, warship, russophobia.*, huyryk, putin.*, arestovych, yermak (emoji), avakov, yushchenko.*, shrek, joke.*) | `src/regexp/index.ts`, `utils.ts` |
| Російська | пул відповідей: `ua-hostile-generic` + `ua-hostile-russian` + `ua-hostile-piss` + 9 рядків з `module-ru.ts` | `src/neural/modules/module-ru.ts`, `src/data/responses/` |
| Команди | `market.rate.all`, `market.rate.currency` (сутність валюти) | `module-ua-market.ts` |
| | `alert.all`, `alert.rate`, `alert.sandwich` | `module-ua-alert.ts` |
| | `warship` (втрати ворога) | `module-ua-warship.ts` |
| | `age` (вік акаунта за ID) | `module-ua-age.ts` |
| | `statistics` («стата») | `module-ua-core.ts` |
| | `insult`, `praise`, `reaction.upvote`, `reaction.downvote` (+ струмені) | `module-ua-core.ts` |
| Балачки | 17 інтентів `chatter.*` (вкл. гімн, анекдот, Крим), 6 інтентів `love.*` | `module-ua-chatter.ts`, `module-ua-love.ts` |
| **Не переносимо** | `module-ru-hack`, REST/дашборд, Redis, лог повідомлень, кількість учасників, статуси kicked/muted | — |

---

## 6. Порядок виконання

```
P01 → P02 → P03 ─┬→ P10 → P11 ─┬→ P12 ───────────────┐
                 │             ├→ P13 → P14🟡 → P15 ─┤
                 │             ├→ P16 → P17a,b,c ────┼→ P20 → P21 → P30 → P31 → P32 → P40 → P41
                 │             └→ P18 ───────────────┘
Стан на 2026-12-11: усе до P41 включно ✅ — новий бот (`petlyuryk_mayachnya_bot`) працює в проді
на сервері власника (/opt/petlyuryk — тека довільна, `deploy/install-timer.sh`; compose-проєкт `petlyuryk-v4`, нічне автооновлення).
Відкрите: P14 п. 4 (розширити датасет), прибрати старий бот/Redis і `legacy/` після ~2026-12-25, ідеї P50+.
P14 (датасет) можна починати одразу після P02, паралельно
P50+ — лише після P41 і окремого рішення власника
```

---

## 7. Задачі

### Фаза 0 — Каркас і дані

#### P01 · Новий каркас проєкту (S) — ✅ зроблено
- ⚠️ Частина каркаса вже є (зроблено разом із P13): `pyproject.toml`, `src/petlyuryk/`, `tests/lang/`, `scripts/eval_lang.py`, `docs/`, `AGENTS.md`, Python-рядки в `.gitignore`. **Не видаляй і не перезаписуй їх**, лише доповнюй.
- **Кроки:**
  1. Гілка `v4` від `neural`. Перенести старий код у `legacy/` (`git mv`): `src/*.ts`, `src/data/`, `src/neural/`, `src/regexp/`, `src/rest/`, `src/store/`, `public/`, `package.json`, `package-lock.json`, `tsconfig.json`, `Dockerfile`, `docker-compose.yml`, `.eslintrc`, `.editorconfig`, `.dockerignore`, `.husky/`, `README.rst`. **`src/petlyuryk/` не чіпати.**
  2. **Не** запускати `uv init` — доповнити наявний `pyproject.toml`: `requires-python = ">=3.14"`, залежності: `aiogram`, `lingua-language-detector`, `rapidfuzz`, `regex`, `httpx`, `aiosqlite`, `pydantic-settings`, `pyyaml`. Dev: `pytest`, `pytest-asyncio`, `ruff`, `mypy`, `types-PyYAML`.
  3. Структура:
     ```
     src/petlyuryk/
       __main__.py        config.py      logging.py
       pipeline.py        bot.py         storage.py     http.py    resources.py
       lang/             # детектор мови (вже є, P13)
       handlers/rules.py  handlers/russian.py  handlers/intents.py  handlers/dunno.py
       features/market.py features/alert.py features/warship.py features/age.py features/stats.py
       data/              # YAML (P02) і lexicon/ (вже є)
     tests/
     ```
  4. `ruff` (line-length 110, правила `E,F,I,UP,B,ASYNC`), `mypy` (`check_untyped_defs = true`), `.editorconfig` (4 пробіли для `.py`), `.gitignore` (Python-рядки вже додано).
- **Приймання:** `uv run pytest` (порожній тест-смоук), `ruff` і `mypy` зелені; `legacy/` містить старий код.

#### P02 · Перенести дані в YAML (M) — *P01* — ✅ зроблено
- **Файли:** `src/petlyuryk/data/responses.yaml`, `src/petlyuryk/data/rules.yaml`, `src/petlyuryk/data/intents.yaml`, `src/petlyuryk/resources.py` (завантаження через `importlib.resources` + валідація pydantic-моделями). Назва модуля не `data.py`, бо `petlyuryk/data/` уже пакет.
- **Кроки:**
  1. `responses.yaml` — усі пули з `legacy/src/data/responses/*.json` і `praises/`, `insults/` дослівно, плюс інлайн-масиви з TS-модулів. Пул `russian` = три hostile-пули + 9 рядків із `module-ru.ts`.
  2. `rules.yaml` — кожне правило з `legacy/src/regexp/index.ts`:
     ```yaml
     - intent: glory.ukraine
       triggers:
         - { match: end, pattern: 'Слава Україні', flags: i }
       responses: ['Героям Слава!']
       probability: 1.0
     ```
     `match` ∈ `part|full|start|end|raw` (як `matchPart/Full/Start/End` у `utils.ts`; `raw` — без обгортки, для emoji-правила). Два правила `kherson` злити в одне (вийшло 31 правило).
  3. `intents.yaml` — кожен інтент з `legacy/src/neural/modules/*` (крім `ru`, `ru-hack`): `utterances`, `answers` або `handler: <назва>`, сутності (`currency` з `module-ua-market.ts`).
  4. Словники детектора вже є (`src/petlyuryk/data/lexicon/`), їх не чіпати.
- **Приймання:** тест завантажує всі YAML без помилок; кількість правил = 31 (32 у старому коді, два `kherson` злито), інтентів = кількість у legacy мінус `None`-корпуси; жоден текст відповіді не загубився (тест порівнює множину рядків зі старими JSON).

#### P03 · Специфікація зі старих тестів (S) — *P02* — ✅ зроблено
- **Кроки:** перенести кейси з `legacy/src/regexp/index.test.ts` (117) і `legacy/src/neural/index.test.ts` у `tests/spec/rules.yaml` і `tests/spec/intents.yaml` у форматі `{ text, expect_intent | null }`. Кейси «російська» з neural-тестів перенести в `tests/spec/russian.yaml` (`expect: RU`), «українська нейтральна» — з `expect: UK`.
- **Приймання:** YAML-файли існують і читаються; тести, які їх використовують, з'являться в P12/P13/P16.

- **Результат P03:** `tests/spec/{rules,intents,russian,ignored}.yaml` (117 / 524 / 56 / 145 кейсів). Формат: `expect_intent` або `not_intent` (правила й інтенти), `expect: RU` (російські), `expect_not: RU` (ігноровані; у старих тестах це «ukrainian.none», повтори, смайли, сміх). Усі 117 кейсів `rules.yaml` вже перевірено проти `src/petlyuryk/data/rules.yaml` тимчасовим скриптом — розбіжностей нуль.
- **Відомі розбіжності детектора зі специфікацією (для P14/P15, не помилки P03):**
  - `russian.yaml`: 13 кейсів детектор не ловить — одиночні слова без маркерів і з упевненістю lingua < 0.9 (`всу`, `ебут`, `лично`, `благодарю`, `украина`, `челюсть`, `путин`, `закрепить`), літери `ы ё ъ э` поодинці (замало літер) і `ЬІ` (м'який знак + українська «І», імітація «ы»).
  - `ignored.yaml`: 2 кейси детектор помилково вважає російськими — `пищить` (українське слово) і `ющенко` (прізвище). Це кандидати у `config/exceptions.txt` (файл власника, виконавці його не чіпають — лише повідомити).
  - Сміх і розтягнуті вигуки (`ахпхпхпх`, `ОООООО`) тепер ігноруються детектором (додано в рамках P03).

### Фаза 1 — Ядро

#### P10 · Конфіг і логування (S) — *P01* — ✅ зроблено
- `config.py` (pydantic-settings, префікс `PETLYURYK_`): `TELEGRAM_TOKEN` (обов'язковий), `DB_PATH` (`/data/petlyuryk.db`, у контейнері), `LOG_LEVEL` (`INFO`), `ALERTS_URL` (`https://vadimklimenko.com/map/statuses.json`), `RU_MIN_CONFIDENCE` (`0.85`, для фраз без явних маркерів), `RU_SINGLE_WORD_MIN_CONFIDENCE` (`0.9`), `UK_MIN_SHARE` (`0.85`), `RU_REPLY_PROBABILITY` (`1.0`), `RU_COOLDOWN_SECONDS` (`120`). `.env.example`. Три пороги детектора передаються в `DetectorConfig` (P13).
- Логування: stdlib `logging`, формат `ts level event key=value`. Текст повідомлень — лише на `DEBUG`.
- **Приймання:** без токена — зрозуміла помилка й вихід з кодом 1.

#### P11 · Конвеєр обробки (S) — *P10* — ✅ зроблено
- `pipeline.py`: `@dataclass Request(id, chat_id, chat_title, is_group, user_id, username, first_name, text, is_bot_trigger, reply_to: ReplyTo | None)`, `ReplyTo(message_id, user_id, text, is_addressed_to_bot)`, `Response(intent, text, reply_to_message_id | None)`.
- `Pipeline` — список async-хендлерів `(Request) -> Response | None`; перший не-`None` виграє (аналог `legacy/src/controller.ts`).
- Фікстура `make_request(**overrides)` для тестів.
- **Приймання:** юніт-тести порядку хендлерів.

#### P12 · Правила-регулярки (M) — *P11, P03* — ✅ зроблено
- `handlers/rules.py`: компіляція `rules.yaml` через `regex`. Обгортки дослівно з `legacy/src/regexp/utils.ts`: `MSG_START = ^\s*`, `MSG_END = \s*(?:\.|\?|,|!)*?$`, роздільник `(?:^|\s|\.|\?|,|!)` / `(?:$|\s|\.|\?|,|!)`. Прапорець `i` лише там, де він є в оригіналі: `glory.capitalize` чутливе до регістру!
- `probability` < 1 → `random.random()`; у тестах випадковість вимикається (параметр).
- **Приймання:** **100 %** кейсів з `tests/spec/rules.yaml`.
- **Доповнення 2026-12-11 (власник):** правило `anatoliy` — «восьмибітний» у будь-якій формі (також «8-бітний», «восьмибитный») → «Дякую, Толік.» / «Тут що, Толік є?» / «А де Анатолій?»; 15 кейсів у `tests/spec/rules.yaml`. Нові жарти додаються так само: правило в `rules.yaml` + кейси в spec. **Перенесено 2026-12-11:** `rules.yaml` тепер у `config/rules.yaml` (поза пакетом), шлях `PETLYURYK_RULES_PATH`; `RulesFile` перечитує його щохвилини (`watch_rules`), зламаний файл не валить бота — лишаються попередні правила, помилка в лозі; перевірка — `python -m petlyuryk.check_config`. `Resources` більше не містить `rules` (див. `load_rules`, `rule_responses`).

#### P13 · Детектор мови uk/ru (L) — ✅ ВИКОНАНО 2026-12-11
Зроблено до P01, тому файли вже лежать у репозиторії. Документація: **`docs/lang-detector.md`**.
- **Код:** `src/petlyuryk/lang/` (`detector.py`, `lexicon.py`, `backends.py`, `evaluation.py`); словники в `src/petlyuryk/data/lexicon/`; тести в `tests/lang/`; `scripts/eval_lang.py`; мінімальний `pyproject.toml`.
- **Інтерфейс для решти задач:**
  ```python
  from petlyuryk.lang import Detector, DetectorConfig, Lexicon, default_scorer
  detector = Detector(config=DetectorConfig(uk_min_share=..., ru_min_confidence=..., ru_single_word_min_confidence=...),
                      scorer=default_scorer())   # створити ОДИН раз на старті (lingua вантажить моделі)
  det = detector.detect(text)   # Detection(lang: 'RU'|'UK'|'UNKNOWN', confidence, ru_tokens, uk_tokens, neutral_tokens, reason, tokens)
  ```
  Детектор синхронний і швидкий (< 1 мс без lingua); у async-коді викликати напряму.
- **Відхилення від початкового плану:** дані в `src/petlyuryk/data/` (а не в кореневій `data/`, яка в `.gitignore` і містить дані старого Redis); пороги за замовчуванням `ru_min_confidence = 0.85` (було 0.75); текст у лапках не рахується, якщо поза лапками є українські слова (`ignore_quotes`). Шаблон «-ать» свідомо не використовується: розмовні українські інфінітиви (чекать, казать) пишуться так само.
- **Перевірено з lingua (2026-12-11, Python 3.14, lingua 2.2.0):** `LinguaScorer` працює; на датасеті 356 фраз precision(RU) = 1.000, recall(RU) = 0.945 (лише правила: 0.932). Зниження `ru_min_confidence` до 0.55–0.7 дає +1–3 спіймані фрази ціною 2 хибних RU на українській — тому лишили 0.85.

#### P14 · Датасет і метрики детектора (M) — 🟡 ЧАСТКОВО (розмітку перевірено власником)
Уже є: `tests/lang/dataset.yaml` (356 фраз, з них 110 — контрольний набір), `tests/lang/review.csv`, `scripts/eval_lang.py` (метрики, CSV, `--private` для експорту чату), `tests/lang/test_quality.py` (поріг precision ≥ 0.97, recall ≥ 0.90; без lingua тег `hard_ru` не рахується). Поточні метрики: з lingua precision 1.00, recall 0.945; лише на правилах — 1.00 / 0.93. Мітки перевірено власником 2026-12-11 (`reviewed: true`).

Залишилось:
1. ~~Перевірка розмітки власником~~ — зроблено. Наслідок: цитата рахується, якщо поза лапками немає українських слів (див. `docs/lang-detector.md`).
2. Перший прогін у CI **з lingua** (P31): переглянути вивід `test_quality`. Якщо з'являться хибні RU на тегах `shared_words`/`short` — підняти `ru_min_confidence`/`ru_single_word_min_confidence`; якщо `LinguaScorer` падає — виправити виклик API lingua.
3. ✅ 2026-12-11 власник прогнав експорт групи (36 255 повідомлень, 929 → RU, з них 146 — лише за lingua, серед яких багато хибних). **Рішення власника:** `PETLYURYK_RU_REQUIRE_MARKER=true` (за замовчуванням) — без явно російського слова бот не реагує (`DetectorConfig.require_ru_marker`); власник додав у `config/exceptions.txt`: пищить, чо, щас, ваще, понятно, опять. Тести якості міряють детектор **без** `exceptions.txt` (`Lexicon.without_exceptions()`), щоб вибір власника не ламав CI. Метрики на датасеті: без виключень і без strict — 1.000/0.945; strict — ≈0.93; strict + виключення власника (як у проді) — 1.000/0.870.
   Було: опційно власник проганяє `uv run python scripts/eval_lang.py --private result.json` на експорті своєї групи і додає знайдені помилки в датасет.
4. Додати ще ≥ 50 фраз з тегами, яких мало (`mixed_quote`, `threshold`, `latin_i`), щоб вийти на 400+.

#### P15 · Російська реакція (S) — *P13* — ✅ зроблено
- `handlers/russian.py`: якщо `detect().lang == 'RU'` → відповідь із пулу `russian`, `intent='russian'`.
- **Кулдаун:** не частіше ніж раз на `RU_COOLDOWN_SECONDS` (120 с) для пари (chat_id, user_id), у пам'яті (`dict` з часом останньої відповіді; після рестарту скидається, це нормально). Під час кулдауну російське повідомлення ігнорується мовчки: не відповідаємо, але `processed` рахуємо. Кулдаун стосується **лише** російської реакції, а не правил-регулярок чи команд.
- `RU_REPLY_PROBABILITY` (за замовчуванням 1.0) застосовується після кулдауну.
- **Приймання:** тести з фіктивним детектором і підмінним годинником: RU → відповідь; RU через 30 с від тієї ж людини → тиша; RU від іншої людини → відповідь; RU через 121 с → відповідь; UK → тиша.

#### P16 · Розпізнавання команд (M) — *P11, P03* — ✅ зроблено
- `handlers/intents.py`: нормалізація тексту → для кожного інтенту найкращий `rapidfuzz.fuzz.WRatio` серед `utterances`; спершу точний збіг, далі нечіткий з порогом `85` (налаштовується на `tests/spec/intents.yaml`). Сутність `currency` — пошук будь-якого синоніма з `intents.yaml` у тексті (заміна `@currency` у прикладах).
- Повертає `(intent, score, entities)`; виконання дії — в P17.
- **Приймання:** ≥ **90 %** кейсів з `tests/spec/intents.yaml`; жоден кейс «українська нейтральна» не дає інтенту, якщо до бота не звертались.
- **Результат P16:** `IntentMatcher.match(text) -> IntentMatch(intent, score, entities, exact) | None` і `is_addressed(request)`. Замість чистого `WRatio` — F1 по словах (точний збіг / спільна основа / `fuzz.ratio` ≥ 85 для слів від 5 літер), поріг **0.5** на шкалі 0–1; на `tests/spec/intents.yaml` — **100 %** (524/524). `WRatio` по всьому рядку давав хибні збіги на коротких словах («гімно» → гімн), тому від нього відмовились. Поле `exact` потрібне P17c (insult/praise: лише нечіткий збіг → «Мені здалось, чи ти биканув?»).

#### P17a · Зовнішні API: курси, тривоги, втрати (M) — *P16* — ✅ зроблено
- `http.py`: спільний `httpx.AsyncClient`, таймаут 5 с, `get_json(url, ttl=60)` з кешем у пам'яті.
- `market.py` — PrivatBank (`/p24api/pubinfo?json&exchange&coursid=5`) і Coinbase (`/v2/exchange-rates?currency=`), формати відповідей і гілки (`uah`, `usd/eur`, `rub` → «Стабільно йде на дно.», крипта) — як у `legacy/.../module-ua-market.ts`.
- `alert.py` — `ALERTS_URL`, тексти й пороги (`<1`, `<3`, `<6`) — як у legacy.
- `warship.py` — `russianwarship.rip/api/v1/statistics/latest`; список категорій узяти з legacy і доповнити полями, **які реально є у відповіді API** (наприклад `uav_systems`).
- **Кожен** хендлер у `try/except` → «Щось зламалось, спробуй пізніше.»
- **Приймання:** тести з `respx`-моками, включно з «API не відповідає 10 с» → помилкова відповідь за ≤ 6 с.
- **Результат P17a:** `HttpClient.get_json(url, ttl)` (загальний таймаут через `asyncio.timeout`, кеш лише успішних відповідей; TTL: курси 60 с, тривоги 30 с, втрати 600 с). Функції `market_all(http)`, `market_currency(http, code)`, `alert_all(http, url)`, `alert_rate(http, url)`, `warship(http)` повертають готовий текст і ніколи не кидають винятків. Структуру відповідей API звірено з живими ендпоінтами 2026-12-11; у втрати додано 8 нових категорій (`uav_systems` та ін.). Назви регіонів екрануються для `parse_mode=HTML`. **Виправлення після P40 (2026-12-11):** API оголошує тривоги переважно по районах (`enabled` області = false), тож область тепер «під тривогою», якщо тривога в ній або в будь-якому районі; райони перелічуються. Тривоги довші за 30 днів (Крим, Севастополь, Луганщина) — окремим рядком «Постійна тривога» і не рахуються в «рівень тривоги». Тест на реальному знімку API — `tests/fixtures/alerts_2026-12-11.json`. Рішення власника: у загальному списку — **лише області** (без районів); новий запит «Петлюрику, тривога <місто/область>» → «🔴 … — тривога» (з районами) або «🟢 … — тривоги немає» (`find_region`, `format_region`; до `alert.all` додано приклади «тривога», «чи є тривога»).

#### P17b · Вік акаунта (S) — *P16* — ✅ зроблено
- Перенести таблицю з `module-ua-age.ts` і **увімкнути лінійну інтерполяцію** (у legacy вона закоментована). Нові опорні точки — лише з відкритого джерела з посиланням у коментарі (напр. `wjclub/telegram-bot-getids`); **не вигадувати**. Якщо джерела немає — залишити старі точки й екстраполяцію за двома останніми.
- Відповідь на reply боту — «22.05.1879», як у legacy.
- **Результат P17b:** `features/age.py: age_answer(request)`, `estimate_created(user_id)`. 48 опорних точок з GetIDsBot (MIT, коміт `0bb2e75` від 2026-03-07; 43 старі + 5 нових до 2025-09), лінійна інтерполяція; після останньої точки — екстраполяція за двома останніми, не пізніше поточної дати.

#### P17c · Реакції, похвала/образи, балачки, «не знаю» (M) — *P16, P18* — ✅ зроблено
- Статичні відповіді з `answers` (chatter, love, alert.sandwich).
- `insult` / `praise`: точний збіг → відповідь з пулу; лише нечіткий → «Мені здалось, чи ти биканув?» (аналог `score < 0.95` у legacy).
- `reaction.upvote` / `reaction.downvote`: логіка reply-адресата і «nice try» — дослівно з `module-ua-core.ts`; `downvote` збільшує лічильник струменів чату (P18).
- `handlers/dunno.py` — правило 5.1 п. 8.
- **Приймання:** тест на кожну гілку upvote/downvote/dunno.
- **Результат P17c:** `handlers/intents.py: IntentsHandler(storage=, http=, alerts_url=)` — хендлер конвеєра: `is_addressed` → `IntentMatcher` → відповідь (`intent.<id>`), диспетчер `handler:` з `intents.yaml` на функції `features/*`. Низький score: `score < min_score` → `low_score_answer` (exact-збіг завжди 1.0). Реакції upvote/downvote, «nice try» і `bump_piss` — як у legacy (струмінь рахується завжди). `handlers/dunno.py: DunnoHandler` — останній у конвеєрі. **Доповнення 2026-12-11 (рішення власника):** інформаційні команди (`warship`, `alert.all`, `alert.rate`, `market.rate.all`, `market.rate.currency`; налаштовується `PETLYURYK_UNADDRESSED_INTENTS`) працюють у групі **без звертання**, якщо повідомлення ≤ 4 змістовних слів, score ≥ 0.6 і та сама команда в чаті не відповідала без звертання останні 60 с (`PETLYURYK_UNADDRESSED_COOLDOWN_SECONDS`). Матчер тепер не вважає командою текст, що точно дорівнює фразі з `dunno.utterances` («все», «гімно»), якщо це не приклад інтенту; spec P16 лишився 100 %.

#### P18 · SQLite: лічильники і «стата» (S) — *P11* — ✅ зроблено
- `storage.py`: таблиця `chats(chat_id TEXT PRIMARY KEY, title TEXT, processed INT, responded INT, piss INT, updated_at TEXT)`. Атомарні `INSERT … ON CONFLICT DO UPDATE SET x = x + 1`. Схема створюється на старті (`PRAGMA user_version` для майбутніх міграцій), `journal_mode=WAL`.
- `features/stats.py` — текст як у legacy: «У чаті {назва} було оброблено {N} повідомлень та надіслано {M} відповідей. Струменів відправлено: {P}.»
- **Приймання:** тести на тимчасовій БД, включно з 100 паралельними інкрементами.
- **Результат P18:** `Storage` (async context manager; `bump_processed/bump_responded/bump_piss(chat_id, title)`, `get_chat`, `ping` для P21), `features/stats.py: stats_answer(request, storage)`. `chat_id` — `INTEGER`, а не `TEXT` (ID Telegram — цілі числа). `title=None` не затирає збережену назву. Якщо чату ще немає в БД — `stats_answer` повертає `None` (бот мовчить, як у legacy).

### Фаза 2 — Telegram

#### P20 · Бот на aiogram (L) — *P12, P15, P17a–c, P18* — ✅ зроблено (без перевірки на живому Telegram — це P40)
- `bot.py`: `Dispatcher` + `Router`; хендлери `message(F.text)` і `my_chat_member`. Перетворення `Message → Request` за розділом 5.1 (фільтр, тригер, reply-адресат).
- Надсилання: `reply_parameters=ReplyParameters(message_id=…, allow_sending_without_reply=True)`, `parse_mode=HTML`, `link_preview_options=LinkPreviewOptions(is_disabled=True)`. Помилки Telegram (`TelegramForbiddenError`, `TelegramBadRequest`) — лог `WARNING`, без падіння. На 429 — повтор після `retry_after` (aiogram middleware або ручний retry один раз).
- Запуск: `await bot.delete_webhook(drop_pending_updates=True)`, `dp.start_polling(bot, allowed_updates=['message','my_chat_member'])`. Graceful shutdown на SIGTERM: закрити httpx і SQLite.
- `__main__.py`: `python -m petlyuryk`.
- **Приймання:** юніт-тести перетворення `Message → Request` на 6+ фікстурах (приват, група з тригером, група без, reply боту, reply іншому, переслане); ручна перевірка на **тестовому** боті (P40).
- **Результат P20:** `bot.py`: чисті `message_to_request`, `is_bot_added`, `BotLogic` (повертає `Outgoing`, нічого не надсилає сам), `send_with_retry` (один повтор на 429; інші помилки Telegram — WARNING), `build_pipeline` (rules → russian → intents → dunno), `run_bot`. Додатково до плану: ігноруються `is_automatic_forward` (пости каналу в групі обговорення); у форумах «відповідь» на корінь гілки не вважається reply, а відповідь іде в ту саму гілку (`message_thread_id`); `/start@bot` теж працює; невалідний токен → `invalid_token` і код виходу 1. Старт перевірено до `getMe` (lingua, SQLite підіймаються); з робочої машини api.telegram.org недоступний.

#### P21 · Healthcheck (S) — *P20* — ✅ зроблено
- Фонова задача раз на 30 с пише час у `/tmp/heartbeat`; `petlyuryk.healthcheck` завершується з кодом 1, якщо файлу немає або він старший за 90 с.
- **Результат P21:** `petlyuryk/healthcheck.py`; серцебиття пишеться лише коли `storage.ping()` успішний; шлях — `PETLYURYK_HEARTBEAT_PATH` (за замовчуванням `/tmp/heartbeat`); задача стартує після `getMe` і скасовується при зупинці.

### Фаза 3 — Docker і CI/CD

#### P30 · Dockerfile і compose (S) — *P21* — ✅ файли готові, збірку перевірить CI (P31)
```dockerfile
FROM ghcr.io/astral-sh/uv:python3.14-bookworm-slim AS build
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src ./src
RUN uv sync --frozen --no-dev

FROM python:3.14-slim-bookworm
WORKDIR /app
COPY --from=build /app /app
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1
RUN useradd -r -u 10001 bot && mkdir /data && chown bot /data
USER bot
VOLUME /data
HEALTHCHECK --interval=30s --timeout=5s CMD python -m petlyuryk.healthcheck
CMD ["python", "-m", "petlyuryk"]
```
`compose.yaml`: один сервіс `bot`, `image: ghcr.io/anian-igor/petlyuryk:${TAG:-latest}`, `env_file: .env`, том `./state:/data` (не `./data` — там лежать дані старого Redis), `restart: unless-stopped`, `stop_grace_period: 30s`, логи `json-file` (`max-size: 10m`, `max-file: 3`). **Жодних опублікованих портів.**
- **Приймання:** `docker compose up` на тестовому токені працює; ~~образ < 200 МБ~~ — **недосяжно**: бінарник `lingua-language-detector` 2.2 містить моделі всіх мов і важить ~290 МБ сам по собі; очікуваний розмір образу ~450 МБ. Для домашнього сервера прийнятно.
- **Результат P30:** `Dockerfile` (як вище + `--no-editable`, кеш uv, `start-period=60s` для healthcheck, змінні `PETLYURYK_DB_PATH`/`PETLYURYK_HEARTBEAT_PATH`), `.dockerignore` (білий список: `pyproject.toml`, `uv.lock`, `src/`), `compose.yaml`. На робочій машині Docker немає — образ зібрано не було.

#### P31 · GitHub Actions (S) — *P30* — ✅ файли готові, перший запуск — після пуша `v4`
- `ci.yml` (push/PR): `astral-sh/setup-uv`, `uv sync`, ruff, mypy, pytest (включно з порогом детектора).
- `release.yml` (push у `v4`, згодом у основну гілку): збірка і пуш у GHCR з тегами `sha-<short>` і `latest` (`docker/build-push-action`, `permissions: packages: write`).
- `dependabot.yml`: `uv`, `github-actions`, `docker` — щотижня.
- Видалити старий `.github/workflows/neural.yaml`.
- **Результат P31:** `ci.yaml` (усі гілки, крім `v4`, і PR: ruff, format, mypy, pytest, `eval_lang.py` з lingua), `release.yaml` (push у `v4`: тести → збірка amd64 і димова перевірка в контейнері (lingua, детектор, вихід без токена) → публікація `linux/amd64,linux/arm64` з тегами `sha-<short>` і `latest`), `dependabot.yml` (uv, github-actions, docker; щотижня, у `v4`). Версії дій — актуальні на 2026-12-11 (checkout v7, setup-uv v10.4.2 (тегу `v10` у setup-uv немає, лише повні версії), docker/* v4–v7). Перший CI-прогін із lingua закриває пункт P14 «перевірити в CI».

#### P32 · Автооновлення на локальному сервері (S) — *P31* — ✅ зроблено (на сервері не перевірено)
Сервер локальний, тож GitHub до нього не достукається. Оновлення **тягне сам сервер**:
- `deploy/update.sh`: `cd /opt/petlyuryk && docker compose pull -q bot && docker compose up -d bot && docker image prune -f`.
- `deploy/petlyuryk-update.service` + `.timer` (systemd, **раз на ніч о 04:00 за Києвом** — рішення власника 2026-12-11) або рядок для `crontab`.
- GHCR-пакет **публічний**: після першого пуша в налаштуваннях пакета на GitHub виставити *Visibility: Public*. `docker login` на сервері не потрібен.
- `deploy/README.md` — інструкція встановлення в 5 кроків.
- **Приймання:** пуш у гілку → нова версія на сервері наступної ночі без ручних дій (або одразу — `sudo deploy/update.sh`).
- **Результат P32:** `deploy/update.sh` перезапускає контейнер лише якщо образ змінився, чекає `healthy` до 3 хв, інакше відкочується на попередній образ (`docker tag <old> …:latest`) і виходить з кодом 1; `docker image prune` — лише після успіху. Сценарії «той самий образ / новий healthy / новий unhealthy → відкат / перший запуск» перевірено із заглушкою `docker`. Таймер: `OnCalendar=*-*-* 04:00:00 Europe/Kyiv`, `RandomizedDelaySec=15min`, `Persistent=true`. Скрипт не робить `git pull`: зміни в `compose.yaml`/`deploy/` на сервер переносяться вручну. **Доповнення:** тека встановлення довільна — `update.sh` визначає її за своїм розташуванням (або `PETLYURYK_DIR`), systemd-unit генерує `deploy/install-timer.sh [ТЕКА]` (статичний `.service` прибрано); теки бази й виключень можна винести через `PETLYURYK_STATE_DIR`/`PETLYURYK_CONFIG_DIR` у `.env` (інтерполяція в `compose.yaml`).

### Фаза 4 — Перемикання (виконує власник)

#### P40 · Репетиція на тестовому боті (власник + чекліст) — ✅ 2026-12-11 (знайдено й виправлено тривоги по районах)
1. BotFather → новий тестовий бот → **Group Privacy: Disabled** (інакше бот не бачить повідомлень групи).
2. Тестова група з 2–3 людьми, запуск нової версії з тестовим токеном.
3. Чекліст: `/start`; «Слава Україні» → «Героям Слава!»; «україна» → про велику літеру; 10 російських фраз (короткі, довгі, суржик) → реакція; 10 українських, **включно зі словами, спільними для обох мов** → тиша; «Петлюрику, курс / де тривога / русня / стата / скільки коштує біток»; reply боту «тут струмінь» → лічильник у «статі» зріс; reply на повідомлення бота з незрозумілим текстом → ланцюжок «не знаю».
4. Хибні спрацювання → додати в `tests/lang/dataset.yaml`, підправити P13, повторити.

#### P41 · Бойове перемикання (простій ~1 хв) — ✅ 2026-12-11 (новий бот у проді; старий каталог і Redis тримати до ~2026-12-25)
1. На сервері в каталозі старого бота: `docker compose down` (зупиняє бот, Redis і RedisInsight; відкриті порти 2205/2206 зникають).
2. У новому каталозі (`/opt/petlyuryk`) `.env` з **тим самим бойовим токеном** → `docker compose up -d`. Групи, юзернейм і налаштування прив'язані до токена, тож учасники нічого не помітять.
3. Якщо в логах `Conflict: terminated by other getUpdates request`, десь ще працює старий процес: знайти й зупинити.
4. Перевірка: смоук із P40 у реальній групі, `docker compose ps` → `healthy`.
5. **Відкат:** `docker compose down` у новому каталозі → `docker compose up -d` у старому. Старий каталог і образи тримати 2 тижні, потім видалити разом із `legacy/` (окремий PR).

### Фаза 5 — Ідеї на потім (лише після P41 і рішення власника)

- **P50 Ескалація:** лічильник російських повідомлень на (чат, користувач) у SQLite (без текстів), що жорсткіші відповіді для рецидивістів.
- **P51 Заохочення:** зрідка хвалити користувача, який раніше писав російською, а тепер пише українською.
- **P52 Налаштування чату:** команда для адмінів групи `/suvorist 1–3` (поріг детектора, ймовірність відповіді).
- **P53 Транслітерація:** розпізнавати російську латиницею («privet kak dela»).
- **P54 LLM-фолбек:** лише для класифікації складних випадків. Не для генерації відповідей: вартість, затримка, і моделі часто відмовляються писати образи.

---

## 8. Відкриті питання

Усі блокуючі питання вирішено (розділ 2). **`config/exceptions.txt`** (перенесено з `src/petlyuryk/data/lexicon/` 2026-12-11) власник наповнює сам; виконавцям його не чіпати. Файл не вшитий у пакет: compose монтує `./config` у `/app/config:ro`, бот перечитує файл раз на хвилину (`ExceptionsFile`, `watch_exceptions`, `PETLYURYK_EXCEPTIONS_PATH`), тож кожен власник сервера править свою копію без перезбирання образу.
