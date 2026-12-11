from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

import pytest

from petlyuryk.features.age import BOT_ANSWER, POINTS, age_answer, estimate_created, format_date
from petlyuryk.pipeline import ReplyTo, Request

NOW = datetime(2026, 12, 11, tzinfo=UTC)


def ms(dt: datetime) -> int:
    return int(dt.timestamp() * 1000)


def test_points_sorted_and_include_legacy() -> None:
    ids = [p[0] for p in POINTS]
    assert ids == sorted(ids) and len(set(ids)) == len(ids)
    assert (1974255900, 1634000000000) in POINTS  # остання точка legacy
    assert len(POINTS) == 48


def test_exact_point() -> None:
    assert ms(estimate_created(805158066, NOW)) == 1563208000000


def test_interpolation_between_points() -> None:
    (id1, t1), (id2, t2) = (805158066, 1563208000000), (1974255900, 1634000000000)
    middle = estimate_created((id1 + id2) // 2, NOW)
    assert abs(ms(middle) - (t1 + t2) / 2) < 60_000


def test_below_first_point() -> None:
    assert ms(estimate_created(1, NOW)) == POINTS[0][1]


def test_extrapolation_capped_by_now() -> None:
    last_id, last_t = POINTS[-1]
    after = estimate_created(last_id + 10_000_000, NOW)
    assert ms(after) > last_t and after <= NOW
    assert estimate_created(10**12, NOW) == NOW


def test_format() -> None:
    assert format_date(datetime(2021, 10, 12, tzinfo=UTC)) == "12.10.2021"


def test_answers(make_request: Callable[..., Request]) -> None:
    own = age_answer(make_request(user_id=805158066), NOW)
    assert own == "Приблизна дата створення вашого акаунту - 15.07.2019."
    to_bot = ReplyTo(message_id=1, user_id=999, text="x", is_addressed_to_bot=True)
    assert age_answer(make_request(reply_to=to_bot), NOW) == BOT_ANSWER
    to_user = ReplyTo(message_id=1, user_id=805158066, text="x", is_addressed_to_bot=False)
    assert age_answer(make_request(user_id=1, reply_to=to_user), NOW) == (
        "Приблизна дата створення цього акаунту - 15.07.2019."
    )


@pytest.mark.parametrize("user_id", [1, 10**8, 10**9, 5 * 10**9, 9 * 10**9])
def test_never_raises(user_id: int) -> None:
    assert 2013 <= estimate_created(user_id, NOW).year <= 2026
