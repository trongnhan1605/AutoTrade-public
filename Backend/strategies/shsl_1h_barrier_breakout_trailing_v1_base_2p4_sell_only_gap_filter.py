from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from DB import get_chart_data
from backtesting.engine import TimelineBacktestEngine, _to_float
from strategies.shsl_1h_barrier_breakout_trailing_v1_base_2p0 import (
    END_DATE,
    EXCEL_HEADERS,
    EXCEL_SHEET_NAME,
    EXCEL_SUMMARY_NAME,
    EXECUTION_INTERVAL,
    SIGNAL_DELTA,
    SIGNAL_INTERVAL,
    START_DATE,
    ShSl1hBarrierBreakoutAdapter,
    _chart_ready_line,
    _extrema_confirmation_markers_from_events,
    _signal_confirmation_lines_from_events,
    _signal_markers_from_events,
    _signal_review_markers_from_events,
    _validate_basic_no_lookahead,
)
from strategies.shsl_4h_barrier_requote_trailing_v1 import (
    BARRIER_MAX_PRICE_GAP_RATIO,
    EXPANSION_RATIO,
    ORDER_NOTIONAL_USD,
    PROVIDER,
    ROUND_TRIP_FEE_BPS,
    STRUCTURE_BREAK_ONLY,
    SYMBOL,
    TP_R_MULTIPLE,
    _iso,
    _line_value_at,
)


STRATEGY_NAME = 'SHSL_1H_Barrier_Breakout_Trailing_V1_Base_2p4_SELL_Only_Gap_Filter'
REPORT_PREFIX = 'shsl_1h_barrier_breakout_trailing_v1_base_2p4_sell_only_gap_filter'
BASE_RATIO = 0.024
MIN_BREAK_GAP_RATIO = 0.00186451


class ShSl1hBarrierBreakoutSellOnlyGapFilterAdapter(ShSl1hBarrierBreakoutAdapter):
    strategy_name = STRATEGY_NAME

    def __init__(
        self,
        candles_1h: List[Dict[str, Any]],
        *,
        base_ratio: float = BASE_RATIO,
        tp_r_multiple: float = TP_R_MULTIPLE,
        barrier_max_gap_ratio: float = BARRIER_MAX_PRICE_GAP_RATIO,
        min_break_gap_ratio: float = MIN_BREAK_GAP_RATIO,
    ) -> None:
        super().__init__(
            candles_1h,
            base_ratio=base_ratio,
            tp_r_multiple=tp_r_multiple,
            barrier_max_gap_ratio=barrier_max_gap_ratio,
        )
        self.min_break_gap_ratio = min_break_gap_ratio
        self.skipped_break_gap_filter = 0

    def _process_4h_close(self, decision_idx: int, has_open_position: bool) -> Optional[Dict[str, Any]]:
        confirmed = self._update_extrema(decision_idx)
        if has_open_position or decision_idx <= 0:
            return None

        signal_time = self._candle_close_time(decision_idx)
        signal_open_time = self.times[decision_idx]
        if signal_time is None or signal_open_time is None:
            return None

        quote_idx = decision_idx + 1
        previous_idx = decision_idx
        close_price = self.closes[decision_idx]
        previous_close = self.closes[decision_idx - 1]

        lower_line = self._latest_barrier('lower')
        if lower_line is None:
            self.skipped_no_barrier += 1
            return None

        break_level = _line_value_at(lower_line, quote_idx)
        previous_level = _line_value_at(lower_line, previous_idx)
        lower_record = self._ensure_unique_barrier_line(
            lower_line,
            decision_idx=decision_idx,
            signal_time=signal_time,
            side='SELL',
            barrier_kind='lower_sl_sl_breakout_sell_only_gap_filter',
        )
        if not (previous_close >= previous_level and close_price < break_level):
            self.skipped_no_limit_side += 1
            return None

        break_gap_ratio = (break_level - close_price) / max(close_price, 1e-9)
        if break_gap_ratio < self.min_break_gap_ratio:
            self.skipped_break_gap_filter += 1
            self.events.append({
                'time': _iso(signal_time),
                'type': 'SHSL_BARRIER_BREAKOUT_REJECTED',
                'decision_idx': decision_idx,
                'side': 'SELL',
                'reason': 'BREAK_GAP_BELOW_MIN',
                'break_gap_ratio': round(break_gap_ratio, 8),
                'min_break_gap_ratio': self.min_break_gap_ratio,
                'close': round(close_price, 4),
                'break_level': round(break_level, 4),
                'new_extrema': confirmed,
            })
            return None

        lower_record['selected_for_order'] = True
        lower_record['order_created'] = True
        entry_price = close_price
        stop_price = entry_price * (1.0 + self.base_ratio)
        take_profit_price = entry_price * (1.0 - self.base_ratio * self.tp_r_multiple)
        self.lower_barrier_quotes += 1

        line = _chart_ready_line(lower_line)
        line['display_end_idx'] = quote_idx
        line['display_end_time'] = _iso(signal_time)
        line['display_end_price'] = round(break_level, 6)
        line['project_to_entry'] = False

        self.events.append({
            'time': _iso(signal_time),
            'type': 'SHSL_BARRIER_BREAKOUT_SIGNAL',
            'decision_idx': decision_idx,
            'signal_open_time': _iso(signal_open_time),
            'confirm_signal_time': _iso(signal_time),
            'order_created_time': _iso(signal_time),
            'side': 'SELL',
            'barrier_kind': 'lower_sl_sl_breakout_sell_only_gap_filter',
            'entry_price': round(entry_price, 4),
            'break_level': round(break_level, 4),
            'break_gap_ratio': round(break_gap_ratio, 8),
            'min_break_gap_ratio': self.min_break_gap_ratio,
            'stop_price': round(stop_price, 4),
            'take_profit_price': round(take_profit_price, 4),
            'signal_line': line,
            'close': round(close_price, 4),
            'previous_close': round(previous_close, 4),
            'new_extrema': confirmed,
        })
        return {
            'order_type': 'SHSL_BARRIER_BREAKOUT_MARKET_SELL_ONLY_GAP_FILTER',
            'side': 'SELL',
            'created_idx': decision_idx,
            'decision_idx': decision_idx,
            'signal_open_time': _iso(signal_open_time),
            'signal_time': _iso(signal_time),
            'created_time': _iso(signal_time),
            'active_from': _iso(signal_time),
            'expires_at': _iso(signal_time + SIGNAL_DELTA),
            'entry_price': entry_price,
            'stop_price': stop_price,
            'take_profit_price': take_profit_price,
            'execution_type': 'MARKET',
            'setup_entry_price': entry_price,
            'base_ratio': self.base_ratio,
            'tp_r_multiple': self.tp_r_multiple,
            'signal_line': line,
            'status': 'PENDING',
        }

    def summary(self) -> Dict[str, Any]:
        summary = super().summary()
        summary.update({
            'strategy': STRATEGY_NAME,
            'strategy_mode': 'breakout_sell_only_gap_filter',
            'breakout_rule': 'SELL only when completed 1h close crosses below projected lower SL/SL barrier and break_gap_ratio >= 0.00186451.',
            'base_ratio': self.base_ratio,
            'tp_r_multiple': self.tp_r_multiple,
            'tp_ratio_initial': self.base_ratio * self.tp_r_multiple,
            'min_break_gap_ratio': self.min_break_gap_ratio,
            'barrier_max_price_gap_ratio': self.barrier_max_gap_ratio,
            'expansion_ratio': EXPANSION_RATIO,
            'structure_break_only': STRUCTURE_BREAK_ONLY,
            'shsl_source': 'local_streaming_confirmed_from_1h_ohlcv_only',
            'skipped_break_gap_filter': self.skipped_break_gap_filter,
        })
        return summary


def run_strategy_5m_simulation(
    candles_1h: List[Dict[str, Any]],
    candles_5m: List[Dict[str, Any]],
    *,
    order_notional_usd: float = ORDER_NOTIONAL_USD,
    round_trip_fee_bps: float = ROUND_TRIP_FEE_BPS,
    base_ratio: float = BASE_RATIO,
    tp_r_multiple: float = TP_R_MULTIPLE,
    barrier_max_gap_ratio: float = BARRIER_MAX_PRICE_GAP_RATIO,
    min_break_gap_ratio: float = MIN_BREAK_GAP_RATIO,
    keep_events: bool = False,
) -> Dict[str, Any]:
    adapter = ShSl1hBarrierBreakoutSellOnlyGapFilterAdapter(
        candles_1h,
        base_ratio=base_ratio,
        tp_r_multiple=tp_r_multiple,
        barrier_max_gap_ratio=barrier_max_gap_ratio,
        min_break_gap_ratio=min_break_gap_ratio,
    )
    engine = TimelineBacktestEngine(
        adapter,
        candles_5m,
        execution_interval=EXECUTION_INTERVAL,
        order_notional_usd=order_notional_usd,
        round_trip_fee_bps=round_trip_fee_bps,
        base_ratio=base_ratio,
        tp_r_multiple=tp_r_multiple,
        trace_execution='none',
    )
    result = engine.run()
    events = result.get('events') or []
    result['signal_markers'] = _signal_markers_from_events(events)
    result['signal_review_markers'] = _signal_review_markers_from_events(events)
    result['extrema_confirmation_markers'] = _extrema_confirmation_markers_from_events(events)
    result['signal_confirmation_lines'] = _signal_confirmation_lines_from_events(events)
    result['unique_barrier_lines'] = adapter.unique_barrier_lines
    result['barrier_lines'] = adapter.unique_barrier_lines
    result['strategy_name'] = STRATEGY_NAME
    result['strategy'] = STRATEGY_NAME
    result['summary']['strategy'] = STRATEGY_NAME
    for trade in result.get('trades') or []:
        trade['strategy'] = STRATEGY_NAME
    if not keep_events:
        result['events'] = []
        result['pending_orders'] = []
    result['meta'].update({
        'strategy_adapter': 'ShSl1hBarrierBreakoutSellOnlyGapFilterAdapter',
        'signal_interval': SIGNAL_INTERVAL,
        'fill_assumption': 'Breakout is confirmed only after a completed 1h candle close. SELL entry is MARKET at the next 5m execution candle open.',
        'barrier_rule': 'Lower barrier uses the two nearest confirmed SL points; abs(price1 / price2 - 1) must be below 20%. Upper SH/SH barrier is not traded.',
        'order_rule': 'SELL on 1h close crossing below projected lower SL/SL barrier when break_gap_ratio >= 0.00186451. BUY setups are disabled.',
        'trailing_rule': '1R moves stop to entry minus round-trip fee cover; each additional R moves stop to (n-1)R and extends take profit to (3+n)R.',
        'profile': 'base_2p4_sell_only_gap_filter',
        'profile_note': 'SHSL 1H lower barrier breakout SELL-only profile with base_ratio=2.4% and min break gap 0.186451%.',
    })
    return result


def run_strategy(
    *,
    start_date: str = START_DATE,
    end_date: str = END_DATE,
    provider: str = PROVIDER,
    base_ratio: float = BASE_RATIO,
    tp_r_multiple: float = TP_R_MULTIPLE,
    barrier_max_gap_ratio: float = BARRIER_MAX_PRICE_GAP_RATIO,
    min_break_gap_ratio: float = MIN_BREAK_GAP_RATIO,
    keep_events: bool = False,
) -> Dict[str, Any]:
    candles_1h = get_chart_data(
        symbol=SYMBOL,
        interval=SIGNAL_INTERVAL,
        start_date=start_date,
        end_date=end_date,
        provider=provider,
        include_flags=False,
    )
    candles_5m = get_chart_data(
        symbol=SYMBOL,
        interval=EXECUTION_INTERVAL,
        start_date=start_date,
        end_date=end_date,
        provider=provider,
        include_flags=False,
    )
    if not candles_1h or not candles_5m:
        raise SystemExit('Missing 1h or 5m candles for requested range.')

    result = run_strategy_5m_simulation(
        candles_1h,
        candles_5m,
        order_notional_usd=ORDER_NOTIONAL_USD,
        round_trip_fee_bps=ROUND_TRIP_FEE_BPS,
        base_ratio=base_ratio,
        tp_r_multiple=tp_r_multiple,
        barrier_max_gap_ratio=barrier_max_gap_ratio,
        min_break_gap_ratio=min_break_gap_ratio,
        keep_events=keep_events,
    )
    result['meta'].update({
        'provider': provider,
        'symbol': SYMBOL,
        'requested_start_date': start_date,
        'requested_end_date': end_date,
        'actual_1h_start': candles_1h[0].get('timestamp'),
        'actual_1h_end': candles_1h[-1].get('timestamp'),
        'actual_5m_start': candles_5m[0].get('timestamp'),
        'actual_5m_end': candles_5m[-1].get('timestamp'),
    })
    return result


def _excel_row(result: Dict[str, Any], report_path: Path, source_script: Path) -> List[Any]:
    summary = result.get('summary') or {}
    meta = result.get('meta') or {}
    validation = meta.get('validation') or {}
    return [
        STRATEGY_NAME,
        source_script.name,
        meta.get('provider'),
        meta.get('symbol'),
        meta.get('requested_start_date'),
        meta.get('requested_end_date'),
        meta.get('signal_interval') or SIGNAL_INTERVAL,
        EXECUTION_INTERVAL,
        summary.get('total_trades'),
        summary.get('win_rate'),
        summary.get('net_profit'),
        summary.get('profit_factor'),
        summary.get('max_drawdown'),
        summary.get('gross_profit'),
        summary.get('gross_loss'),
        summary.get('avg_net_pnl'),
        f'{ROUND_TRIP_FEE_BPS} bps round trip',
        meta.get('fill_assumption'),
        str(report_path),
        validation.get('status'),
        validation.get('error_count'),
        'SELL-only lower SL/SL breakout; base_ratio=2.4%; rejects sell break gap below 0.186451%.',
    ]


def _write_excel_summary(result: Dict[str, Any], report_path: Path) -> Path:
    from openpyxl import Workbook, load_workbook
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    excel_path = report_path.parent / EXCEL_SUMMARY_NAME
    if excel_path.exists():
        workbook = load_workbook(excel_path)
        sheet = workbook[EXCEL_SHEET_NAME] if EXCEL_SHEET_NAME in workbook.sheetnames else workbook.active
        sheet.title = EXCEL_SHEET_NAME
    else:
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = EXCEL_SHEET_NAME
        sheet.append(EXCEL_HEADERS)

    existing_headers = [cell.value for cell in sheet[1]]
    if existing_headers != EXCEL_HEADERS:
        for col_idx, header in enumerate(EXCEL_HEADERS, start=1):
            sheet.cell(row=1, column=col_idx, value=header)

    source_script = Path(__file__).resolve()
    row = _excel_row(result, report_path, source_script)
    key_columns = {
        'Strategy': row[0],
        'Source Script': row[1],
        'Provider': row[2],
        'Start Date': row[4],
        'End Date': row[5],
    }
    target_row = None
    for row_idx in range(2, sheet.max_row + 1):
        if all(sheet.cell(row=row_idx, column=EXCEL_HEADERS.index(name) + 1).value == value for name, value in key_columns.items()):
            target_row = row_idx
            break
    if target_row is None:
        target_row = sheet.max_row + 1
    for col_idx, value in enumerate(row, start=1):
        sheet.cell(row=target_row, column=col_idx, value=value)

    for cell in sheet[1]:
        cell.font = Font(bold=True)
    for col_idx, header in enumerate(EXCEL_HEADERS, start=1):
        max_len = max(len(str(header)), *(len(str(sheet.cell(row=row_idx, column=col_idx).value or '')) for row_idx in range(2, sheet.max_row + 1)))
        sheet.column_dimensions[get_column_letter(col_idx)].width = min(max_len + 2, 72)
    sheet.freeze_panes = 'A2'
    workbook.save(excel_path)
    return excel_path


def _delete_excel_rows_for_deleted_strategies() -> None:
    from openpyxl import load_workbook

    excel_path = Path(__file__).resolve().parent / 'reports' / EXCEL_SUMMARY_NAME
    if not excel_path.exists():
        return
    workbook = load_workbook(excel_path)
    sheet = workbook[EXCEL_SHEET_NAME] if EXCEL_SHEET_NAME in workbook.sheetnames else workbook.active
    headers = [cell.value for cell in sheet[1]]
    if 'Strategy' not in headers:
        return
    strategy_col = headers.index('Strategy') + 1
    delete_names = {'SHSL_1H_Barrier_Breakout_Trailing_V1_Base_2p0_SELL_Only'}
    for row_idx in range(sheet.max_row, 1, -1):
        if sheet.cell(row=row_idx, column=strategy_col).value in delete_names:
            sheet.delete_rows(row_idx)
    workbook.save(excel_path)


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description='Run SH/SL 1H lower barrier breakout SELL-only base 2.4% gap-filter profile.')
    parser.add_argument('--start-date', default=START_DATE)
    parser.add_argument('--end-date', default=END_DATE)
    parser.add_argument('--provider', default=PROVIDER)
    parser.add_argument('--base-ratio', type=float, default=BASE_RATIO)
    parser.add_argument('--tp-r-multiple', type=float, default=TP_R_MULTIPLE)
    parser.add_argument('--barrier-max-gap-ratio', type=float, default=BARRIER_MAX_PRICE_GAP_RATIO)
    parser.add_argument('--min-break-gap-ratio', type=float, default=MIN_BREAK_GAP_RATIO)
    parser.add_argument('--keep-events', action='store_true')
    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    result = run_strategy(
        start_date=args.start_date,
        end_date=args.end_date,
        provider=args.provider,
        base_ratio=args.base_ratio,
        tp_r_multiple=args.tp_r_multiple,
        barrier_max_gap_ratio=args.barrier_max_gap_ratio,
        min_break_gap_ratio=args.min_break_gap_ratio,
        keep_events=args.keep_events,
    )
    report_dir = Path(__file__).resolve().parent / 'reports'
    report_dir.mkdir(parents=True, exist_ok=True)
    pnl_token = int(round(_to_float(result['summary']['net_profit'])))
    win_rate_token = f"{_to_float(result['summary']['win_rate']):.2f}".replace('.', '_')
    output_path = report_dir / f'{REPORT_PREFIX}_5m_timeline_pnl_{pnl_token}_wr_{win_rate_token}.json'
    result['meta']['validation'] = _validate_basic_no_lookahead(result)
    output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    _delete_excel_rows_for_deleted_strategies()
    excel_path = _write_excel_summary(result, output_path)
    print('output=', output_path)
    print('excel=', excel_path)
    print('summary=', json.dumps(result['summary'], ensure_ascii=False))


if __name__ == '__main__':
    main()
