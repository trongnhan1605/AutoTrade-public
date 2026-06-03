"""Run selected live-candidate research backtests and write JSON/Excel artifacts."""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

BACKEND_DIR = Path(__file__).resolve().parents[1]
STRATEGIES_DIR = BACKEND_DIR / 'strategies'
REPORT_DIR = STRATEGIES_DIR / 'reports'
sys.path.insert(0, str(BACKEND_DIR))

from backtesting.engine import _to_float
from DB import get_chart_data
from strategies.shsl_1h_barrier_breakout_trailing_v1_base_2p0 import _validate_basic_no_lookahead


STRATEGIES = [
    {
        'module': 'strategies.shsl_1h_barrier_breakout_trailing_v1_base_2p6_buy_only_gap_filter_meta_lgbm',
        'source': 'Backend/strategies/shsl_1h_barrier_breakout_trailing_v1_base_2p6_buy_only_gap_filter_meta_lgbm.py',
    },
    {
        'module': 'strategies.shsl_1h_barrier_breakout_trailing_v1_base_2p4_sell_only_gap_filter_meta_lgbm',
        'source': 'Backend/strategies/shsl_1h_barrier_breakout_trailing_v1_base_2p4_sell_only_gap_filter_meta_lgbm.py',
    },
    {
        'module': 'strategies.triangle_peak_bottom_1h_long_breakout_trailing_v1_base_3p6_meta_lgbm',
        'source': 'Backend/strategies/triangle_peak_bottom_1h_long_breakout_trailing_v1_base_3p6_meta_lgbm.py',
    },
    {
        'module': 'strategies.triangle_peak_bottom_1h_sell_breakout_trailing_v1_base_2p4_meta_lgbm',
        'source': 'Backend/strategies/triangle_peak_bottom_1h_sell_breakout_trailing_v1_base_2p4_meta_lgbm.py',
    },
]

EXCEL_HEADERS = [
    'Strategy',
    'Source Script',
    'Provider',
    'Symbol',
    'Start Date',
    'End Date',
    'Signal Interval',
    'Execution Interval',
    'Trades',
    'Win Rate',
    'Net Profit',
    'Profit Factor',
    'Max Drawdown',
    'Gross Profit',
    'Gross Loss',
    'Avg Net PnL',
    'Fee Assumption',
    'Fill Assumption',
    'Report JSON Path',
    'Validated No Lookahead',
    'Notes',
]


def _import_module(name: str):
    import importlib

    return importlib.import_module(name)


def _safe_dt(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value.replace('Z', '+00:00')).replace(tzinfo=None)
        except ValueError:
            return None
    return None


def _trade_time(trade: Dict[str, Any]) -> datetime | None:
    for key in ('exit_time', 'entry_time', 'filled_at_time', 'signal_time'):
        value = _safe_dt(trade.get(key))
        if value is not None:
            return value
    return None


def _build_period_breakdown(trades: List[Dict[str, Any]], period: str) -> List[Dict[str, Any]]:
    grouped: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for trade in trades:
        ts = _trade_time(trade)
        if ts is None:
            continue
        key = f'{ts.year:04d}' if period == 'year' else f'{ts.year:04d}-{ts.month:02d}'
        grouped[key].append(trade)
    rows = []
    for key, items in sorted(grouped.items()):
        pnl_values = [_to_float(item.get('net_pnl')) for item in items]
        wins = [value for value in pnl_values if value > 0]
        losses = [value for value in pnl_values if value < 0]
        gross_profit = sum(wins)
        gross_loss = abs(sum(losses))
        rows.append({
            'Period': key,
            'Trades': len(items),
            'Win Rate': round((len(wins) / len(items) * 100.0) if items else 0.0, 4),
            'Net Profit': round(gross_profit - gross_loss, 4),
            'Profit Factor': round((gross_profit / gross_loss) if gross_loss else (gross_profit if gross_profit else 0.0), 4),
            'Gross Profit': round(gross_profit, 4),
            'Gross Loss': round(gross_loss, 4),
        })
    return rows


def _write_json(result: Dict[str, Any], provider: str, symbol: str, threshold: float) -> Path:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    strategy = result.get('strategy_name') or result.get('strategy') or 'strategy'
    prefix = str(strategy).lower().replace(' ', '_')
    pnl_token = int(round(_to_float((result.get('summary') or {}).get('net_profit'))))
    win_rate_token = f"{_to_float((result.get('summary') or {}).get('win_rate')):.2f}".replace('.', '_')
    threshold_token = str(threshold).replace('.', 'p')
    output_path = REPORT_DIR / f'{prefix}_{provider}_{symbol}_thr_{threshold_token}_5m_timeline_pnl_{pnl_token}_wr_{win_rate_token}.json'
    output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), encoding='utf-8')
    return output_path


def _excel_row(result: Dict[str, Any], source_script: str, report_path: Path) -> List[Any]:
    summary = result.get('summary') or {}
    meta = result.get('meta') or {}
    validation = meta.get('validation') or {}
    return [
        result.get('strategy_name') or result.get('strategy'),
        source_script,
        meta.get('provider'),
        meta.get('symbol'),
        meta.get('requested_start_date'),
        meta.get('requested_end_date'),
        meta.get('signal_interval'),
        meta.get('execution_interval'),
        summary.get('total_trades'),
        summary.get('win_rate'),
        summary.get('net_profit'),
        summary.get('profit_factor'),
        summary.get('max_drawdown'),
        summary.get('gross_profit'),
        summary.get('gross_loss'),
        summary.get('avg_net_pnl'),
        meta.get('fee_assumption') or f"{meta.get('round_trip_fee_bps', 'unknown')} bps round trip",
        meta.get('fill_assumption'),
        str(report_path),
        validation.get('status'),
        'Bitget BTCUSDT futures validation run for live-candidate strategy. Meta-LGBM artifact is pre-trained; treat as research validation, not new model training.',
    ]


def _write_excel(results: List[Dict[str, Any]], excel_path: Path) -> None:
    from openpyxl import Workbook, load_workbook
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    if excel_path.exists():
        workbook = load_workbook(excel_path)
    else:
        workbook = Workbook()
    if 'Backtests' in workbook.sheetnames:
        sheet = workbook['Backtests']
    else:
        sheet = workbook.active
        sheet.title = 'Backtests'
    for col_idx, header in enumerate(EXCEL_HEADERS, start=1):
        sheet.cell(row=1, column=col_idx, value=header)
    for item in results:
        row = _excel_row(item['result'], item['source_script'], item['report_path'])
        key = (row[0], row[1], row[2], row[3], row[4], row[5])
        target_row = None
        for idx in range(2, sheet.max_row + 1):
            existing = tuple(sheet.cell(row=idx, column=col).value for col in range(1, 7))
            if existing == key:
                target_row = idx
                break
        if target_row is None:
            target_row = sheet.max_row + 1
        for col_idx, value in enumerate(row, start=1):
            sheet.cell(row=target_row, column=col_idx, value=value)

    for name, period in [('Yearly', 'year'), ('Monthly', 'month')]:
        if name in workbook.sheetnames:
            del workbook[name]
        sheet_period = workbook.create_sheet(name)
        headers = ['Strategy', 'Provider', 'Symbol', 'Period', 'Trades', 'Win Rate', 'Net Profit', 'Profit Factor', 'Gross Profit', 'Gross Loss']
        sheet_period.append(headers)
        for item in results:
            result = item['result']
            meta = result.get('meta') or {}
            for row in _build_period_breakdown(result.get('trades') or [], period):
                sheet_period.append([
                    result.get('strategy_name') or result.get('strategy'),
                    meta.get('provider'),
                    meta.get('symbol'),
                    row['Period'],
                    row['Trades'],
                    row['Win Rate'],
                    row['Net Profit'],
                    row['Profit Factor'],
                    row['Gross Profit'],
                    row['Gross Loss'],
                ])

    for ws in workbook.worksheets:
        for cell in ws[1]:
            cell.font = Font(bold=True)
        for col_idx in range(1, ws.max_column + 1):
            header = ws.cell(row=1, column=col_idx).value or ''
            max_len = max(len(str(header)), *(len(str(ws.cell(row=row_idx, column=col_idx).value or '')) for row_idx in range(2, ws.max_row + 1)))
            ws.column_dimensions[get_column_letter(col_idx)].width = min(max_len + 2, 80)
        ws.freeze_panes = 'A2'
    workbook.save(excel_path)


def _write_checklist(results: List[Dict[str, Any]], checklist_path: Path) -> None:
    lines = [
        '# Backtest Validation Checklist - Bitget BTCUSDT Live Candidates',
        '',
        'Source template: docs/BACKTEST_VALIDATION_CHECKLIST.md',
        '',
        'Result: Research validation batch. JSON and Excel artifacts generated. Manual chart review still required before any live decision.',
        '',
    ]
    for item in results:
        result = item['result']
        meta = result.get('meta') or {}
        validation = meta.get('validation') or {}
        lines.extend([
            f"## {result.get('strategy_name') or result.get('strategy')}",
            '',
            f"- [x] Strategy/source/provider/symbol/date range recorded: `{item['source_script']}` / `{meta.get('provider')}` / `{meta.get('symbol')}` / `{meta.get('requested_start_date')}` -> `{meta.get('requested_end_date')}`.",
            f"- [x] Signal/execution timeframe recorded: `{meta.get('signal_interval')}` / `{meta.get('execution_interval')}`.",
            f"- [x] JSON report generated: `{item['report_path']}`.",
            f"- [x] Excel summary updated: `{item['excel_path']}`.",
            f"- [x] Timeline engine fill assumption recorded: `{meta.get('fill_assumption')}`.",
            f"- [x] No-lookahead invariant status: `{validation.get('status')}` errors={validation.get('error_count')}.",
            '- [ ] Manual chart overlay review of sample win/loss/trailing trades.',
            '- [ ] Meta-LGBM training leakage review before treating this as live-valid on Bitget.',
            '',
        ])
    checklist_path.write_text('\n'.join(lines), encoding='utf-8')


def _ensure_actual_data_ranges(result: Dict[str, Any], provider: str, symbol: str, start_date: str, end_date: str) -> None:
    meta = result.setdefault('meta', {})
    signal_interval = meta.get('signal_interval') or '1h'
    execution_interval = meta.get('execution_interval') or '5m'
    if not meta.get('actual_1h_start') or not meta.get('actual_1h_end'):
        candles = get_chart_data(
            symbol=symbol,
            interval=signal_interval,
            start_date=start_date,
            end_date=end_date,
            provider=provider,
            include_flags=False,
        )
        if candles:
            meta['actual_1h_start'] = candles[0].get('timestamp')
            meta['actual_1h_end'] = candles[-1].get('timestamp')
    if not meta.get('actual_5m_start') or not meta.get('actual_5m_end'):
        candles = get_chart_data(
            symbol=symbol,
            interval=execution_interval,
            start_date=start_date,
            end_date=end_date,
            provider=provider,
            include_flags=False,
        )
        if candles:
            meta['actual_5m_start'] = candles[0].get('timestamp')
            meta['actual_5m_end'] = candles[-1].get('timestamp')


def main() -> int:
    parser = argparse.ArgumentParser(description='Run live-candidate research strategies on a selected provider/symbol.')
    parser.add_argument('--provider', default='bitget')
    parser.add_argument('--symbol', default='BTCUSDT')
    parser.add_argument('--start-date', default='2019-07-10')
    parser.add_argument('--end-date', default='2026-05-28')
    parser.add_argument('--threshold', type=float, default=0.50)
    parser.add_argument('--keep-events', action='store_true')
    args = parser.parse_args()

    results = []
    excel_path = REPORT_DIR / 'backtest_results.xlsx'
    for spec in STRATEGIES:
        module = _import_module(spec['module'])
        print(f"[RUN] {spec['module']} provider={args.provider} symbol={args.symbol}")
        result = module.run_strategy(
            start_date=args.start_date,
            end_date=args.end_date,
            provider=args.provider,
            threshold=args.threshold,
            keep_events=args.keep_events,
        )
        result.setdefault('meta', {})
        result['meta'].setdefault('provider', args.provider)
        result['meta'].setdefault('symbol', args.symbol)
        result['meta'].setdefault('requested_start_date', args.start_date)
        result['meta'].setdefault('requested_end_date', args.end_date)
        result['meta'].setdefault('fill_assumption', 'TimelineBacktestEngine 5m intrabar path: green open-low-high-close, red open-high-low-close')
        result['meta'].setdefault('fee_assumption', 'round-trip fee bps from strategy constants')
        _ensure_actual_data_ranges(result, args.provider, args.symbol, args.start_date, args.end_date)
        result['meta']['validation'] = _validate_basic_no_lookahead(result)
        result['yearly_breakdown'] = _build_period_breakdown(result.get('trades') or [], 'year')
        result['monthly_breakdown'] = _build_period_breakdown(result.get('trades') or [], 'month')
        report_path = _write_json(result, args.provider, args.symbol, args.threshold)
        results.append({
            'result': result,
            'source_script': spec['source'],
            'report_path': report_path,
            'excel_path': excel_path,
        })
        print('output=', report_path)
        print('summary=', json.dumps(result.get('summary') or {}, ensure_ascii=False))

    _write_excel(results, excel_path)
    checklist_path = REPORT_DIR / f'backtest_validation_bitget_{args.symbol}_live_candidates.md'
    _write_checklist(results, checklist_path)
    print('excel=', excel_path)
    print('checklist=', checklist_path)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
