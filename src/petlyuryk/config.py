"""Конфігурація бота: змінні оточення з префіксом ``PETLYURYK_`` (і файл ``.env`` для локального запуску)."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from petlyuryk.lang import DetectorConfig


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="PETLYURYK_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    telegram_token: SecretStr = Field(description="Токен бота від @BotFather (обов'язковий).")
    db_path: Path = Path("/data/petlyuryk.db")
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    alerts_url: str = "https://vadimklimenko.com/map/statuses.json"

    # Детектор російської мови (див. docs/lang-detector.md):
    ru_min_confidence: float = Field(default=0.85, ge=0.0, le=1.0)
    ru_single_word_min_confidence: float = Field(default=0.9, ge=0.0, le=1.0)
    uk_min_share: float = Field(default=0.85, ge=0.0, le=1.0)
    # Реагувати лише тоді, коли в повідомленні є хоча б одне явно російське слово (рішення власника
    # 2026-12-11: без цього lingua давала хибні спрацювання на українських фразах).
    ru_require_marker: bool = True
    # Слова, на які бот не реагує ніколи. Файл перечитується під час роботи (раз на хвилину).
    exceptions_path: Path = Path("config/exceptions.txt")
    # Жарти на ключові слова (regexp-правила). Теж перечитуються під час роботи.
    rules_path: Path = Path("config/rules.yaml")

    # Реакція на російську:
    ru_reply_probability: float = Field(default=1.0, ge=0.0, le=1.0)
    ru_cooldown_seconds: int = Field(default=120, ge=0)

    # Команди, які працюють у групі без звертання «Петлюрику» (id з data/intents.yaml, через кому;
    # порожньо — вимкнути). Та сама команда без звертання — не частіше ніж раз
    # на UNADDRESSED_COOLDOWN_SECONDS у чаті.
    unaddressed_intents: str = "warship,alert.all,alert.rate,market.rate.all,market.rate.currency"
    unaddressed_cooldown_seconds: int = Field(default=60, ge=0)

    def unaddressed_intent_ids(self) -> list[str]:
        return [i.strip() for i in self.unaddressed_intents.split(",") if i.strip()]

    def detector_config(self) -> DetectorConfig:
        """Пороги детектора з налаштувань (решта параметрів — за замовчуванням)."""
        return DetectorConfig(
            uk_min_share=self.uk_min_share,
            ru_min_confidence=self.ru_min_confidence,
            ru_single_word_min_confidence=self.ru_single_word_min_confidence,
            require_ru_marker=self.ru_require_marker,
        )
