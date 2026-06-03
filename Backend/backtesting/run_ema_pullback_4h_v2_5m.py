from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any, Dict, Iterable, List

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from DB import get_chart_data
from strategies.ema_pullback_4h_persistent_arm_trailing_v2 import (
    BASE_RATIO,
    END_DATE,
    ORDER_NOTIONAL_USD,
    PROVIDER,
    REPORT_PREFIX,
    ROUND_TRIP_FEE_BPS,
    SIGNAL_INTERVAL,
    START_DATE,
    SYMBOL,
    TP_R_MULTIPLE,
    run_strategy_5m_simulation,
)
from strategies.strategy_shared_utils import _to_float


DEFAULT_PRINT_TYPES = {
    'SIGNAL_4H_EVALUATED',
    'ORDER_PLACED',
    'EXECUTION_CANDLE',
    'ORDER_FILLED',
    'TRAIL_UPDATED',
    'POSITION_CLOSED',
    'CANCELLED_EXPIRED_BEFORE_EXECUTION',
}


def _fmt_price(value: Any) -> str:
    try:
        return f'{float(value):.4f}'
    except (TypeError, ValueError):
        return '-'


def _compact_state(state: Dict[str, Any] | None) -> str:
    if not state:
        return '-'
    side = state.get('side') or '-'
    entry = _fmt_price(state.get('entry_price'))
    stop = _fmt_price(state.get('stop_price'))
    tp = _fmt_price(state.get('take_profit_price'))
    trail = state.get('trail_step_count')
    if trail is None:
        return f'{side} entry={entry} SL={stop} TP={tp}'
    return f'{side} entry={entry} SL={stop} TP={tp} trail={trail}'


def _event_line(event: Dict[str, Any]) -> str:
    event_type = event.get('type')
    time = event.get('time') or '-'
    if event_type == 'SIGNAL_4H_EVALUATED':
        order = event.get('order') or {}
        order_text = '-'
        if order:
            order_text = (
                f"{order.get('side')} entry={_fmt_price(order.get('entry_price'))} "
                f"SL={_fmt_price(order.get('stop_price'))} TP={_fmt_price(order.get('take_profit_price'))} "
                f"expires={order.get('expires_at')}"
            )
        return (
            f"{time} | 4H_SIGNAL idx={event.get('decision_idx')} "
            f"trend={event.get('trend_side')} arm {event.get('armed_before')}->{event.get('armed_after')} "
            f"arm_action={event.get('arm_action')} order_action={event.get('order_action')} "
            f"close={_fmt_price(event.get('close'))} ema34={_fmt_price(event.get('ema34'))} "
            f"ema89={_fmt_price(event.get('ema89'))} ema200={_fmt_price(event.get('ema200'))} "
            f"order={order_text}"
        )
    if event_type == 'ORDER_PLACED':
        return (
            f"{time} | ORDER_PLACED {event.get('side')} "
            f"entry={_fmt_price(event.get('entry_price'))} "
            f"signal={event.get('signal_time')} expires={event.get('expires_at')}"
        )
    if event_type == 'EXECUTION_CANDLE':
        path = ' -> '.join(_fmt_price(value) for value in event.get('path') or [])
        return (
            f"{time} | 5M O={_fmt_price(event.get('open'))} H={_fmt_price(event.get('high'))} "
            f"L={_fmt_price(event.get('low'))} C={_fmt_price(event.get('close'))} "
            f"path=[{path}] pending { _compact_state(event.get('pending_before')) } -> "
            f"{ _compact_state(event.get('pending_after')) } position "
            f"{ _compact_state(event.get('position_before')) } -> { _compact_state(event.get('position_after')) }"
        )
    if event_type == 'ORDER_FILLED':
        return (
            f"{time} | ORDER_FILLED {event.get('side')} "
            f"entry={_fmt_price(event.get('entry_price'))} signal={event.get('signal_time')}"
        )
    if event_type == 'TRAIL_UPDATED':
        return (
            f"{time} | TRAIL_UPDATED {event.get('side')} step={event.get('trail_step_count')} "
            f"SL={_fmt_price(event.get('stop_price'))} TP={_fmt_price(event.get('take_profit_price'))}"
        )
    if event_type == 'POSITION_CLOSED':
        return (
            f"{time} | POSITION_CLOSED {event.get('side')} reason={event.get('exit_reason')} "
            f"exit={_fmt_price(event.get('exit_price'))} net={_fmt_price(event.get('net_pnl'))}"
        )
    if str(event_type or '').startswith('CANCELLED'):
        return (
            f"{time} | {event_type} {event.get('side')} entry={_fmt_price(event.get('entry_price'))}"
        )
    return f'{time} | {event_type} {json.dumps(event, ensure_ascii=False)}'


def _iter_print_events(
    events: List[Dict[str, Any]],
    event_types: Iterable[str],
    *,
    since: str | None,
    until: str | None,
) -> Iterable[Dict[str, Any]]:
    wanted = set(event_types)
    for event in events:
        event_time = str(event.get('time') or '')
        if event.get('type') not in wanted:
            continue
        if since and event_time < since:
            continue
        if until and event_time > until:
            continue
        yield event


def _print_events(result: Dict[str, Any], args: argparse.Namespace) -> None:
    raw_types = [item.strip() for item in (args.event_types or '').split(',') if item.strip()]
    event_types = raw_types or sorted(DEFAULT_PRINT_TYPES)
    print('\n=== TIMELINE TRACE ===')
    printed = 0
    for event in _iter_print_events(result.get('events') or [], event_types, since=args.since, until=args.until):
        print(_event_line(event))
        printed += 1
        if args.event_limit and printed >= args.event_limit:
            print(f'... stopped after {printed} events; use --event-limit 0 for all')
            break
    print(f'=== TRACE EVENTS PRINTED: {printed} ===\n')


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description='Run EMA Pullback 4H V2 through the 5m timeline backtest engine.')
    parser.add_argument('--base-ratio', type=float, default=BASE_RATIO, help='Base ratio, e.g. 0.02 or 0.017.')
    parser.add_argument('--print-events', action='store_true', help='Print timeline events to terminal.')
    parser.add_argument('--event-limit', type=int, default=120, help='Max events to print. Use 0 for all.')
    parser.add_argument(
        '--event-types',
        default='',
        help='Comma-separated event types. Default prints signal/order/execution/fill/trail/close/cancel.',
    )
    parser.add_argument('--since', default=None, help='Only print events at or after this ISO time.')
    parser.add_argument('--until', default=None, help='Only print events at or before this ISO time.')
    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    candles_4h = get_chart_data(
        symbol=SYMBOL,
        interval=SIGNAL_INTERVAL,
        start_date=START_DATE,
        end_date=END_DATE,
        provider=PROVIDER,
        include_flags=False,
    )
    candles_5m = get_chart_data(
        symbol=SYMBOL,
        interval='5m',
        start_date=START_DATE,
        end_date=END_DATE,
        provider=PROVIDER,
        include_flags=False,
    )
    result = run_strategy_5m_simulation(
        candles_4h,
        candles_5m,
        order_notional_usd=ORDER_NOTIONAL_USD,
        round_trip_fee_bps=ROUND_TRIP_FEE_BPS,
        base_ratio=args.base_ratio,
        tp_r_multiple=TP_R_MULTIPLE,
    )
    report_dir = BACKEND_DIR / 'strategies' / 'reports'
    report_dir.mkdir(parents=True, exist_ok=True)
    pnl_token = int(round(_to_float(result['summary']['net_profit'])))
    win_rate_token = f"{_to_float(result['summary']['win_rate']):.2f}".replace('.', '_')
    output_path = report_dir / f'{REPORT_PREFIX}_5m_timeline_pnl_{pnl_token}_wr_{win_rate_token}.json'
    output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')

    print('output=', output_path)
    print('summary=', json.dumps(result['summary'], ensure_ascii=False))
    if args.print_events:
        _print_events(result, args)


if __name__ == '__main__':
    main()
