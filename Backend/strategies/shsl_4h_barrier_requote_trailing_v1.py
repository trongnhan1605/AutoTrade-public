from __future__ import annotations

import argparse
import json
from datetime import datetime, timedelta
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional, Tuple

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from DB import get_chart_data
from backtesting.engine import TimelineBacktestEngine, _iso, _to_dt, _to_float
from strategies.strategy_shared_utils import END_DATE, ORDER_NOTIONAL_USD, PROVIDER, START_DATE, SYMBOL


STRATEGY_NAME = 'SHSL_4H_Barrier_Requote_Trailing_V1'
REPORT_PREFIX = 'shsl_4h_barrier_requote_trailing_v1'
SIGNAL_INTERVAL = '4h'
EXECUTION_INTERVAL = '5m'
SIGNAL_DELTA = timedelta(hours=4)

BASE_RATIO = 0.02
TP_R_MULTIPLE = 3.0
ROUND_TRIP_FEE_BPS = 10.0
BARRIER_MAX_PRICE_GAP_RATIO = 0.20
EXPANSION_RATIO = 0.0
STRUCTURE_BREAK_ONLY = False


def _line_value_at(line: Dict[str, Any], idx: int) -> float:
    x1 = int(line.get('x1', line.get('idx1', 0)) or 0)
    x2 = int(line.get('x2', line.get('idx2', x1)) or x1)
    y1 = _to_float(line.get('y1', line.get('price1')))
    y2 = _to_float(line.get('y2', line.get('price2')))
    if x2 == x1:
        return y2
    return y1 + ((y2 - y1) * ((idx - x1) / (x2 - x1)))


class ShSlBarrierRequoteAdapter:
    strategy_name = STRATEGY_NAME

    def __init__(
        self,
        candles_4h: List[Dict[str, Any]],
        *,
        base_ratio: float = BASE_RATIO,
        tp_r_multiple: float = TP_R_MULTIPLE,
        barrier_max_gap_ratio: float = BARRIER_MAX_PRICE_GAP_RATIO,
    ) -> None:
        self.candles = sorted(candles_4h, key=lambda item: _to_dt(item.get('timestamp')) or datetime.min)
        self.times = [_to_dt(item.get('timestamp')) for item in self.candles]
        self.close_times = [_to_dt(item.get('Close_time')) for item in self.candles]
        self.opens = [_to_float(item.get('Open_price')) for item in self.candles]
        self.highs = [_to_float(item.get('High_price')) for item in self.candles]
        self.lows = [_to_float(item.get('Low_price')) for item in self.candles]
        self.closes = [_to_float(item.get('Close_price')) for item in self.candles]
        self.base_ratio = base_ratio
        self.tp_r_multiple = tp_r_multiple
        self.barrier_max_gap_ratio = barrier_max_gap_ratio

        self.next_idx = 1
        self._last_extrema_processed_idx = 0
        self.sh: List[Dict[str, Any]] = []
        self.sl: List[Dict[str, Any]] = []
        self.peaks: List[Dict[str, Any]] = []
        self.bottoms: List[Dict[str, Any]] = []
        self.events: List[Dict[str, Any]] = []
        self.unique_barrier_lines: List[Dict[str, Any]] = []
        self._barrier_keys: set[Tuple[str, int, int]] = set()

        self.STATE_SWING_SEARCH_PEAK = 0
        self.STATE_SWING_SEARCH_BOTTOM = 1
        self.STATE_STRUCT_SEARCH_SH = 0
        self.STATE_STRUCT_SEARCH_SL = 1
        self.swing_state = self.STATE_SWING_SEARCH_PEAK
        self.struct_state = self.STATE_STRUCT_SEARCH_SH
        self.candidate_swing: Optional[int] = 0
        self.candidate_SH: Optional[int] = None
        self.candidate_SL: Optional[int] = None
        self.last_peak: Optional[int] = None
        self.last_bottom: Optional[int] = None
        self.last_SH: Optional[int] = None
        self.last_SL: Optional[int] = None
        self.flag_lower_high = False
        self.flag_higher_low = False
        self.flag_break_swing = False

        self.signals_processed = 0
        self.upper_barrier_quotes = 0
        self.lower_barrier_quotes = 0
        self.skipped_no_barrier = 0
        self.skipped_no_limit_side = 0

    def on_time(self, current_time: datetime, has_open_position: bool) -> List[Dict[str, Any]]:
        intents: List[Dict[str, Any]] = []
        while self.next_idx < len(self.candles) - 1:
            candle_time = self.times[self.next_idx]
            signal_time = self._candle_close_time(self.next_idx)
            if candle_time is None or signal_time is None:
                self.next_idx += 1
                continue
            if signal_time > current_time:
                break
            intent = self._process_4h_close(self.next_idx, has_open_position)
            self.signals_processed += 1
            if intent is not None:
                intents.append(intent)
            self.next_idx += 1
        return intents

    def _min_index(self, start: Optional[int], end: Optional[int]) -> Optional[int]:
        if start is None or end is None:
            return None
        best = start
        for pos in range(start + 1, end + 1):
            if self.lows[pos] < self.lows[best]:
                best = pos
        return best

    def _max_index(self, start: Optional[int], end: Optional[int]) -> Optional[int]:
        if start is None or end is None:
            return None
        best = start
        for pos in range(start + 1, end + 1):
            if self.highs[pos] > self.highs[best]:
                best = pos
        return best

    def _candle_close_time(self, idx: int) -> Optional[datetime]:
        if 0 <= idx < len(self.close_times) and self.close_times[idx] is not None:
            return self.close_times[idx]
        if idx + 1 < len(self.times):
            return self.times[idx + 1]
        return None

    @staticmethod
    def _structure_range_pass(range1: float, range2: float) -> bool:
        if STRUCTURE_BREAK_ONLY:
            return True
        return range1 >= EXPANSION_RATIO * range2

    def _extrema_record(
        self,
        kind: str,
        idx: int,
        confirmed_at_idx: int,
        price: float,
        confirmed_by: str,
        extra: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        usable_at_idx = confirmed_at_idx + 1 if confirmed_at_idx + 1 < len(self.times) else None
        usable_at_time = self._candle_close_time(confirmed_at_idx)
        item = {
            'type': kind,
            'idx': idx,
            'time': _iso(self.times[idx]),
            'price': price,
            'confirmed_at_idx': confirmed_at_idx,
            'confirmed_candle_open_time': _iso(self.times[confirmed_at_idx]),
            'confirmed_at_time': _iso(usable_at_time),
            'usable_at_idx': usable_at_idx,
            'usable_at_time': _iso(usable_at_time),
            'confirmed_by': confirmed_by,
        }
        if extra:
            item.update(extra)
        return item

    def _update_extrema(self, idx: int) -> Optional[Dict[str, Any]]:
        if idx <= self._last_extrema_processed_idx or idx >= len(self.candles):
            return None
        self._last_extrema_processed_idx = idx

        new_extrema: Optional[Dict[str, Any]] = None
        high = self.highs[idx]
        low = self.lows[idx]
        close = self.closes[idx]
        swing_confirmed_peak = False
        swing_confirmed_bottom = False

        if self.candidate_swing is None:
            self.candidate_swing = idx

        if self.swing_state == self.STATE_SWING_SEARCH_PEAK:
            if high > self.highs[self.candidate_swing]:
                self.candidate_swing = idx
            elif close < self.lows[self.candidate_swing]:
                self.last_peak = self.candidate_swing
                peak = self._extrema_record(
                    'Peak',
                    self.last_peak,
                    idx,
                    self.highs[self.last_peak],
                    'close_below_candidate_low',
                    {'confirm_close': close, 'candidate_low': self.lows[self.last_peak]},
                )
                self.peaks.append(peak)
                self.swing_state = self.STATE_SWING_SEARCH_BOTTOM
                self.candidate_swing = self._min_index(self.last_peak, idx)
                swing_confirmed_peak = True
                new_extrema = peak
        else:
            if low < self.lows[self.candidate_swing]:
                self.candidate_swing = idx
            elif close > self.highs[self.candidate_swing]:
                self.last_bottom = self.candidate_swing
                bottom = self._extrema_record(
                    'Bottom',
                    self.last_bottom,
                    idx,
                    self.lows[self.last_bottom],
                    'close_above_candidate_high',
                    {'confirm_close': close, 'candidate_high': self.highs[self.last_bottom]},
                )
                self.bottoms.append(bottom)
                self.swing_state = self.STATE_SWING_SEARCH_PEAK
                self.candidate_swing = self._max_index(self.last_bottom, idx)
                swing_confirmed_bottom = True
                new_extrema = bottom

        if self.struct_state == self.STATE_STRUCT_SEARCH_SH and self.last_peak is not None:
            if self.candidate_SH is None:
                self.candidate_SH = self.last_SL if self.last_SL is not None else self.last_peak
                self.flag_lower_high = False
                self.flag_break_swing = False
            elif high > self.highs[self.candidate_SH]:
                self.candidate_SH = idx
                self.flag_lower_high = False
                self.flag_break_swing = False

            if swing_confirmed_peak:
                if self.highs[self.last_peak] > self.highs[self.candidate_SH]:
                    self.candidate_SH = self.last_peak
                    self.flag_lower_high = False
                    self.flag_break_swing = False
                elif self.highs[self.last_peak] < self.highs[self.candidate_SH]:
                    self.flag_lower_high = True

            if self.last_bottom is not None and close < self.lows[self.last_bottom]:
                self.flag_break_swing = True

            cond3 = True
            range1 = None
            range2 = None
            if self.flag_break_swing and self.last_SL is not None:
                range1 = abs(self.highs[self.candidate_SH] - low)
                range2 = abs(self.highs[self.candidate_SH] - self.lows[self.last_SL])
                cond3 = self._structure_range_pass(range1, range2)

            if self.flag_break_swing and cond3:
                self.last_SH = self.candidate_SH
                item = self._extrema_record(
                    'SH',
                    self.last_SH,
                    idx,
                    self.highs[self.last_SH],
                    'close_below_last_bottom',
                    {
                        'confirm_close': close,
                        'last_bottom_idx': self.last_bottom,
                        'last_bottom_price': self.lows[self.last_bottom] if self.last_bottom is not None else None,
                        'range1': range1,
                        'range2': range2,
                    },
                )
                self.sh.append(item)
                self.struct_state = self.STATE_STRUCT_SEARCH_SL
                self.candidate_SL = self._min_index(self.last_SH, idx)
                self.flag_lower_high = False
                self.flag_break_swing = False
                self.flag_higher_low = False
                new_extrema = item

        elif self.struct_state == self.STATE_STRUCT_SEARCH_SL and self.last_bottom is not None:
            if self.candidate_SL is None:
                self.candidate_SL = self.last_SH if self.last_SH is not None else self.last_bottom
                self.flag_higher_low = False
                self.flag_break_swing = False
            elif low < self.lows[self.candidate_SL]:
                self.candidate_SL = idx
                self.flag_higher_low = False
                self.flag_break_swing = False

            if swing_confirmed_bottom:
                if self.lows[self.last_bottom] < self.lows[self.candidate_SL]:
                    self.candidate_SL = self.last_bottom
                    self.flag_higher_low = False
                    self.flag_break_swing = False
                elif self.lows[self.last_bottom] > self.lows[self.candidate_SL]:
                    self.flag_higher_low = True

            if self.last_peak is not None and close > self.highs[self.last_peak]:
                self.flag_break_swing = True

            cond3 = True
            range1 = None
            range2 = None
            if self.flag_break_swing and self.last_SH is not None:
                range1 = abs(high - self.lows[self.candidate_SL])
                range2 = abs(self.highs[self.last_SH] - self.lows[self.candidate_SL])
                cond3 = self._structure_range_pass(range1, range2)

            if self.flag_break_swing and cond3:
                self.last_SL = self.candidate_SL
                item = self._extrema_record(
                    'SL',
                    self.last_SL,
                    idx,
                    self.lows[self.last_SL],
                    'close_above_last_peak',
                    {
                        'confirm_close': close,
                        'last_peak_idx': self.last_peak,
                        'last_peak_price': self.highs[self.last_peak] if self.last_peak is not None else None,
                        'range1': range1,
                        'range2': range2,
                    },
                )
                self.sl.append(item)
                self.struct_state = self.STATE_STRUCT_SEARCH_SH
                self.candidate_SH = self._max_index(self.last_SL, idx)
                self.flag_higher_low = False
                self.flag_break_swing = False
                self.flag_lower_high = False
                new_extrema = item

        return new_extrema

    def _latest_barrier(self, kind: str) -> Optional[Dict[str, Any]]:
        points = self.sh if kind == 'upper' else self.sl
        if len(points) < 2:
            return None
        p1 = points[-2]
        p2 = points[-1]
        price1 = _to_float(p1.get('price'))
        price2 = _to_float(p2.get('price'))
        if price1 <= 0.0 or price2 <= 0.0:
            return None
        if abs(price2 / price1 - 1.0) > self.barrier_max_gap_ratio:
            return None
        return {
            'kind': kind,
            'x1': int(p1['idx']),
            'y1': price1,
            'time1': p1.get('time'),
            'x2': int(p2['idx']),
            'y2': price2,
            'time2': p2.get('time'),
            'anchor_a_idx': int(p1['idx']),
            'anchor_a_time': p1.get('time'),
            'anchor_a_price': price1,
            'anchor_b_idx': int(p2['idx']),
            'anchor_b_time': p2.get('time'),
            'anchor_b_price': price2,
            'display_start_idx': int(p1['idx']),
            'display_start_time': p1.get('time'),
            'price1': price1,
            'price2': price2,
            'project_to_entry': True,
        }

    def _ensure_unique_barrier_line(
        self,
        line: Dict[str, Any],
        *,
        decision_idx: int,
        signal_time: datetime,
        side: str,
        barrier_kind: str,
    ) -> Dict[str, Any]:
        key = (barrier_kind, int(line.get('x1', 0)), int(line.get('x2', 0)))
        for record in self.unique_barrier_lines:
            existing_key = (record.get('barrier_kind'), int(record.get('x1', 0)), int(record.get('x2', 0)))
            if existing_key == key:
                return record
        record = {
            **dict(line),
            'barrier_kind': barrier_kind,
            'decision_idx': decision_idx,
            'signal_time': _iso(signal_time),
            'side': side,
            'selected_for_order': False,
            'order_created': False,
        }
        self.unique_barrier_lines.append(record)
        self._barrier_keys.add(key)
        return record

    def _process_4h_close(self, decision_idx: int, has_open_position: bool) -> Optional[Dict[str, Any]]:
        confirmed = self._update_extrema(decision_idx)
        if has_open_position:
            return None
        signal_time = self._candle_close_time(decision_idx)
        signal_open_time = self.times[decision_idx]
        if signal_time is None or signal_open_time is None:
            return None

        quote_idx = decision_idx + 1
        candidates: List[Dict[str, Any]] = []
        upper_line = self._latest_barrier('upper')
        if upper_line is not None:
            entry_price = _line_value_at(upper_line, quote_idx)
            if entry_price > 0:
                candidates.append(('SELL', upper_line, entry_price, 'upper_sh_sh_requote'))
        lower_line = self._latest_barrier('lower')
        if lower_line is not None:
            entry_price = _line_value_at(lower_line, quote_idx)
            if entry_price > 0:
                candidates.append(('BUY', lower_line, entry_price, 'lower_sl_sl_requote'))
        if not candidates:
            self.skipped_no_barrier += 1
            return None

        side, line, entry_price, barrier_kind = candidates[-1]
        if side == 'BUY':
            stop_price = entry_price * (1.0 - self.base_ratio)
            take_profit_price = entry_price * (1.0 + self.base_ratio * self.tp_r_multiple)
            self.lower_barrier_quotes += 1
        else:
            stop_price = entry_price * (1.0 + self.base_ratio)
            take_profit_price = entry_price * (1.0 - self.base_ratio * self.tp_r_multiple)
            self.upper_barrier_quotes += 1

        record = self._ensure_unique_barrier_line(
            line,
            decision_idx=decision_idx,
            signal_time=signal_time,
            side=side,
            barrier_kind=barrier_kind,
        )
        record['selected_for_order'] = True
        record['order_created'] = True

        self.events.append({
            'time': _iso(signal_time),
            'type': 'SHSL_BARRIER_REQUOTE_SIGNAL',
            'decision_idx': decision_idx,
            'side': side,
            'barrier_kind': barrier_kind,
            'entry_price': round(entry_price, 4),
            'stop_price': round(stop_price, 4),
            'take_profit_price': round(take_profit_price, 4),
            'signal_line': dict(line),
            'new_extrema': confirmed,
        })
        return {
            'order_type': 'SHSL_BARRIER_REQUOTE_LIMIT',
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
            'execution_type': 'LIMIT',
            'setup_entry_price': entry_price,
            'base_ratio': self.base_ratio,
            'tp_r_multiple': self.tp_r_multiple,
            'signal_line': dict(line),
            'status': 'PENDING',
        }

    def drain_events(self) -> List[Dict[str, Any]]:
        events = self.events
        self.events = []
        return events

    def summary(self) -> Dict[str, Any]:
        return {
            'strategy': self.strategy_name,
            'signal_interval': SIGNAL_INTERVAL,
            'execution_interval': EXECUTION_INTERVAL,
            'base_ratio': self.base_ratio,
            'tp_r_multiple': self.tp_r_multiple,
            'tp_ratio_initial': self.base_ratio * self.tp_r_multiple,
            'barrier_max_price_gap_ratio': self.barrier_max_gap_ratio,
            'expansion_ratio': EXPANSION_RATIO,
            'structure_break_only': STRUCTURE_BREAK_ONLY,
            'shsl_source': 'local_streaming_confirmed_from_4h_ohlcv_only',
            'signals_processed': self.signals_processed,
            'confirmed_sh': len(self.sh),
            'confirmed_sl': len(self.sl),
            'upper_barrier_quotes': self.upper_barrier_quotes,
            'lower_barrier_quotes': self.lower_barrier_quotes,
            'skipped_no_barrier': self.skipped_no_barrier,
            'skipped_no_limit_side': self.skipped_no_limit_side,
        }


def _signal_markers_from_events(events: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [
        {
            'time': event.get('time'),
            'marker_type': 'SIG',
            'side': event.get('side'),
            'price': event.get('entry_price'),
            'decision_idx': event.get('decision_idx'),
            'label': event.get('barrier_kind'),
        }
        for event in events
        if event.get('type') == 'SHSL_BARRIER_REQUOTE_SIGNAL'
    ]


def run_strategy_5m_simulation(
    candles_4h: List[Dict[str, Any]],
    candles_5m: List[Dict[str, Any]],
    *,
    order_notional_usd: float = ORDER_NOTIONAL_USD,
    round_trip_fee_bps: float = ROUND_TRIP_FEE_BPS,
    base_ratio: float = BASE_RATIO,
    tp_r_multiple: float = TP_R_MULTIPLE,
    barrier_max_gap_ratio: float = BARRIER_MAX_PRICE_GAP_RATIO,
    keep_events: bool = False,
) -> Dict[str, Any]:
    adapter = ShSlBarrierRequoteAdapter(
        candles_4h,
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
    result['unique_barrier_lines'] = adapter.unique_barrier_lines
    result['barrier_lines'] = adapter.unique_barrier_lines
    if not keep_events:
        result['events'] = []
        result['pending_orders'] = []
    result['meta'].update({
        'strategy_adapter': 'ShSlBarrierRequoteAdapter',
        'signal_interval': SIGNAL_INTERVAL,
        'fill_assumption': 'Requote signal is confirmed only after a completed 4h candle close; 5m candles simulate limit fill, SL, TP, and trailing.',
        'barrier_rule': 'Upper barrier uses the two nearest confirmed SH points; lower barrier uses the two nearest confirmed SL points.',
        'trailing_rule': '1R moves stop to entry plus round-trip fee cover; each additional R moves stop to (n-1)R and extends take profit to (3+n)R.',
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
        interval=EXECUTION_INTERVAL,
        start_date=start_date,
        end_date=end_date,
        provider=provider,
        include_flags=False,
    )
    if not candles_4h or not candles_5m:
        raise SystemExit('Missing 4h or 5m candles for requested range.')
    result = run_strategy_5m_simulation(
        candles_4h,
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
        'actual_4h_start': candles_4h[0].get('timestamp'),
        'actual_4h_end': candles_4h[-1].get('timestamp'),
        'actual_5m_start': candles_5m[0].get('timestamp'),
        'actual_5m_end': candles_5m[-1].get('timestamp'),
    })
    return result


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description='Run SH/SL 4H barrier requote strategy through the 5m timeline engine.')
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
    output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print('output=', output_path)
    print('summary=', json.dumps(result['summary'], ensure_ascii=False))


if __name__ == '__main__':
    main()
