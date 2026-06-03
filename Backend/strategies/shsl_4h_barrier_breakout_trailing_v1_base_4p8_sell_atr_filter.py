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
from strategies.shsl_4h_barrier_breakout_trailing_v1 import (
    ShSlBarrierBreakoutAdapter,
    _signal_markers_from_events,
)
from strategies.shsl_4h_barrier_requote_trailing_v1 import (
    BARRIER_MAX_PRICE_GAP_RATIO,
    EXECUTION_INTERVAL,
    ORDER_NOTIONAL_USD,
    PROVIDER,
    ROUND_TRIP_FEE_BPS,
    SIGNAL_DELTA,
    SIGNAL_INTERVAL,
    SYMBOL,
    TP_R_MULTIPLE,
    _iso,
    _line_value_at,
)


STRATEGY_NAME = 'SHSL_4H_Barrier_Breakout_Trailing_V1_Base_4p8_SELL_ATR_Filter'
REPORT_PREFIX = 'shsl_4h_barrier_breakout_trailing_v1_base_4p8_sell_atr_filter'
START_DATE = '2019-01-01'
END_DATE = '2026-04-28'
BASE_RATIO = 0.048
SELL_ATR_PERIOD = 14
SELL_ATR_MAX_PCT = 2.5


class ShSlBarrierBreakoutSellAtrFilterAdapter(ShSlBarrierBreakoutAdapter):
    strategy_name = STRATEGY_NAME

    def __init__(
        self,
        candles_4h: List[Dict[str, Any]],
        *,
        base_ratio: float = BASE_RATIO,
        tp_r_multiple: float = TP_R_MULTIPLE,
        barrier_max_gap_ratio: float = BARRIER_MAX_PRICE_GAP_RATIO,
        sell_atr_period: int = SELL_ATR_PERIOD,
        sell_atr_max_pct: float = SELL_ATR_MAX_PCT,
    ) -> None:
        super().__init__(
            candles_4h,
            base_ratio=base_ratio,
            tp_r_multiple=tp_r_multiple,
            barrier_max_gap_ratio=barrier_max_gap_ratio,
        )
        self.sell_atr_period = sell_atr_period
        self.sell_atr_max_pct = sell_atr_max_pct
        self.skipped_sell_atr_filter = 0

    def _atr_pct_at(self, idx: int) -> float:
        if idx <= 0:
            return 0.0
        start = max(1, idx - self.sell_atr_period + 1)
        true_ranges: List[float] = []
        for pos in range(start, idx + 1):
            high = self.highs[pos]
            low = self.lows[pos]
            previous_close = self.closes[pos - 1]
            true_ranges.append(max(high - low, abs(high - previous_close), abs(low - previous_close)))
        close = self.closes[idx]
        if not true_ranges or close <= 0:
            return 0.0
        return (sum(true_ranges) / len(true_ranges)) / close * 100.0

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
        sell_atr_pct = self._atr_pct_at(decision_idx)
        if side == 'SELL' and sell_atr_pct >= self.sell_atr_max_pct:
            self.skipped_sell_atr_filter += 1
            self.events.append({
                'time': _iso(signal_time),
                'type': 'SHSL_BARRIER_BREAKOUT_SIGNAL_SKIPPED_SELL_ATR',
                'decision_idx': decision_idx,
                'side': side,
                'entry_price': round(selected['entry_price'], 4),
                'break_level': round(selected['break_level'], 4),
                'sell_atr_pct': round(sell_atr_pct, 4),
                'sell_atr_max_pct': self.sell_atr_max_pct,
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

        line = dict(selected['line'])
        line['display_end_idx'] = quote_idx
        line['display_end_time'] = _iso(signal_time)
        line['display_end_price'] = round(selected['break_level'], 6)
        line['project_to_entry'] = False

        self.events.append({
            'time': _iso(signal_time),
            'type': 'SHSL_BARRIER_BREAKOUT_SIGNAL',
            'decision_idx': decision_idx,
            'side': side,
            'barrier_kind': selected['barrier_kind'],
            'entry_price': round(entry_price, 4),
            'break_level': round(selected['break_level'], 4),
            'stop_price': round(stop_price, 4),
            'take_profit_price': round(take_profit_price, 4),
            'sell_atr_pct': round(sell_atr_pct, 4),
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
            'sell_atr_period': self.sell_atr_period,
            'sell_atr_max_pct': self.sell_atr_max_pct,
            'skipped_sell_atr_filter': self.skipped_sell_atr_filter,
            'filter_rule': 'Skip SELL breakout signals when ATR14 on completed 4h candles is >= 2.5% of close.',
        })
        return summary


def run_strategy_5m_simulation(
    candles_4h: List[Dict[str, Any]],
    candles_5m: List[Dict[str, Any]],
    *,
    order_notional_usd: float = ORDER_NOTIONAL_USD,
    round_trip_fee_bps: float = ROUND_TRIP_FEE_BPS,
    base_ratio: float = BASE_RATIO,
    tp_r_multiple: float = TP_R_MULTIPLE,
    barrier_max_gap_ratio: float = BARRIER_MAX_PRICE_GAP_RATIO,
    sell_atr_period: int = SELL_ATR_PERIOD,
    sell_atr_max_pct: float = SELL_ATR_MAX_PCT,
    keep_events: bool = False,
) -> Dict[str, Any]:
    adapter = ShSlBarrierBreakoutSellAtrFilterAdapter(
        candles_4h,
        base_ratio=base_ratio,
        tp_r_multiple=tp_r_multiple,
        barrier_max_gap_ratio=barrier_max_gap_ratio,
        sell_atr_period=sell_atr_period,
        sell_atr_max_pct=sell_atr_max_pct,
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
    result['strategy_name'] = STRATEGY_NAME
    result['strategy'] = STRATEGY_NAME
    if not keep_events:
        result['events'] = []
        result['pending_orders'] = []
    result['meta'].update({
        'strategy_adapter': 'ShSlBarrierBreakoutSellAtrFilterAdapter',
        'signal_interval': SIGNAL_INTERVAL,
        'fill_assumption': 'Breakout is confirmed only after a completed 4h candle close. Entry is MARKET at the next 5m execution candle open.',
        'barrier_rule': 'Upper barrier uses the two nearest confirmed SH points; lower barrier uses the two nearest confirmed SL points; abs(price1 / price2 - 1) must be below 20%.',
        'order_rule': 'BUY on 4h close crossing above projected upper barrier; SELL on 4h close crossing below projected lower barrier, unless SELL ATR filter blocks it.',
        'filter_rule': 'Skip SELL breakout signals when ATR14 on completed 4h candles is >= 2.5% of close.',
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
    sell_atr_period: int = SELL_ATR_PERIOD,
    sell_atr_max_pct: float = SELL_ATR_MAX_PCT,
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
        sell_atr_period=sell_atr_period,
        sell_atr_max_pct=sell_atr_max_pct,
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
    parser = argparse.ArgumentParser(description='Run SH/SL 4H barrier breakout base 4.8% profile with SELL ATR filter.')
    parser.add_argument('--start-date', default=START_DATE)
    parser.add_argument('--end-date', default=END_DATE)
    parser.add_argument('--provider', default=PROVIDER)
    parser.add_argument('--base-ratio', type=float, default=BASE_RATIO)
    parser.add_argument('--tp-r-multiple', type=float, default=TP_R_MULTIPLE)
    parser.add_argument('--barrier-max-gap-ratio', type=float, default=BARRIER_MAX_PRICE_GAP_RATIO)
    parser.add_argument('--sell-atr-period', type=int, default=SELL_ATR_PERIOD)
    parser.add_argument('--sell-atr-max-pct', type=float, default=SELL_ATR_MAX_PCT)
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
        sell_atr_period=args.sell_atr_period,
        sell_atr_max_pct=args.sell_atr_max_pct,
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
