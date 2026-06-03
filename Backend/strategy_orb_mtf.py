"""Sequential 15m opening-range breakout strategy with 4h trend bias.

Design goals:
- No lookahead.
- Only OHLCV is visible at each point in time.
- All calculations are derived incrementally from historical candles.
- Entries and exits are processed one candle at a time on 15m data.
"""

from collections import deque
from datetime import datetime, timedelta
from utils.time_utils import parse_hcm_input_datetime


STRATEGY_ORB_MTF_V1 = 'ORB_4H_OpeningRange_V1'
DEFAULT_ORDER_NOTIONAL_USD = 1000.0
def _to_float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _to_dt(value):
    return parse_hcm_input_datetime(value)


def _fmt_ts(value):
    dt = _to_dt(value)
    if not dt:
        return str(value)
    return dt.strftime('%Y-%m-%d %H:%M:%S') + ' ICT (UTC+7)'


def _log(enabled, logger, message):
    if not enabled:
        return
    if logger:
        logger(message)
    else:
        print(message, flush=True)


def _max_drawdown(equity_curve):
    if not equity_curve:
        return 0.0
    peak = equity_curve[0]
    max_dd = 0.0
    for value in equity_curve:
        if value > peak:
            peak = value
        dd = peak - value
        if dd > max_dd:
            max_dd = dd
    return max_dd


def run_orb_mtf_v1_backtest(data_4h, data_15m, verbose=True, logger=None, order_notional_usd=DEFAULT_ORDER_NOTIONAL_USD):
    """Run the ORB + 4h bias backtest sequentially.

    Strategy rules tuned on 2025 data:
    - Bias: use completed 4h EMA regime only.
    - Range: first 20 x 15m candles of each day.
    - Entry: first close outside the range in the regime direction.
    - Stop: opposite side of range plus 0.1 ATR(14) buffer.
    - TP: 1.4R.
    - One trade per day.
    - Fees: 4 bps round-trip.
    - Exit unresolved trades at next day open.
    """
    try:
        order_notional_usd = _to_float(order_notional_usd)
        if order_notional_usd <= 0:
            order_notional_usd = DEFAULT_ORDER_NOTIONAL_USD

        opening_bars = 20
        stop_buffer_atr = 0.1
        tp_r_multiple = 1.4
        fee_bps_round_trip = 4.0
        atr_length = 14
        ema_fast_alpha = 0.18
        ema_slow_alpha = 0.06

        if not data_4h or not data_15m:
            _log(verbose, logger, '[BACKTEST-ORB] Missing 4h or 15m data. Return empty result.')
            return {
                'summary': {
                    'strategy': STRATEGY_ORB_MTF_V1,
                    'total_setups': 0,
                    'skipped_setups': 0,
                    'total_trades': 0,
                    'closed_trades': 0,
                    'open_trades': 0,
                    'win_trades': 0,
                    'loss_trades': 0,
                    'win_rate': 0.0,
                    'gross_profit': 0.0,
                    'gross_loss': 0.0,
                    'net_profit': 0.0,
                    'profit_factor': 0.0,
                    'max_drawdown': 0.0,
                    'mode_switches': 0,
                    'order_notional_usd': round(order_notional_usd, 4),
                    'max_concurrent_open_orders': 0,
                    'required_capital_usd': 0.0,
                    'total_order_notional_usd': 0.0
                },
                'trades': [],
                'meta': {
                    'count_4h': len(data_4h or []),
                    'count_15m': len(data_15m or []),
                    'detected_with_streaming_only': True,
                    'order_notional_usd': round(order_notional_usd, 4)
                }
            }

        candles_4h = sorted(data_4h, key=lambda x: _to_dt(x.get('timestamp')) or datetime.min)
        candles_15m = sorted(data_15m, key=lambda x: _to_dt(x.get('timestamp')) or datetime.min)

        _log(verbose, logger, f"[BACKTEST-ORB] Loaded 4h candles={len(candles_4h)} range={_fmt_ts(candles_4h[0].get('timestamp'))} -> {_fmt_ts(candles_4h[-1].get('timestamp'))}")
        _log(verbose, logger, f"[BACKTEST-ORB] Loaded 15m candles={len(candles_15m)} range={_fmt_ts(candles_15m[0].get('timestamp'))} -> {_fmt_ts(candles_15m[-1].get('timestamp'))}")

        ptr_4h = 0
        ema_fast_4h = None
        ema_slow_4h = None
        current_mode = None
        mode_switches = 0

        prev_close_15m = None
        atr_window = deque(maxlen=atr_length)

        current_day = None
        day_bar_index = 0
        opening_range_high = None
        opening_range_low = None
        took_trade_today = False

        active_trade = None
        trades = []
        total_setups = 0
        skipped_setups = 0
        order_seq = 0

        for idx, candle in enumerate(candles_15m):
            ts = _to_dt(candle.get('timestamp'))
            if not ts:
                continue

            open_price = _to_float(candle.get('Open_price'))
            high_price = _to_float(candle.get('High_price'))
            low_price = _to_float(candle.get('Low_price'))
            close_price = _to_float(candle.get('Close_price'))

            while ptr_4h < len(candles_4h):
                candle_4h_time = _to_dt(candles_4h[ptr_4h].get('timestamp'))
                if candle_4h_time is None or candle_4h_time > ts:
                    break
                close_4h = _to_float(candles_4h[ptr_4h].get('Close_price'))
                ema_fast_4h = close_4h if ema_fast_4h is None else ema_fast_4h + ema_fast_alpha * (close_4h - ema_fast_4h)
                ema_slow_4h = close_4h if ema_slow_4h is None else ema_slow_4h + ema_slow_alpha * (close_4h - ema_slow_4h)

                next_mode = current_mode
                if ema_fast_4h is not None and ema_slow_4h is not None:
                    if ema_fast_4h > ema_slow_4h:
                        next_mode = 'BUY'
                    elif ema_fast_4h < ema_slow_4h:
                        next_mode = 'SELL'

                if current_mode and next_mode and current_mode != next_mode:
                    mode_switches += 1
                current_mode = next_mode
                ptr_4h += 1

            true_range = high_price - low_price
            if prev_close_15m is not None:
                true_range = max(
                    high_price - low_price,
                    abs(high_price - prev_close_15m),
                    abs(low_price - prev_close_15m)
                )
            atr_value = (sum(atr_window) / len(atr_window)) if len(atr_window) == atr_length else None

            candle_day = ts.date()
            if candle_day != current_day:
                current_day = candle_day
                day_bar_index = 0
                opening_range_high = None
                opening_range_low = None
                took_trade_today = False

            if day_bar_index < opening_bars:
                opening_range_high = high_price if opening_range_high is None else max(opening_range_high, high_price)
                opening_range_low = low_price if opening_range_low is None else min(opening_range_low, low_price)

            if active_trade and idx > active_trade['entry_index']:
                exit_price = None
                exit_reason = None

                if active_trade['side'] == 'BUY':
                    stop_hit = low_price <= active_trade['stop_price']
                    tp_hit = high_price >= active_trade['take_profit_price']
                    if stop_hit and tp_hit:
                        exit_price = active_trade['stop_price']
                        exit_reason = 'BOTH_HIT_STOP_PRIORITY'
                    elif stop_hit:
                        exit_price = active_trade['stop_price']
                        exit_reason = 'STOP_LOSS'
                    elif tp_hit:
                        exit_price = active_trade['take_profit_price']
                        exit_reason = 'TAKE_PROFIT'
                    elif candle_day != active_trade['entry_day']:
                        exit_price = open_price
                        exit_reason = 'NEXT_DAY_OPEN'
                else:
                    stop_hit = high_price >= active_trade['stop_price']
                    tp_hit = low_price <= active_trade['take_profit_price']
                    if stop_hit and tp_hit:
                        exit_price = active_trade['stop_price']
                        exit_reason = 'BOTH_HIT_STOP_PRIORITY'
                    elif stop_hit:
                        exit_price = active_trade['stop_price']
                        exit_reason = 'STOP_LOSS'
                    elif tp_hit:
                        exit_price = active_trade['take_profit_price']
                        exit_reason = 'TAKE_PROFIT'
                    elif candle_day != active_trade['entry_day']:
                        exit_price = open_price
                        exit_reason = 'NEXT_DAY_OPEN'

                if exit_price is not None:
                    quantity = active_trade['quantity']
                    if active_trade['side'] == 'BUY':
                        pnl_price = exit_price - active_trade['entry_price']
                    else:
                        pnl_price = active_trade['entry_price'] - exit_price
                    gross_pnl_usd = pnl_price * quantity
                    fees_usd = (active_trade['entry_price'] + exit_price) * quantity * (fee_bps_round_trip / 10000.0)
                    pnl_usd = gross_pnl_usd - fees_usd
                    r_multiple = pnl_usd / active_trade['risk_usd'] if active_trade['risk_usd'] > 0 else 0.0

                    active_trade['status'] = 'CLOSED'
                    active_trade['exit_time'] = candle.get('timestamp')
                    active_trade['exit_index'] = idx
                    active_trade['exit_price'] = round(exit_price, 4)
                    active_trade['exit_reason'] = exit_reason
                    active_trade['pnl_price'] = round(pnl_price, 4)
                    active_trade['pnl_usd'] = round(pnl_usd, 4)
                    active_trade['pnl'] = round(pnl_usd, 4)
                    active_trade['r_multiple'] = round(r_multiple, 4)
                    active_trade['meta']['fees_usd'] = round(fees_usd, 4)

                    _log(verbose, logger, f"[ORDER-UPDATE] {active_trade['order_tag']} status=CLOSED reason={exit_reason} exit_time={_fmt_ts(active_trade['exit_time'])} exit={round(exit_price, 4)} pnl_usd={round(pnl_usd, 4)}")
                    trades.append(active_trade)
                    active_trade = None

            if (
                active_trade is None
                and atr_value is not None
                and opening_range_high is not None
                and opening_range_low is not None
                and day_bar_index >= opening_bars
                and not took_trade_today
                and current_mode in {'BUY', 'SELL'}
            ):
                entry_price = None
                side = None
                stop_price = None
                take_profit_price = None
                trade_mode = current_mode

                if current_mode == 'BUY' and close_price > opening_range_high:
                    side = 'BUY'
                    entry_price = close_price
                    stop_price = opening_range_low - stop_buffer_atr * atr_value
                    risk_price = entry_price - stop_price
                    if risk_price > 0:
                        take_profit_price = entry_price + risk_price * tp_r_multiple
                elif current_mode == 'SELL' and close_price < opening_range_low:
                    side = 'SELL'
                    entry_price = close_price
                    stop_price = opening_range_high + stop_buffer_atr * atr_value
                    risk_price = stop_price - entry_price
                    if risk_price > 0:
                        take_profit_price = entry_price - risk_price * tp_r_multiple
                else:
                    risk_price = None

                if side:
                    total_setups += 1
                    if not risk_price or risk_price <= 0 or take_profit_price is None:
                        skipped_setups += 1
                        took_trade_today = True
                        _log(verbose, logger, f"[SKIP] ORB setup idx={idx} time={_fmt_ts(candle.get('timestamp'))} reason=invalid_risk mode={trade_mode}")
                    else:
                        order_seq += 1
                        quantity = (order_notional_usd / entry_price) if entry_price > 0 else 0.0
                        risk_usd = risk_price * quantity
                        order_tag = f"ORD-{order_seq}"
                        _log(verbose, logger, f"[ORDER-CREATE] {order_tag} strategy={STRATEGY_ORB_MTF_V1} side={side} signal_idx={idx} signal_time={_fmt_ts(candle.get('timestamp'))} entry={round(entry_price, 4)} sl={round(stop_price, 4)} tp={round(take_profit_price, 4)}")

                        active_trade = {
                            'strategy': STRATEGY_ORB_MTF_V1,
                            'order_tag': order_tag,
                            'mode': trade_mode,
                            'side': side,
                            'split_no': 1,
                            'signal_time': candle.get('timestamp'),
                            'signal_index': idx,
                            'entry_time': candle.get('timestamp'),
                            'entry_index': idx,
                            'entry_day': candle_day,
                            'entry_price': round(entry_price, 4),
                            'stop_price': round(stop_price, 4),
                            'take_profit_price': round(take_profit_price, 4),
                            'status': 'OPEN',
                            'exit_time': None,
                            'exit_index': None,
                            'exit_price': None,
                            'exit_reason': None,
                            'order_notional_usd': round(order_notional_usd, 4),
                            'quantity': round(quantity, 8),
                            'risk_usd': risk_usd,
                            'pnl_price': None,
                            'pnl_usd': None,
                            'pnl': None,
                            'r_multiple': None,
                            'meta': {
                                'opening_bars': opening_bars,
                                'opening_range_high': round(opening_range_high, 4),
                                'opening_range_low': round(opening_range_low, 4),
                                'stop_buffer_atr': stop_buffer_atr,
                                'tp_r_multiple': tp_r_multiple,
                                'fee_bps_round_trip': fee_bps_round_trip,
                                'ema_fast_alpha_4h': ema_fast_alpha,
                                'ema_slow_alpha_4h': ema_slow_alpha,
                                'atr_length_15m': atr_length
                            }
                        }
                        took_trade_today = True

            atr_window.append(true_range)
            prev_close_15m = close_price
            day_bar_index += 1

        total_trades = len(trades) + (1 if active_trade else 0)
        closed_trades = [t for t in trades if t.get('status') == 'CLOSED' and t.get('pnl_usd') is not None]
        open_trades = [active_trade] if active_trade else []

        win_trades = sum(1 for t in closed_trades if t['pnl_usd'] > 0)
        loss_trades = sum(1 for t in closed_trades if t['pnl_usd'] < 0)
        gross_profit = round(sum(t['pnl_usd'] for t in closed_trades if t['pnl_usd'] > 0), 4)
        gross_loss = round(abs(sum(t['pnl_usd'] for t in closed_trades if t['pnl_usd'] < 0)), 4)
        net_profit = round(gross_profit - gross_loss, 4)
        win_rate = round((win_trades / len(closed_trades)) * 100.0, 2) if closed_trades else 0.0
        profit_factor = round((gross_profit / gross_loss), 4) if gross_loss > 0 else 0.0

        equity_curve = []
        running = 0.0
        for trade in closed_trades:
            running += trade['pnl_usd']
            equity_curve.append(running)
        max_drawdown = round(_max_drawdown(equity_curve), 4)

        max_open_orders = 1 if total_trades > 0 else 0
        required_capital_usd = round(order_notional_usd if total_trades > 0 else 0.0, 4)
        total_order_notional_usd = round(total_trades * order_notional_usd, 4)

        _log(verbose, logger, f"[BACKTEST-ORB] setups={total_setups} skipped={skipped_setups} trades={total_trades} win_rate={win_rate}% net={net_profit} drawdown={max_drawdown}")

        return {
            'summary': {
                'strategy': STRATEGY_ORB_MTF_V1,
                'total_setups': total_setups,
                'skipped_setups': skipped_setups,
                'total_trades': total_trades,
                'closed_trades': len(closed_trades),
                'open_trades': len(open_trades),
                'win_trades': win_trades,
                'loss_trades': loss_trades,
                'win_rate': win_rate,
                'gross_profit': gross_profit,
                'gross_loss': gross_loss,
                'net_profit': net_profit,
                'profit_factor': profit_factor,
                'max_drawdown': max_drawdown,
                'mode_switches': mode_switches,
                'order_notional_usd': round(order_notional_usd, 4),
                'max_concurrent_open_orders': max_open_orders,
                'required_capital_usd': required_capital_usd,
                'total_order_notional_usd': total_order_notional_usd
            },
            'trades': trades + open_trades,
            'meta': {
                'count_4h': len(candles_4h),
                'count_15m': len(candles_15m),
                'detected_with_streaming_only': True,
                'opening_bars': opening_bars,
                'stop_buffer_atr': stop_buffer_atr,
                'tp_r_multiple': tp_r_multiple,
                'fee_bps_round_trip': fee_bps_round_trip,
                'ema_fast_alpha_4h': ema_fast_alpha,
                'ema_slow_alpha_4h': ema_slow_alpha,
                'atr_length_15m': atr_length,
                'order_notional_usd': round(order_notional_usd, 4)
            }
        }
    except Exception as exc:
        traceback_message = str(exc)
        _log(True, logger, f'[BACKTEST-ORB] Error: {traceback_message}')
        raise