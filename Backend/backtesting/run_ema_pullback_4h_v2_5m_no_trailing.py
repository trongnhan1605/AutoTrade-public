from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any, Dict

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from DB import get_chart_data
from backtesting.adapters.ema_pullback_4h_v2 import EmaPullback4hV2Adapter
from backtesting.engine import TimelineBacktestEngine, _to_float
from strategies.ema_pullback_4h_persistent_arm_trailing_v2 import (
    BASE_RATIO,
    REPORT_PREFIX,
    ROUND_TRIP_FEE_BPS,
    SIGNAL_INTERVAL,
    SYMBOL,
    TP_R_MULTIPLE,
)
from strategies.strategy_shared_utils import ORDER_NOTIONAL_USD, PROVIDER


class NoTrailingTimelineBacktestEngine(TimelineBacktestEngine):
    def _apply_trailing_steps(self, high_price: float, low_price: float, event_time) -> int:
        return 0

    def _stop_exit_reason(self, position: Dict[str, Any]) -> str:
        return 'STOP_LOSS'


def _signal_markers_from_events(events: list[Dict[str, Any]]) -> list[Dict[str, Any]]:
    filled_keys = {
        (
            event.get('signal_time'),
            event.get('side'),
            round(_to_float(event.get('entry_price')), 4),
        )
        for event in events
        if event.get('type') == 'ORDER_FILLED'
    }
    markers: list[Dict[str, Any]] = []
    emitted_arms = set()
    current_arm = None
    current_arm_key = None

    for event in events:
        if event.get('type') != 'SIGNAL_4H_EVALUATED':
            continue
        time = event.get('signal_close_time') or event.get('time')
        if event.get('disarmed_reason'):
            current_arm = None
            current_arm_key = None
        if event.get('arm_action') in {'ARM_BUY', 'ARM_SELL'}:
            side = event.get('armed_after') or event.get('trend_side')
            current_arm_key = ('ARM', time, side)
            current_arm = {
                'time': time,
                'marker_type': 'ARM',
                'side': side,
                'price': event.get('close'),
                'decision_idx': event.get('decision_idx'),
                'label': event.get('arm_action'),
                'scope': 'filled_order_regime',
            }
        if not event.get('has_order_intent'):
            continue
        order = event.get('order') or {}
        order_key = (
            order.get('created_time') or time,
            order.get('side'),
            round(_to_float(order.get('entry_price')), 4),
        )
        if order_key not in filled_keys:
            continue
        if current_arm is not None and current_arm_key not in emitted_arms:
            emitted_arms.add(current_arm_key)
            markers.append(dict(current_arm))
        markers.append({
            'time': time,
            'marker_type': 'SIG',
            'side': order.get('side'),
            'price': order.get('entry_price') or event.get('ema34'),
            'decision_idx': event.get('decision_idx'),
            'label': event.get('order_action'),
            'entry_price': order.get('entry_price'),
            'stop_price': order.get('stop_price'),
            'take_profit_price': order.get('take_profit_price'),
            'expires_at': order.get('expires_at'),
            'scope': 'filled_order_no_trailing',
        })
    return markers


def run_no_trailing(
    *,
    start_date: str,
    end_date: str,
    provider: str,
    base_ratio: float,
) -> Dict[str, Any]:
    candles_4h = get_chart_data(
        symbol=SYMBOL,
        interval=SIGNAL_INTERVAL,
        start_date=start_date,
        end_date=end_date,
        provider=provider,
        include_flags=False,
    )
    candles_5m = get_chart_data(
        symbol=SYMBOL,
        interval='5m',
        start_date=start_date,
        end_date=end_date,
        provider=provider,
        include_flags=False,
    )
    if not candles_4h or not candles_5m:
        raise SystemExit('Missing 4h or 5m candles for requested range.')

    adapter = EmaPullback4hV2Adapter(
        candles_4h,
        base_ratio=base_ratio,
        tp_r_multiple=TP_R_MULTIPLE,
    )
    engine = NoTrailingTimelineBacktestEngine(
        adapter,
        candles_5m,
        execution_interval='5m',
        order_notional_usd=ORDER_NOTIONAL_USD,
        round_trip_fee_bps=ROUND_TRIP_FEE_BPS,
        base_ratio=base_ratio,
        tp_r_multiple=TP_R_MULTIPLE,
        trace_execution='none',
    )
    result = engine.run()
    result['signal_markers'] = _signal_markers_from_events(result.get('events') or [])
    result['events'] = []
    result['pending_orders'] = []
    result['meta'].update({
        'provider': provider,
        'symbol': SYMBOL,
        'requested_start_date': start_date,
        'requested_end_date': end_date,
        'actual_4h_start': candles_4h[0].get('timestamp'),
        'actual_4h_end': candles_4h[-1].get('timestamp'),
        'actual_5m_start': candles_5m[0].get('timestamp'),
        'actual_5m_end': candles_5m[-1].get('timestamp'),
        'strategy_adapter': 'EmaPullback4hV2Adapter',
        'trailing_enabled': False,
        'exit_rule': 'Initial stop and initial 3R take-profit only; no stop movement and no TP extension.',
        'fill_assumption': '5m candles use green open->low->high->close and red open->high->low->close; strategy emits order intents only after 4h signal close.',
    })
    result['summary']['trailing_enabled'] = False
    return result


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description='Run EMA Pullback 4H V2 with 5m execution and trailing disabled.')
    parser.add_argument('--start-date', default='2019-01-01')
    parser.add_argument('--end-date', default='2026-12-31')
    parser.add_argument('--provider', default=PROVIDER)
    parser.add_argument('--base-ratio', type=float, default=BASE_RATIO)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    result = run_no_trailing(
        start_date=args.start_date,
        end_date=args.end_date,
        provider=args.provider,
        base_ratio=args.base_ratio,
    )
    report_dir = BACKEND_DIR / 'strategies' / 'reports'
    report_dir.mkdir(parents=True, exist_ok=True)
    pnl_token = int(round(_to_float(result['summary']['net_profit'])))
    win_rate_token = f"{_to_float(result['summary']['win_rate']):.2f}".replace('.', '_')
    ratio_token = f"{args.base_ratio * 100:.1f}".replace('.', '_')
    output_path = report_dir / f'{REPORT_PREFIX}_5m_timeline_no_trailing_base_{ratio_token}_pnl_{pnl_token}_wr_{win_rate_token}.json'
    output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print('output=', output_path)
    print('summary=', json.dumps(result['summary'], ensure_ascii=False))


if __name__ == '__main__':
    main()
