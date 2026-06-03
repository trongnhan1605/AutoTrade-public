from __future__ import annotations

from datetime import datetime, timedelta
import json
from math import floor
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from config import EXPANSION_RATIO, STRUCTURE_BREAK_ONLY
from DB import get_chart_data


STRATEGY_NAME = 'Bias4H_SHSL_1HSignal_15MExecution_Trailing_3R_V1'
REPORT_PREFIX = 'bias4h_shsl_1h_signal_15m_execution_trailing_3r_v1'
PROVIDER = 'binance'
SYMBOL = 'BTCUSDT'
BIAS_INTERVAL = '4h'
SIGNAL_INTERVAL = '1h'
EXECUTION_INTERVAL = '15m'
ORDER_NOTIONAL_USD = 1000.0
ROUND_TRIP_FEE_BPS = 4.0
FEE_BUFFER_BPS = 10.0
INITIAL_TP_R = 3.0
MAX_RISK_PCT_OF_ENTRY = 0.02

STATE_SWING_SEARCH_PEAK = 0
STATE_SWING_SEARCH_BOTTOM = 1
STATE_STRUCT_SEARCH_SH = 0
STATE_STRUCT_SEARCH_SL = 1


def _to_float(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _to_dt(value: Any) -> Optional[datetime]:
    if isinstance(value, datetime):
        return value
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    except ValueError:
        return None


def _candle_timestamp(candle: Dict[str, Any]) -> Any:
    return candle.get('Open_time') or candle.get('timestamp')


def _candle_dt(candle: Dict[str, Any]) -> Optional[datetime]:
    return _to_dt(_candle_timestamp(candle))


def _max_drawdown(equity_curve: List[float]) -> float:
    if not equity_curve:
        return 0.0
    peak = equity_curve[0]
    max_dd = 0.0
    for value in equity_curve:
        if value > peak:
            peak = value
        drawdown = peak - value
        if drawdown > max_dd:
            max_dd = drawdown
    return max_dd


def _build_performance_breakdown(trades: List[Dict[str, Any]]) -> Dict[str, float]:
    total_trades = len(trades)
    win_trades = sum(1 for trade in trades if _to_float(trade.get('net_pnl')) > 0)
    loss_trades = total_trades - win_trades
    gross_profit = round(sum(max(_to_float(trade.get('net_pnl')), 0.0) for trade in trades), 4)
    gross_loss_signed = round(sum(min(_to_float(trade.get('net_pnl')), 0.0) for trade in trades), 4)
    net_profit = round(gross_profit + gross_loss_signed, 4)
    profit_factor = round(gross_profit / abs(gross_loss_signed), 4) if gross_loss_signed < 0 else 999.0
    avg_net_pnl = round(net_profit / total_trades, 4) if total_trades else 0.0
    win_rate = round((win_trades / total_trades) * 100, 4) if total_trades else 0.0
    return {
        'total_trades': total_trades,
        'win_trades': win_trades,
        'loss_trades': loss_trades,
        'win_rate': win_rate,
        'gross_profit': gross_profit,
        'gross_loss': round(abs(gross_loss_signed), 4),
        'net_profit': net_profit,
        'profit_factor': profit_factor,
        'avg_net_pnl': avg_net_pnl,
    }


def _build_yearly_breakdown(trades: List[Dict[str, Any]]) -> Dict[str, Dict[str, float]]:
    grouped: Dict[str, List[Dict[str, Any]]] = {}
    for trade in trades:
        exit_dt = _to_dt(trade.get('exit_time'))
        if exit_dt is None:
            continue
        grouped.setdefault(str(exit_dt.year), []).append(trade)

    result: Dict[str, Dict[str, float]] = {}
    for year in sorted(grouped.keys()):
        year_trades = grouped[year]
        metrics = _build_performance_breakdown(year_trades)
        equity_curve = [0.0]
        for trade in year_trades:
            equity_curve.append(equity_curve[-1] + _to_float(trade.get('net_pnl')))
        metrics['max_drawdown'] = round(_max_drawdown(equity_curve), 4)
        result[year] = metrics
    return result


def _min_index(values: List[float], start: int, end: int) -> Optional[int]:
    if start is None or end is None:
        return None
    idx = start
    min_val = values[start]
    for pos in range(start + 1, end + 1):
        if values[pos] < min_val:
            min_val = values[pos]
            idx = pos
    return idx


def _max_index(values: List[float], start: int, end: int) -> Optional[int]:
    if start is None or end is None:
        return None
    idx = start
    max_val = values[start]
    for pos in range(start + 1, end + 1):
        if values[pos] > max_val:
            max_val = values[pos]
            idx = pos
    return idx


def _structure_range_pass(range1: float, range2: float) -> bool:
    if STRUCTURE_BREAK_ONLY:
        return True
    return range1 >= EXPANSION_RATIO * range2


def _stream_extrema_events(candles: List[Dict[str, Any]]) -> Dict[str, Any]:
    if not candles:
        return {'events': [], 'indices': {'peak': [], 'bottom': [], 'sh': [], 'sl': []}}

    highs = [_to_float(item.get('High_price')) for item in candles]
    lows = [_to_float(item.get('Low_price')) for item in candles]
    closes = [_to_float(item.get('Close_price')) for item in candles]

    swing_state = STATE_SWING_SEARCH_PEAK
    struct_state = STATE_STRUCT_SEARCH_SH
    candidate_swing = 0
    candidate_struct: Optional[int] = None
    last_peak: Optional[int] = None
    last_bottom: Optional[int] = None
    last_sh: Optional[int] = None
    last_sl: Optional[int] = None
    flag_break_swing = False

    events: List[Dict[str, Any]] = []
    indices = {'peak': [], 'bottom': [], 'sh': [], 'sl': []}

    for idx in range(len(candles)):
        high = highs[idx]
        low = lows[idx]
        close = closes[idx]
        swing_confirmed_peak = False
        swing_confirmed_bottom = False

        if idx > 0:
            if swing_state == STATE_SWING_SEARCH_PEAK:
                if high > highs[candidate_swing]:
                    candidate_swing = idx
                elif close < lows[candidate_swing]:
                    last_peak = candidate_swing
                    indices['peak'].append(last_peak)
                    events.append({'type': 'peak', 'extrema_idx': last_peak, 'confirm_idx': idx, 'extrema_price': highs[last_peak]})
                    swing_state = STATE_SWING_SEARCH_BOTTOM
                    candidate_swing = _min_index(lows, last_peak, idx)
                    swing_confirmed_peak = True
            else:
                if low < lows[candidate_swing]:
                    candidate_swing = idx
                elif close > highs[candidate_swing]:
                    last_bottom = candidate_swing
                    indices['bottom'].append(last_bottom)
                    events.append({'type': 'bottom', 'extrema_idx': last_bottom, 'confirm_idx': idx, 'extrema_price': lows[last_bottom]})
                    swing_state = STATE_SWING_SEARCH_PEAK
                    candidate_swing = _max_index(highs, last_bottom, idx)
                    swing_confirmed_bottom = True

        if struct_state == STATE_STRUCT_SEARCH_SH and last_peak is not None:
            if candidate_struct is None:
                candidate_struct = last_sl if last_sl is not None else last_peak
                flag_break_swing = False
            elif high > highs[candidate_struct]:
                candidate_struct = idx
                flag_break_swing = False

            if swing_confirmed_peak and highs[last_peak] > highs[candidate_struct]:
                candidate_struct = last_peak
                flag_break_swing = False

            if last_bottom is not None and close < lows[last_bottom]:
                flag_break_swing = True

            cond3 = True
            if flag_break_swing and last_sl is not None:
                range1 = abs(highs[candidate_struct] - low)
                range2 = abs(highs[candidate_struct] - lows[last_sl])
                cond3 = _structure_range_pass(range1, range2)

            if flag_break_swing and cond3:
                last_sh = candidate_struct
                indices['sh'].append(last_sh)
                events.append({'type': 'sh', 'extrema_idx': last_sh, 'confirm_idx': idx, 'extrema_price': highs[last_sh]})
                struct_state = STATE_STRUCT_SEARCH_SL
                candidate_struct = _min_index(lows, last_sh, idx)
                flag_break_swing = False

        elif struct_state == STATE_STRUCT_SEARCH_SL and last_bottom is not None:
            if candidate_struct is None:
                candidate_struct = last_sh if last_sh is not None else last_bottom
                flag_break_swing = False
            elif low < lows[candidate_struct]:
                candidate_struct = idx
                flag_break_swing = False

            if swing_confirmed_bottom and lows[last_bottom] < lows[candidate_struct]:
                candidate_struct = last_bottom
                flag_break_swing = False

            if last_peak is not None and close > highs[last_peak]:
                flag_break_swing = True

            cond3 = True
            if flag_break_swing and last_sh is not None:
                range1 = abs(high - lows[candidate_struct])
                range2 = abs(highs[last_sh] - lows[candidate_struct])
                cond3 = _structure_range_pass(range1, range2)

            if flag_break_swing and cond3:
                last_sl = candidate_struct
                indices['sl'].append(last_sl)
                events.append({'type': 'sl', 'extrema_idx': last_sl, 'confirm_idx': idx, 'extrema_price': lows[last_sl]})
                struct_state = STATE_STRUCT_SEARCH_SH
                candidate_struct = _max_index(highs, last_sl, idx)
                flag_break_swing = False

    return {'events': events, 'indices': indices}


def _bias_activation_time(candle_open_dt: datetime, interval: str) -> datetime:
    if interval == '4h':
        return candle_open_dt + timedelta(hours=4)
    if interval == '1h':
        return candle_open_dt + timedelta(hours=1)
    raise ValueError(f'Unsupported interval for activation: {interval}')


def _build_bias_events(candles_4h: List[Dict[str, Any]], events_4h: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    bias_events: List[Dict[str, Any]] = []
    for event in events_4h:
        if event['type'] not in {'sh', 'sl'}:
            continue
        confirm_dt = _candle_dt(candles_4h[event['confirm_idx']])
        if confirm_dt is None:
            continue
        bias_events.append({
            'activation_dt': _bias_activation_time(confirm_dt, BIAS_INTERVAL),
            'bias': 'SELL' if event['type'] == 'sh' else 'BUY',
            'source_type': event['type'],
            'extrema_idx': event['extrema_idx'],
            'confirm_idx': event['confirm_idx'],
        })
    return bias_events


def _bias_for_time(target_dt: datetime, bias_events: List[Dict[str, Any]]) -> Optional[str]:
    current_bias = None
    for event in bias_events:
        if event['activation_dt'] <= target_dt:
            current_bias = event['bias']
        else:
            break
    return current_bias


def _entry_fee(notional: float) -> float:
    return notional * (ROUND_TRIP_FEE_BPS / 20000.0)


def _exit_fee(notional: float) -> float:
    return notional * (ROUND_TRIP_FEE_BPS / 20000.0)


def _apply_trailing(position: Dict[str, Any], candle: Dict[str, Any]) -> bool:
    high_price = _to_float(candle.get('High_price'))
    low_price = _to_float(candle.get('Low_price'))
    entry_price = _to_float(position['entry_price'])
    risk_r = _to_float(position['risk_r'])
    direction = position['direction']
    if risk_r <= 0:
        return False

    moved_r = (high_price - entry_price) / risk_r if direction == 'LONG' else (entry_price - low_price) / risk_r
    milestone = floor(moved_r + 1e-9)
    if milestone <= position['milestone_reached']:
        return False

    updated = False
    for next_milestone in range(position['milestone_reached'] + 1, milestone + 1):
        if direction == 'LONG':
            new_stop = entry_price * (1.0 + FEE_BUFFER_BPS / 10000.0) if next_milestone == 1 else entry_price + ((next_milestone - 1) * risk_r)
            new_tp = entry_price + ((next_milestone + INITIAL_TP_R) * risk_r)
            if new_stop > _to_float(position['stop_price']):
                position['stop_price'] = round(new_stop, 4)
            if new_tp > _to_float(position['take_profit_price']):
                position['take_profit_price'] = round(new_tp, 4)
        else:
            new_stop = entry_price * (1.0 - FEE_BUFFER_BPS / 10000.0) if next_milestone == 1 else entry_price - ((next_milestone - 1) * risk_r)
            new_tp = entry_price - ((next_milestone + INITIAL_TP_R) * risk_r)
            if new_stop < _to_float(position['stop_price']):
                position['stop_price'] = round(new_stop, 4)
            if new_tp < _to_float(position['take_profit_price']):
                position['take_profit_price'] = round(new_tp, 4)
        position['milestone_reached'] = next_milestone
        updated = True
    return updated


def _build_trade(position: Dict[str, Any], exit_candle: Dict[str, Any], exit_price: float, exit_reason: str) -> Dict[str, Any]:
    qty = _to_float(position['quantity'])
    entry_price = _to_float(position['entry_price'])
    direction = position['direction']
    gross_pnl = (exit_price - entry_price) * qty if direction == 'LONG' else (entry_price - exit_price) * qty
    fees = _entry_fee(ORDER_NOTIONAL_USD) + _exit_fee(abs(exit_price * qty))
    net_pnl = gross_pnl - fees
    return {
        'direction': direction,
        'entry_time': position['entry_time'],
        'signal_time': position['signal_time'],
        'signal_type': position['signal_type'],
        'bias': position['bias'],
        'entry_price': round(entry_price, 4),
        'exit_time': _candle_timestamp(exit_candle),
        'exit_price': round(exit_price, 4),
        'stop_price_final': round(_to_float(position['stop_price']), 4),
        'take_profit_final': round(_to_float(position['take_profit_price']), 4),
        'risk_r': round(_to_float(position['risk_r']), 4),
        'milestone_reached': position['milestone_reached'],
        'exit_reason': exit_reason,
        'gross_pnl': round(gross_pnl, 4),
        'fees': round(fees, 4),
        'net_pnl': round(net_pnl, 4),
    }


def _check_exit(position: Dict[str, Any], candle: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    high_price = _to_float(candle.get('High_price'))
    low_price = _to_float(candle.get('Low_price'))
    stop_price = _to_float(position['stop_price'])
    tp_price = _to_float(position['take_profit_price'])
    direction = position['direction']

    if direction == 'LONG':
        hit_stop = low_price <= stop_price
        hit_tp = high_price >= tp_price
    else:
        hit_stop = high_price >= stop_price
        hit_tp = low_price <= tp_price

    if hit_stop and hit_tp:
        return _build_trade(position, candle, stop_price, 'AMBIGUOUS_BOTH_HIT_STOP_FIRST')
    if hit_stop:
        return _build_trade(position, candle, stop_price, 'STOP_LOSS')
    if hit_tp:
        return _build_trade(position, candle, tp_price, 'TAKE_PROFIT')
    return None


def _build_signal_setups(
    candles_1h: List[Dict[str, Any]],
    signal_events: List[Dict[str, Any]],
    bias_events: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    setups: List[Dict[str, Any]] = []
    for event in signal_events:
        if event['type'] not in {'peak', 'bottom'}:
            continue
        confirm_candle = candles_1h[event['confirm_idx']]
        confirm_dt = _candle_dt(confirm_candle)
        if confirm_dt is None:
            continue
        activation_dt = _bias_activation_time(confirm_dt, SIGNAL_INTERVAL)
        bias = _bias_for_time(activation_dt, bias_events)
        if bias is None:
            continue

        entry_price = _to_float(confirm_candle.get('Close_price'))
        extrema_price = _to_float(event.get('extrema_price'))

        if bias == 'BUY' and event['type'] == 'bottom':
            risk_r = entry_price - extrema_price
            if risk_r <= 0:
                continue
            if (risk_r / entry_price) >= MAX_RISK_PCT_OF_ENTRY:
                continue
            setups.append({
                'activation_dt': activation_dt,
                'direction': 'LONG',
                'bias': bias,
                'entry_time': activation_dt.isoformat(),
                'signal_time': _candle_timestamp(confirm_candle),
                'signal_type': 'bottom',
                'entry_price': round(entry_price, 4),
                'stop_price': round(extrema_price, 4),
                'take_profit_price': round(entry_price + (INITIAL_TP_R * risk_r), 4),
                'risk_r': round(risk_r, 4),
                'quantity': ORDER_NOTIONAL_USD / entry_price if entry_price > 0 else 0.0,
                'milestone_reached': 0,
            })
        elif bias == 'SELL' and event['type'] == 'peak':
            risk_r = extrema_price - entry_price
            if risk_r <= 0:
                continue
            if (risk_r / entry_price) >= MAX_RISK_PCT_OF_ENTRY:
                continue
            setups.append({
                'activation_dt': activation_dt,
                'direction': 'SHORT',
                'bias': bias,
                'entry_time': activation_dt.isoformat(),
                'signal_time': _candle_timestamp(confirm_candle),
                'signal_type': 'peak',
                'entry_price': round(entry_price, 4),
                'stop_price': round(extrema_price, 4),
                'take_profit_price': round(entry_price - (INITIAL_TP_R * risk_r), 4),
                'risk_r': round(risk_r, 4),
                'quantity': ORDER_NOTIONAL_USD / entry_price if entry_price > 0 else 0.0,
                'milestone_reached': 0,
            })
    return setups


def run_strategy(
    candles_4h: List[Dict[str, Any]],
    candles_1h: List[Dict[str, Any]],
    candles_15m: List[Dict[str, Any]],
) -> Dict[str, Any]:
    bias_stream = _stream_extrema_events(candles_4h)
    signal_stream = _stream_extrema_events(candles_1h)
    bias_events = _build_bias_events(candles_4h, bias_stream['events'])
    setups = _build_signal_setups(candles_1h, signal_stream['events'], bias_events)

    trades: List[Dict[str, Any]] = []
    equity_curve = [0.0]
    open_position: Optional[Dict[str, Any]] = None
    setup_idx = 0
    trailing_updates = 0
    long_entries = 0
    short_entries = 0
    skipped_signals_while_open = 0
    ambiguous_both_hit = 0

    for candle in candles_15m:
        candle_dt = _candle_dt(candle)
        if candle_dt is None:
            continue

        if open_position is not None:
            while setup_idx < len(setups) and setups[setup_idx]['activation_dt'] <= candle_dt:
                skipped_signals_while_open += 1
                setup_idx += 1

            exit_trade = _check_exit(open_position, candle)
            if exit_trade is not None:
                if exit_trade['exit_reason'] == 'AMBIGUOUS_BOTH_HIT_STOP_FIRST':
                    ambiguous_both_hit += 1
                trades.append(exit_trade)
                equity_curve.append(equity_curve[-1] + _to_float(exit_trade.get('net_pnl')))
                open_position = None
            else:
                if _apply_trailing(open_position, candle):
                    trailing_updates += 1
            continue

        if setup_idx < len(setups) and setups[setup_idx]['activation_dt'] <= candle_dt:
            open_position = dict(setups[setup_idx])
            if open_position['direction'] == 'LONG':
                long_entries += 1
            else:
                short_entries += 1
            setup_idx += 1
            # Do not inspect the same 15m candle used to activate the entry.
            # Its full high/low range is not knowable at entry time.
            continue

    if open_position is not None and candles_15m:
        last_candle = candles_15m[-1]
        exit_price = _to_float(last_candle.get('Close_price'))
        final_trade = _build_trade(open_position, last_candle, exit_price, 'FORCED_CLOSE_END_OF_DATA')
        trades.append(final_trade)
        equity_curve.append(equity_curve[-1] + _to_float(final_trade.get('net_pnl')))

    metrics = _build_performance_breakdown(trades)
    metrics.update({
        'max_drawdown': round(_max_drawdown(equity_curve), 4),
        'long_entries': long_entries,
        'short_entries': short_entries,
        'trailing_updates': trailing_updates,
        'bias_sh_events': len(bias_stream['indices']['sh']),
        'bias_sl_events': len(bias_stream['indices']['sl']),
        'signal_setups': len(setups),
        'skipped_signals_while_open': skipped_signals_while_open,
        'ambiguous_both_hit_count': ambiguous_both_hit,
        'profit_vs_1000_notional_pct': round((metrics['net_profit'] / ORDER_NOTIONAL_USD) * 100, 4),
    })

    return {
        'strategy': STRATEGY_NAME,
        'provider': PROVIDER,
        'symbol': SYMBOL,
        'bias_interval': BIAS_INTERVAL,
        'signal_interval': SIGNAL_INTERVAL,
        'execution_interval': EXECUTION_INTERVAL,
        'uses_db_flags': False,
        'bias_logic': '4h confirmed SH => SELL bias, 4h confirmed SL => BUY bias; bias activates only after 4h confirm candle closes',
        'signal_logic': '1h confirmed peak under SELL bias, 1h confirmed bottom under BUY bias',
        'execution_logic': 'entry at 1h confirm close from next 15m candle onward; 15m resolves SL/TP/trailing; ambiguous TP/SL counted separately',
        'yearly_breakdown': _build_yearly_breakdown(trades),
        'summary': metrics,
        'metrics': metrics,
        'trades': trades,
    }


def main() -> None:
    candles_4h = get_chart_data(provider=PROVIDER, interval=BIAS_INTERVAL, symbol=SYMBOL)
    candles_1h = get_chart_data(provider=PROVIDER, interval=SIGNAL_INTERVAL, symbol=SYMBOL)
    candles_15m = get_chart_data(provider=PROVIDER, interval=EXECUTION_INTERVAL, symbol=SYMBOL)

    result = run_strategy(candles_4h, candles_1h, candles_15m)
    report_dir = Path(__file__).resolve().parent / 'reports'
    report_dir.mkdir(parents=True, exist_ok=True)
    report_path = report_dir / f'{REPORT_PREFIX}.json'
    report_path.write_text(json.dumps(result, indent=2), encoding='utf-8')

    print('strategy=', STRATEGY_NAME)
    print('report=', report_path)
    print('uses_db_flags=', result['uses_db_flags'])
    print('metrics=', json.dumps(result['metrics'], indent=2))
    print('yearly_breakdown=', json.dumps(result['yearly_breakdown'], indent=2))


if __name__ == '__main__':
    main()
