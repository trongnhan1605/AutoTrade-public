"""Backtest strategies for AutoTrade (strict streaming, no lookahead)."""
from datetime import datetime, timedelta
import traceback
from config import EXPANSION_RATIO, STRUCTURE_BREAK_ONLY
from utils.time_utils import parse_hcm_input_datetime


STRATEGY_PBHL_V1 = 'PBHL_Version1'
STRATEGY_FVG_SH_SL_V01 = 'FVG_SH_SL_Version.01'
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


def _structure_range_pass(range1, range2):
    if STRUCTURE_BREAK_ONLY:
        return True
    return range1 >= EXPANSION_RATIO * range2


def _target_is_favorable(side, entry, target):
    if side == 'BUY':
        return target > entry
    if side == 'SELL':
        return target < entry
    return False


def _avg_rr_for_targets(side, entries, stop, target):
    rr_values = []
    for entry in entries:
        if side == 'SELL':
            risk = stop - entry
            reward = entry - target
        else:
            risk = entry - stop
            reward = target - entry

        if risk <= 0:
            return None
        rr_values.append(reward / risk)

    if not rr_values:
        return None
    return sum(rr_values) / len(rr_values)


def _max_concurrent_open_orders(trades, last_index=None):
    if not trades:
        return 0, None

    timeline = {}
    for trade in trades:
        start_idx = trade.get('signal_index')
        end_idx = trade.get('exit_index')

        if start_idx is None:
            continue
        start_idx = int(start_idx)
        if end_idx is None:
            end_idx = last_index if last_index is not None else start_idx
        else:
            end_idx = int(end_idx)

        timeline[start_idx] = timeline.get(start_idx, 0) + 1
        timeline[end_idx + 1] = timeline.get(end_idx + 1, 0) - 1

    if not timeline:
        return 0, None

    running = 0
    max_open = 0
    max_at_index = None

    for idx in sorted(timeline.keys()):
        running += timeline[idx]
        if running > max_open:
            max_open = running
            max_at_index = idx

    return max_open, max_at_index


def _min_index(values, start, end):
    if start is None or end is None:
        return None
    idx = start
    min_val = values[start]
    for j in range(start + 1, end + 1):
        if values[j] < min_val:
            min_val = values[j]
            idx = j
    return idx


def _max_index(values, start, end):
    if start is None or end is None:
        return None
    idx = start
    max_val = values[start]
    for j in range(start + 1, end + 1):
        if values[j] > max_val:
            max_val = values[j]
            idx = j
    return idx


def _simulate_split(side, entry, stop, target, candles, start_idx):
    for idx in range(start_idx, len(candles)):
        candle = candles[idx]
        high = _to_float(candle.get('High_price'))
        low = _to_float(candle.get('Low_price'))

        if side == 'SELL':
            stop_hit = high >= stop
            target_hit = low <= target
            if stop_hit and target_hit:
                exit_price = stop
                exit_reason = 'BOTH_HIT_STOP_PRIORITY'
            elif stop_hit:
                exit_price = stop
                exit_reason = 'STOP_LOSS'
            elif target_hit:
                exit_price = target
                exit_reason = 'TAKE_PROFIT'
            else:
                continue
            pnl = entry - exit_price
            return idx, exit_price, exit_reason, pnl

        stop_hit = low <= stop
        target_hit = high >= target
        if stop_hit and target_hit:
            exit_price = stop
            exit_reason = 'BOTH_HIT_STOP_PRIORITY'
        elif stop_hit:
            exit_price = stop
            exit_reason = 'STOP_LOSS'
        elif target_hit:
            exit_price = target
            exit_reason = 'TAKE_PROFIT'
        else:
            continue
        pnl = exit_price - entry
        return idx, exit_price, exit_reason, pnl

    # No more candles to validate TP/SL.
    # Keep order open and return null exit fields.
    return None, None, 'OPEN_NO_MORE_DATA', None


def _stream_extrema_events(candles):
    """Return streaming extrema events with confirmation index.

    Event shape:
    {
      'type': 'peak'|'bottom'|'sh'|'sl',
      'extrema_idx': <index of swing point>,
      'confirm_idx': <index of candle where confirmation happened>
    }
    """
    if not candles:
        return [], {'peak': [], 'bottom': [], 'sh': [], 'sl': []}

    highs = [_to_float(item.get('High_price', 0)) for item in candles]
    lows = [_to_float(item.get('Low_price', 0)) for item in candles]
    closes = [_to_float(item.get('Close_price', 0)) for item in candles]

    STATE_SWING_SEARCH_PEAK = 0
    STATE_SWING_SEARCH_BOTTOM = 1
    STATE_STRUCT_SEARCH_SH = 0
    STATE_STRUCT_SEARCH_SL = 1

    swing_state = STATE_SWING_SEARCH_PEAK
    struct_state = STATE_STRUCT_SEARCH_SH

    candidate_swing = 0
    candidate_struct = None

    last_peak = None
    last_bottom = None
    last_sh = None
    last_sl = None

    flag_break_swing = False

    events = []
    indices = {'peak': [], 'bottom': [], 'sh': [], 'sl': []}

    for i in range(len(candles)):
        high = highs[i]
        low = lows[i]
        close = closes[i]

        swing_confirmed_peak = False
        swing_confirmed_bottom = False

        if i > 0:
            if swing_state == STATE_SWING_SEARCH_PEAK:
                if high > highs[candidate_swing]:
                    candidate_swing = i
                elif close < lows[candidate_swing]:
                    last_peak = candidate_swing
                    indices['peak'].append(last_peak)
                    events.append({'type': 'peak', 'extrema_idx': last_peak, 'confirm_idx': i})
                    swing_state = STATE_SWING_SEARCH_BOTTOM
                    candidate_swing = _min_index(lows, last_peak, i)
                    swing_confirmed_peak = True
            else:
                if low < lows[candidate_swing]:
                    candidate_swing = i
                elif close > highs[candidate_swing]:
                    last_bottom = candidate_swing
                    indices['bottom'].append(last_bottom)
                    events.append({'type': 'bottom', 'extrema_idx': last_bottom, 'confirm_idx': i})
                    swing_state = STATE_SWING_SEARCH_PEAK
                    candidate_swing = _max_index(highs, last_bottom, i)
                    swing_confirmed_bottom = True

        if struct_state == STATE_STRUCT_SEARCH_SH and last_peak is not None:
            if candidate_struct is None:
                candidate_struct = last_sl if last_sl is not None else last_peak
                flag_break_swing = False
            elif high > highs[candidate_struct]:
                candidate_struct = i
                flag_break_swing = False

            if swing_confirmed_peak and highs[last_peak] > highs[candidate_struct]:
                candidate_struct = last_peak
                flag_break_swing = False

            if last_bottom is not None and close < lows[last_bottom]:
                flag_break_swing = True

            cond3 = True
            if flag_break_swing and last_sl is not None:
                # Lần 2+: check range vs SL trước
                range1 = abs(highs[candidate_struct] - low)
                range2 = abs(highs[candidate_struct] - lows[last_sl])
                cond3 = _structure_range_pass(range1, range2)
            # Lần đầu tiên (last_sl is None): cond3 = True (tự động accept Peak làm SH)

            if flag_break_swing and cond3:
                last_sh = candidate_struct
                indices['sh'].append(last_sh)
                events.append({'type': 'sh', 'extrema_idx': last_sh, 'confirm_idx': i})
                struct_state = STATE_STRUCT_SEARCH_SL
                candidate_struct = _min_index(lows, last_sh, i)
                flag_break_swing = False

        elif struct_state == STATE_STRUCT_SEARCH_SL and last_bottom is not None:
            if candidate_struct is None:
                candidate_struct = last_sh if last_sh is not None else last_bottom
                flag_break_swing = False
            elif low < lows[candidate_struct]:
                candidate_struct = i
                flag_break_swing = False

            if swing_confirmed_bottom and lows[last_bottom] < lows[candidate_struct]:
                candidate_struct = last_bottom
                flag_break_swing = False

            if last_peak is not None and close > highs[last_peak]:
                flag_break_swing = True

            cond3 = True
            if flag_break_swing and last_sh is not None:
                # Lần 2+: check range vs SH trước
                range1 = abs(high - lows[candidate_struct])
                range2 = abs(highs[last_sh] - lows[candidate_struct])
                cond3 = _structure_range_pass(range1, range2)
            # Lần đầu tiên (last_sh is None): cond3 = True (tự động accept Bottom làm SL)

            if flag_break_swing and cond3:
                last_sl = candidate_struct
                indices['sl'].append(last_sl)
                events.append({'type': 'sl', 'extrema_idx': last_sl, 'confirm_idx': i})
                struct_state = STATE_STRUCT_SEARCH_SH
                candidate_struct = _max_index(highs, last_sl, i)
                flag_break_swing = False

    return events, indices


def run_pbhl_version1_backtest(data_4h, data_15m, verbose=True, logger=None, order_notional_usd=DEFAULT_ORDER_NOTIONAL_USD):
    """Strict streaming simulation:
    - Feed candles one-by-one.
    - Peak/Bottom/SH/SL only exist when confirmation candle arrives.
    - Entries are evaluated at confirmation time, never before.
    """
    try:
        order_notional_usd = _to_float(order_notional_usd)
        if order_notional_usd <= 0:
            order_notional_usd = DEFAULT_ORDER_NOTIONAL_USD

        if not data_4h or not data_15m:
            _log(verbose, logger, '[BACKTEST] Missing 4h or 15m data. Return empty result.')
            return {
                'summary': {
                    'strategy': STRATEGY_PBHL_V1,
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
                    'detected_with_streaming_extrema': True,
                    'order_notional_usd': round(order_notional_usd, 4)
                }
            }

        candles_4h = sorted(data_4h, key=lambda x: _to_dt(x.get('timestamp')) or datetime.min)
        candles_15m = sorted(data_15m, key=lambda x: _to_dt(x.get('timestamp')) or datetime.min)

        _log(verbose, logger, f"[BACKTEST] Loaded 4h candles={len(candles_4h)} range={_fmt_ts(candles_4h[0].get('timestamp'))} -> {_fmt_ts(candles_4h[-1].get('timestamp'))}")
        _log(verbose, logger, f"[BACKTEST] Loaded 15m candles={len(candles_15m)} range={_fmt_ts(candles_15m[0].get('timestamp'))} -> {_fmt_ts(candles_15m[-1].get('timestamp'))}")

        events_4h, idx_4h = _stream_extrema_events(candles_4h)
        events_15m, idx_15m = _stream_extrema_events(candles_15m)

        _log(verbose, logger, f"[BACKTEST] 4h confirmed extrema: peaks={len(idx_4h['peak'])} bottoms={len(idx_4h['bottom'])} sh={len(idx_4h['sh'])} sl={len(idx_4h['sl'])}")
        _log(verbose, logger, f"[BACKTEST] 15m confirmed extrema: peaks={len(idx_15m['peak'])} bottoms={len(idx_15m['bottom'])} sh={len(idx_15m['sh'])} sl={len(idx_15m['sl'])}")

        for ev in events_4h:
            row = candles_4h[ev['extrema_idx']]
            confirm_row = candles_4h[ev['confirm_idx']]
            _log(verbose, logger, f"[4H-CONFIRM] type={ev['type'].upper()} extrema_idx={ev['extrema_idx']} extrema_time={_fmt_ts(row.get('timestamp'))} confirm_idx={ev['confirm_idx']} confirm_time={_fmt_ts(confirm_row.get('timestamp'))}")

        events_4h.sort(key=lambda e: _to_dt(candles_4h[e['confirm_idx']].get('timestamp')) or datetime.min)
        events_15m.sort(key=lambda e: _to_dt(candles_15m[e['confirm_idx']].get('timestamp')) or datetime.min)

        # 15m confirmed state (only confirmed points are usable)
        last_peak_15m = None
        last_bottom_15m = None
        last_sh_15m = None
        last_sl_15m = None

        # 4h confirmed state (for TP anchors)
        last_peak_4h = None
        last_bottom_4h = None
        last_sh_4h = None
        last_sl_4h = None

        current_mode = None
        current_mode_source_4h = None
        mode_switches = 0
        ptr4h = 0
        ptr15m = 0
        order_seq = 0

        trades = []
        total_setups = 0
        skipped_setups = 0

        for i, row15 in enumerate(candles_15m):
            ts15 = _to_dt(row15.get('timestamp'))
            if not ts15:
                continue

            # Inject newly confirmed 4h events up to this 15m time.
            while ptr4h < len(events_4h):
                ev4 = events_4h[ptr4h]
                ev4_confirm_time = _to_dt(candles_4h[ev4['confirm_idx']].get('timestamp'))
                if ev4_confirm_time is None or ev4_confirm_time > ts15:
                    break

                if ev4['type'] == 'sh':
                    last_sh_4h = ev4['extrema_idx']
                    current_mode = 'SELL'
                    current_mode_source_4h = ev4['extrema_idx']
                    mode_switches += 1
                    _log(verbose, logger, f"[REGIME] MODE=SELL activated by 4h SH extrema_idx={ev4['extrema_idx']} confirm_time={_fmt_ts(ev4_confirm_time)}")
                elif ev4['type'] == 'sl':
                    last_sl_4h = ev4['extrema_idx']
                    current_mode = 'BUY'
                    current_mode_source_4h = ev4['extrema_idx']
                    mode_switches += 1
                    _log(verbose, logger, f"[REGIME] MODE=BUY activated by 4h SL extrema_idx={ev4['extrema_idx']} confirm_time={_fmt_ts(ev4_confirm_time)}")
                elif ev4['type'] == 'peak':
                    last_peak_4h = ev4['extrema_idx']
                elif ev4['type'] == 'bottom':
                    last_bottom_4h = ev4['extrema_idx']

                ptr4h += 1

            # Inject newly confirmed 15m events on this candle.
            events_now = []
            while ptr15m < len(events_15m):
                ev15 = events_15m[ptr15m]
                if ev15['confirm_idx'] != i:
                    if ev15['confirm_idx'] < i:
                        ptr15m += 1
                        continue
                    break
                events_now.append(ev15)
                ptr15m += 1

            # Update confirmed state before decisioning this candle.
            for ev in events_now:
                ex_idx = ev['extrema_idx']
                ex_row = candles_15m[ex_idx]
                _log(verbose, logger, f"[15M-CONFIRM] type={ev['type'].upper()} extrema_idx={ex_idx} extrema_time={_fmt_ts(ex_row.get('timestamp'))} confirm_idx={i} confirm_time={_fmt_ts(ts15)}")

                if ev['type'] == 'peak':
                    last_peak_15m = ex_idx
                elif ev['type'] == 'bottom':
                    last_bottom_15m = ex_idx
                elif ev['type'] == 'sh':
                    last_sh_15m = ex_idx
                elif ev['type'] == 'sl':
                    last_sl_15m = ex_idx

            if current_mode not in ('BUY', 'SELL'):
                continue

            for ev in events_now:
                if ev['type'] == 'peak' and current_mode == 'SELL':
                    total_setups += 1

                    entry_idx = i + 1
                    if entry_idx >= len(candles_15m):
                        skipped_setups += 1
                        _log(verbose, logger, f"[SKIP] SELL confirm_idx={i} reason=no_entry_candle_after_confirm")
                        continue

                    searching_sl = (last_sh_15m is not None) and (last_sl_15m is None or last_sh_15m > last_sl_15m)
                    if not searching_sl or last_bottom_4h is None or last_sl_4h is None:
                        skipped_setups += 1
                        _log(verbose, logger, f"[SKIP] SELL confirm_idx={i} reason=state_not_valid searching_sl={searching_sl} last_bottom_4h={last_bottom_4h} last_sl_4h={last_sl_4h}")
                        continue

                    entry_row = candles_15m[entry_idx]
                    entry = _to_float(entry_row.get('Open_price'))
                    peak_high = _to_float(candles_15m[ev['extrema_idx']].get('High_price'))
                    stop = peak_high + 5.0
                    risk = stop - entry
                    if risk <= 0:
                        skipped_setups += 1
                        _log(verbose, logger, f"[SKIP] SELL confirm_idx={i} reason=invalid_risk entry={entry} sl={stop}")
                        continue

                    tp1 = _to_float(candles_4h[last_bottom_4h].get('Low_price'))
                    tp2 = entry - (4.0 * risk)
                    tp3 = _to_float(candles_4h[last_sl_4h].get('Low_price'))
                    targets = [tp1, tp2, tp3]

                    min_profit_level = entry - risk
                    if any(tp >= min_profit_level for tp in targets):
                        skipped_setups += 1
                        _log(
                            verbose,
                            logger,
                            f"[SKIP] SELL confirm_idx={i} reason=min_1R_not_met entry={entry} risk={round(risk, 4)} min_profit_level={round(min_profit_level, 4)} tp1={tp1} tp2={tp2} tp3={tp3}"
                        )
                        continue

                    _log(verbose, logger, f"[SETUP] SELL confirm_idx={i} confirm_time={_fmt_ts(row15.get('timestamp'))} entry_idx={entry_idx} entry_time={_fmt_ts(entry_row.get('timestamp'))} entry={entry} sl={stop} tp1={tp1} tp2={tp2} tp3={tp3}")

                    for split_no, tp in enumerate(targets, start=1):
                        if not _target_is_favorable('SELL', entry, tp):
                            skipped_setups += 1
                            _log(verbose, logger, f"[SKIP] SELL confirm_idx={i} split={split_no} reason=invalid_tp_direction entry={entry} tp={tp}")
                            continue

                        order_seq += 1
                        tag = f"ORD-{order_seq}"
                        _log(verbose, logger, f"[ORDER-CREATE] {tag} side=SELL split={split_no} entry={entry} sl={stop} tp={tp}")

                        exit_idx, exit_price, exit_reason, pnl_price = _simulate_split('SELL', entry, stop, tp, candles_15m, entry_idx)
                        qty = (order_notional_usd / entry) if entry > 0 else 0.0
                        if pnl_price is None or exit_idx is None:
                            pnl_usd = None
                            r_multiple = None
                            exit_time = None
                            order_status = 'OPEN'
                            _log(verbose, logger, f"[ORDER-UPDATE] {tag} status=OPEN reason={exit_reason} (no future candle to resolve TP/SL)")
                        else:
                            pnl_usd = pnl_price * qty
                            r_multiple = pnl_price / risk if risk else 0.0
                            exit_time = candles_15m[exit_idx].get('timestamp')
                            order_status = 'CLOSED'
                            _log(verbose, logger, f"[ORDER-UPDATE] {tag} status=CLOSED reason={exit_reason} exit_idx={exit_idx} exit_time={_fmt_ts(exit_time)} exit={exit_price} pnl_price={round(pnl_price, 4)} pnl_usd={round(pnl_usd, 4)} r={round(r_multiple, 4)}")

                        trades.append({
                            'strategy': STRATEGY_PBHL_V1,
                            'order_tag': tag,
                            'mode': 'SELL',
                            'side': 'SELL',
                            'split_no': split_no,
                            'signal_time': row15.get('timestamp'),
                            'signal_index': i,
                            'entry_time': entry_row.get('timestamp'),
                            'entry_index': entry_idx,
                            'entry_price': round(entry, 4),
                            'stop_price': round(stop, 4),
                            'take_profit_price': round(tp, 4),
                            'status': order_status,
                            'exit_time': exit_time,
                            'exit_index': exit_idx,
                            'exit_price': round(exit_price, 4) if exit_price is not None else None,
                            'exit_reason': exit_reason,
                            'order_notional_usd': round(order_notional_usd, 4),
                            'quantity': round(qty, 8),
                            'pnl_price': round(pnl_price, 4) if pnl_price is not None else None,
                            'pnl_usd': round(pnl_usd, 4) if pnl_usd is not None else None,
                            'pnl': round(pnl_usd, 4) if pnl_usd is not None else None,
                            'r_multiple': round(r_multiple, 4) if r_multiple is not None else None,
                            'meta': {
                                'signal_confirmed_type': 'peak',
                                'signal_extrema_idx': ev['extrema_idx'],
                                'mode_source_4h_idx': current_mode_source_4h,
                                'tp1_source_bottom_4h_idx': last_bottom_4h,
                                'tp3_source_sl_4h_idx': last_sl_4h
                            }
                        })

                elif ev['type'] == 'bottom' and current_mode == 'BUY':
                    total_setups += 1

                    entry_idx = i + 1
                    if entry_idx >= len(candles_15m):
                        skipped_setups += 1
                        _log(verbose, logger, f"[SKIP] BUY confirm_idx={i} reason=no_entry_candle_after_confirm")
                        continue

                    searching_sh = (last_sl_15m is not None) and (last_sh_15m is None or last_sl_15m > last_sh_15m)
                    if not searching_sh or last_peak_4h is None or last_sh_4h is None:
                        skipped_setups += 1
                        _log(verbose, logger, f"[SKIP] BUY confirm_idx={i} reason=state_not_valid searching_sh={searching_sh} last_peak_4h={last_peak_4h} last_sh_4h={last_sh_4h}")
                        continue

                    entry_row = candles_15m[entry_idx]
                    entry = _to_float(entry_row.get('Open_price'))
                    bottom_low = _to_float(candles_15m[ev['extrema_idx']].get('Low_price'))
                    stop = bottom_low - 5.0
                    risk = entry - stop
                    if risk <= 0:
                        skipped_setups += 1
                        _log(verbose, logger, f"[SKIP] BUY confirm_idx={i} reason=invalid_risk entry={entry} sl={stop}")
                        continue

                    tp1 = _to_float(candles_4h[last_peak_4h].get('High_price'))
                    tp2 = entry + (4.0 * risk)
                    tp3 = _to_float(candles_4h[last_sh_4h].get('High_price'))
                    targets = [tp1, tp2, tp3]

                    min_profit_level = entry + risk
                    if any(tp <= min_profit_level for tp in targets):
                        skipped_setups += 1
                        _log(
                            verbose,
                            logger,
                            f"[SKIP] BUY confirm_idx={i} reason=min_1R_not_met entry={entry} risk={round(risk, 4)} min_profit_level={round(min_profit_level, 4)} tp1={tp1} tp2={tp2} tp3={tp3}"
                        )
                        continue

                    _log(verbose, logger, f"[SETUP] BUY confirm_idx={i} confirm_time={_fmt_ts(row15.get('timestamp'))} entry_idx={entry_idx} entry_time={_fmt_ts(entry_row.get('timestamp'))} entry={entry} sl={stop} tp1={tp1} tp2={tp2} tp3={tp3}")

                    for split_no, tp in enumerate(targets, start=1):
                        if not _target_is_favorable('BUY', entry, tp):
                            skipped_setups += 1
                            _log(verbose, logger, f"[SKIP] BUY confirm_idx={i} split={split_no} reason=invalid_tp_direction entry={entry} tp={tp}")
                            continue

                        order_seq += 1
                        tag = f"ORD-{order_seq}"
                        _log(verbose, logger, f"[ORDER-CREATE] {tag} side=BUY split={split_no} entry={entry} sl={stop} tp={tp}")

                        exit_idx, exit_price, exit_reason, pnl_price = _simulate_split('BUY', entry, stop, tp, candles_15m, entry_idx)
                        qty = (order_notional_usd / entry) if entry > 0 else 0.0
                        if pnl_price is None or exit_idx is None:
                            pnl_usd = None
                            r_multiple = None
                            exit_time = None
                            order_status = 'OPEN'
                            _log(verbose, logger, f"[ORDER-UPDATE] {tag} status=OPEN reason={exit_reason} (no future candle to resolve TP/SL)")
                        else:
                            pnl_usd = pnl_price * qty
                            r_multiple = pnl_price / risk if risk else 0.0
                            exit_time = candles_15m[exit_idx].get('timestamp')
                            order_status = 'CLOSED'
                            _log(verbose, logger, f"[ORDER-UPDATE] {tag} status=CLOSED reason={exit_reason} exit_idx={exit_idx} exit_time={_fmt_ts(exit_time)} exit={exit_price} pnl_price={round(pnl_price, 4)} pnl_usd={round(pnl_usd, 4)} r={round(r_multiple, 4)}")

                        trades.append({
                            'strategy': STRATEGY_PBHL_V1,
                            'order_tag': tag,
                            'mode': 'BUY',
                            'side': 'BUY',
                            'split_no': split_no,
                            'signal_time': row15.get('timestamp'),
                            'signal_index': i,
                            'entry_time': entry_row.get('timestamp'),
                            'entry_index': entry_idx,
                            'entry_price': round(entry, 4),
                            'stop_price': round(stop, 4),
                            'take_profit_price': round(tp, 4),
                            'status': order_status,
                            'exit_time': exit_time,
                            'exit_index': exit_idx,
                            'exit_price': round(exit_price, 4) if exit_price is not None else None,
                            'exit_reason': exit_reason,
                            'order_notional_usd': round(order_notional_usd, 4),
                            'quantity': round(qty, 8),
                            'pnl_price': round(pnl_price, 4) if pnl_price is not None else None,
                            'pnl_usd': round(pnl_usd, 4) if pnl_usd is not None else None,
                            'pnl': round(pnl_usd, 4) if pnl_usd is not None else None,
                            'r_multiple': round(r_multiple, 4) if r_multiple is not None else None,
                            'meta': {
                                'signal_confirmed_type': 'bottom',
                                'signal_extrema_idx': ev['extrema_idx'],
                                'mode_source_4h_idx': current_mode_source_4h,
                                'tp1_source_peak_4h_idx': last_peak_4h,
                                'tp3_source_sh_4h_idx': last_sh_4h
                            }
                        })

        total_trades = len(trades)
        closed_trades = [t for t in trades if t.get('status') == 'CLOSED' and t.get('pnl_usd') is not None]
        open_trades = [t for t in trades if t.get('status') == 'OPEN']

        win_trades = sum(1 for t in closed_trades if t['pnl_usd'] > 0)
        loss_trades = sum(1 for t in closed_trades if t['pnl_usd'] < 0)
        gross_profit = round(sum(t['pnl_usd'] for t in closed_trades if t['pnl_usd'] > 0), 4)
        gross_loss = round(abs(sum(t['pnl_usd'] for t in closed_trades if t['pnl_usd'] < 0)), 4)
        net_profit = round(gross_profit - gross_loss, 4)
        win_rate = round((win_trades / len(closed_trades)) * 100.0, 2) if closed_trades else 0.0
        profit_factor = round((gross_profit / gross_loss), 4) if gross_loss > 0 else 0.0

        equity = []
        running = 0.0
        for trade in closed_trades:
            running += trade['pnl_usd']
            equity.append(running)
        max_drawdown = round(_max_drawdown(equity), 4)

        max_open_orders, max_open_at_idx = _max_concurrent_open_orders(trades, last_index=len(candles_15m) - 1)
        required_capital_usd = round(max_open_orders * order_notional_usd, 4)
        total_order_notional_usd = round(total_trades * order_notional_usd, 4)
        max_open_at_time = None
        if max_open_at_idx is not None and 0 <= max_open_at_idx < len(candles_15m):
            max_open_at_time = candles_15m[max_open_at_idx].get('timestamp')

        _log(verbose, logger, '[BACKTEST] Completed (strict streaming mode)')
        _log(verbose, logger, f"[BACKTEST] setups={total_setups} skipped={skipped_setups} trades={total_trades} win_rate={win_rate}% net={net_profit} drawdown={max_drawdown} max_open_orders={max_open_orders} required_capital_usd={required_capital_usd}")

        return {
            'summary': {
                'strategy': STRATEGY_PBHL_V1,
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
            'trades': trades,
            'meta': {
                'count_4h': len(candles_4h),
                'count_15m': len(candles_15m),
                'count_4h_peak': len(idx_4h['peak']),
                'count_4h_bottom': len(idx_4h['bottom']),
                'count_4h_sh': len(idx_4h['sh']),
                'count_4h_sl': len(idx_4h['sl']),
                'count_15m_peak': len(idx_15m['peak']),
                'count_15m_bottom': len(idx_15m['bottom']),
                'count_15m_sh': len(idx_15m['sh']),
                'count_15m_sl': len(idx_15m['sl']),
                'detected_with_streaming_extrema': True,
                'strict_no_lookahead': True,
                'verbose_logs_enabled': bool(verbose),
                'order_notional_usd': round(order_notional_usd, 4),
                'max_open_orders_at_index': max_open_at_idx,
                'max_open_orders_at_time': max_open_at_time,
                'execution_rule': 'Entry at OPEN of the next 15m candle after confirmation; TP/SL checking starts from that entry candle.',
                'split_rules': {
                    'split_1': 'TP1 uses 4h opposite swing (SELL: Bottom.Low, BUY: Peak.High).',
                    'split_2': 'TP2 = entry +/- 4R from entry (entry - 4R for SELL, entry + 4R for BUY).',
                    'split_3': 'TP3 uses 4h structure anchor (SELL: SL.Low, BUY: SH.High).',
                    'min_rr_filter': 'Setup is skipped unless all TP targets satisfy at least 1R profit (SELL: TP < entry - R, BUY: TP > entry + R).'
                }
            }
        }

    except Exception:
        _log(True, logger, '[BACKTEST-ERROR] Exception in run_pbhl_version1_backtest')
        _log(True, logger, traceback.format_exc())
        raise


def run_fvg_sh_sl_version_01_backtest(data_4h, data_15m, verbose=True, logger=None, order_notional_usd=DEFAULT_ORDER_NOTIONAL_USD):
    """FVG + SH/SL strategy (streaming, no lookahead).

    - Detect SH/SL/Peak/Bottom on 15m stream.
    - Build FVG zone from the candle immediately after SH/SL extrema candle.
    - Track whether FVG zone is filled while streaming candles.
    - SELL trigger: after a new SL, price retests last SH with unfilled SH-FVG zone.
    - BUY trigger: after a new SH, price retests last SL with unfilled SL-FVG zone.
    """
    try:
        order_notional_usd = _to_float(order_notional_usd)
        if order_notional_usd <= 0:
            order_notional_usd = DEFAULT_ORDER_NOTIONAL_USD

        if not data_15m:
            _log(verbose, logger, '[BACKTEST-FVG] Missing 15m data. Return empty result.')
            return {
                'summary': {
                    'strategy': STRATEGY_FVG_SH_SL_V01,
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
                    'detected_with_streaming_extrema': True,
                    'order_notional_usd': round(order_notional_usd, 4)
                }
            }

        candles_4h = sorted(data_4h or [], key=lambda x: _to_dt(x.get('timestamp')) or datetime.min)
        candles_15m = sorted(data_15m, key=lambda x: _to_dt(x.get('timestamp')) or datetime.min)
        events_15m, idx_15m = _stream_extrema_events(candles_15m)

        events_by_confirm_idx = {}
        for ev in events_15m:
            events_by_confirm_idx.setdefault(ev['confirm_idx'], []).append(ev)

        def _idx_time(idx):
            if idx is None or idx < 0 or idx >= len(candles_15m):
                return 'N/A'
            return _fmt_ts(candles_15m[idx].get('timestamp'))

        def _build_zone(extrema_idx, confirm_idx, event_type):
            middle_idx = extrema_idx + 1
            third_idx = extrema_idx + 2
            if third_idx >= len(candles_15m):
                return None

            first_low = _to_float(candles_15m[extrema_idx].get('Low_price'))
            first_high = _to_float(candles_15m[extrema_idx].get('High_price'))
            third_low = _to_float(candles_15m[third_idx].get('Low_price'))
            third_high = _to_float(candles_15m[third_idx].get('High_price'))

            if event_type == 'sh':
                # Bearish 3-candle FVG at SH(i): low(i) - high(i+2) > 0
                gap = first_low - third_high
                if gap <= 0:
                    return None
                zone_low = third_high
                zone_high = first_low
            elif event_type == 'sl':
                # Bullish 3-candle FVG at SL(i): low(i+2) - high(i) > 0
                gap = third_low - first_high
                if gap <= 0:
                    return None
                zone_low = first_high
                zone_high = third_low
            else:
                return None

            if zone_high <= zone_low:
                return None

            filled = False
            for p in range(third_idx + 1, confirm_idx + 1):
                hi = _to_float(candles_15m[p].get('High_price'))
                lo = _to_float(candles_15m[p].get('Low_price'))
                if hi >= zone_high and lo <= zone_low:
                    filled = True
                    break

            return {
                'fvg_idx': middle_idx,
                'fvg_extrema_idx': extrema_idx,
                'fvg_third_idx': third_idx,
                'fvg_type': event_type,
                'low': zone_low,
                'high': zone_high,
                'gap_size': round(zone_high - zone_low, 4),
                'filled': filled
            }

        last_sh = None
        last_sl = None
        order_seq = 0
        total_setups = 0
        skipped_setups = 0
        trades = []

        used_sell_keys = set()
        used_buy_keys = set()

        for i, row in enumerate(candles_15m):
            hi = _to_float(row.get('High_price'))
            lo = _to_float(row.get('Low_price'))

            events_now = events_by_confirm_idx.get(i, [])
            for ev in events_now:
                ex_idx = ev['extrema_idx']
                ex_row = candles_15m[ex_idx]

                if ev['type'] == 'sh':
                    zone = _build_zone(ex_idx, i, 'sh')
                    last_sh = {
                        'extrema_idx': ex_idx,
                        'confirm_idx': i,
                        'high': _to_float(ex_row.get('High_price')),
                        'low': _to_float(ex_row.get('Low_price')),
                        'zone': zone
                    }
                    _log(verbose, logger, f"[15M-SH] extrema_idx={ex_idx} extrema_time={_idx_time(ex_idx)} confirm_idx={i} confirm_time={_idx_time(i)} high={last_sh['high']} low={last_sh['low']} zone={zone}")
                    if zone and zone.get('filled'):
                        _log(verbose, logger, f"[FVG-INVALID] SH-linked FVG already filled before/at confirm extrema_idx={ex_idx} extrema_time={_idx_time(ex_idx)} confirm_idx={i} confirm_time={_idx_time(i)} fvg_mid_idx={zone.get('fvg_idx')} fvg_mid_time={_idx_time(zone.get('fvg_idx'))} fvg_third_idx={zone.get('fvg_third_idx')} fvg_third_time={_idx_time(zone.get('fvg_third_idx'))}. Setup using this zone will be skipped.")

                elif ev['type'] == 'sl':
                    zone = _build_zone(ex_idx, i, 'sl')
                    last_sl = {
                        'extrema_idx': ex_idx,
                        'confirm_idx': i,
                        'high': _to_float(ex_row.get('High_price')),
                        'low': _to_float(ex_row.get('Low_price')),
                        'zone': zone
                    }
                    _log(verbose, logger, f"[15M-SL] extrema_idx={ex_idx} extrema_time={_idx_time(ex_idx)} confirm_idx={i} confirm_time={_idx_time(i)} high={last_sl['high']} low={last_sl['low']} zone={zone}")
                    if zone and zone.get('filled'):
                        _log(verbose, logger, f"[FVG-INVALID] SL-linked FVG already filled before/at confirm extrema_idx={ex_idx} extrema_time={_idx_time(ex_idx)} confirm_idx={i} confirm_time={_idx_time(i)} fvg_mid_idx={zone.get('fvg_idx')} fvg_mid_time={_idx_time(zone.get('fvg_idx'))} fvg_third_idx={zone.get('fvg_third_idx')} fvg_third_time={_idx_time(zone.get('fvg_third_idx'))}. Setup using this zone will be skipped.")

            # SELL setup: from new SL retest last SH with unfilled SH-zone.
            if last_sh and last_sl and last_sl['confirm_idx'] > last_sh['confirm_idx']:
                z = last_sh.get('zone')
                if z and not z.get('filled'):
                    # Trigger on first retest of SH-linked FVG zone.
                    touch_sh = (hi >= z['low'] and lo <= z['high'])
                    setup_key = (last_sh['confirm_idx'], last_sl['confirm_idx'])
                    if touch_sh and setup_key not in used_sell_keys:
                        total_setups += 1
                        _log(verbose, logger, f"[FVG-TOUCH] SELL idx={i} time={_idx_time(i)} zone_low={z['low']} zone_high={z['high']} sh_idx={last_sh['extrema_idx']} sl_idx={last_sl['extrema_idx']}")

                        tp = last_sl['high']
                        stop = last_sh['high'] + 1.0
                        entry_candidates = [
                            z['low'],
                            z['high'],
                            (z['low'] + last_sh['high']) / 2.0
                        ]

                        if any(not _target_is_favorable('SELL', e, tp) for e in entry_candidates):
                            skipped_setups += 1
                            used_sell_keys.add(setup_key)
                            _log(verbose, logger, f"[SKIP] FVG-SELL confirm_idx={i} confirm_time={_idx_time(i)} reason=invalid_tp_direction entries={entry_candidates} tp={tp}")
                        else:
                            avg_rr = _avg_rr_for_targets('SELL', entry_candidates, stop, tp)
                            if avg_rr is None or avg_rr <= 2.0:
                                skipped_setups += 1
                                used_sell_keys.add(setup_key)
                                _log(verbose, logger, f"[SKIP] FVG-SELL confirm_idx={i} confirm_time={_idx_time(i)} reason=avg_rr_not_gt_2 avg_rr={avg_rr} entries={entry_candidates} stop={stop} tp={tp}")
                            else:
                                used_sell_keys.add(setup_key)
                                for split_no, entry in enumerate(entry_candidates, start=1):
                                    risk = stop - entry
                                    if risk <= 0:
                                        skipped_setups += 1
                                        _log(verbose, logger, f"[SKIP] FVG-SELL confirm_idx={i} confirm_time={_idx_time(i)} split={split_no} reason=invalid_risk entry={entry} stop={stop}")
                                        continue

                                    order_seq += 1
                                    tag = f"ORD-{order_seq}"
                                    _log(verbose, logger, f"[ORDER-CREATE] {tag} strategy=FVG_SH_SL_V01 side=SELL split={split_no} signal_idx={i} signal_time={_idx_time(i)} entry={entry} sl={stop} tp={tp} avg_rr={round(avg_rr, 4)}")

                                    exit_idx, exit_price, exit_reason, pnl_price = _simulate_split('SELL', entry, stop, tp, candles_15m, i + 1)
                                    qty = (order_notional_usd / entry) if entry > 0 else 0.0

                                    if pnl_price is None or exit_idx is None:
                                        pnl_usd = None
                                        r_multiple = None
                                        exit_time = None
                                        order_status = 'OPEN'
                                        _log(verbose, logger, f"[ORDER-UPDATE] {tag} status=OPEN reason={exit_reason} (no future candle to resolve TP/SL)")
                                    else:
                                        pnl_usd = pnl_price * qty
                                        r_multiple = pnl_price / risk if risk else 0.0
                                        exit_time = candles_15m[exit_idx].get('timestamp')
                                        order_status = 'CLOSED'
                                        _log(verbose, logger, f"[ORDER-UPDATE] {tag} status=CLOSED reason={exit_reason} exit_idx={exit_idx} exit_time={_fmt_ts(exit_time)} exit={exit_price} pnl_price={round(pnl_price, 4)} pnl_usd={round(pnl_usd, 4)} r={round(r_multiple, 4)}")

                                    trades.append({
                                        'strategy': STRATEGY_FVG_SH_SL_V01,
                                        'order_tag': tag,
                                        'mode': 'SELL',
                                        'side': 'SELL',
                                        'split_no': split_no,
                                        'signal_time': row.get('timestamp'),
                                        'signal_index': i,
                                        'entry_time': row.get('timestamp'),
                                        'entry_index': i,
                                        'entry_price': round(entry, 4),
                                        'stop_price': round(stop, 4),
                                        'take_profit_price': round(tp, 4),
                                        'status': order_status,
                                        'exit_time': exit_time,
                                        'exit_index': exit_idx,
                                        'exit_price': round(exit_price, 4) if exit_price is not None else None,
                                        'exit_reason': exit_reason,
                                        'order_notional_usd': round(order_notional_usd, 4),
                                        'quantity': round(qty, 8),
                                        'pnl_price': round(pnl_price, 4) if pnl_price is not None else None,
                                        'pnl_usd': round(pnl_usd, 4) if pnl_usd is not None else None,
                                        'pnl': round(pnl_usd, 4) if pnl_usd is not None else None,
                                        'r_multiple': round(r_multiple, 4) if r_multiple is not None else None,
                                        'meta': {
                                            'avg_rr_setup': round(avg_rr, 4),
                                            'sh_confirm_idx': last_sh['confirm_idx'],
                                            'sl_confirm_idx': last_sl['confirm_idx'],
                                            'fvg_low': z['low'],
                                            'fvg_high': z['high'],
                                            'entry_formula': 'E1=LowFVG,E2=HighFVG,E3=Avg(LowFVG,HighSH)',
                                            'tp_formula': 'TP=HighSL',
                                            'sl_formula': 'SL=HighSH+1'
                                        }
                                    })

            # BUY setup: from new SH retest last SL with unfilled SL-zone.
            if last_sh and last_sl and last_sh['confirm_idx'] > last_sl['confirm_idx']:
                z = last_sl.get('zone')
                if z and not z.get('filled'):
                    # Trigger on first retest of SL-linked FVG zone.
                    touch_sl = (hi >= z['low'] and lo <= z['high'])
                    setup_key = (last_sl['confirm_idx'], last_sh['confirm_idx'])
                    if touch_sl and setup_key not in used_buy_keys:
                        total_setups += 1
                        _log(verbose, logger, f"[FVG-TOUCH] BUY idx={i} time={_idx_time(i)} zone_low={z['low']} zone_high={z['high']} sl_idx={last_sl['extrema_idx']} sh_idx={last_sh['extrema_idx']}")

                        tp = last_sh['low']
                        stop = last_sl['low'] - 1.0
                        entry_candidates = [
                            z['high'],
                            z['low'],
                            (z['high'] + last_sl['low']) / 2.0
                        ]

                        if any(not _target_is_favorable('BUY', e, tp) for e in entry_candidates):
                            skipped_setups += 1
                            used_buy_keys.add(setup_key)
                            _log(verbose, logger, f"[SKIP] FVG-BUY confirm_idx={i} confirm_time={_idx_time(i)} reason=invalid_tp_direction entries={entry_candidates} tp={tp}")
                        else:
                            avg_rr = _avg_rr_for_targets('BUY', entry_candidates, stop, tp)
                            if avg_rr is None or avg_rr <= 2.0:
                                skipped_setups += 1
                                used_buy_keys.add(setup_key)
                                _log(verbose, logger, f"[SKIP] FVG-BUY confirm_idx={i} confirm_time={_idx_time(i)} reason=avg_rr_not_gt_2 avg_rr={avg_rr} entries={entry_candidates} stop={stop} tp={tp}")
                            else:
                                used_buy_keys.add(setup_key)
                                for split_no, entry in enumerate(entry_candidates, start=1):
                                    risk = entry - stop
                                    if risk <= 0:
                                        skipped_setups += 1
                                        _log(verbose, logger, f"[SKIP] FVG-BUY confirm_idx={i} confirm_time={_idx_time(i)} split={split_no} reason=invalid_risk entry={entry} stop={stop}")
                                        continue

                                    order_seq += 1
                                    tag = f"ORD-{order_seq}"
                                    _log(verbose, logger, f"[ORDER-CREATE] {tag} strategy=FVG_SH_SL_V01 side=BUY split={split_no} signal_idx={i} signal_time={_idx_time(i)} entry={entry} sl={stop} tp={tp} avg_rr={round(avg_rr, 4)}")

                                    exit_idx, exit_price, exit_reason, pnl_price = _simulate_split('BUY', entry, stop, tp, candles_15m, i + 1)
                                    qty = (order_notional_usd / entry) if entry > 0 else 0.0

                                    if pnl_price is None or exit_idx is None:
                                        pnl_usd = None
                                        r_multiple = None
                                        exit_time = None
                                        order_status = 'OPEN'
                                        _log(verbose, logger, f"[ORDER-UPDATE] {tag} status=OPEN reason={exit_reason} (no future candle to resolve TP/SL)")
                                    else:
                                        pnl_usd = pnl_price * qty
                                        r_multiple = pnl_price / risk if risk else 0.0
                                        exit_time = candles_15m[exit_idx].get('timestamp')
                                        order_status = 'CLOSED'
                                        _log(verbose, logger, f"[ORDER-UPDATE] {tag} status=CLOSED reason={exit_reason} exit_idx={exit_idx} exit_time={_fmt_ts(exit_time)} exit={exit_price} pnl_price={round(pnl_price, 4)} pnl_usd={round(pnl_usd, 4)} r={round(r_multiple, 4)}")

                                    trades.append({
                                        'strategy': STRATEGY_FVG_SH_SL_V01,
                                        'order_tag': tag,
                                        'mode': 'BUY',
                                        'side': 'BUY',
                                        'split_no': split_no,
                                        'signal_time': row.get('timestamp'),
                                        'signal_index': i,
                                        'entry_time': row.get('timestamp'),
                                        'entry_index': i,
                                        'entry_price': round(entry, 4),
                                        'stop_price': round(stop, 4),
                                        'take_profit_price': round(tp, 4),
                                        'status': order_status,
                                        'exit_time': exit_time,
                                        'exit_index': exit_idx,
                                        'exit_price': round(exit_price, 4) if exit_price is not None else None,
                                        'exit_reason': exit_reason,
                                        'order_notional_usd': round(order_notional_usd, 4),
                                        'quantity': round(qty, 8),
                                        'pnl_price': round(pnl_price, 4) if pnl_price is not None else None,
                                        'pnl_usd': round(pnl_usd, 4) if pnl_usd is not None else None,
                                        'pnl': round(pnl_usd, 4) if pnl_usd is not None else None,
                                        'r_multiple': round(r_multiple, 4) if r_multiple is not None else None,
                                        'meta': {
                                            'avg_rr_setup': round(avg_rr, 4),
                                            'sh_confirm_idx': last_sh['confirm_idx'],
                                            'sl_confirm_idx': last_sl['confirm_idx'],
                                            'fvg_low': z['low'],
                                            'fvg_high': z['high'],
                                            'entry_formula': 'E1=HighFVG,E2=LowFVG,E3=Avg(HighFVG,LowSL)',
                                            'tp_formula': 'TP=LowSH',
                                            'sl_formula': 'SL=LowSL-1'
                                        }
                                    })

            # Update zone fill status after setup evaluation so the same retest candle
            # can still trigger entries before zone is marked as consumed.
            if last_sh and last_sh['zone'] and not last_sh['zone']['filled']:
                z = last_sh['zone']
                if hi >= z['high'] and lo <= z['low']:
                    z['filled'] = True
                    _log(verbose, logger, f"[FVG-FILL] SH zone filled at idx={i} time={_fmt_ts(row.get('timestamp'))}")
            if last_sl and last_sl['zone'] and not last_sl['zone']['filled']:
                z = last_sl['zone']
                if hi >= z['high'] and lo <= z['low']:
                    z['filled'] = True
                    _log(verbose, logger, f"[FVG-FILL] SL zone filled at idx={i} time={_fmt_ts(row.get('timestamp'))}")

        total_trades = len(trades)
        closed_trades = [t for t in trades if t.get('status') == 'CLOSED' and t.get('pnl_usd') is not None]
        open_trades = [t for t in trades if t.get('status') == 'OPEN']

        win_trades = sum(1 for t in closed_trades if t['pnl_usd'] > 0)
        loss_trades = sum(1 for t in closed_trades if t['pnl_usd'] < 0)
        gross_profit = round(sum(t['pnl_usd'] for t in closed_trades if t['pnl_usd'] > 0), 4)
        gross_loss = round(abs(sum(t['pnl_usd'] for t in closed_trades if t['pnl_usd'] < 0)), 4)
        net_profit = round(gross_profit - gross_loss, 4)
        win_rate = round((win_trades / len(closed_trades)) * 100.0, 2) if closed_trades else 0.0
        profit_factor = round((gross_profit / gross_loss), 4) if gross_loss > 0 else 0.0

        equity = []
        running = 0.0
        for trade in closed_trades:
            running += trade['pnl_usd']
            equity.append(running)
        max_drawdown = round(_max_drawdown(equity), 4)

        max_open_orders, max_open_at_idx = _max_concurrent_open_orders(trades, last_index=len(candles_15m) - 1)
        required_capital_usd = round(max_open_orders * order_notional_usd, 4)
        total_order_notional_usd = round(total_trades * order_notional_usd, 4)

        max_open_at_time = None
        if max_open_at_idx is not None and 0 <= max_open_at_idx < len(candles_15m):
            max_open_at_time = candles_15m[max_open_at_idx].get('timestamp')

        return {
            'summary': {
                'strategy': STRATEGY_FVG_SH_SL_V01,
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
                'mode_switches': 0,
                'order_notional_usd': round(order_notional_usd, 4),
                'max_concurrent_open_orders': max_open_orders,
                'required_capital_usd': required_capital_usd,
                'total_order_notional_usd': total_order_notional_usd
            },
            'trades': trades,
            'meta': {
                'count_4h': len(candles_4h),
                'count_15m': len(candles_15m),
                'count_15m_peak': len(idx_15m['peak']),
                'count_15m_bottom': len(idx_15m['bottom']),
                'count_15m_sh': len(idx_15m['sh']),
                'count_15m_sl': len(idx_15m['sl']),
                'detected_with_streaming_extrema': True,
                'strict_no_lookahead': True,
                'verbose_logs_enabled': bool(verbose),
                'order_notional_usd': round(order_notional_usd, 4),
                'max_open_orders_at_index': max_open_at_idx,
                'max_open_orders_at_time': max_open_at_time,
                'execution_rule': 'Sell after SL->retest SH with unfilled SH-FVG; Buy after SH->retest SL with unfilled SL-FVG.',
                'split_rules': {
                    'fvg_definition': '3-candle FVG around SH/SL candle i: SH uses low(i)-high(i+2)>0, SL uses low(i+2)-high(i)>0; candle i+1 is the FVG middle candle.',
                    'sell': 'Entries=[LowFVG, HighFVG, Avg(LowFVG,HighSH)], SL=HighSH+1, TP=HighSL',
                    'buy': 'Entries=[HighFVG, LowFVG, Avg(HighFVG,LowSL)], SL=LowSL-1, TP=LowSH',
                    'avg_rr_filter': 'Average R:R across 3 entries must be > 2.0'
                }
            }
        }

    except Exception:
        _log(True, logger, '[BACKTEST-ERROR] Exception in run_fvg_sh_sl_version_01_backtest')
        _log(True, logger, traceback.format_exc())
        raise
