from __future__ import annotations

from datetime import datetime, timedelta

from strategies.msnr_1h_sweep_choch_retest_v1 import MsnrSweepChochRetestAdapter


def _candle(open_time: datetime, high: float, low: float, close: float):
    return {
        'timestamp': open_time.isoformat(),
        'Open_price': close,
        'High_price': high,
        'Low_price': low,
        'Close_price': close,
        'Volume': 1.0,
    }


def test_msnr_adapter_emits_long_after_htf_up_support_sweep_and_choch():
    base = datetime(2025, 1, 1)
    candles_4h = [
        _candle(base + timedelta(hours=0), 100, 90, 95),
        _candle(base + timedelta(hours=4), 110, 95, 108),
        _candle(base + timedelta(hours=8), 104, 92, 93),
        _candle(base + timedelta(hours=12), 112, 96, 111),
        _candle(base + timedelta(hours=16), 109, 101, 108),
        _candle(base + timedelta(hours=20), 118, 107, 117),
    ]
    candles_1h = [
        _candle(base + timedelta(hours=0), 100, 95, 98),
        _candle(base + timedelta(hours=1), 110, 100, 108),
        _candle(base + timedelta(hours=2), 105, 96, 97),
        _candle(base + timedelta(hours=3), 112, 101, 111),
        _candle(base + timedelta(hours=4), 109, 99, 100),
        _candle(base + timedelta(hours=5), 115, 102, 114),
        _candle(base + timedelta(hours=6), 112, 104, 111),
        _candle(base + timedelta(hours=7), 118, 113.5, 116),
        _candle(base + timedelta(hours=8), 119, 107, 118),
    ]
    adapter = MsnrSweepChochRetestAdapter(candles_4h, candles_1h)
    adapter.events_4h = [
        {
            'type': 'SL',
            'idx': 2,
            'time': (base + timedelta(hours=8)).isoformat(),
            'price': 92,
            'confirmed_at_time': (base + timedelta(hours=6)).isoformat(),
        }
    ]
    adapter.events_1h = [
        {
            'type': 'SL',
            'idx': 4,
            'time': (base + timedelta(hours=4)).isoformat(),
            'price': 114,
            'confirmed_at_time': (base + timedelta(hours=5)).isoformat(),
        },
        {
            'type': 'Peak',
            'idx': 5,
            'time': (base + timedelta(hours=5)).isoformat(),
            'price': 115,
            'confirmed_at_time': (base + timedelta(hours=6)).isoformat(),
        },
        {
            'type': 'SH',
            'idx': 5,
            'time': (base + timedelta(hours=5)).isoformat(),
            'price': 115,
            'confirmed_at_time': (base + timedelta(hours=6)).isoformat(),
        },
    ]

    intents = adapter.on_time(base + timedelta(hours=9), has_open_position=False)

    assert intents
    assert intents[-1]['side'] == 'BUY'
    assert intents[-1]['stop_price'] < intents[-1]['entry_price'] < intents[-1]['take_profit_price']
