from __future__ import annotations

from pathlib import Path
import sys
import time
from typing import Any, Dict, List

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from strategies import run_strategy_provider_sweep_0p2_to_5p0 as sweep


REPORT_DIR = Path(__file__).resolve().parent / 'reports'
BINANCE_SWEEP = REPORT_DIR / 'strategy_provider_sweep_0p2_to_5p0.xlsx'
OUTPUT = REPORT_DIR / 'strategy_bingx_validation_from_binance_shortlist.xlsx'


SHORTLIST_MODULES = {
    'strategies.shsl_1h_gap_filter_combo_v1',
    'strategies.shsl_1h_barrier_breakout_trailing_v1_base_2p0',
    'strategies.shsl_4h_barrier_breakout_trailing_v1_base_4p8_sell_atr_filter',
    'strategies.shsl_4h_barrier_breakout_trailing_v1',
    'strategies.shsl_4h_barrier_breakout_trailing_v1_base_4p8',
    'strategies.shsl_4h_breakout_tight_barrier_v1',
    'strategies.shsl_1h_barrier_breakout_trailing_v1_base_2p4_entry_filter',
    'strategies.shsl_1h_barrier_breakout_trailing_v1_base_2p6_buy_only_gap_filter',
    'strategies.shsl_1h_barrier_breakout_trailing_v1_base_2p4_sell_only_gap_filter',
    'strategies.bias4h_shsl_1h_signal_15m_execution_trailing_3r_v1',
}


def read_best_rows() -> List[Dict[str, Any]]:
    workbook = load_workbook(BINANCE_SWEEP, read_only=True, data_only=True)
    sheet = workbook['BestByStrategy']
    headers = [cell.value for cell in next(sheet.iter_rows(min_row=1, max_row=1))]
    rows = []
    for values in sheet.iter_rows(min_row=2, values_only=True):
        row = dict(zip(headers, values))
        if row.get('Module') in SHORTLIST_MODULES:
            rows.append(row)
    return rows


def write_excel(rows: List[List[Any]], errors: List[List[Any]]) -> None:
    headers = [
        'Strategy',
        'Module',
        'Binance Ratio %',
        'Binance Trades',
        'Binance Win Rate',
        'Binance Net Profit',
        'Binance Profit Factor',
        'BingX Trades',
        'BingX Win Rate',
        'BingX Net Profit',
        'BingX Profit Factor',
        'BingX Max Drawdown',
        'PnL Delta BingX - Binance',
        'BingX / Binance PnL',
        'Provider',
        'Status',
        'Elapsed Seconds',
    ]
    error_headers = ['Strategy', 'Module', 'Ratio %', 'Error', 'Traceback']

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = 'Validation'
    sheet.append(headers)
    for row in rows:
        sheet.append(row)

    errors_sheet = workbook.create_sheet('Errors')
    errors_sheet.append(error_headers)
    for row in errors:
        errors_sheet.append(row)

    notes = workbook.create_sheet('Notes')
    notes.append(['Key', 'Value'])
    notes.append(['source_binance_sweep', str(BINANCE_SWEEP)])
    notes.append(['provider_flow', 'These are BingX real-PnL validation runs for Binance shortlist best ratios.'])
    notes.append(['provider', 'bingx'])

    for ws in workbook.worksheets:
        for cell in ws[1]:
            cell.font = Font(bold=True)
        for column_cells in ws.columns:
            max_len = max(len(str(cell.value)) if cell.value is not None else 0 for cell in column_cells)
            ws.column_dimensions[get_column_letter(column_cells[0].column)].width = min(max(max_len + 2, 10), 70)
        ws.freeze_panes = 'A2'

    workbook.save(OUTPUT)


def f(value: Any) -> float:
    try:
        return float(value or 0)
    except Exception:
        return 0.0


def main() -> None:
    best_rows = read_best_rows()
    cache = sweep.CandleCache()
    rows: List[List[Any]] = []
    errors: List[List[Any]] = []

    for best in best_rows:
        module_name = best['Module']
        ratio_pct = best.get('Base Ratio %')
        ratio = f(ratio_pct) / 100.0 if ratio_pct is not None else None
        module = sweep.load_modules([module_name], cache)[0]
        started = time.perf_counter()
        try:
            result = sweep.run_module(
                module,
                provider='bingx',
                start_date=sweep.START_DATE,
                end_date=sweep.END_DATE,
                base_ratio=ratio,
            )
            summary = result.get('summary') or result.get('metrics') or {}
            binance_pnl = f(best.get('Net Profit'))
            bingx_pnl = f(summary.get('net_profit'))
            rows.append([
                best.get('Strategy'),
                module_name,
                ratio_pct,
                best.get('Total Trades'),
                best.get('Win Rate'),
                best.get('Net Profit'),
                best.get('Profit Factor'),
                summary.get('total_trades'),
                summary.get('win_rate'),
                summary.get('net_profit'),
                summary.get('profit_factor'),
                summary.get('max_drawdown'),
                round(bingx_pnl - binance_pnl, 4),
                round(bingx_pnl / binance_pnl, 4) if binance_pnl else None,
                'bingx',
                'ok',
                round(time.perf_counter() - started, 3),
            ])
            write_excel(rows, errors)
            print(f"OK {best.get('Strategy')} ratio={ratio_pct}% bingx_pnl={summary.get('net_profit')} trades={summary.get('total_trades')}")
        except BaseException as exc:
            import traceback
            errors.append([best.get('Strategy'), module_name, ratio_pct, str(exc), traceback.format_exc()])
            write_excel(rows, errors)
            print(f"ERR {best.get('Strategy')} ratio={ratio_pct}% error={exc}")

    write_excel(rows, errors)
    print('excel=', OUTPUT)
    print('rows=', len(rows), 'errors=', len(errors))


if __name__ == '__main__':
    main()
