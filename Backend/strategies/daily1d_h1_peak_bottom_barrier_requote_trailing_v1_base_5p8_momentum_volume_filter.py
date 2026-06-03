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


STRATEGY_NAME = 'Daily1D_H1_PeakBottom_Barrier_Requote_Trailing_V1_Base_5p8_MomentumVolumeFilter'
REPORT_PREFIX = 'daily1d_h1_peak_bottom_barrier_requote_trailing_v1_base_5p8_momentum_volume_filter'
BIAS_INTERVAL = '1d'
SIGNAL_INTERVAL = '1h'
EXECUTION_INTERVAL = '5m'

BASE_RATIO = 0.058
TP_R_MULTIPLE = 3.0
ROUND_TRIP_FEE_BPS = 10.0

FILTER_LOOKBACK_HOURS = 24
FILTER_VOLUME_PERIOD = 20
BUY_RET24_MAX = -5.0
BUY_VOL_REL_MIN = 2.0
SELL_RET24_MIN = 2.0
SELL_VOL_REL_MIN = 3.0

STATE_SEARCH_PEAK = 'SEARCH_PEAK'
STATE_SEARCH_BOTTOM = 'SEARCH_BOTTOM'


def _min_index(values: List[float], start: int, end: int) -> Optional[int]:
    if start > end:
        return None
    idx = start
    min_val = values[start]
    for pos in range(start + 1, end + 1):
        if values[pos] < min_val:
            min_val = values[pos]
            idx = pos
    return idx


def _max_index(values: List[float], start: int, end: int) -> Optional[int]:
    if start > end:
        return None
    idx = start
    max_val = values[start]
    for pos in range(start + 1, end + 1):
        if values[pos] > max_val:
            max_val = values[pos]
            idx = pos
    return idx


def _stream_daily_peak_bottom_events(candles: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    if not candles:
        return []

    highs = [_to_float(item.get('High_price')) for item in candles]
    lows = [_to_float(item.get('Low_price')) for item in candles]
    closes = [_to_float(item.get('Close_price')) for item in candles]

    swing_state = STATE_SEARCH_PEAK
    candidate_swing = 0
    events: List[Dict[str, Any]] = []

    for idx in range(1, len(candles)):
        high = highs[idx]
        low = lows[idx]
        close = closes[idx]

        if swing_state == STATE_SEARCH_PEAK:
            if high > highs[candidate_swing]:
                candidate_swing = idx
            elif close < lows[candidate_swing]:
                events.append({
                    'type': 'peak',
                    'extrema_idx': candidate_swing,
                    'confirm_idx': idx,
                    'new_state': STATE_SEARCH_BOTTOM,
                })
                swing_state = STATE_SEARCH_BOTTOM
                next_candidate = _min_index(lows, candidate_swing, idx)
                candidate_swing = next_candidate if next_candidate is not None else idx
        else:
            if low < lows[candidate_swing]:
                candidate_swing = idx
            elif close > highs[candidate_swing]:
                events.append({
                    'type': 'bottom',
                    'extrema_idx': candidate_swing,
                    'confirm_idx': idx,
                    'new_state': STATE_SEARCH_PEAK,
                })
                swing_state = STATE_SEARCH_PEAK
                next_candidate = _max_index(highs, candidate_swing, idx)
                candidate_swing = next_candidate if next_candidate is not None else idx

    return events


def _h1_candle_for_daily_extreme(
    candles_1h: List[Dict[str, Any]],
    daily_open_time: datetime,
    event_type: str,
) -> Optional[Dict[str, Any]]:
    day_end = daily_open_time + timedelta(days=1)
    day_candles = [
        candle for candle in candles_1h
        if (candle_time := _to_dt(candle.get('timestamp'))) is not None
        and daily_open_time <= candle_time < day_end
    ]
    if not day_candles:
        return None
    if event_type == 'peak':
        return max(day_candles, key=lambda item: _to_float(item.get('High_price')))
    return min(day_candles, key=lambda item: _to_float(item.get('Low_price')))


class DailyPeakBottomBarrierRequoteAdapter:
    strategy_name = STRATEGY_NAME

    def __init__(
        self,
        candles_1d: List[Dict[str, Any]],
        candles_1h: List[Dict[str, Any]],
        *,
        base_ratio: float = BASE_RATIO,
        tp_r_multiple: float = TP_R_MULTIPLE,
    ) -> None:
        self.candles_1d = sorted(candles_1d, key=lambda item: _to_dt(item.get('timestamp')) or datetime.min)
        self.candles_1h = sorted(candles_1h, key=lambda item: _to_dt(item.get('timestamp')) or datetime.min)
        self.h1_filter_rows = self._build_h1_filter_rows()
        self.base_ratio = base_ratio
        self.tp_r_multiple = tp_r_multiple
        self.events = self._build_zone_events()
        self.next_event_idx = 0
        self.strategy_events: List[Dict[str, Any]] = []

        self.latest_upper_zone: Optional[Dict[str, Any]] = None
        self.latest_lower_zone: Optional[Dict[str, Any]] = None
        self.signals_processed = 0
        self.upper_zones_confirmed = 0
        self.lower_zones_confirmed = 0
        self.short_quotes = 0
        self.buy_quotes = 0
        self.skipped_no_opposite_zone = 0
        self.skipped_invalid_target = 0
        self.skipped_has_open_position = 0
        self.entry_filter_rejections = 0
        self.entry_filter_rejected_buy = 0
        self.entry_filter_rejected_sell = 0

    def _build_h1_filter_rows(self) -> List[Dict[str, Any]]:
        rows: List[Dict[str, Any]] = []
        closes = [_to_float(item.get('Close_price')) for item in self.candles_1h]
        volumes = [_to_float(item.get('Volume')) for item in self.candles_1h]
        for idx, candle in enumerate(self.candles_1h):
            candle_time = _to_dt(candle.get('timestamp'))
            if candle_time is None:
                continue
            ret24 = None
            if idx >= FILTER_LOOKBACK_HOURS and closes[idx - FILTER_LOOKBACK_HOURS] > 0.0:
                ret24 = (closes[idx] / closes[idx - FILTER_LOOKBACK_HOURS] - 1.0) * 100.0
            vol_rel20 = None
            if idx >= FILTER_VOLUME_PERIOD - 1:
                avg_volume = sum(volumes[idx - FILTER_VOLUME_PERIOD + 1:idx + 1]) / FILTER_VOLUME_PERIOD
                vol_rel20 = volumes[idx] / avg_volume if avg_volume > 0.0 else None
            rows.append({
                'timestamp': candle_time,
                'closed_at': candle_time + timedelta(hours=1),
                'ret24': ret24,
                'vol_rel20': vol_rel20,
            })
        return rows

    def _latest_closed_h1_filter(self, current_time: datetime) -> Optional[Dict[str, Any]]:
        selected: Optional[Dict[str, Any]] = None
        for row in self.h1_filter_rows:
            if row['closed_at'] <= current_time:
                selected = row
            else:
                break
        return selected

    def on_before_order_fill(
        self,
        order: Dict[str, Any],
        _candle_idx: int,
        fill_time: datetime,
    ) -> Dict[str, Any]:
        snapshot = self._latest_closed_h1_filter(fill_time)
        if snapshot is None:
            return {'allowed': True}
        ret24 = snapshot.get('ret24')
        vol_rel20 = snapshot.get('vol_rel20')
        if ret24 is None or vol_rel20 is None:
            return {'allowed': True}

        side = order.get('side')
        reject_buy = (
            side == 'BUY'
            and _to_float(ret24) <= BUY_RET24_MAX
            and _to_float(vol_rel20) >= BUY_VOL_REL_MIN
        )
        reject_sell = (
            side == 'SELL'
            and _to_float(ret24) >= SELL_RET24_MIN
            and _to_float(vol_rel20) >= SELL_VOL_REL_MIN
        )
        if not reject_buy and not reject_sell:
            return {'allowed': True}

        self.entry_filter_rejections += 1
        if side == 'BUY':
            self.entry_filter_rejected_buy += 1
        elif side == 'SELL':
            self.entry_filter_rejected_sell += 1
        return {
            'allowed': False,
            'reason': 'h1_ret24_volume_continuation',
            'filter': {
                'h1_closed_at': _iso(snapshot.get('closed_at')),
                'ret24': round(_to_float(ret24), 4),
                'vol_rel20': round(_to_float(vol_rel20), 4),
            },
        }

    def _build_zone_events(self) -> List[Dict[str, Any]]:
        zone_events: List[Dict[str, Any]] = []
        for event in _stream_daily_peak_bottom_events(self.candles_1d):
            extrema_idx = int(event['extrema_idx'])
            confirm_idx = int(event['confirm_idx'])
            if extrema_idx >= len(self.candles_1d) or confirm_idx >= len(self.candles_1d):
                continue
            daily_candle = self.candles_1d[extrema_idx]
            confirm_candle = self.candles_1d[confirm_idx]
            daily_time = _to_dt(daily_candle.get('timestamp'))
            confirm_time = _to_dt(confirm_candle.get('timestamp'))
            if daily_time is None or confirm_time is None:
                continue
            h1_candle = _h1_candle_for_daily_extreme(self.candles_1h, daily_time, event['type'])
            if h1_candle is None:
                continue
            h1_time = _to_dt(h1_candle.get('timestamp'))
            if h1_time is None:
                continue

            if event['type'] == 'peak':
                entry_price = _to_float(h1_candle.get('Low_price'))
                zone_price = _to_float(h1_candle.get('High_price'))
            else:
                entry_price = _to_float(h1_candle.get('High_price'))
                zone_price = _to_float(h1_candle.get('Low_price'))
            if entry_price <= 0.0 or zone_price <= 0.0:
                continue

            zone_events.append({
                'type': event['type'],
                'confirm_time': confirm_time + timedelta(days=1),
                'daily_extrema_time': _iso(daily_time),
                'daily_confirm_time': _iso(confirm_time + timedelta(days=1)),
                'daily_extrema_idx': extrema_idx,
                'daily_confirm_idx': confirm_idx,
                'h1_extreme_time': _iso(h1_time),
                'h1_high': round(_to_float(h1_candle.get('High_price')), 6),
                'h1_low': round(_to_float(h1_candle.get('Low_price')), 6),
                'h1_open': round(_to_float(h1_candle.get('Open_price')), 6),
                'h1_close': round(_to_float(h1_candle.get('Close_price')), 6),
                'zone_price': round(zone_price, 6),
                'entry_price': round(entry_price, 6),
            })
        return sorted(zone_events, key=lambda item: item['confirm_time'])

    def on_time(self, current_time: datetime, has_open_position: bool) -> List[Dict[str, Any]]:
        intents: List[Dict[str, Any]] = []
        while self.next_event_idx < len(self.events):
            event = self.events[self.next_event_idx]
            confirm_time = event['confirm_time']
            if confirm_time > current_time:
                break
            self.next_event_idx += 1
            self.signals_processed += 1

            if event['type'] == 'peak':
                self.latest_upper_zone = event
                self.upper_zones_confirmed += 1
                intent = self._build_short_intent(event, current_time, has_open_position)
            else:
                self.latest_lower_zone = event
                self.lower_zones_confirmed += 1
                intent = self._build_buy_intent(event, current_time, has_open_position)

            self.strategy_events.append({
                'time': _iso(current_time),
                'type': 'DAILY_PB_H1_ZONE_CONFIRMED',
                'zone_type': event['type'],
                'daily_extrema_time': event['daily_extrema_time'],
                'daily_confirm_time': event['daily_confirm_time'],
                'h1_extreme_time': event['h1_extreme_time'],
                'entry_price': event['entry_price'],
                'zone_price': event['zone_price'],
            })

            if intent is not None:
                intents.append(intent)
        return intents

    def _build_short_intent(
        self,
        zone: Dict[str, Any],
        current_time: datetime,
        has_open_position: bool,
    ) -> Optional[Dict[str, Any]]:
        if self.latest_lower_zone is None:
            self.skipped_no_opposite_zone += 1
            return None
        entry_price = _to_float(zone.get('entry_price'))
        opposite_target = _to_float(self.latest_lower_zone.get('h1_high'))
        if opposite_target <= 0.0 or opposite_target >= entry_price:
            self.skipped_invalid_target += 1
            return None
        stop_price = entry_price * (1.0 + self.base_ratio)
        three_r_target = entry_price * (1.0 - self.base_ratio * self.tp_r_multiple)
        take_profit_price = max(three_r_target, opposite_target)
        self.short_quotes += 1
        return self._order_payload(
            side='SELL',
            zone=zone,
            opposite_zone=self.latest_lower_zone,
            current_time=current_time,
            entry_price=entry_price,
            stop_price=stop_price,
            take_profit_price=take_profit_price,
            target_kind='bottom_h1_high',
            opposite_target=opposite_target,
        )

    def _build_buy_intent(
        self,
        zone: Dict[str, Any],
        current_time: datetime,
        has_open_position: bool,
    ) -> Optional[Dict[str, Any]]:
        if self.latest_upper_zone is None:
            self.skipped_no_opposite_zone += 1
            return None
        entry_price = _to_float(zone.get('entry_price'))
        opposite_target = _to_float(self.latest_upper_zone.get('h1_low'))
        if opposite_target <= 0.0 or opposite_target <= entry_price:
            self.skipped_invalid_target += 1
            return None
        stop_price = entry_price * (1.0 - self.base_ratio)
        three_r_target = entry_price * (1.0 + self.base_ratio * self.tp_r_multiple)
        take_profit_price = min(three_r_target, opposite_target)
        self.buy_quotes += 1
        return self._order_payload(
            side='BUY',
            zone=zone,
            opposite_zone=self.latest_upper_zone,
            current_time=current_time,
            entry_price=entry_price,
            stop_price=stop_price,
            take_profit_price=take_profit_price,
            target_kind='peak_h1_low',
            opposite_target=opposite_target,
        )

    def _order_payload(
        self,
        *,
        side: str,
        zone: Dict[str, Any],
        opposite_zone: Dict[str, Any],
        current_time: datetime,
        entry_price: float,
        stop_price: float,
        take_profit_price: float,
        target_kind: str,
        opposite_target: float,
    ) -> Dict[str, Any]:
        payload = {
            'side': side,
            'order_type': 'DAILY_PB_H1_BARRIER_REQUOTE_LIMIT',
            'execution_type': 'LIMIT',
            'signal_time': _iso(current_time),
            'created_time': _iso(current_time),
            'expires_at': None,
            'entry_price': entry_price,
            'setup_entry_price': entry_price,
            'stop_price': stop_price,
            'take_profit_price': take_profit_price,
            'base_ratio': self.base_ratio,
            'tp_r_multiple': self.tp_r_multiple,
            'signal_line': {
                'kind': f"{zone['type']}_h1_barrier",
                'daily_extrema_time': zone['daily_extrema_time'],
                'daily_confirm_time': zone['daily_confirm_time'],
                'h1_extreme_time': zone['h1_extreme_time'],
                'h1_high': zone['h1_high'],
                'h1_low': zone['h1_low'],
                'zone_price': zone['zone_price'],
                'entry_price': round(entry_price, 6),
            },
            'target_line': {
                'kind': target_kind,
                'opposite_daily_extrema_time': opposite_zone['daily_extrema_time'],
                'opposite_h1_extreme_time': opposite_zone['h1_extreme_time'],
                'opposite_target_price': round(opposite_target, 6),
                'three_r_target_price': round(
                    entry_price * (1.0 + self.base_ratio * self.tp_r_multiple)
                    if side == 'BUY'
                    else entry_price * (1.0 - self.base_ratio * self.tp_r_multiple),
                    6,
                ),
                'selected_take_profit_price': round(take_profit_price, 6),
            },
        }
        self.strategy_events.append({
            'time': _iso(current_time),
            'type': 'DAILY_PB_H1_BARRIER_ORDER_SIGNAL',
            'side': side,
            'entry_price': round(entry_price, 6),
            'stop_price': round(stop_price, 6),
            'take_profit_price': round(take_profit_price, 6),
            'target_kind': target_kind,
        })
        return payload

    def drain_events(self) -> List[Dict[str, Any]]:
        events = self.strategy_events
        self.strategy_events = []
        return events

    def summary(self) -> Dict[str, Any]:
        return {
            'bias_interval': BIAS_INTERVAL,
            'signal_interval': SIGNAL_INTERVAL,
            'execution_interval': EXECUTION_INTERVAL,
            'base_ratio': self.base_ratio,
            'tp_r_multiple': self.tp_r_multiple,
            'tp_ratio_initial': self.base_ratio * self.tp_r_multiple,
            'daily_peak_bottom_source': 'streaming_confirmed_1d_ohlcv_only',
            'zone_rule': 'Use the 1h candle inside the confirmed daily peak/bottom day that made the daily high/low.',
            'upper_zones_confirmed': self.upper_zones_confirmed,
            'lower_zones_confirmed': self.lower_zones_confirmed,
            'short_quotes': self.short_quotes,
            'buy_quotes': self.buy_quotes,
            'signals_processed': self.signals_processed,
            'skipped_no_opposite_zone': self.skipped_no_opposite_zone,
            'skipped_invalid_target': self.skipped_invalid_target,
            'skipped_has_open_position': self.skipped_has_open_position,
            'entry_filter_rejections': self.entry_filter_rejections,
            'entry_filter_rejected_buy': self.entry_filter_rejected_buy,
            'entry_filter_rejected_sell': self.entry_filter_rejected_sell,
            'entry_filter_rule': {
                'buy_reject': f'latest closed H1 ret24 <= {BUY_RET24_MAX}% and volume_rel20 >= {BUY_VOL_REL_MIN}',
                'sell_reject': f'latest closed H1 ret24 >= {SELL_RET24_MIN}% and volume_rel20 >= {SELL_VOL_REL_MIN}',
            },
        }


def _signal_markers_from_events(events: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    markers: List[Dict[str, Any]] = []
    for event in events:
        if event.get('type') != 'DAILY_PB_H1_BARRIER_ORDER_SIGNAL':
            continue
        markers.append({
            'time': event.get('time'),
            'marker_type': 'SIG',
            'side': event.get('side'),
            'price': event.get('entry_price'),
            'label': event.get('target_kind'),
        })
    return markers


def run_strategy_5m_simulation(
    candles_1d: List[Dict[str, Any]],
    candles_1h: List[Dict[str, Any]],
    candles_5m: List[Dict[str, Any]],
    *,
    order_notional_usd: float = ORDER_NOTIONAL_USD,
    round_trip_fee_bps: float = ROUND_TRIP_FEE_BPS,
    base_ratio: float = BASE_RATIO,
    tp_r_multiple: float = TP_R_MULTIPLE,
    keep_events: bool = False,
) -> Dict[str, Any]:
    adapter = DailyPeakBottomBarrierRequoteAdapter(
        candles_1d,
        candles_1h,
        base_ratio=base_ratio,
        tp_r_multiple=tp_r_multiple,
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
    if not keep_events:
        result['events'] = []
        result['pending_orders'] = []
    result['meta'].update({
        'strategy_adapter': 'DailyPeakBottomBarrierRequoteAdapter',
        'bias_interval': BIAS_INTERVAL,
        'signal_interval': SIGNAL_INTERVAL,
        'fill_assumption': 'Daily peak/bottom is confirmed only after the daily confirmation candle closes; 5m candles simulate limit fill, SL, TP, and trailing.',
        'entry_rule': 'SELL limit at low of the 1h candle that made the confirmed daily peak; BUY limit at high of the 1h candle that made the confirmed daily bottom.',
        'pending_order_rule': 'Pending BUY and SELL limit orders can coexist. A pending BUY is cancelled only by a newer confirmed daily bottom before fill; a pending SELL is cancelled only by a newer confirmed daily peak before fill. Filled orders become positions and are managed only by SL, TP, trailing, or final close.',
        'entry_filter_rule': 'Before a touched limit order is filled, use the latest fully closed H1 candle: reject BUY during strong 24h selloff with high relative volume, reject SELL during strong 24h pump with high relative volume.',
        'target_rule': 'Initial TP is the closer favorable target between 3R and the opposite H1 barrier price; trailing engine can still extend TP after favorable R steps.',
    })
    return result


def run_strategy(
    *,
    start_date: str = START_DATE,
    end_date: str = END_DATE,
    provider: str = PROVIDER,
    base_ratio: float = BASE_RATIO,
    tp_r_multiple: float = TP_R_MULTIPLE,
    keep_events: bool = False,
) -> Dict[str, Any]:
    candles_1d = get_chart_data(
        symbol=SYMBOL,
        interval=BIAS_INTERVAL,
        start_date=start_date,
        end_date=end_date,
        provider=provider,
        include_flags=False,
    )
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
    if not candles_1d or not candles_1h or not candles_5m:
        raise SystemExit('Missing 1d, 1h, or 5m candles for requested range.')

    result = run_strategy_5m_simulation(
        candles_1d,
        candles_1h,
        candles_5m,
        order_notional_usd=ORDER_NOTIONAL_USD,
        round_trip_fee_bps=ROUND_TRIP_FEE_BPS,
        base_ratio=base_ratio,
        tp_r_multiple=tp_r_multiple,
        keep_events=keep_events,
    )
    result['meta'].update({
        'provider': provider,
        'symbol': SYMBOL,
        'requested_start_date': start_date,
        'requested_end_date': end_date,
        'actual_1d_start': candles_1d[0].get('timestamp'),
        'actual_1d_end': candles_1d[-1].get('timestamp'),
        'actual_1h_start': candles_1h[0].get('timestamp'),
        'actual_1h_end': candles_1h[-1].get('timestamp'),
        'actual_5m_start': candles_5m[0].get('timestamp'),
        'actual_5m_end': candles_5m[-1].get('timestamp'),
    })
    return result


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description='Run Daily 1D Peak/Bottom H1 barrier requote trailing strategy.')
    parser.add_argument('--start-date', default=START_DATE)
    parser.add_argument('--end-date', default=END_DATE)
    parser.add_argument('--provider', default=PROVIDER)
    parser.add_argument('--base-ratio', type=float, default=BASE_RATIO)
    parser.add_argument('--tp-r-multiple', type=float, default=TP_R_MULTIPLE)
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
