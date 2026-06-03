from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from backtesting.engine import TimelineBacktestEngine, _to_dt, _to_float
from strategies.technical_indicators import _ema_series
from strategies.ema_pullback_4h_persistent_arm_trailing_v2 import (
    EMA_FAST,
    EMA_MID,
    EMA_SLOW,
    INTRABAR_INTERVAL,
    ROUND_TRIP_FEE_BPS,
    SIGNAL_INTERVAL,
    STRATEGY_NAME,
    TP_R_MULTIPLE,
)
from strategies.strategy_shared_utils import ORDER_NOTIONAL_USD


SIGNAL_DELTA = timedelta(hours=4)


def _trend_side(ema34: float, ema89: float, ema200: float) -> Optional[str]:
    if ema34 > ema89 > ema200:
        return 'BUY'
    if ema34 < ema89 < ema200:
        return 'SELL'
    return None


def _iso(value: Optional[datetime]) -> Optional[str]:
    return value.isoformat() if isinstance(value, datetime) else None


class EmaPullback4hV2Adapter:
    strategy_name = STRATEGY_NAME

    def __init__(
        self,
        candles_4h: List[Dict[str, Any]],
        *,
        base_ratio: float,
        tp_r_multiple: float = TP_R_MULTIPLE,
    ) -> None:
        self.candles = sorted(candles_4h, key=lambda item: _to_dt(item.get('timestamp')) or datetime.min)
        self.base_ratio = base_ratio
        self.tp_r_multiple = tp_r_multiple
        self.closes = [_to_float(item.get('Close_price')) for item in self.candles]
        self.ema34 = _ema_series(self.closes, EMA_FAST)
        self.ema89 = _ema_series(self.closes, EMA_MID)
        self.ema200 = _ema_series(self.closes, EMA_SLOW)
        self.times = [_to_dt(item.get('timestamp')) for item in self.candles]
        self.next_decision_idx = EMA_SLOW
        self.armed_side: Optional[str] = None

        self.arm_activation_count = 0
        self.long_armed_bars = 0
        self.short_armed_bars = 0
        self.long_entries_placed = 0
        self.short_entries_placed = 0
        self.skipped_no_trend = 0
        self.skipped_not_extended_yet = 0
        self.disarmed_cross_count = 0
        self.signals_processed = 0
        self.events: List[Dict[str, Any]] = []

    def on_time(self, current_time: datetime, has_open_position: bool) -> List[Dict[str, Any]]:
        intents: List[Dict[str, Any]] = []
        while self.next_decision_idx < len(self.candles) - 1:
            decision_idx = self.next_decision_idx
            signal_close_time = self.times[decision_idx + 1]
            if signal_close_time is None or signal_close_time > current_time:
                break
            intent = self._process_decision(decision_idx, has_open_position)
            if intent is not None:
                intents.append(intent)
            self.signals_processed += 1
            self.next_decision_idx += 1
        return intents

    def _process_decision(self, decision_idx: int, has_open_position: bool) -> Optional[Dict[str, Any]]:
        candle_time = self.times[decision_idx]
        signal_close_time = self.times[decision_idx + 1]
        expires_at = (
            self.times[decision_idx + 2]
            if decision_idx + 2 < len(self.candles)
            else (signal_close_time + SIGNAL_DELTA if signal_close_time is not None else None)
        )

        current_close = self.closes[decision_idx]
        current_ema34 = self.ema34[decision_idx]
        current_ema89 = self.ema89[decision_idx]
        current_ema200 = self.ema200[decision_idx]
        trend_side = _trend_side(current_ema34, current_ema89, current_ema200)
        armed_before = self.armed_side
        disarmed_reason = None

        if self.armed_side == 'BUY' and current_ema34 <= current_ema89:
            self.armed_side = None
            self.disarmed_cross_count += 1
            disarmed_reason = 'BUY_EMA34_CROSSED_BELOW_EMA89'
        elif self.armed_side == 'SELL' and current_ema34 >= current_ema89:
            self.armed_side = None
            self.disarmed_cross_count += 1
            disarmed_reason = 'SELL_EMA34_CROSSED_ABOVE_EMA89'

        arm_action = None
        if self.armed_side is None:
            if trend_side == 'BUY' and current_close >= current_ema34 * (1.0 + self.base_ratio):
                self.armed_side = 'BUY'
                self.arm_activation_count += 1
                arm_action = 'ARM_BUY'
            elif trend_side == 'SELL' and current_close <= current_ema34 * (1.0 - self.base_ratio):
                self.armed_side = 'SELL'
                self.arm_activation_count += 1
                arm_action = 'ARM_SELL'
            else:
                if trend_side is None:
                    self.skipped_no_trend += 1
                    arm_action = 'SKIP_NO_TREND'
                else:
                    self.skipped_not_extended_yet += 1
                    arm_action = 'SKIP_NOT_EXTENDED'

        if self.armed_side == 'BUY':
            self.long_armed_bars += 1
        elif self.armed_side == 'SELL':
            self.short_armed_bars += 1

        order_intent: Optional[Dict[str, Any]] = None
        order_action = 'NO_ORDER'
        if has_open_position or self.armed_side is None:
            order_action = 'SKIP_HAS_OPEN_POSITION' if has_open_position else 'SKIP_NOT_ARMED'
            self._record_signal_event(
                decision_idx,
                candle_time,
                signal_close_time,
                expires_at,
                current_close,
                current_ema34,
                current_ema89,
                current_ema200,
                trend_side,
                armed_before,
                self.armed_side,
                arm_action,
                disarmed_reason,
                order_action,
                None,
            )
            return None

        if self.armed_side == 'BUY' and current_close >= current_ema34:
            entry_price = current_ema34
            stop_price = entry_price * (1.0 - self.base_ratio)
            take_profit_price = entry_price * (1.0 + (self.base_ratio * self.tp_r_multiple))
            self.long_entries_placed += 1
            side = 'BUY'
            order_action = 'PLACE_BUY_LIMIT'
        elif self.armed_side == 'SELL' and current_close <= current_ema34:
            entry_price = current_ema34
            stop_price = entry_price * (1.0 + self.base_ratio)
            take_profit_price = entry_price * (1.0 - (self.base_ratio * self.tp_r_multiple))
            self.short_entries_placed += 1
            side = 'SELL'
            order_action = 'PLACE_SELL_LIMIT'
        else:
            order_action = 'SKIP_PRICE_NOT_ON_ARMED_SIDE'
            self._record_signal_event(
                decision_idx,
                candle_time,
                signal_close_time,
                expires_at,
                current_close,
                current_ema34,
                current_ema89,
                current_ema200,
                trend_side,
                armed_before,
                self.armed_side,
                arm_action,
                disarmed_reason,
                order_action,
                None,
            )
            return None

        order_intent = {
            'order_type': 'EMA34_RETEST_PERSISTENT_ARM',
            'side': side,
            'created_idx': decision_idx,
            'decision_idx': decision_idx,
            'signal_open_time': _iso(candle_time),
            'signal_time': _iso(signal_close_time),
            'created_time': _iso(signal_close_time),
            'active_from': _iso(signal_close_time),
            'expires_at': _iso(expires_at),
            'entry_price': entry_price,
            'stop_price': stop_price,
            'take_profit_price': take_profit_price,
            'execution_type': 'LIMIT',
            'setup_entry_price': entry_price,
            'base_ratio': self.base_ratio,
            'tp_r_multiple': self.tp_r_multiple,
            'status': 'PENDING',
        }
        self._record_signal_event(
            decision_idx,
            candle_time,
            signal_close_time,
            expires_at,
            current_close,
            current_ema34,
            current_ema89,
            current_ema200,
            trend_side,
            armed_before,
            self.armed_side,
            arm_action,
            disarmed_reason,
            order_action,
            order_intent,
        )
        return order_intent

    def _record_signal_event(
        self,
        decision_idx: int,
        candle_time: Optional[datetime],
        signal_close_time: Optional[datetime],
        expires_at: Optional[datetime],
        current_close: float,
        current_ema34: float,
        current_ema89: float,
        current_ema200: float,
        trend_side: Optional[str],
        armed_before: Optional[str],
        armed_after: Optional[str],
        arm_action: Optional[str],
        disarmed_reason: Optional[str],
        order_action: str,
        order_intent: Optional[Dict[str, Any]],
    ) -> None:
        event: Dict[str, Any] = {
            'time': _iso(signal_close_time),
            'type': 'SIGNAL_4H_EVALUATED',
            'decision_idx': decision_idx,
            'signal_open_time': _iso(candle_time),
            'signal_close_time': _iso(signal_close_time),
            'next_signal_close_time': _iso(expires_at),
            'close': round(current_close, 4),
            'ema34': round(current_ema34, 4),
            'ema89': round(current_ema89, 4),
            'ema200': round(current_ema200, 4),
            'trend_side': trend_side,
            'armed_before': armed_before,
            'armed_after': armed_after,
            'arm_action': arm_action,
            'disarmed_reason': disarmed_reason,
            'order_action': order_action,
            'has_order_intent': order_intent is not None,
        }
        if order_intent is not None:
            event['order'] = {
                'side': order_intent.get('side'),
                'entry_price': round(_to_float(order_intent.get('entry_price')), 4),
                'stop_price': round(_to_float(order_intent.get('stop_price')), 4),
                'take_profit_price': round(_to_float(order_intent.get('take_profit_price')), 4),
                'created_time': order_intent.get('created_time'),
                'expires_at': order_intent.get('expires_at'),
                'status': order_intent.get('status'),
            }
        self.events.append(event)

    def drain_events(self) -> List[Dict[str, Any]]:
        events = self.events
        self.events = []
        return events

    def summary(self) -> Dict[str, Any]:
        return {
            'signal_interval': SIGNAL_INTERVAL,
            'intrabar_interval': INTRABAR_INTERVAL,
            'execution_interval': '5m',
            'ema_fast': EMA_FAST,
            'ema_mid': EMA_MID,
            'ema_slow': EMA_SLOW,
            'base_ratio': self.base_ratio,
            'tp_r_multiple': self.tp_r_multiple,
            'tp_ratio': self.base_ratio * self.tp_r_multiple,
            'arm_activation_count': self.arm_activation_count,
            'long_armed_bars': self.long_armed_bars,
            'short_armed_bars': self.short_armed_bars,
            'long_entries_placed': self.long_entries_placed,
            'short_entries_placed': self.short_entries_placed,
            'skipped_no_trend': self.skipped_no_trend,
            'skipped_not_extended_yet': self.skipped_not_extended_yet,
            'disarmed_cross_count': self.disarmed_cross_count,
            'signals_processed': self.signals_processed,
        }


def run_ema_pullback_4h_v2_5m_simulation(
    candles_4h: List[Dict[str, Any]],
    candles_5m: List[Dict[str, Any]],
    *,
    order_notional_usd: float = ORDER_NOTIONAL_USD,
    round_trip_fee_bps: float = ROUND_TRIP_FEE_BPS,
    base_ratio: float = 0.02,
    tp_r_multiple: float = TP_R_MULTIPLE,
) -> Dict[str, Any]:
    adapter = EmaPullback4hV2Adapter(
        candles_4h,
        base_ratio=base_ratio,
        tp_r_multiple=tp_r_multiple,
    )
    engine = TimelineBacktestEngine(
        adapter,
        candles_5m,
        execution_interval='5m',
        order_notional_usd=order_notional_usd,
        round_trip_fee_bps=round_trip_fee_bps,
        base_ratio=base_ratio,
        tp_r_multiple=tp_r_multiple,
    )
    result = engine.run()
    result['meta'].update({
        'signal_interval': SIGNAL_INTERVAL,
        'strategy_adapter': 'EmaPullback4hV2Adapter',
        'fill_assumption': '5m candles use green open->low->high->close and red open->high->low->close; strategy emits order intents only after 4h signal close',
    })
    return result
