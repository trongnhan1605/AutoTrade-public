from __future__ import annotations

import argparse
from datetime import datetime
import importlib
import inspect
from pathlib import Path
import sys
import time
import traceback
from typing import Any, Dict, List, Tuple

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from DB import get_chart_data as db_get_chart_data


PROVIDER = 'binance'
START_DATE = '2019-01-01'
END_DATE = '2026-04-28'
SWEEP_START_PCT = 0.2
SWEEP_END_PCT = 5.0
SWEEP_STEP_PCT = 0.2
OUTPUT_NAME = 'strategy_provider_sweep_0p2_to_5p0.xlsx'

RATIO_STRATEGIES = [
    'strategies.shsl_4h_barrier_requote_trailing_v1',
    'strategies.shsl_4h_barrier_breakout_trailing_v1',
    'strategies.shsl_4h_barrier_breakout_trailing_v1_base_4p8',
    'strategies.shsl_4h_barrier_breakout_trailing_v1_base_4p8_sell_atr_filter',
    'strategies.shsl_1h_barrier_breakout_trailing_v1_base_2p0',
    'strategies.shsl_1h_barrier_breakout_trailing_v1_base_2p4_entry_filter',
    'strategies.shsl_1h_barrier_breakout_trailing_v1_base_2p6_buy_only_gap_filter',
    'strategies.shsl_1h_barrier_breakout_trailing_v1_base_2p4_sell_only_gap_filter',
    'strategies.daily1d_h1_peak_bottom_barrier_requote_trailing_v1_base_5p8',
    'strategies.daily1d_h1_peak_bottom_barrier_requote_trailing_v1_base_5p8_momentum_volume_filter',
    'strategies.shsl_1h_gap_filter_combo_v1',
    'strategies.shsl_4h_breakout_tight_barrier_v1',
    'strategies.daily1d_h1_peak_bottom_fast_tp_v1',
]

BASELINE_ONLY_STRATEGIES = [
    'strategies.bias4h_shsl_1h_signal_15m_execution_trailing_3r_v1',
]

SUMMARY_HEADERS = [
    'Run Type',
    'Strategy',
    'Module',
    'Provider',
    'Symbol',
    'Base Ratio',
    'Base Ratio %',
    'TP R Multiple',
    'Start Date',
    'End Date',
    'Signal Interval',
    'Execution Interval',
    'Total Trades',
    'Win Rate',
    'Net Profit',
    'Profit Factor',
    'Max Drawdown',
    'Gross Profit',
    'Gross Loss',
    'Avg Net PnL',
    'Long/Buy Trades',
    'Short/Sell Trades',
    'Positive Years',
    'Negative Years',
    'Actual Data Start',
    'Actual Data End',
    'Fill Assumption',
    'Profile',
    'Elapsed Seconds',
    'Status',
]

ERROR_HEADERS = [
    'Run Type',
    'Strategy Module',
    'Provider',
    'Base Ratio',
    'Base Ratio %',
    'Error',
    'Traceback',
]


class CandleCache:
    def __init__(self):
        self._cache: Dict[Tuple[Any, ...], List[Dict[str, Any]]] = {}

    def get_chart_data(self, symbol='BTCUSDT', interval='1h', start_date=None, end_date=None, limit=None, provider=None, include_flags=False):
        key = (
            str(symbol or 'BTCUSDT').upper(),
            str(interval or '1h'),
            str(start_date or ''),
            str(end_date or ''),
            str(limit or ''),
            str(provider or PROVIDER).lower(),
            bool(include_flags),
        )
        if key not in self._cache:
            self._cache[key] = db_get_chart_data(
                symbol=symbol,
                interval=interval,
                start_date=start_date,
                end_date=end_date,
                limit=limit,
                provider=provider,
                include_flags=include_flags,
            )
        return self._cache[key]


def ratio_values(start_pct: float, end_pct: float, step_pct: float) -> List[float]:
    values = []
    current = start_pct
    while current <= end_pct + 1e-9:
        values.append(round(current / 100.0, 6))
        current = round(current + step_pct, 10)
    return values


def patch_module_candle_loader(module, cache: CandleCache) -> None:
    if hasattr(module, 'get_chart_data'):
        module.get_chart_data = cache.get_chart_data


def load_modules(module_names: List[str], cache: CandleCache) -> List[Any]:
    modules = []
    for module_name in module_names:
        module = importlib.import_module(module_name)
        patch_module_candle_loader(module, cache)
        modules.append(module)
    for module_name in list(sys.modules):
        if module_name.startswith('strategies.'):
            patch_module_candle_loader(sys.modules[module_name], cache)
    return modules


def strategy_name(module, result: Dict[str, Any] | None = None) -> str:
    return str(
        (result or {}).get('strategy_name')
        or (result or {}).get('strategy')
        or getattr(module, 'STRATEGY_NAME', '')
        or getattr(module, 'REPORT_PREFIX', '')
        or module.__name__.split('.')[-1]
    )


def to_float(value, default=0.0) -> float:
    try:
        if value is None:
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def trade_time(trade: Dict[str, Any]) -> str:
    return str(trade.get('entry_time') or trade.get('exit_time') or trade.get('signal_time') or trade.get('created_time') or '')


def yearly_counts(trades: List[Dict[str, Any]]) -> Tuple[int, int]:
    yearly: Dict[str, float] = {}
    for trade in trades:
        raw_time = trade_time(trade)
        try:
            year = str(datetime.fromisoformat(raw_time.replace('Z', '')).year)
        except ValueError:
            year = 'unknown'
        yearly[year] = yearly.get(year, 0.0) + to_float(trade.get('net_pnl'))
    return (
        sum(1 for value in yearly.values() if value > 0),
        sum(1 for value in yearly.values() if value < 0),
    )


def actual_range(meta: Dict[str, Any]) -> Tuple[Any, Any]:
    starts = [value for key, value in meta.items() if key.startswith('actual_') and key.endswith('_start') and value]
    ends = [value for key, value in meta.items() if key.startswith('actual_') and key.endswith('_end') and value]
    return (min(starts) if starts else None, max(ends) if ends else None)


def result_row(run_type: str, module, provider: str, base_ratio: float | None, result: Dict[str, Any], elapsed: float) -> List[Any]:
    summary = result.get('summary') or result.get('metrics') or {}
    meta = result.get('meta') or {}
    trades = result.get('trades') or []
    positive_years, negative_years = yearly_counts(trades)
    actual_start, actual_end = actual_range(meta)
    return [
        run_type,
        strategy_name(module, result),
        module.__name__,
        meta.get('provider') or result.get('provider') or provider,
        meta.get('symbol') or result.get('symbol') or getattr(module, 'SYMBOL', 'BTCUSDT'),
        base_ratio,
        round(base_ratio * 100, 4) if base_ratio is not None else None,
        meta.get('tp_r_multiple') or getattr(module, 'TP_R_MULTIPLE', None),
        meta.get('requested_start_date') or START_DATE,
        meta.get('requested_end_date') or END_DATE,
        meta.get('signal_interval') or result.get('signal_interval') or getattr(module, 'SIGNAL_INTERVAL', None),
        meta.get('execution_interval') or result.get('execution_interval') or getattr(module, 'EXECUTION_INTERVAL', None),
        summary.get('total_trades'),
        summary.get('win_rate'),
        summary.get('net_profit'),
        summary.get('profit_factor'),
        summary.get('max_drawdown'),
        summary.get('gross_profit'),
        summary.get('gross_loss'),
        summary.get('avg_net_pnl'),
        summary.get('long_entries') or summary.get('buy_trades'),
        summary.get('short_entries') or summary.get('sell_trades'),
        positive_years,
        negative_years,
        actual_start,
        actual_end,
        meta.get('fill_assumption'),
        meta.get('profile') or meta.get('profile_note'),
        round(elapsed, 3),
        'ok',
    ]


def run_module(module, *, provider: str, start_date: str, end_date: str, base_ratio: float | None):
    kwargs = {
        'start_date': start_date,
        'end_date': end_date,
        'provider': provider,
        'keep_events': False,
    }
    signature = inspect.signature(module.run_strategy)
    supported = set(signature.parameters)
    kwargs = {key: value for key, value in kwargs.items() if key in supported}
    if base_ratio is not None and 'base_ratio' in supported:
        kwargs['base_ratio'] = base_ratio
    required_positionals = [
        param
        for param in signature.parameters.values()
        if param.default is inspect._empty
        and param.kind in {inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD}
    ]
    if required_positionals:
        candles_4h = module.get_chart_data(provider=provider, interval=getattr(module, 'BIAS_INTERVAL', '4h'), symbol=getattr(module, 'SYMBOL', 'BTCUSDT'))
        candles_1h = module.get_chart_data(provider=provider, interval=getattr(module, 'SIGNAL_INTERVAL', '1h'), symbol=getattr(module, 'SYMBOL', 'BTCUSDT'))
        candles_15m = module.get_chart_data(provider=provider, interval=getattr(module, 'EXECUTION_INTERVAL', '15m'), symbol=getattr(module, 'SYMBOL', 'BTCUSDT'))
        return module.run_strategy(candles_4h, candles_1h, candles_15m)
    return module.run_strategy(**kwargs)


def write_excel(output_path: Path, rows: List[List[Any]], errors: List[List[Any]]) -> None:
    from openpyxl import Workbook
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    workbook = Workbook()
    summary = workbook.active
    summary.title = 'Summary'
    summary.append(SUMMARY_HEADERS)
    for row in rows:
        summary.append(row)

    best = workbook.create_sheet('BestByStrategy')
    best.append(SUMMARY_HEADERS)
    best_rows = {}
    strategy_idx = SUMMARY_HEADERS.index('Strategy')
    pnl_idx = SUMMARY_HEADERS.index('Net Profit')
    for row in rows:
        key = row[strategy_idx]
        if key not in best_rows or to_float(row[pnl_idx]) > to_float(best_rows[key][pnl_idx]):
            best_rows[key] = row
    for row in sorted(best_rows.values(), key=lambda item: to_float(item[pnl_idx]), reverse=True):
        best.append(row)

    error_sheet = workbook.create_sheet('Errors')
    error_sheet.append(ERROR_HEADERS)
    for row in errors:
        error_sheet.append(row)

    notes = workbook.create_sheet('Notes')
    notes.append(['Key', 'Value'])
    notes.append(['provider_flow', 'Research/backtest sweep uses Binance. Use BingX only for real-PnL validation after shortlist.'])
    notes.append(['provider', PROVIDER])
    notes.append(['sweep_range_pct', f'{SWEEP_START_PCT} to {SWEEP_END_PCT}, step {SWEEP_STEP_PCT}'])
    notes.append(['generated_at', datetime.now().isoformat(timespec='seconds')])

    for sheet in workbook.worksheets:
        for cell in sheet[1]:
            cell.font = Font(bold=True)
        for column_cells in sheet.columns:
            max_len = max(len(str(cell.value)) if cell.value is not None else 0 for cell in column_cells)
            sheet.column_dimensions[get_column_letter(column_cells[0].column)].width = min(max(max_len + 2, 10), 60)
        sheet.freeze_panes = 'A2'

    output_path.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(output_path)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description='Run provider-aware strategy sweep 0.2% to 5.0%.')
    parser.add_argument('--provider', default=PROVIDER)
    parser.add_argument('--start-date', default=START_DATE)
    parser.add_argument('--end-date', default=END_DATE)
    parser.add_argument('--start-pct', type=float, default=SWEEP_START_PCT)
    parser.add_argument('--end-pct', type=float, default=SWEEP_END_PCT)
    parser.add_argument('--step-pct', type=float, default=SWEEP_STEP_PCT)
    parser.add_argument('--output', default=str(Path(__file__).resolve().parent / 'reports' / OUTPUT_NAME))
    parser.add_argument('--max-ratios', type=int, default=0, help='Optional smoke-test limit for ratio count.')
    parser.add_argument('--only-module-index', type=int, default=-1, help='Run only one ratio strategy by zero-based index.')
    parser.add_argument('--checkpoint-every', type=int, default=1, help='Write Excel every N completed rows/errors. Use 0 to write only at the end.')
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    provider = str(args.provider or PROVIDER).lower()
    if provider != 'binance':
        raise SystemExit("Research sweep must use provider='binance'. Use BingX validation only after shortlist.")

    cache = CandleCache()
    ratio_names = RATIO_STRATEGIES
    if args.only_module_index >= 0:
        if args.only_module_index >= len(RATIO_STRATEGIES):
            raise SystemExit(f'only-module-index out of range: {args.only_module_index}')
        ratio_names = [RATIO_STRATEGIES[args.only_module_index]]

    ratio_modules = load_modules(ratio_names, cache)
    baseline_modules = load_modules(BASELINE_ONLY_STRATEGIES, cache)
    if args.only_module_index >= 0:
        baseline_modules = []
    ratios = ratio_values(args.start_pct, args.end_pct, args.step_pct)
    if args.max_ratios and args.max_ratios > 0:
        ratios = ratios[:args.max_ratios]

    rows: List[List[Any]] = []
    errors: List[List[Any]] = []
    output_path = Path(args.output)

    def checkpoint() -> None:
        if args.checkpoint_every and (len(rows) + len(errors)) % args.checkpoint_every == 0:
            write_excel(output_path, rows, errors)

    for module in ratio_modules:
        for ratio in ratios:
            started = time.perf_counter()
            try:
                result = run_module(
                    module,
                    provider=provider,
                    start_date=args.start_date,
                    end_date=args.end_date,
                    base_ratio=ratio,
                )
                rows.append(result_row('ratio_sweep', module, provider, ratio, result, time.perf_counter() - started))
                checkpoint()
                print(f"OK {strategy_name(module, result)} provider={provider} ratio={ratio * 100:.1f}% pnl={result.get('summary', {}).get('net_profit')}")
            except BaseException as exc:
                errors.append([
                    'ratio_sweep',
                    module.__name__,
                    provider,
                    ratio,
                    round(ratio * 100, 4),
                    str(exc),
                    traceback.format_exc(),
                ])
                checkpoint()
                print(f"ERR {module.__name__} provider={provider} ratio={ratio * 100:.1f}% error={exc}")

    for module in baseline_modules:
        started = time.perf_counter()
        try:
            result = run_module(
                module,
                provider=provider,
                start_date=args.start_date,
                end_date=args.end_date,
                base_ratio=None,
            )
            rows.append(result_row('baseline_only', module, provider, None, result, time.perf_counter() - started))
            checkpoint()
            print(f"OK {strategy_name(module, result)} provider={provider} baseline pnl={result.get('summary', result.get('metrics', {})).get('net_profit')}")
        except BaseException as exc:
            errors.append([
                'baseline_only',
                module.__name__,
                provider,
                None,
                None,
                str(exc),
                traceback.format_exc(),
            ])
            checkpoint()
            print(f"ERR {module.__name__} provider={provider} baseline error={exc}")

    write_excel(output_path, rows, errors)
    print('excel=', output_path)
    print('rows=', len(rows), 'errors=', len(errors))


if __name__ == '__main__':
    main()
