import logging
from pathlib import Path

import pytest
from pydantic import ValidationError

from petlyuryk.__main__ import load_settings
from petlyuryk.config import Settings
from petlyuryk.logging import configure_logging, log_event


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Ізолювати від справжніх змінних оточення та .env у поточній теці."""
    import os

    for key in list(os.environ):
        if key.startswith("PETLYURYK_"):
            monkeypatch.delenv(key)
    monkeypatch.chdir(tmp_path)


def test_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PETLYURYK_TELEGRAM_TOKEN", "123:abc")
    s = Settings()  # type: ignore[call-arg]
    assert s.telegram_token.get_secret_value() == "123:abc"
    assert s.db_path == Path("/data/petlyuryk.db")
    assert s.log_level == "INFO"
    assert s.alerts_url == "https://vadimklimenko.com/map/statuses.json"
    assert (s.ru_min_confidence, s.ru_single_word_min_confidence, s.uk_min_share) == (0.85, 0.9, 0.85)
    assert s.ru_require_marker is True
    assert s.detector_config().require_ru_marker is True
    assert (s.ru_reply_probability, s.ru_cooldown_seconds) == (1.0, 120)


def test_token_is_not_leaked_in_repr(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PETLYURYK_TELEGRAM_TOKEN", "123:secret")
    assert "secret" not in repr(Settings())  # type: ignore[call-arg]


def test_env_overrides_and_detector_config(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PETLYURYK_TELEGRAM_TOKEN", "t")
    monkeypatch.setenv("PETLYURYK_UK_MIN_SHARE", "0.8")
    monkeypatch.setenv("PETLYURYK_RU_MIN_CONFIDENCE", "0.7")
    monkeypatch.setenv("PETLYURYK_RU_SINGLE_WORD_MIN_CONFIDENCE", "0.95")
    cfg = Settings().detector_config()  # type: ignore[call-arg]
    assert (cfg.uk_min_share, cfg.ru_min_confidence, cfg.ru_single_word_min_confidence) == (0.8, 0.7, 0.95)


def test_dotenv_file_is_read(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("PETLYURYK_TELEGRAM_TOKEN=from-file\n", encoding="utf-8")
    assert Settings().telegram_token.get_secret_value() == "from-file"  # type: ignore[call-arg]


def test_out_of_range_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PETLYURYK_TELEGRAM_TOKEN", "t")
    monkeypatch.setenv("PETLYURYK_UK_MIN_SHARE", "1.5")
    with pytest.raises(ValidationError):
        Settings()  # type: ignore[call-arg]


def test_missing_token_exits_with_code_1(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as info:
        load_settings()
    assert info.value.code == 1
    err = capsys.readouterr().err
    assert "PETLYURYK_TELEGRAM_TOKEN" in err and ".env.example" in err


def test_log_event_format(caplog: pytest.LogCaptureFixture) -> None:
    logger = logging.getLogger("petlyuryk.test")
    with caplog.at_level(logging.INFO, logger="petlyuryk.test"):
        log_event(logger, logging.INFO, "reply", chat=5, note="два слова", empty="")
    assert caplog.messages == ['reply chat=5 note="два слова" empty=""']


def test_log_event_respects_level(caplog: pytest.LogCaptureFixture) -> None:
    logger = logging.getLogger("petlyuryk.test2")
    with caplog.at_level(logging.INFO, logger="petlyuryk.test2"):
        log_event(logger, logging.DEBUG, "message", text="секрет")
    assert caplog.messages == []


def test_configure_logging_format(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("INFO")
    log_event(logging.getLogger("x"), logging.INFO, "startup", a=1)
    line = capsys.readouterr().err.strip()
    assert line.endswith(" INFO startup a=1") and line[4] == "-"


def test_unaddressed_intents(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PETLYURYK_TELEGRAM_TOKEN", "t")
    assert Settings().unaddressed_intent_ids()[0] == "warship"  # type: ignore[call-arg]
    monkeypatch.setenv("PETLYURYK_UNADDRESSED_INTENTS", " warship , statistics ,")
    assert Settings().unaddressed_intent_ids() == ["warship", "statistics"]  # type: ignore[call-arg]
    monkeypatch.setenv("PETLYURYK_UNADDRESSED_INTENTS", "")
    assert Settings().unaddressed_intent_ids() == []  # type: ignore[call-arg]
