from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from petlyuryk import healthcheck
from petlyuryk.healthcheck import beat, heartbeat_loop, is_healthy


def test_missing_file_is_unhealthy(tmp_path: Path) -> None:
    assert not is_healthy(tmp_path / "nope")


def test_fresh_and_stale(tmp_path: Path) -> None:
    path = tmp_path / "hb"
    beat(path, now=1000)
    assert is_healthy(path, now=1089)
    assert not is_healthy(path, now=1091)


def test_garbage_is_unhealthy(tmp_path: Path) -> None:
    path = tmp_path / "hb"
    path.write_text("не число", encoding="utf-8")
    assert not is_healthy(path)


async def test_loop_writes_only_when_check_passes(tmp_path: Path) -> None:
    ok_path, bad_path = tmp_path / "ok", tmp_path / "bad"

    async def ok() -> bool:
        return True

    async def bad() -> bool:
        return False

    tasks = [
        asyncio.create_task(heartbeat_loop(ok_path, ok, interval=0.01)),
        asyncio.create_task(heartbeat_loop(bad_path, bad, interval=0.01)),
    ]
    await asyncio.sleep(0.05)
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    assert is_healthy(ok_path) and not bad_path.exists()


@pytest.mark.parametrize(("fresh", "code"), [(True, 0), (False, 1)])
def test_main_exit_code(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fresh: bool, code: int) -> None:
    path = tmp_path / "hb"
    if fresh:
        beat(path)
    monkeypatch.setenv("PETLYURYK_HEARTBEAT_PATH", str(path))
    with pytest.raises(SystemExit) as info:
        healthcheck.main()
    assert info.value.code == code
