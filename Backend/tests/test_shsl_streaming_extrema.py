from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from strategies.shsl_1h_barrier_breakout_trailing_v1_base_2p0 import ShSl1hBarrierBreakoutAdapter


def _candle(open_time: datetime, high: float, low: float = 90.0, close: float = 100.0):
    return {
        'timestamp': open_time.isoformat(),
        'Open_price': close,
        'High_price': high,
        'Low_price': low,
        'Close_price': close,
        'Volume': 1.0,
    }


@pytest.mark.unit
def test_shsl_adapter_does_not_confirm_just_closed_candle_with_unclosed_right_candle():
    base = datetime(2025, 1, 1)
    candles = [
        _candle(base + timedelta(hours=0), high=100.0, low=95.0, close=98.0),
        _candle(base + timedelta(hours=1), high=90.0, low=85.0, close=88.0),
        _candle(base + timedelta(hours=2), high=120.0, low=115.0, close=118.0),
        _candle(base + timedelta(hours=3), high=100.0, low=90.0, close=95.0),
    ]
    adapter = ShSl1hBarrierBreakoutAdapter(candles)

    adapter.on_time(base + timedelta(hours=3), has_open_position=False)

    assert all(point['idx'] != 2 for point in adapter.peaks)
    assert all(point['idx'] != 2 for point in adapter.sh)


@pytest.mark.unit
def test_shsl_adapter_confirms_previous_candle_after_current_candle_closes():
    base = datetime(2025, 1, 1)
    candles = [
        _candle(base + timedelta(hours=0), high=100.0, low=95.0, close=99.0),
        _candle(base + timedelta(hours=1), high=120.0, low=110.0, close=118.0),
        _candle(base + timedelta(hours=2), high=112.0, low=100.0, close=105.0),
        _candle(base + timedelta(hours=3), high=108.0, low=99.0, close=104.0),
    ]
    adapter = ShSl1hBarrierBreakoutAdapter(candles)

    adapter.on_time(base + timedelta(hours=3), has_open_position=False)

    assert [(point['idx'], point['confirmed_at_idx']) for point in adapter.peaks] == [(1, 2)]
    assert adapter.peaks[0]['confirmed_candle_open_time'] == (base + timedelta(hours=2)).isoformat()
    assert adapter.peaks[0]['confirmed_at_time'] == (base + timedelta(hours=3)).isoformat()
    assert adapter.peaks[0]['usable_at_idx'] == 3
    assert adapter.peaks[0]['usable_at_time'] == (base + timedelta(hours=3)).isoformat()
