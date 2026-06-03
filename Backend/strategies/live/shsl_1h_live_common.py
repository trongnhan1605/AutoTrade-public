from __future__ import annotations

from datetime import timedelta
from typing import Any, Dict, List, Optional

from backtesting.engine import _to_dt, _to_float
from strategies.shsl_1h_barrier_breakout_trailing_v1_base_2p0 import (
    SIGNAL_INTERVAL,
    ShSl1hBarrierBreakoutAdapter,
)
from strategies.shsl_1h_barrier_breakout_trailing_v1_base_2p4_entry_filter import (
    BUY_MAX_RET24_PCT,
    MIN_BREAKOUT_DISTANCE_PCT,
    SELL_MIN_VOLUME_RATIO,
    ShSl1hBarrierBreakoutEntryFilterAdapter,
)
from strategies.shsl_4h_barrier_requote_trailing_v1 import (
    BARRIER_MAX_PRICE_GAP_RATIO,
    TP_R_MULTIPLE,
    _iso,
    _line_value_at,
)


SIGNAL_DELTA = timedelta(hours=1)


def _signal_time_for_completed_candle(adapter: ShSl1hBarrierBreakoutAdapter, idx: int):
    close_time = adapter._candle_close_time(idx)
    if close_time is not None:
        return close_time
    candle_time = adapter.times[idx] if 0 <= idx < len(adapter.times) else None
    return candle_time + SIGNAL_DELTA if candle_time is not None else None


def _volume_ratio_at(adapter: ShSl1hBarrierBreakoutEntryFilterAdapter, idx: int, period: int = 24) -> Optional[float]:
    if idx < period - 1:
        return None
    window = adapter.volumes[idx - period + 1:idx + 1]
    average = sum(window) / len(window) if window else 0.0
    if average <= 0:
        return None
    return adapter.volumes[idx] / average


def _ret24_pct_at(adapter: ShSl1hBarrierBreakoutEntryFilterAdapter, idx: int) -> Optional[float]:
    if idx < 24:
        return None
    previous = adapter.closes[idx - 24]
    if previous <= 0:
        return None
    return (adapter.closes[idx] / previous - 1.0) * 100.0


def evaluate_shsl_1h_breakout_signal(
    candles_1h: List[Dict[str, Any]],
    *,
    strategy_name: str,
    base_ratio: float,
    tp_r_multiple: float = TP_R_MULTIPLE,
    barrier_max_gap_ratio: float = BARRIER_MAX_PRICE_GAP_RATIO,
    entry_filter: bool = False,
    allowed_side: Optional[str] = None,
    min_breakout_distance_pct: Optional[float] = None,
) -> Dict[str, Any]:
    candles = sorted(candles_1h or [], key=lambda item: _to_dt(item.get('timestamp')) or _to_dt(item.get('Open_time')))
    if len(candles) < 4:
        return {
            'strategy_name': strategy_name,
            'pending_order': None,
            'open_position': None,
            'live_state': {
                'signal_interval': SIGNAL_INTERVAL,
                'base_ratio': base_ratio,
                'tp_r_multiple': tp_r_multiple,
                'reason': 'NOT_ENOUGH_CANDLES',
            },
        }

    adapter_cls = ShSl1hBarrierBreakoutEntryFilterAdapter if entry_filter else ShSl1hBarrierBreakoutAdapter
    adapter = adapter_cls(
        candles,
        base_ratio=base_ratio,
        tp_r_multiple=tp_r_multiple,
        barrier_max_gap_ratio=barrier_max_gap_ratio,
    )
    adapter.strategy_name = strategy_name

    decision_idx = len(adapter.candles) - 1
    for idx in range(1, decision_idx + 1):
        adapter._update_extrema(idx)

    if decision_idx <= 0:
        return {
            'strategy_name': strategy_name,
            'pending_order': None,
            'open_position': None,
            'live_state': {
                'signal_interval': SIGNAL_INTERVAL,
                'last_completed_1h_time': candles[-1].get('timestamp'),
                'base_ratio': base_ratio,
                'tp_r_multiple': tp_r_multiple,
                'reason': 'NOT_ENOUGH_DECISION_HISTORY',
            },
        }

    signal_open_time = adapter.times[decision_idx]
    signal_time = _signal_time_for_completed_candle(adapter, decision_idx)
    if signal_time is None or signal_open_time is None:
        return {
            'strategy_name': strategy_name,
            'pending_order': None,
            'open_position': None,
            'live_state': {
                'signal_interval': SIGNAL_INTERVAL,
                'last_completed_1h_time': candles[-1].get('timestamp'),
                'base_ratio': base_ratio,
                'tp_r_multiple': tp_r_multiple,
                'reason': 'MISSING_SIGNAL_TIME',
            },
        }

    previous_idx = decision_idx - 1
    quote_idx = decision_idx + 1
    close_price = adapter.closes[decision_idx]
    previous_close = adapter.closes[previous_idx]
    candidates: List[Dict[str, Any]] = []

    upper_line = adapter._latest_barrier('upper')
    if upper_line is not None:
        break_level = _line_value_at(upper_line, quote_idx)
        previous_level = _line_value_at(upper_line, decision_idx)
        if previous_close <= previous_level and close_price > break_level:
            candidates.append({
                'side': 'BUY',
                'line': upper_line,
                'entry_price': close_price,
                'break_level': break_level,
                'breakout_distance_pct': abs(close_price - break_level) / max(close_price, 1e-9) * 100.0,
                'distance': abs(close_price - break_level) / max(close_price, 1e-9),
                'barrier_kind': 'upper_sh_sh_breakout',
            })

    lower_line = adapter._latest_barrier('lower')
    if lower_line is not None:
        break_level = _line_value_at(lower_line, quote_idx)
        previous_level = _line_value_at(lower_line, decision_idx)
        if previous_close >= previous_level and close_price < break_level:
            candidates.append({
                'side': 'SELL',
                'line': lower_line,
                'entry_price': close_price,
                'break_level': break_level,
                'breakout_distance_pct': abs(break_level - close_price) / max(close_price, 1e-9) * 100.0,
                'distance': abs(break_level - close_price) / max(close_price, 1e-9),
                'barrier_kind': 'lower_sl_sl_breakout',
            })

    if not candidates:
        return {
            'strategy_name': strategy_name,
            'pending_order': None,
            'open_position': None,
            'live_state': {
                'signal_interval': SIGNAL_INTERVAL,
                'last_completed_1h_time': _iso(signal_open_time),
                'signal_time': _iso(signal_time),
                'base_ratio': base_ratio,
                'tp_r_multiple': tp_r_multiple,
                'close': round(close_price, 4),
                'previous_close': round(previous_close, 4),
                'confirmed_sh': len(adapter.sh),
                'confirmed_sl': len(adapter.sl),
                'reason': 'NO_BREAKOUT_SIGNAL',
            },
        }

    normalized_allowed_side = str(allowed_side or '').upper() or None
    if normalized_allowed_side in {'BUY', 'SELL'}:
        candidates = [item for item in candidates if item.get('side') == normalized_allowed_side]

    if not candidates:
        return {
            'strategy_name': strategy_name,
            'pending_order': None,
            'open_position': None,
            'live_state': {
                'signal_interval': SIGNAL_INTERVAL,
                'last_completed_1h_time': _iso(signal_open_time),
                'signal_time': _iso(signal_time),
                'base_ratio': base_ratio,
                'tp_r_multiple': tp_r_multiple,
                'close': round(close_price, 4),
                'previous_close': round(previous_close, 4),
                'confirmed_sh': len(adapter.sh),
                'confirmed_sl': len(adapter.sl),
                'allowed_side': normalized_allowed_side,
                'reason': 'NO_ALLOWED_SIDE_BREAKOUT_SIGNAL',
            },
        }

    selected = sorted(candidates, key=lambda item: item['distance'])[0]
    side = selected['side']
    breakout_distance_pct = _to_float(selected.get('breakout_distance_pct'))
    ret24_pct = _ret24_pct_at(adapter, decision_idx) if entry_filter else None
    volume_ratio = _volume_ratio_at(adapter, decision_idx) if entry_filter else None

    filter_reason = None
    effective_min_breakout_distance_pct = (
        (MIN_BREAKOUT_DISTANCE_PCT if entry_filter else 0.0)
        if min_breakout_distance_pct is None
        else min_breakout_distance_pct
    )
    if breakout_distance_pct < effective_min_breakout_distance_pct:
        filter_reason = 'ENTRY_FILTER_BREAKOUT_DISTANCE'
    elif entry_filter:
        if side == 'BUY' and ret24_pct is not None and ret24_pct >= BUY_MAX_RET24_PCT:
            filter_reason = 'ENTRY_FILTER_BUY_RET24'
        elif side == 'SELL' and volume_ratio is not None and volume_ratio < SELL_MIN_VOLUME_RATIO:
            filter_reason = 'ENTRY_FILTER_SELL_VOLUME'

    if filter_reason is not None:
        return {
            'strategy_name': strategy_name,
            'pending_order': None,
            'open_position': None,
            'live_state': {
                'signal_interval': SIGNAL_INTERVAL,
                'last_completed_1h_time': _iso(signal_open_time),
                'signal_time': _iso(signal_time),
                'side': side,
                'base_ratio': base_ratio,
                'tp_r_multiple': tp_r_multiple,
                'breakout_distance_pct': round(breakout_distance_pct, 4),
                'min_breakout_distance_pct': round(effective_min_breakout_distance_pct, 6),
                'allowed_side': normalized_allowed_side,
                'ret24_pct': round(ret24_pct, 4) if ret24_pct is not None else None,
                'volume_ratio': round(volume_ratio, 4) if volume_ratio is not None else None,
                'reason': filter_reason,
            },
        }

    entry_price = selected['entry_price']
    if side == 'BUY':
        stop_price = entry_price * (1.0 - base_ratio)
        take_profit_price = entry_price * (1.0 + base_ratio * tp_r_multiple)
    else:
        stop_price = entry_price * (1.0 + base_ratio)
        take_profit_price = entry_price * (1.0 - base_ratio * tp_r_multiple)

    line = dict(selected['line'])
    line['display_end_idx'] = quote_idx
    line['display_end_time'] = _iso(signal_time)
    line['display_end_price'] = round(selected['break_level'], 6)
    line['project_to_entry'] = False
    pending_order = {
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
        'base_ratio': base_ratio,
        'tp_r_multiple': tp_r_multiple,
        'signal_line': line,
        'status': 'PENDING',
    }
    return {
        'strategy_name': strategy_name,
        'pending_order': pending_order,
        'open_position': None,
        'live_state': {
            'signal_interval': SIGNAL_INTERVAL,
            'last_completed_1h_time': _iso(signal_open_time),
            'signal_time': _iso(signal_time),
            'side': side,
            'base_ratio': base_ratio,
            'tp_r_multiple': tp_r_multiple,
            'close': round(close_price, 4),
            'previous_close': round(previous_close, 4),
            'break_level': round(selected['break_level'], 4),
            'breakout_distance_pct': round(breakout_distance_pct, 4),
            'min_breakout_distance_pct': round(effective_min_breakout_distance_pct, 6),
            'allowed_side': normalized_allowed_side,
            'ret24_pct': round(ret24_pct, 4) if ret24_pct is not None else None,
            'volume_ratio': round(volume_ratio, 4) if volume_ratio is not None else None,
            'confirmed_sh': len(adapter.sh),
            'confirmed_sl': len(adapter.sl),
            'reason': 'SIGNAL_READY',
        },
    }
