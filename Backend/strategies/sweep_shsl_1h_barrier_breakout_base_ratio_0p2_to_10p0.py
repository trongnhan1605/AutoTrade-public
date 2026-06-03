from __future__ import annotations

import csv
import json
from collections import defaultdict
from pathlib import Path
import sys
from typing import Any, Dict, List

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from DB import get_chart_data
from backtesting.engine import _to_float
from strategies.shsl_1h_barrier_breakout_trailing_v1_base_2p0 import (
    END_DATE,
    EXECUTION_INTERVAL,
    REPORT_PREFIX,
    SIGNAL_INTERVAL,
    START_DATE,
    run_strategy_5m_simulation,
)
from strategies.shsl_4h_barrier_requote_trailing_v1 import (
    BARRIER_MAX_PRICE_GAP_RATIO,
    ORDER_NOTIONAL_USD,
    PROVIDER,
    ROUND_TRIP_FEE_BPS,
    SYMBOL,
    TP_R_MULTIPLE,
)


SWEEP_START_PCT = 0.2
SWEEP_END_PCT = 10.0
SWEEP_STEP_PCT = 0.2
OUTPUT_STEM = 'shsl_1h_barrier_breakout_trailing_v1_base_ratio_sweep_0p2_to_10p0_2019_2026'


def _build_ratio_values() -> List[float]:
    values: List[float] = []
    current = int(round(SWEEP_START_PCT * 10))
    end = int(round(SWEEP_END_PCT * 10))
    step = int(round(SWEEP_STEP_PCT * 10))
    while current <= end:
        values.append(current / 1000.0)
        current += step
    return values


def _trade_breakdowns(trades: List[Dict[str, Any]]) -> Dict[str, Any]:
    yearly = defaultdict(float)
    monthly = defaultdict(float)
    for trade in trades:
        entry_time = str(trade.get('entry_time') or '')
        if len(entry_time) < 7:
            continue
        pnl = _to_float(trade.get('net_pnl'))
        yearly[entry_time[:4]] += pnl
        monthly[entry_time[:7]] += pnl

    positive_years = sum(1 for value in yearly.values() if value > 0)
    negative_years = sum(1 for value in yearly.values() if value < 0)
    best_month = max(monthly.items(), key=lambda item: item[1]) if monthly else (None, 0.0)
    worst_month = min(monthly.items(), key=lambda item: item[1]) if monthly else (None, 0.0)
    return {
        'positive_years': positive_years,
        'negative_years': negative_years,
        'best_month': best_month[0],
        'best_month_pnl': round(best_month[1], 4),
        'worst_month': worst_month[0],
        'worst_month_pnl': round(worst_month[1], 4),
        'yearly_pnl': {key: round(yearly[key], 4) for key in sorted(yearly)},
    }


def _row_from_result(base_ratio: float, result: Dict[str, Any]) -> Dict[str, Any]:
    summary = result['summary']
    row = {
        'base_ratio_pct': round(base_ratio * 100.0, 4),
        'base_ratio': base_ratio,
        'trades': int(summary.get('total_trades', 0)),
        'win_rate': _to_float(summary.get('win_rate')),
        'net_profit': _to_float(summary.get('net_profit')),
        'profit_factor': _to_float(summary.get('profit_factor')),
        'max_drawdown': _to_float(summary.get('max_drawdown')),
        'avg_net_pnl': _to_float(summary.get('avg_net_pnl')),
        'filled_orders': int(summary.get('filled_orders', 0)),
        'trailing_adjustments': int(summary.get('trailing_adjustments', 0)),
    }
    row.update(_trade_breakdowns(result.get('trades') or []))
    return row


def _score_net_profit_to_drawdown(row: Dict[str, Any]) -> float:
    drawdown = _to_float(row.get('max_drawdown'))
    if drawdown <= 0:
        return _to_float(row.get('net_profit'))
    return _to_float(row.get('net_profit')) / drawdown


def run_sweep() -> Dict[str, Any]:
    candles_1h = get_chart_data(
        symbol=SYMBOL,
        interval=SIGNAL_INTERVAL,
        start_date=START_DATE,
        end_date=END_DATE,
        provider=PROVIDER,
        include_flags=False,
    )
    candles_5m = get_chart_data(
        symbol=SYMBOL,
        interval=EXECUTION_INTERVAL,
        start_date=START_DATE,
        end_date=END_DATE,
        provider=PROVIDER,
        include_flags=False,
    )
    if not candles_1h or not candles_5m:
        raise SystemExit('Missing 1h or 5m candles for requested range.')

    rows: List[Dict[str, Any]] = []
    for base_ratio in _build_ratio_values():
        result = run_strategy_5m_simulation(
            candles_1h,
            candles_5m,
            order_notional_usd=ORDER_NOTIONAL_USD,
            round_trip_fee_bps=ROUND_TRIP_FEE_BPS,
            base_ratio=base_ratio,
            tp_r_multiple=TP_R_MULTIPLE,
            barrier_max_gap_ratio=BARRIER_MAX_PRICE_GAP_RATIO,
            keep_events=False,
        )
        row = _row_from_result(base_ratio, result)
        rows.append(row)
        print(
            f"base_ratio_pct={row['base_ratio_pct']:.1f} "
            f"trades={row['trades']} pnl={row['net_profit']:.4f} "
            f"pf={row['profit_factor']:.4f} dd={row['max_drawdown']:.4f}"
        )

    best_by_net_profit = max(rows, key=lambda row: _to_float(row['net_profit'])) if rows else None
    best_by_profit_factor = max(rows, key=lambda row: _to_float(row['profit_factor'])) if rows else None
    best_by_net_profit_to_max_drawdown = max(rows, key=_score_net_profit_to_drawdown) if rows else None
    return {
        'strategy': REPORT_PREFIX,
        'start_date': START_DATE,
        'end_date': END_DATE,
        'provider': PROVIDER,
        'symbol': SYMBOL,
        'signal_interval': SIGNAL_INTERVAL,
        'execution_interval': EXECUTION_INTERVAL,
        'order_notional_usd': ORDER_NOTIONAL_USD,
        'round_trip_fee_bps': ROUND_TRIP_FEE_BPS,
        'tp_r_multiple': TP_R_MULTIPLE,
        'barrier_max_price_gap_ratio': BARRIER_MAX_PRICE_GAP_RATIO,
        'actual_1h_start': candles_1h[0].get('timestamp'),
        'actual_1h_end': candles_1h[-1].get('timestamp'),
        'actual_5m_start': candles_5m[0].get('timestamp'),
        'actual_5m_end': candles_5m[-1].get('timestamp'),
        'sweep': 'base_ratio_pct_0.2_to_10.0_step_0.2',
        'rows': rows,
        'best_by_net_profit': best_by_net_profit,
        'best_by_profit_factor': best_by_profit_factor,
        'best_by_net_profit_to_max_drawdown': best_by_net_profit_to_max_drawdown,
    }


def main() -> None:
    result = run_sweep()
    report_dir = Path(__file__).resolve().parent / 'reports'
    report_dir.mkdir(parents=True, exist_ok=True)
    json_path = report_dir / f'{OUTPUT_STEM}.json'
    csv_path = report_dir / f'{OUTPUT_STEM}.csv'
    json_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')

    rows = result.get('rows') or []
    if rows:
        fieldnames = [
            'base_ratio_pct',
            'base_ratio',
            'trades',
            'win_rate',
            'net_profit',
            'profit_factor',
            'max_drawdown',
            'avg_net_pnl',
            'filled_orders',
            'trailing_adjustments',
            'positive_years',
            'negative_years',
            'best_month',
            'best_month_pnl',
            'worst_month',
            'worst_month_pnl',
            'yearly_pnl',
        ]
        with csv_path.open('w', newline='', encoding='utf-8') as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)

    print('output_json=', json_path)
    print('output_csv=', csv_path)
    print('best_by_net_profit=', json.dumps(result.get('best_by_net_profit'), ensure_ascii=False))
    print('best_by_profit_factor=', json.dumps(result.get('best_by_profit_factor'), ensure_ascii=False))
    print('best_by_net_profit_to_max_drawdown=', json.dumps(result.get('best_by_net_profit_to_max_drawdown'), ensure_ascii=False))


if __name__ == '__main__':
    main()
