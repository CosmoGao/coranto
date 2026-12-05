from datetime import UTC, datetime, timedelta

import pytest

from app.services.wall_service import health_error_summary, trend_periods


@pytest.mark.parametrize(("window", "days"), [("24h", 1), ("7d", 7)])
def test_trend_windows_are_adjacent_and_equal(window, days):
    now = datetime(2026, 11, 7, 4, 30, tzinfo=UTC)
    current, previous = trend_periods(window, now)
    assert current.end == now
    assert current.start == previous.end == now - timedelta(days=days)
    assert previous.start == now - timedelta(days=2 * days)


def test_health_error_text_uses_known_messages_only():
    assert health_error_summary(False, "FETCH_TIMEOUT") is None
    assert health_error_summary(True, "FETCH_TIMEOUT") == "采集超时，可稍后重试。"
    assert health_error_summary(True, "fixture raw error") == "采集失败，请检查信息源配置。"
