from __future__ import annotations

from datetime import datetime

import pytest

from backtesting.engine import TimelineBacktestEngine


class OneSignalAdapter:
    strategy_name = 'OneSignal'

    def __init__(self):
        self.emitted = False

    def on_time(self, current_time: datetime, has_open_position: bool):
        if self.emitted or current_time < datetime(2025, 1, 1, 4, 0):
            return []
        self.emitted = True
        return [{
            'order_type': 'TEST_LIMIT',
            'side': 'BUY',
            'signal_time': '2025-01-01T04:00:00',
            'created_time': '2025-01-01T04:00:00',
            'expires_at': '2025-01-01T08:00:00',
            'entry_price': 100.0,
            'stop_price': 98.0,
            'take_profit_price': 106.0,
            'base_ratio': 0.02,
            'tp_r_multiple': 3.0,
        }]

    def summary(self):
        return {'signals_processed': 1}


@pytest.mark.unit
class TestTimelineBacktestEngine:
    def test_order_cannot_fill_before_signal_time(self):
        candles_5m = [
            {
                'timestamp': '2025-01-01T03:55:00',
                'Open_price': 105.0,
                'High_price': 106.0,
                'Low_price': 99.0,
                'Close_price': 104.0,
            },
            {
                'timestamp': '2025-01-01T04:00:00',
                'Open_price': 104.0,
                'High_price': 105.0,
                'Low_price': 100.0,
                'Close_price': 103.0,
            },
        ]

        result = TimelineBacktestEngine(
            OneSignalAdapter(),
            candles_5m,
            execution_interval='5m',
            order_notional_usd=1000.0,
            round_trip_fee_bps=0.0,
            base_ratio=0.02,
            tp_r_multiple=3.0,
        ).run()

        filled_orders = [item for item in result['pending_orders'] if item.get('status') == 'FILLED']

        assert len(filled_orders) == 1
        assert filled_orders[0]['filled_at_time'] == '2025-01-01T04:00:00'
        assert filled_orders[0]['filled_at_time'] >= filled_orders[0]['created_time']

