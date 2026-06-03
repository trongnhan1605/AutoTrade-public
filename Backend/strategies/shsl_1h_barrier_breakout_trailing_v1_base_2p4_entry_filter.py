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
from backtesting.engine import TimelineBacktestEngine, _to_dt, _to_float
from strategies.shsl_1h_barrier_breakout_trailing_v1_base_2p0 import (
    END_DATE,
    EXECUTION_INTERVAL,
    SIGNAL_DELTA,
    SIGNAL_INTERVAL,
    START_DATE,
    ShSl1hBarrierBreakoutAdapter,
    _signal_markers_from_events,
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


STRATEGY_NAME = 'SHSL_1H_Barrier_Breakout_Trailing_V1_Base_2p4_Entry_Filter'
REPORT_PREFIX = 'shsl_1h_barrier_breakout_trailing_v1_base_2p4_entry_filter'
BASE_RATIO = 0.024
MIN_BREAKOUT_DISTANCE_PCT = 0.05
BUY_MAX_RET24_PCT = 0.0
SELL_MIN_VOLUME_RATIO = 0.7
EXCEL_SUMMARY_NAME = 'backtest_results.xlsx'
EXCEL_SHEET_NAME = 'Backtests'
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
    'Validation Error Count',
    'Notes',
]


def _chart_ready_line(line: Dict[str, Any]) -> Dict[str, Any]:
    enriched = dict(line)
    if 'anchor_a_idx' not in enriched and 'x1' in enriched:
        enriched['anchor_a_idx'] = enriched.get('x1')
        enriched['anchor_a_time'] = enriched.get('time1')
        enriched['anchor_a_price'] = enriched.get('y1')
    if 'anchor_b_idx' not in enriched and 'x2' in enriched:
        enriched['anchor_b_idx'] = enriched.get('x2')
        enriched['anchor_b_time'] = enriched.get('time2')
        enriched['anchor_b_price'] = enriched.get('y2')
    enriched.setdefault('display_start_idx', enriched.get('anchor_a_idx'))
    enriched.setdefault('display_start_time', enriched.get('anchor_a_time'))
    return enriched


class ShSl1hBarrierBreakoutEntryFilterAdapter(ShSl1hBarrierBreakoutAdapter):
    strategy_name = STRATEGY_NAME

    def __init__(
        self,
        candles_1h: List[Dict[str, Any]],
        *,
        base_ratio: float = BASE_RATIO,
        tp_r_multiple: float = TP_R_MULTIPLE,
        barrier_max_gap_ratio: float = BARRIER_MAX_PRICE_GAP_RATIO,
        min_breakout_distance_pct: float = MIN_BREAKOUT_DISTANCE_PCT,
        buy_max_ret24_pct: float = BUY_MAX_RET24_PCT,
        sell_min_volume_ratio: float = SELL_MIN_VOLUME_RATIO,
    ) -> None:
        super().__init__(
            candles_1h,
            base_ratio=base_ratio,
            tp_r_multiple=tp_r_multiple,
            barrier_max_gap_ratio=barrier_max_gap_ratio,
        )
        self.volumes = [_to_float(item.get('Volume')) for item in self.candles]
        self.min_breakout_distance_pct = min_breakout_distance_pct
        self.buy_max_ret24_pct = buy_max_ret24_pct
        self.sell_min_volume_ratio = sell_min_volume_ratio
        self.skipped_breakout_distance_filter = 0
        self.skipped_buy_ret24_filter = 0
        self.skipped_sell_volume_filter = 0

    def _ret24_pct_at(self, idx: int) -> Optional[float]:
        if idx < 24:
            return None
        previous = self.closes[idx - 24]
        if previous <= 0:
            return None
        return (self.closes[idx] / previous - 1.0) * 100.0

    def _volume_ratio_at(self, idx: int, period: int = 24) -> Optional[float]:
        if idx < period - 1:
            return None
        window = self.volumes[idx - period + 1:idx + 1]
        average = sum(window) / len(window) if window else 0.0
        if average <= 0:
            return None
        return self.volumes[idx] / average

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
        candidates: List[Dict[str, Any]] = []

        upper_line = self._latest_barrier('upper')
        if upper_line is not None:
            break_level = _line_value_at(upper_line, quote_idx)
            previous_level = _line_value_at(upper_line, previous_idx)
            upper_record = self._ensure_unique_barrier_line(
                upper_line,
                decision_idx=decision_idx,
                signal_time=signal_time,
                side='BUY',
                barrier_kind='upper_sh_sh_breakout',
            )
            if previous_close <= previous_level and close_price > break_level:
                candidates.append({
                    'side': 'BUY',
                    'line': upper_line,
                    'entry_price': close_price,
                    'break_level': break_level,
                    'breakout_distance_pct': abs(close_price - break_level) / max(close_price, 1e-9) * 100.0,
                    'distance': abs(close_price - break_level) / max(close_price, 1e-9),
                    'barrier_kind': 'upper_sh_sh_breakout',
                    'barrier_record': upper_record,
                })
            else:
                self.skipped_no_limit_side += 1

        lower_line = self._latest_barrier('lower')
        if lower_line is not None:
            break_level = _line_value_at(lower_line, quote_idx)
            previous_level = _line_value_at(lower_line, previous_idx)
            lower_record = self._ensure_unique_barrier_line(
                lower_line,
                decision_idx=decision_idx,
                signal_time=signal_time,
                side='SELL',
                barrier_kind='lower_sl_sl_breakout',
            )
            if previous_close >= previous_level and close_price < break_level:
                candidates.append({
                    'side': 'SELL',
                    'line': lower_line,
                    'entry_price': close_price,
                    'break_level': break_level,
                    'breakout_distance_pct': abs(break_level - close_price) / max(close_price, 1e-9) * 100.0,
                    'distance': abs(break_level - close_price) / max(close_price, 1e-9),
                    'barrier_kind': 'lower_sl_sl_breakout',
                    'barrier_record': lower_record,
                })
            else:
                self.skipped_no_limit_side += 1

        if not candidates:
            self.skipped_no_barrier += 1
            return None

        selected = sorted(candidates, key=lambda item: item['distance'])[0]
        side = selected['side']
        breakout_distance_pct = _to_float(selected.get('breakout_distance_pct'))
        ret24_pct = self._ret24_pct_at(decision_idx)
        volume_ratio = self._volume_ratio_at(decision_idx)

        skip_reason: Optional[str] = None
        if breakout_distance_pct < self.min_breakout_distance_pct:
            self.skipped_breakout_distance_filter += 1
            skip_reason = 'ENTRY_FILTER_BREAKOUT_DISTANCE'
        elif side == 'BUY' and ret24_pct is not None and ret24_pct >= self.buy_max_ret24_pct:
            self.skipped_buy_ret24_filter += 1
            skip_reason = 'ENTRY_FILTER_BUY_RET24'
        elif side == 'SELL' and volume_ratio is not None and volume_ratio < self.sell_min_volume_ratio:
            self.skipped_sell_volume_filter += 1
            skip_reason = 'ENTRY_FILTER_SELL_VOLUME'

        if skip_reason is not None:
            self.events.append({
                'time': _iso(signal_time),
                'type': f'SHSL_BARRIER_BREAKOUT_SIGNAL_SKIPPED_{skip_reason}',
                'decision_idx': decision_idx,
                'signal_open_time': _iso(signal_open_time),
                'confirm_signal_time': _iso(signal_time),
                'side': side,
                'entry_price': round(selected['entry_price'], 4),
                'break_level': round(selected['break_level'], 4),
                'breakout_distance_pct': round(breakout_distance_pct, 4),
                'ret24_pct': round(ret24_pct, 4) if ret24_pct is not None else None,
                'volume_ratio': round(volume_ratio, 4) if volume_ratio is not None else None,
                'close': round(close_price, 4),
                'previous_close': round(previous_close, 4),
                'signal_line': _chart_ready_line(selected['line']),
                'new_extrema': confirmed,
            })
            return None

        if selected.get('barrier_record') is not None:
            selected['barrier_record']['selected_for_order'] = True
            selected['barrier_record']['order_created'] = True

        entry_price = selected['entry_price']
        if side == 'BUY':
            stop_price = entry_price * (1.0 - self.base_ratio)
            take_profit_price = entry_price * (1.0 + self.base_ratio * self.tp_r_multiple)
            self.upper_barrier_quotes += 1
        else:
            stop_price = entry_price * (1.0 + self.base_ratio)
            take_profit_price = entry_price * (1.0 - self.base_ratio * self.tp_r_multiple)
            self.lower_barrier_quotes += 1

        line = _chart_ready_line(selected['line'])
        line['display_end_idx'] = quote_idx
        line['display_end_time'] = _iso(signal_time)
        line['display_end_price'] = round(selected['break_level'], 6)
        line['project_to_entry'] = False

        self.events.append({
            'time': _iso(signal_time),
            'type': 'SHSL_BARRIER_BREAKOUT_SIGNAL',
            'decision_idx': decision_idx,
            'signal_open_time': _iso(signal_open_time),
            'confirm_signal_time': _iso(signal_time),
            'order_created_time': _iso(signal_time),
            'side': side,
            'barrier_kind': selected['barrier_kind'],
            'entry_price': round(entry_price, 4),
            'break_level': round(selected['break_level'], 4),
            'breakout_distance_pct': round(breakout_distance_pct, 4),
            'ret24_pct': round(ret24_pct, 4) if ret24_pct is not None else None,
            'volume_ratio': round(volume_ratio, 4) if volume_ratio is not None else None,
            'stop_price': round(stop_price, 4),
            'take_profit_price': round(take_profit_price, 4),
            'signal_line': line,
            'close': round(close_price, 4),
            'previous_close': round(previous_close, 4),
            'new_extrema': confirmed,
        })
        return {
            'order_type': 'SHSL_BARRIER_BREAKOUT_MARKET',
            'side': side,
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
            'base_ratio': self.base_ratio,
            'min_breakout_distance_pct': self.min_breakout_distance_pct,
            'buy_max_ret24_pct': self.buy_max_ret24_pct,
            'sell_min_volume_ratio': self.sell_min_volume_ratio,
            'skipped_breakout_distance_filter': self.skipped_breakout_distance_filter,
            'skipped_buy_ret24_filter': self.skipped_buy_ret24_filter,
            'skipped_sell_volume_filter': self.skipped_sell_volume_filter,
            'filter_rule': 'Skip all breakouts with distance < 0.05%; skip BUY when completed 1h ret24 >= 0%; skip SELL when completed 1h volume / 24h average volume < 0.7.',
            'shsl_source': 'local_streaming_confirmed_from_1h_ohlcv_only',
            'strategy_mode': 'breakout_entry_filter',
            'breakout_rule': 'BUY when completed 1h close crosses above projected upper SH/SH barrier; SELL when completed 1h close crosses below projected lower SL/SL barrier.',
            'expansion_ratio': EXPANSION_RATIO,
            'structure_break_only': STRUCTURE_BREAK_ONLY,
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
    keep_events: bool = False,
) -> Dict[str, Any]:
    adapter = ShSl1hBarrierBreakoutEntryFilterAdapter(
        candles_1h,
        base_ratio=base_ratio,
        tp_r_multiple=tp_r_multiple,
        barrier_max_gap_ratio=barrier_max_gap_ratio,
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
        'strategy_adapter': 'ShSl1hBarrierBreakoutEntryFilterAdapter',
        'signal_interval': SIGNAL_INTERVAL,
        'fill_assumption': 'Breakout is confirmed only after a completed 1h candle close. Entry is MARKET at the next 5m execution candle open.',
        'barrier_rule': 'Upper barrier uses the two nearest confirmed SH points; lower barrier uses the two nearest confirmed SL points; abs(price1 / price2 - 1) must be below 20%.',
        'order_rule': 'BUY/SELL 1h barrier breakout only when entry filters pass.',
        'filter_rule': 'Skip all breakouts with distance < 0.05%; skip BUY when completed 1h ret24 >= 0%; skip SELL when completed 1h volume / 24h average volume < 0.7.',
        'trailing_rule': '1R moves stop to entry plus round-trip fee cover; each additional R moves stop to (n-1)R and extends take profit to (3+n)R.',
        'profile': 'base_2p4_entry_filter',
        'profile_note': 'SHSL 1H barrier breakout profile with base_ratio=2.4% and entry filters from losing-trade feature analysis.',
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


def _signal_review_markers_from_events(events: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    markers: List[Dict[str, Any]] = []
    for event in events:
        event_type = str(event.get('type') or '')
        if not event_type.startswith('SHSL_BARRIER_BREAKOUT_SIGNAL'):
            continue
        is_skipped = 'SKIPPED' in event_type
        markers.append({
            'time': event.get('time'),
            'marker_type': 'CONFIRM',
            'side': event.get('side'),
            'price': event.get('entry_price'),
            'decision_idx': event.get('decision_idx'),
            'label': 'SKIP' if is_skipped else 'CONFIRM',
            'status': 'SKIPPED' if is_skipped else 'ORDER_CREATED',
            'reason': event_type.replace('SHSL_BARRIER_BREAKOUT_SIGNAL_SKIPPED_', '') if is_skipped else 'SIGNAL_CONFIRMED',
            'break_level': event.get('break_level'),
            'breakout_distance_pct': event.get('breakout_distance_pct'),
            'ret24_pct': event.get('ret24_pct'),
            'volume_ratio': event.get('volume_ratio'),
        })
    return markers


def _extrema_confirmation_markers_from_events(events: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    markers: List[Dict[str, Any]] = []
    seen = set()
    for event in events:
        extrema = event.get('new_extrema')
        if not isinstance(extrema, dict):
            continue
        key = (extrema.get('type'), extrema.get('idx'), extrema.get('confirmed_at_idx'))
        if key in seen:
            continue
        seen.add(key)
        kind = str(extrema.get('type') or '').upper()
        markers.append({
            'time': extrema.get('confirmed_at_time') or event.get('time'),
            'marker_type': 'CONFIRM',
            'side': 'SELL' if kind in {'PEAK', 'SH'} else 'BUY',
            'price': extrema.get('price'),
            'decision_idx': extrema.get('confirmed_at_idx'),
            'extrema_idx': extrema.get('idx'),
            'extrema_time': extrema.get('time'),
            'label': f'{kind} OK',
            'confirmed_by': extrema.get('confirmed_by'),
            'confirm_close': extrema.get('confirm_close'),
        })
    return markers


def _signal_confirmation_lines_from_events(events: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    lines: List[Dict[str, Any]] = []
    for event in events:
        if event.get('type') != 'SHSL_BARRIER_BREAKOUT_SIGNAL':
            continue
        signal_line = event.get('signal_line')
        if not isinstance(signal_line, dict):
            continue
        line = _chart_ready_line(signal_line)
        start_idx = int(line.get('display_start_idx') or line.get('anchor_a_idx') or line.get('x1'))
        end_idx = int(line.get('display_end_idx') or line.get('anchor_b_idx') or line.get('x2'))
        line['role'] = 'signal_confirm'
        line['start_idx'] = start_idx
        line['end_idx'] = end_idx
        line['start_time'] = line.get('display_start_time') or line.get('anchor_a_time') or line.get('time1')
        line['end_time'] = line.get('display_end_time') or line.get('anchor_b_time') or line.get('time2')
        line['start_price'] = _line_value_at(line, start_idx)
        line['end_price'] = _to_float(line.get('display_end_price')) if line.get('display_end_price') is not None else _line_value_at(line, end_idx)
        line['show_label'] = True
        line['label'] = f"{event.get('side')} confirm"
        line['color'] = 'rgba(37, 99, 235, 0.75)' if event.get('side') == 'BUY' else 'rgba(217, 70, 239, 0.75)'
        line['width'] = 2
        line['dash'] = [9, 4]
        lines.append({
            'source': 'shsl_signal_confirmation',
            'signal_line': line,
            'signal': {
                'time': event.get('time'),
                'side': event.get('side'),
                'entry_price': event.get('entry_price'),
                'break_level': event.get('break_level'),
                'breakout_distance_pct': event.get('breakout_distance_pct'),
            },
        })
    return lines


def _validate_basic_no_lookahead(result: Dict[str, Any]) -> Dict[str, Any]:
    errors: List[str] = []
    for index, trade in enumerate(result.get('trades') or []):
        signal_time = _to_dt(trade.get('signal_time') or trade.get('created_time') or trade.get('order_created_time'))
        created_time = _to_dt(trade.get('order_created_time') or trade.get('created_time') or trade.get('entry_time'))
        entry_time = _to_dt(trade.get('entry_time'))
        exit_time = _to_dt(trade.get('exit_time'))
        if signal_time is not None and created_time is not None and created_time < signal_time:
            errors.append(f'trade[{index}] created before signal')
        if created_time is not None and entry_time is not None and entry_time < created_time:
            errors.append(f'trade[{index}] entry before order creation')
        if entry_time is not None and exit_time is not None and exit_time < entry_time:
            errors.append(f'trade[{index}] exit before entry')

    for index, order in enumerate(result.get('pending_orders') or []):
        signal_time = _to_dt(order.get('signal_time') or order.get('created_time'))
        created_time = _to_dt(order.get('created_time') or order.get('active_from'))
        filled_time = _to_dt(order.get('filled_time') or order.get('entry_time'))
        expires_at = _to_dt(order.get('expires_at'))
        if signal_time is not None and created_time is not None and created_time < signal_time:
            errors.append(f'order[{index}] created before signal')
        if created_time is not None and filled_time is not None and filled_time < created_time:
            errors.append(f'order[{index}] filled before order creation')
        if filled_time is not None and expires_at is not None and filled_time >= expires_at:
            errors.append(f'order[{index}] filled after expiry')

    return {
        'status': 'PASS_BASIC_INVARIANTS' if not errors else 'FAIL_BASIC_INVARIANTS',
        'error_count': len(errors),
        'errors': errors[:25],
        'checks': [
            'trade_created_time >= signal_time',
            'trade_entry_time >= order_created_time',
            'trade_exit_time >= trade_entry_time',
            'filled_order_time >= order_created_time',
            'filled_order_time < expires_at',
        ],
    }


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
        'SH/SL streaming confirmation uses completed candle close_time; entry filter uses completed 1h close/volume only.',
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


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description='Run SH/SL 1H barrier breakout base 2.4% profile with entry filters.')
    parser.add_argument('--start-date', default=START_DATE)
    parser.add_argument('--end-date', default=END_DATE)
    parser.add_argument('--provider', default=PROVIDER)
    parser.add_argument('--base-ratio', type=float, default=BASE_RATIO)
    parser.add_argument('--tp-r-multiple', type=float, default=TP_R_MULTIPLE)
    parser.add_argument('--barrier-max-gap-ratio', type=float, default=BARRIER_MAX_PRICE_GAP_RATIO)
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
        keep_events=args.keep_events,
    )
    report_dir = Path(__file__).resolve().parent / 'reports'
    report_dir.mkdir(parents=True, exist_ok=True)
    pnl_token = int(round(_to_float(result['summary']['net_profit'])))
    win_rate_token = f"{_to_float(result['summary']['win_rate']):.2f}".replace('.', '_')
    output_path = report_dir / f'{REPORT_PREFIX}_5m_timeline_pnl_{pnl_token}_wr_{win_rate_token}.json'
    result['meta']['validation'] = _validate_basic_no_lookahead(result)
    output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    excel_path = _write_excel_summary(result, output_path)
    print('output=', output_path)
    print('excel=', excel_path)
    print('summary=', json.dumps(result['summary'], ensure_ascii=False))


if __name__ == '__main__':
    main()
