# syntax=docker/dockerfile:1
# Петлюрик v4. Збірка: docker build -t petlyuryk .   Запуск: docker compose up -d
FROM ghcr.io/astral-sh/uv:python3.14-bookworm-slim AS build
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --no-install-project
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --no-editable

FROM python:3.14-slim-bookworm
WORKDIR /app
COPY --from=build /app/.venv /app/.venv
# Типовий файл виключень; на сервері compose підміняє теку config/ своєю (див. compose.yaml).
COPY config /app/config
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    PETLYURYK_DB_PATH=/data/petlyuryk.db PETLYURYK_HEARTBEAT_PATH=/tmp/heartbeat \
    PETLYURYK_EXCEPTIONS_PATH=/app/config/exceptions.txt PETLYURYK_RULES_PATH=/app/config/rules.yaml
RUN useradd -r -u 10001 bot && mkdir /data && chown bot /data
USER bot
VOLUME /data
# start-period: lingua завантажує моделі uk/ru кілька секунд
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 CMD ["python", "-m", "petlyuryk.healthcheck"]
STOPSIGNAL SIGTERM
CMD ["python", "-m", "petlyuryk"]
