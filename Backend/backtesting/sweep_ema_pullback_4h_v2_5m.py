from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
import sys
from typing import Any, Dict, List

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from DB import get_chart_data
from backtesting.adapters.ema_pullback_4h_v2 import EmaPullback4hV2Adapter
from backtesting.engine import TimelineBacktestEngine
from strategies.ema_pullback_4h_persistent_arm_trailing_v2 import (
    REPORT_PREFIX,
    ROUND_TRIP_FEE_BPS,
    SIGNAL_INTERVAL,
    SYMBOL,
    TP_R_MULTIPLE,
)
from strategies.strategy_shared_utils import ORDER_NOTIONAL_USD, PROVIDER


def _ratio_values(start_percent: float, end_percent: float, step_percent: float) -> List[float]:
    values: List[float] = []
    current = int(round(start_percent * 10))
    end = int(round(end_percent * 10))
    step = int(round(step_percent * 10))
    while current <= end:
        values.append(current / 1000.0)
        current += step
    return values


def _summary_row(base_ratio: float, result: Dict[str, Any]) -> Dict[str, Any]:
    summary = result.get('summary') or {}
    return {
        'base_ratio_pct': round(base_ratio * 100.0, 1),
        'base_ratio': round(base_ratio, 6),
        'total_trades': summary.get('total_trades', 0),
        'win_rate': summary.get('win_rate', 0.0),
        'net_profit': summary.get('net_profit', 0.0),
        'max_drawdown': summary.get('max_drawdown', 0.0),
        'profit_factor': summary.get('profit_factor', 0.0),
        'filled_orders': summary.get('filled_orders', 0),
        'cancelled_pending_orders': summary.get('cancelled_pending_orders', 0),
        'trailing_adjustments': summary.get('trailing_adjustments', 0),
    }


def _print_table(rows: List[Dict[str, Any]]) -> None:
    headers = ['Base %', 'Trades', 'Win %', 'PnL', 'MDD', 'PF']
    print('| ' + ' | '.join(headers) + ' |')
    print('| ' + ' | '.join(['---:'] * len(headers)) + ' |')
    for row in rows:
        print(
            '| '
            + ' | '.join(
                [
                    f"{row['base_ratio_pct']:.1f}",
                    str(row['total_trades']),
                    f"{float(row['win_rate']):.2f}",
                    f"{float(row['net_profit']):.1f}",
                    f"{float(row['max_drawdown']):.1f}",
                    f"{float(row['profit_factor']):.3f}",
                ]
            )
            + ' |'
        )


def _write_outputs(rows: List[Dict[str, Any]], meta: Dict[str, Any]) -> Dict[str, Path]:
    report_dir = BACKEND_DIR / 'strategies' / 'reports'
    report_dir.mkdir(parents=True, exist_ok=True)
    stem = f'{REPORT_PREFIX}_5m_timeline_base_ratio_sweep_2019_2026'
    csv_path = report_dir / f'{stem}.csv'
    json_path = report_dir / f'{stem}.json'

    with csv_path.open('w', encoding='utf-8', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    json_path.write_text(
        json.dumps({'meta': meta, 'rows': rows}, ensure_ascii=False, indent=2),
        encoding='utf-8',
    )
    return {'csv': csv_path, 'json': json_path}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description='Sweep EMA Pullback 4H V2 base ratio using 5m timeline execution.')
    parser.add_argument('--start-date', default='2019-01-01')
    parser.add_argument('--end-date', default='2026-12-31')
    parser.add_argument('--start-percent', type=float, default=0.4)
    parser.add_argument('--end-percent', type=float, default=10.0)
    parser.add_argument('--step-percent', type=float, default=0.2)
    parser.add_argument('--provider', default=PROVIDER)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    candles_4h = get_chart_data(
        symbol=SYMBOL,
        interval=SIGNAL_INTERVAL,
        start_date=args.start_date,
        end_date=args.end_date,
        provider=args.provider,
        include_flags=False,
    )
    candles_5m = get_chart_data(
        symbol=SYMBOL,
        interval='5m',
        start_date=args.start_date,
        end_date=args.end_date,
        provider=args.provider,
        include_flags=False,
    )
    if not candles_4h or not candles_5m:
        raise SystemExit('Missing 4h or 5m candles for requested range.')

    ratios = _ratio_values(args.start_percent, args.end_percent, args.step_percent)
    rows: List[Dict[str, Any]] = []
    print(
        f'Loaded 4h={len(candles_4h)} {candles_4h[0]["timestamp"]} -> {candles_4h[-1]["timestamp"]}; '
        f'5m={len(candles_5m)} {candles_5m[0]["timestamp"]} -> {candles_5m[-1]["timestamp"]}'
    )
    for idx, base_ratio in enumerate(ratios, start=1):
        adapter = EmaPullback4hV2Adapter(
            candles_4h,
            base_ratio=base_ratio,
            tp_r_multiple=TP_R_MULTIPLE,
        )
        engine = TimelineBacktestEngine(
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
        row = _summary_row(base_ratio, result)
        rows.append(row)
        print(
            f"[{idx:02d}/{len(ratios)}] base={row['base_ratio_pct']:.1f}% "
            f"trades={row['total_trades']} pnl={float(row['net_profit']):.1f} "
            f"mdd={float(row['max_drawdown']):.1f} pf={float(row['profit_factor']):.3f}"
        )

    meta = {
        'strategy': REPORT_PREFIX,
        'symbol': SYMBOL,
        'provider': args.provider,
        'requested_start_date': args.start_date,
        'requested_end_date': args.end_date,
        'actual_4h_start': candles_4h[0]['timestamp'],
        'actual_4h_end': candles_4h[-1]['timestamp'],
        'actual_5m_start': candles_5m[0]['timestamp'],
        'actual_5m_end': candles_5m[-1]['timestamp'],
        'signal_interval': SIGNAL_INTERVAL,
        'execution_interval': '5m',
        'round_trip_fee_bps': ROUND_TRIP_FEE_BPS,
        'order_notional_usd': ORDER_NOTIONAL_USD,
        'tp_r_multiple': TP_R_MULTIPLE,
    }
    outputs = _write_outputs(rows, meta)
    print(f"csv={outputs['csv']}")
    print(f"json={outputs['json']}")
    _print_table(rows)


if __name__ == '__main__':
    main()
