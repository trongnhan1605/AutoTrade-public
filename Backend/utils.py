"""Utility helpers used by the backend."""
from datetime import datetime, timedelta
import os
from env_loader import load_autotrade_env
load_autotrade_env()
import logging
from config import EXPANSION_RATIO, STRUCTURE_BREAK_ONLY
from utils.time_utils import format_hcm_iso, parse_datetime

def _to_float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0

def _format_ts_value(value):
    if isinstance(value, (datetime, str)) and parse_datetime(value) is not None:
        return format_hcm_iso(value)
    return value

def _get_ts(data, idx):
    if idx is None or idx < 0 or idx >= len(data):
        return None
    row = data[idx]
    raw = row.get('timestamp') or row.get('Open_time') or row.get('Open_time_ms')
    return _format_ts_value(raw)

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


def _structure_range_pass(range1, range2, expansion_ratio):
    if STRUCTURE_BREAK_ONLY:
        return True
    return range1 >= expansion_ratio * range2

def find_extrema_streaming_detailed(data, expansion_ratio=None):
    if expansion_ratio is None:
        expansion_ratio = EXPANSION_RATIO
    if not data:
        return {'peaks': [], 'bottoms': [], 'sh': [], 'sl': []}

    highs = [_to_float(item.get('High_price', 0)) for item in data]
    lows = [_to_float(item.get('Low_price', 0)) for item in data]
    closes = [_to_float(item.get('Close_price', 0)) for item in data]

    peaks = []
    bottoms = []
    sh = []
    sl = []

    def _close_ts(idx):
        if idx is None or idx < 0 or idx >= len(data):
            return None
        close_time = data[idx].get('Close_time')
        if close_time:
            return close_time
        return _get_ts(data, idx + 1) if idx + 1 < len(data) else None

    def _record(kind, idx, confirmed_at_idx, price, confirmed_by, extra=None):
        usable_at_idx = confirmed_at_idx + 1 if confirmed_at_idx + 1 < len(data) else None
        usable_at_time = _close_ts(confirmed_at_idx)
        payload = {
            'type': kind,
            'idx': idx,
            'time': _get_ts(data, idx),
            'price': price,
            'confirmed_at_idx': confirmed_at_idx,
            'confirmed_candle_open_time': _get_ts(data, confirmed_at_idx),
            'confirmed_at_time': usable_at_time,
            'usable_at_idx': usable_at_idx,
            'usable_at_time': usable_at_time,
            'confirmed_by': confirmed_by,
        }
        if extra:
            payload.update(extra)
        return payload

    STATE_SWING_SEARCH_PEAK = 0
    STATE_SWING_SEARCH_BOTTOM = 1
    STATE_STRUCT_SEARCH_SH = 0
    STATE_STRUCT_SEARCH_SL = 1

    swing_state = STATE_SWING_SEARCH_PEAK
    struct_state = STATE_STRUCT_SEARCH_SH

    candidate_swing = 0
    last_peak = None
    last_bottom = None

    candidate_SH = None
    candidate_SL = None
    last_SH = None
    last_SL = None

    flag_lower_high = False
    flag_higher_low = False
    flag_break_swing = False

    for i in range(len(data)):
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
                    peaks.append(_record(
                        'Peak',
                        last_peak,
                        i,
                        highs[last_peak],
                        'close_below_candidate_low',
                        {'confirm_close': close, 'candidate_low': lows[last_peak]},
                    ))
                    print(f"[EXTREMA] Peak confirm idx={last_peak} time={_get_ts(data, last_peak)} H={highs[last_peak]:.2f}")
                    swing_state = STATE_SWING_SEARCH_BOTTOM
                    candidate_swing = _min_index(lows, last_peak, i)
                    swing_confirmed_peak = True
            else:
                if low < lows[candidate_swing]:
                    candidate_swing = i
                elif close > highs[candidate_swing]:
                    last_bottom = candidate_swing
                    bottoms.append(_record(
                        'Bottom',
                        last_bottom,
                        i,
                        lows[last_bottom],
                        'close_above_candidate_high',
                        {'confirm_close': close, 'candidate_high': highs[last_bottom]},
                    ))
                    print(f"[EXTREMA] Bottom confirm idx={last_bottom} time={_get_ts(data, last_bottom)} L={lows[last_bottom]:.2f}")
                    swing_state = STATE_SWING_SEARCH_PEAK
                    candidate_swing = _max_index(highs, last_bottom, i)
                    swing_confirmed_bottom = True

        if struct_state == STATE_STRUCT_SEARCH_SH and last_peak is not None:
            if candidate_SH is None:
                candidate_SH = last_SL if last_SL is not None else last_peak
                flag_lower_high = False
                flag_break_swing = False
            elif high > highs[candidate_SH]:
                candidate_SH = i
                flag_lower_high = False
                flag_break_swing = False

            if swing_confirmed_peak:
                if highs[last_peak] > highs[candidate_SH]:
                    candidate_SH = last_peak
                    flag_lower_high = False
                    flag_break_swing = False
                elif highs[last_peak] < highs[candidate_SH]:
                    flag_lower_high = True

            if last_bottom is not None and close < lows[last_bottom]:
                flag_break_swing = True

            cond3 = True
            range1 = None
            range2 = None
            if flag_break_swing and last_SL is not None:
                # Lần 2+: check range vs SL trước
                range1 = abs(highs[candidate_SH] - low)
                range2 = abs(highs[candidate_SH] - lows[last_SL])
                cond3 = _structure_range_pass(range1, range2, expansion_ratio)
            # Lần đầu tiên (last_SL is None): cond3 = True (tự động accept Peak làm SH)

            if flag_break_swing and cond3:
                last_SH = candidate_SH
                sh.append(_record(
                    'SH',
                    last_SH,
                    i,
                    highs[last_SH],
                    'close_below_last_bottom',
                    {
                        'confirm_close': close,
                        'last_bottom_idx': last_bottom,
                        'last_bottom_price': lows[last_bottom] if last_bottom is not None else None,
                        'range1': range1,
                        'range2': range2,
                    },
                ))
                print(
                    f"[EXTREMA] SH confirm idx={last_SH} time={_get_ts(data, last_SH)} "
                    f"close_low={low} cand_high={highs[last_SH]} range1={range1} range2={range2} "
                    f"break={flag_break_swing} cond3={cond3}"
                )
                struct_state = STATE_STRUCT_SEARCH_SL
                candidate_SL = _min_index(lows, last_SH, i)
                flag_lower_high = False
                flag_break_swing = False
                flag_higher_low = False

        elif struct_state == STATE_STRUCT_SEARCH_SL and last_bottom is not None:
            if candidate_SL is None:
                candidate_SL = last_SH if last_SH is not None else last_bottom
                flag_higher_low = False
                flag_break_swing = False
            elif low < lows[candidate_SL]:
                candidate_SL = i
                flag_higher_low = False
                flag_break_swing = False

            if swing_confirmed_bottom:
                if lows[last_bottom] < lows[candidate_SL]:
                    candidate_SL = last_bottom
                    flag_higher_low = False
                    flag_break_swing = False
                elif lows[last_bottom] > lows[candidate_SL]:
                    flag_higher_low = True

            if last_peak is not None and close > highs[last_peak]:
                flag_break_swing = True

            cond3 = True
            range1 = None
            range2 = None
            if flag_break_swing and last_SH is not None:
                # Lần 2+: check range vs SH trước
                range1 = abs(high - lows[candidate_SL])
                range2 = abs(highs[last_SH] - lows[candidate_SL])
                cond3 = _structure_range_pass(range1, range2, expansion_ratio)
            # Lần đầu tiên (last_SH is None): cond3 = True (tự động accept Bottom làm SL)
            if swing_confirmed_bottom:
                print(
                    f"[EXTREMA] SL check on bottom idx={last_bottom} time={_get_ts(data, last_bottom)} "
                    f"cand_idx={candidate_SL} cand_low={lows[candidate_SL]} last_SH={last_SH} "
                    f"last_SL={last_SL} break={flag_break_swing} cond3={cond3} "
                    f"range1={range1} range2={range2} close_high={high}"
                )

            if flag_break_swing and cond3:
                last_SL = candidate_SL
                sl.append(_record(
                    'SL',
                    last_SL,
                    i,
                    lows[last_SL],
                    'close_above_last_peak',
                    {
                        'confirm_close': close,
                        'last_peak_idx': last_peak,
                        'last_peak_price': highs[last_peak] if last_peak is not None else None,
                        'range1': range1,
                        'range2': range2,
                    },
                ))
                print(
                    f"[EXTREMA] SL confirm idx={last_SL} time={_get_ts(data, last_SL)} "
                    f"close_high={high} cand_low={lows[last_SL]} range1={range1} range2={range2} "
                    f"break={flag_break_swing} cond3={cond3}"
                )
                struct_state = STATE_STRUCT_SEARCH_SH
                candidate_SH = _max_index(highs, last_SL, i)
                flag_higher_low = False
                flag_break_swing = False
                flag_lower_high = False

    return {'peaks': peaks, 'bottoms': bottoms, 'sh': sh, 'sl': sl}

def find_extrema_streaming(data, expansion_ratio=None):
    detailed = find_extrema_streaming_detailed(data, expansion_ratio=expansion_ratio)
    return (
        [item['idx'] for item in detailed['peaks']],
        [item['idx'] for item in detailed['bottoms']],
        [item['idx'] for item in detailed['sh']],
        [item['idx'] for item in detailed['sl']],
    )


def _close_ts(data, idx):
    if idx is None or idx < 0 or idx >= len(data):
        return None
    close_time = data[idx].get('Close_time')
    if close_time:
        return close_time
    return _get_ts(data, idx + 1) if idx + 1 < len(data) else None


def _extrema_record(data, kind, idx, confirmed_at_idx, price, confirmed_by, extra=None):
    usable_at_idx = confirmed_at_idx + 1 if confirmed_at_idx + 1 < len(data) else None
    usable_at_time = _close_ts(data, confirmed_at_idx)
    payload = {
        'type': kind,
        'idx': idx,
        'time': _get_ts(data, idx),
        'price': price,
        'confirmed_at_idx': confirmed_at_idx,
        'confirmed_candle_open_time': _get_ts(data, confirmed_at_idx),
        'confirmed_at_time': usable_at_time,
        'usable_at_idx': usable_at_idx,
        'usable_at_time': usable_at_time,
        'confirmed_by': confirmed_by,
    }
    if extra:
        payload.update(extra)
    return payload


def derive_sh_sl_from_peaks_bottoms(data, peaks, bottoms):
    highs = [_to_float(item.get('High_price', 0)) for item in data]
    lows = [_to_float(item.get('Low_price', 0)) for item in data]
    closes = [_to_float(item.get('Close_price', 0)) for item in data]

    events = []
    for item in peaks:
        events.append({**item, '_kind': 'peak'})
    for item in bottoms:
        events.append({**item, '_kind': 'bottom'})
    events.sort(key=lambda item: (item.get('confirmed_at_idx') if item.get('confirmed_at_idx') is not None else item['idx'], item['idx']))

    sh = []
    sl = []
    last_peak = None
    last_bottom = None
    last_sh = None
    last_sl = None
    struct_state = 'search_sh'
    candidate_sh = None
    candidate_sl = None

    def _confirm_idx(item):
        value = item.get('confirmed_at_idx')
        return item['idx'] if value is None else value

    for item in events:
        idx = item['idx']
        confirm_idx = _confirm_idx(item)
        if item['_kind'] == 'peak':
            last_peak = idx
            if struct_state == 'search_sh':
                if candidate_sh is None or highs[idx] >= highs[candidate_sh]:
                    candidate_sh = idx
                if last_bottom is not None:
                    for break_idx in range(confirm_idx, len(data)):
                        if closes[break_idx] < lows[last_bottom]:
                            last_sh = candidate_sh
                            sh.append(_extrema_record(
                                data,
                                'SH',
                                last_sh,
                                break_idx,
                                highs[last_sh],
                                'derived_close_below_last_bottom',
                                {'last_bottom_idx': last_bottom},
                            ))
                            struct_state = 'search_sl'
                            candidate_sl = last_bottom
                            break
        else:
            last_bottom = idx
            if struct_state == 'search_sl':
                if candidate_sl is None or lows[idx] <= lows[candidate_sl]:
                    candidate_sl = idx
                if last_peak is not None:
                    for break_idx in range(confirm_idx, len(data)):
                        if closes[break_idx] > highs[last_peak]:
                            last_sl = candidate_sl
                            sl.append(_extrema_record(
                                data,
                                'SL',
                                last_sl,
                                break_idx,
                                lows[last_sl],
                                'derived_close_above_last_peak',
                                {'last_peak_idx': last_peak},
                            ))
                            struct_state = 'search_sh'
                            candidate_sh = last_peak
                            break

        if last_sh is not None and struct_state == 'search_sl' and candidate_sl is None:
            candidate_sl = last_bottom
        if last_sl is not None and struct_state == 'search_sh' and candidate_sh is None:
            candidate_sh = last_peak

    return sh, sl


def detect_fractal_extrema_detailed(data, lookback=2):
    if not data:
        return {'peaks': [], 'bottoms': [], 'sh': [], 'sl': []}
    lookback = max(1, int(lookback or 2))
    highs = [_to_float(item.get('High_price', 0)) for item in data]
    lows = [_to_float(item.get('Low_price', 0)) for item in data]
    peaks = []
    bottoms = []

    for idx in range(lookback, len(data) - lookback):
        left = range(idx - lookback, idx)
        right = range(idx + 1, idx + lookback + 1)
        if all(highs[idx] > highs[j] for j in left) and all(highs[idx] > highs[j] for j in right):
            peaks.append(_extrema_record(
                data,
                'Peak',
                idx,
                idx + lookback,
                highs[idx],
                'fractal_right_lookback',
                {'lookback': lookback},
            ))
        if all(lows[idx] < lows[j] for j in left) and all(lows[idx] < lows[j] for j in right):
            bottoms.append(_extrema_record(
                data,
                'Bottom',
                idx,
                idx + lookback,
                lows[idx],
                'fractal_right_lookback',
                {'lookback': lookback},
            ))

    sh, sl = derive_sh_sl_from_peaks_bottoms(data, peaks, bottoms)
    return {'peaks': peaks, 'bottoms': bottoms, 'sh': sh, 'sl': sl}


def _average_true_range_at(data, idx, period=14):
    if idx <= 0:
        return 0.0
    start = max(1, idx - period + 1)
    total = 0.0
    count = 0
    for i in range(start, idx + 1):
        high = _to_float(data[i].get('High_price', 0))
        low = _to_float(data[i].get('Low_price', 0))
        prev_close = _to_float(data[i - 1].get('Close_price', 0))
        total += max(high - low, abs(high - prev_close), abs(low - prev_close))
        count += 1
    return total / max(1, count)


def detect_zigzag_extrema_detailed(data, threshold_type='atr', atr_multiplier=0.8, percent=0.5, atr_period=14):
    if not data:
        return {'peaks': [], 'bottoms': [], 'sh': [], 'sl': []}
    highs = [_to_float(item.get('High_price', 0)) for item in data]
    lows = [_to_float(item.get('Low_price', 0)) for item in data]
    threshold_type = str(threshold_type or 'atr').lower()
    atr_multiplier = max(0.01, float(atr_multiplier or 0.8))
    percent = max(0.01, float(percent or 0.5))

    def reversal_threshold(idx, price):
        if threshold_type == 'percent':
            return abs(price) * percent / 100.0
        atr = _average_true_range_at(data, idx, atr_period)
        if atr <= 0:
            return abs(price) * percent / 100.0
        return atr * atr_multiplier

    direction = None
    candidate_idx = 0
    peaks = []
    bottoms = []

    for idx in range(1, len(data)):
        if direction is None:
            up_move = highs[idx] - lows[candidate_idx]
            down_move = highs[candidate_idx] - lows[idx]
            base_price = (highs[candidate_idx] + lows[candidate_idx]) / 2.0
            threshold = reversal_threshold(idx, base_price)
            if up_move >= threshold:
                direction = 'up'
                candidate_idx = idx if highs[idx] >= highs[candidate_idx] else candidate_idx
            elif down_move >= threshold:
                direction = 'down'
                candidate_idx = idx if lows[idx] <= lows[candidate_idx] else candidate_idx
            continue

        if direction == 'up':
            if highs[idx] >= highs[candidate_idx]:
                candidate_idx = idx
                continue
            threshold = reversal_threshold(idx, highs[candidate_idx])
            if highs[candidate_idx] - lows[idx] >= threshold:
                peaks.append(_extrema_record(
                    data,
                    'Peak',
                    candidate_idx,
                    idx,
                    highs[candidate_idx],
                    'zigzag_reversal_down',
                    {'threshold_type': threshold_type, 'threshold': threshold},
                ))
                direction = 'down'
                candidate_idx = idx
        else:
            if lows[idx] <= lows[candidate_idx]:
                candidate_idx = idx
                continue
            threshold = reversal_threshold(idx, lows[candidate_idx])
            if highs[idx] - lows[candidate_idx] >= threshold:
                bottoms.append(_extrema_record(
                    data,
                    'Bottom',
                    candidate_idx,
                    idx,
                    lows[candidate_idx],
                    'zigzag_reversal_up',
                    {'threshold_type': threshold_type, 'threshold': threshold},
                ))
                direction = 'up'
                candidate_idx = idx

    sh, sl = derive_sh_sl_from_peaks_bottoms(data, peaks, bottoms)
    return {'peaks': peaks, 'bottoms': bottoms, 'sh': sh, 'sl': sl}


def find_extrema_by_method(data, method='peak_bottom', **kwargs):
    normalized = str(method or 'peak_bottom').strip().lower().replace('-', '_')
    if normalized in {'peak_bottom', 'streaming', 'current'}:
        return find_extrema_streaming_detailed(
            data,
            expansion_ratio=kwargs.get('expansion_ratio'),
        )
    if normalized == 'fractal':
        return detect_fractal_extrema_detailed(
            data,
            lookback=kwargs.get('fractal_lookback', kwargs.get('lookback', 2)),
        )
    if normalized == 'zigzag':
        return detect_zigzag_extrema_detailed(
            data,
            threshold_type=kwargs.get('zigzag_threshold_type', 'atr'),
            atr_multiplier=kwargs.get('zigzag_atr_multiplier', 0.8),
            percent=kwargs.get('zigzag_percent', 0.5),
        )
    raise ValueError(f"Unsupported extrema method: {method}")

def compute_extrema_incremental(data, last_indices=None, expansion_ratio=None):
    if expansion_ratio is None:
        expansion_ratio = EXPANSION_RATIO
    if not data:
        return [], [], [], []

    highs = [_to_float(item.get('High_price', 0)) for item in data]
    lows = [_to_float(item.get('Low_price', 0)) for item in data]
    closes = [_to_float(item.get('Close_price', 0)) for item in data]

    last_indices = last_indices or {}
    last_peak_idx = last_indices.get('last_peak')
    last_bottom_idx = last_indices.get('last_bottom')
    last_sh_idx = last_indices.get('last_sh')
    last_sl_idx = last_indices.get('last_sl')

    existing_max = max([idx for idx in [last_peak_idx, last_bottom_idx, last_sh_idx, last_sl_idx] if idx is not None] or [-1])

    STATE_SWING_SEARCH_PEAK = 0
    STATE_SWING_SEARCH_BOTTOM = 1
    STATE_STRUCT_SEARCH_SH = 0
    STATE_STRUCT_SEARCH_SL = 1

    if last_peak_idx is None and last_bottom_idx is None:
        swing_state = STATE_SWING_SEARCH_PEAK
        candidate_swing = 0
    elif last_peak_idx is None or (last_bottom_idx is not None and last_bottom_idx > last_peak_idx):
        swing_state = STATE_SWING_SEARCH_PEAK
        candidate_swing = last_bottom_idx
    else:
        swing_state = STATE_SWING_SEARCH_BOTTOM
        candidate_swing = last_peak_idx

    last_peak = last_peak_idx
    last_bottom = last_bottom_idx

    # Struct state depends on swing state:
    # - If no Peak/Bottom yet (searching for Peak), can't search for SH (need Bottom first)
    # - If searching for Bottom but no Peak, can't search for SH
    # - If have Peak but searching for Peak (after SL, need new Peak first), search SH only if have Bottom
    if last_sh_idx is None and last_sl_idx is None:
        struct_state = STATE_STRUCT_SEARCH_SH
        candidate_SH = None
        candidate_SL = None
    elif last_sh_idx is None or (last_sl_idx is not None and last_sl_idx > last_sh_idx):
        struct_state = STATE_STRUCT_SEARCH_SH
        candidate_SH = last_sl_idx
        candidate_SL = None
    else:
        struct_state = STATE_STRUCT_SEARCH_SL
        candidate_SH = None
        candidate_SL = last_sh_idx

    last_SH = last_sh_idx
    last_SL = last_sl_idx

    flag_lower_high = False
    flag_higher_low = False
    flag_break_swing = False

    start_candidates = [idx for idx in [candidate_swing, candidate_SH, candidate_SL, last_peak, last_bottom, last_SH, last_SL] if idx is not None]
    start_idx = max(start_candidates) if start_candidates else 0
    if swing_state == STATE_SWING_SEARCH_BOTTOM and last_peak is not None:
        candidate_swing = _min_index(lows, last_peak, start_idx)
    elif swing_state == STATE_SWING_SEARCH_PEAK and last_bottom is not None:
        candidate_swing = _max_index(highs, last_bottom, start_idx)

    if struct_state == STATE_STRUCT_SEARCH_SH:
        if last_SL is not None:
            candidate_SH = _max_index(highs, last_SL, start_idx)
        elif last_peak is not None:
            candidate_SH = _max_index(highs, last_peak, start_idx)
    elif struct_state == STATE_STRUCT_SEARCH_SL:
        if last_SH is not None:
            candidate_SL = _min_index(lows, last_SH, start_idx)
        elif last_bottom is not None:
            candidate_SL = _min_index(lows, last_bottom, start_idx)

    new_peaks = []
    new_bottoms = []
    new_sh = []
    new_sl = []

    for i in range(start_idx + 1, len(data)):
        high = highs[i]
        low = lows[i]
        close = closes[i]

        swing_confirmed_peak = False
        swing_confirmed_bottom = False

        if swing_state == STATE_SWING_SEARCH_PEAK:
            if high > highs[candidate_swing]:
                candidate_swing = i
            elif close < lows[candidate_swing]:
                last_peak = candidate_swing
                if last_peak > existing_max:
                    new_peaks.append(last_peak)
                print(f"[EXTREMA] Peak confirm idx={last_peak} time={_get_ts(data, last_peak)} H={highs[last_peak]:.2f}")
                swing_state = STATE_SWING_SEARCH_BOTTOM
                candidate_swing = _min_index(lows, last_peak, i)
                swing_confirmed_peak = True
        else:
            if low < lows[candidate_swing]:
                candidate_swing = i
            elif close > highs[candidate_swing]:
                last_bottom = candidate_swing
                if last_bottom > existing_max:
                    new_bottoms.append(last_bottom)
                print(f"[EXTREMA] Bottom confirm idx={last_bottom} time={_get_ts(data, last_bottom)} L={lows[last_bottom]:.2f}")
                swing_state = STATE_SWING_SEARCH_PEAK
                candidate_swing = _max_index(highs, last_bottom, i)
                swing_confirmed_bottom = True

        if struct_state == STATE_STRUCT_SEARCH_SH and last_peak is not None:
            if candidate_SH is None:
                candidate_SH = last_SL if last_SL is not None else last_peak
                flag_lower_high = False
                flag_break_swing = False
            elif high > highs[candidate_SH]:
                candidate_SH = i
                flag_lower_high = False
                flag_break_swing = False

            if swing_confirmed_peak:
                if highs[last_peak] > highs[candidate_SH]:
                    candidate_SH = last_peak
                    flag_lower_high = False
                    flag_break_swing = False
                elif highs[last_peak] < highs[candidate_SH]:
                    flag_lower_high = True

            if last_bottom is not None and close < lows[last_bottom]:
                flag_break_swing = True

            cond3 = True
            range1 = None
            range2 = None
            if flag_break_swing and last_SL is not None:
                # Lần 2+: check range vs SL trước
                range1 = abs(highs[candidate_SH] - low)
                range2 = abs(highs[candidate_SH] - lows[last_SL])
                cond3 = _structure_range_pass(range1, range2, expansion_ratio)
            # Lần đầu tiên (last_SL is None): cond3 = True (tự động accept Peak làm SH)

            # 🔴 DEBUG: Log chi tiết lý do Peak không thành SH
            if swing_confirmed_peak and last_peak is not None and last_bottom is not None:
                if not flag_break_swing:
                    print(
                        f"[EXTREMA-SKIP] Peak->SH at idx={last_peak} time={_get_ts(data, last_peak)} H={highs[last_peak]:.2f} "
                        f"reason=NO_BREAK_SWING (close={close:.2f} >= bottom_low={lows[last_bottom]:.2f})"
                    )
                elif not cond3:
                    print(
                        f"[EXTREMA-SKIP] Peak->SH at idx={last_peak} time={_get_ts(data, last_peak)} H={highs[last_peak]:.2f} "
                        f"reason=RANGE_FAIL (range1={range1:.2f} < {expansion_ratio}*range2={expansion_ratio*range2:.2f})"
                    )

            if flag_break_swing and cond3:
                last_SH = candidate_SH
                if last_SH > existing_max:
                    new_sh.append(last_SH)
                print(
                    f"[EXTREMA] SH confirm idx={last_SH} time={_get_ts(data, last_SH)} "
                    f"close_low={low} cand_high={highs[last_SH]} range1={range1} range2={range2} "
                    f"break={flag_break_swing} cond3={cond3}"
                )
                struct_state = STATE_STRUCT_SEARCH_SL
                candidate_SL = _min_index(lows, last_SH, i)
                flag_lower_high = False
                flag_break_swing = False
                flag_higher_low = False

        elif struct_state == STATE_STRUCT_SEARCH_SL and last_bottom is not None:
            if candidate_SL is None:
                candidate_SL = last_SH if last_SH is not None else last_bottom
                flag_higher_low = False
                flag_break_swing = False
            elif low < lows[candidate_SL]:
                candidate_SL = i
                flag_higher_low = False
                flag_break_swing = False

            if swing_confirmed_bottom:
                if lows[last_bottom] < lows[candidate_SL]:
                    candidate_SL = last_bottom
                    flag_higher_low = False
                    flag_break_swing = False
                elif lows[last_bottom] > lows[candidate_SL]:
                    flag_higher_low = True

            if last_peak is not None and close > highs[last_peak]:
                flag_break_swing = True

            cond3 = True
            range1 = None
            range2 = None
            if flag_break_swing and last_SH is not None:
                # Lần 2+: check range vs SH trước
                range1 = abs(high - lows[candidate_SL])
                range2 = abs(highs[last_SH] - lows[candidate_SL])
                cond3 = _structure_range_pass(range1, range2, expansion_ratio)
            # Lần đầu tiên (last_SH is None): cond3 = True (tự động accept Bottom làm SL)
            if swing_confirmed_bottom:
                print(
                    f"[EXTREMA] SL check on bottom idx={last_bottom} time={_get_ts(data, last_bottom)} "
                    f"cand_idx={candidate_SL} cand_low={lows[candidate_SL]} last_SH={last_SH} "
                    f"last_SL={last_SL} break={flag_break_swing} cond3={cond3} "
                    f"range1={range1} range2={range2} close_high={high}"
                )

            # Debug: log when SL fails cond3 check
            if flag_break_swing and not cond3 and last_SH is not None and last_bottom is not None:
                print(
                    f"[EXTREMA-DEBUG] SL miss (cond3 fail) idx={candidate_SL} time={_get_ts(data, candidate_SL)} "
                    f"close_high={high} cand_low={lows[candidate_SL]} range1={range1} range2={range2}"
                )

            if flag_break_swing and cond3:
                last_SL = candidate_SL
                if last_SL > existing_max:
                    new_sl.append(last_SL)
                print(
                    f"[EXTREMA] SL confirm idx={last_SL} time={_get_ts(data, last_SL)} "
                    f"close_high={high} cand_low={lows[last_SL]} range1={range1} range2={range2} "
                    f"break={flag_break_swing} cond3={cond3}"
                )
                struct_state = STATE_STRUCT_SEARCH_SH
                candidate_SH = _max_index(highs, last_SL, i)
                flag_higher_low = False
                flag_break_swing = False
                flag_lower_high = False

    return new_peaks, new_bottoms, new_sh, new_sl


def detect_fvg(data, peaks_idx, bottoms_idx, lookback_bars=5):
    """
    Detect Fair Value Gap (FVG) after Peaks and Bottoms.
    
    FVG là "khoản trống giá" xác định bằng 3 cây nến (k-1, k, k+1).
    Tìm bắt đầu từ một extrema đã xác nhận (Peak/Bottom/SH/SL) tại i:
    - Với Peak/SH tại i (bearish source):
      - FVG tại k=i+1 nếu Low(i) - High(i+2) > 0  <=> Low(k-1) > High(k+1)
      - FVG tại k=i+2 nếu Low(i+1) - High(i+3) > 0 <=> Low(k-1) > High(k+1)
      - ... chỉ cần kiểm tra tới i+3 (tức k<=i+3, k+1<=i+4)
    - Với Bottom/SL tại i (bullish source):
      - FVG tại k=i+1 nếu Low(i+2) - High(i) > 0  <=> Low(k+1) > High(k-1)
      - FVG tại k=i+2 nếu Low(i+3) - High(i+1) > 0 <=> Low(k+1) > High(k-1)
      - ... tương tự, giới hạn tới i+3
    
    Args:
        data: OHLC data array
        peaks_idx: List of peak indices
        bottoms_idx: List of bottom indices
        lookback_bars: Max steps after extrema (will be capped to 3)
    
    Returns:
        {
            'bullish_fvg': [{'idx': idx, 'time': ts, 'level_low': low, 'level_high': high}, ...],
            'bearish_fvg': [{'idx': idx, 'time': ts, 'level_low': low, 'level_high': high}, ...]
        }
    """
    if not data:
        return {'bullish_fvg': [], 'bearish_fvg': []}
    
    highs = [_to_float(item.get('High_price', 0)) for item in data]
    lows = [_to_float(item.get('Low_price', 0)) for item in data]
    
    bullish_fvg = []  # FVG after Bottom (price goes up)
    bearish_fvg = []  # FVG after Peak (price goes down)

    try:
        max_steps = int(lookback_bars)
    except (TypeError, ValueError):
        max_steps = 3
    max_steps = max(1, min(3, max_steps))
    
    # Bullish sources (Bottom/SL): detect k = i+1..i+max_steps with condition Low(k+1) > High(k-1)
    for bottom_idx in bottoms_idx:
        for step in range(1, max_steps + 1):
            k = bottom_idx + step
            if k - 1 < 0 or k + 1 >= len(data):
                continue
            if lows[k + 1] > highs[k - 1]:
                bullish_fvg.append({
                    'idx': k,
                    'time': _get_ts(data, k),
                    # gap is between High(k-1) and Low(k+1)
                    'level_high': lows[k + 1],
                    'level_low': highs[k - 1],
                    'source_idx': bottom_idx
                })
    
    # Bearish sources (Peak/SH): detect k = i+1..i+max_steps with condition Low(k-1) > High(k+1)
    for peak_idx in peaks_idx:
        for step in range(1, max_steps + 1):
            k = peak_idx + step
            if k - 1 < 0 or k + 1 >= len(data):
                continue
            if lows[k - 1] > highs[k + 1]:
                bearish_fvg.append({
                    'idx': k,
                    'time': _get_ts(data, k),
                    # gap is between High(k+1) and Low(k-1)
                    'level_high': lows[k - 1],
                    'level_low': highs[k + 1],
                    'source_idx': peak_idx
                })
    
    return {
        'bullish_fvg': bullish_fvg,
        'bearish_fvg': bearish_fvg
    }


def _line_value_at(start_idx, start_price, end_idx, end_price, idx):
    if end_idx == start_idx:
        return start_price
    slope = (end_price - start_price) / (end_idx - start_idx)
    return start_price + slope * (idx - start_idx)


def _compute_apex_idx(upper_p1, upper_p2, lower_p1, lower_p2):
    upper_slope = (upper_p2[1] - upper_p1[1]) / (upper_p2[0] - upper_p1[0])
    lower_slope = (lower_p2[1] - lower_p1[1]) / (lower_p2[0] - lower_p1[0])
    if abs(upper_slope - lower_slope) < 1e-12:
        return None

    upper_intercept = upper_p1[1] - upper_slope * upper_p1[0]
    lower_intercept = lower_p1[1] - lower_slope * lower_p1[0]
    return (lower_intercept - upper_intercept) / (upper_slope - lower_slope)


def _extract_flag_indices(data):
    peaks_idx = []
    bottoms_idx = []
    for idx, row in enumerate(data):
        if row.get('IsPeak'):
            peaks_idx.append(idx)
        if row.get('IsBottom'):
            bottoms_idx.append(idx)
    return peaks_idx, bottoms_idx


def _classify_triangle(upper_a, upper_b, lower_a, lower_b, avg_bar_range):
    upper_drop = upper_a - upper_b
    lower_rise = lower_b - lower_a
    flat_threshold = max(avg_bar_range * 0.6, 1e-9)

    upper_is_flat = upper_drop <= flat_threshold
    lower_is_flat = lower_rise <= flat_threshold

    if upper_is_flat and not lower_is_flat:
        return 'ascending'
    if lower_is_flat and not upper_is_flat:
        return 'descending'
    return 'symmetrical'


def _detect_breakout(data, highs, lows, closes, upper_line, lower_line, end_idx, apex_idx, tolerance):
    if not data:
        return {
            'direction': 'none',
            'idx': None,
            'time': None,
            'price': None,
        }

    search_end = min(len(data) - 1, max(end_idx + 1, int(round(apex_idx)) + 3))
    for idx in range(end_idx + 1, search_end + 1):
        upper_value = _line_value_at(
            upper_line['anchor_a_idx'],
            upper_line['anchor_a_price'],
            upper_line['anchor_b_idx'],
            upper_line['anchor_b_price'],
            idx,
        )
        lower_value = _line_value_at(
            lower_line['anchor_a_idx'],
            lower_line['anchor_a_price'],
            lower_line['anchor_b_idx'],
            lower_line['anchor_b_price'],
            idx,
        )

        if closes[idx] > upper_value + tolerance:
            return {
                'direction': 'up',
                'idx': idx,
                'time': _get_ts(data, idx),
                'price': closes[idx],
            }
        if closes[idx] < lower_value - tolerance:
            return {
                'direction': 'down',
                'idx': idx,
                'time': _get_ts(data, idx),
                'price': closes[idx],
            }

    return {
        'direction': 'none',
        'idx': None,
        'time': None,
        'price': None,
    }


def detect_triangles(data, peaks_idx=None, bottoms_idx=None, min_span=8, max_patterns=10, allow_overlap=False):
    """
    Detect converging triangles from confirmed Peak/Bottom points in the provided range.

    The detector is intentionally conservative:
    - upper line must slope down through two Peaks
    - lower line must slope up through two Bottoms
    - distance between lines must shrink materially
    - most candles inside the candidate window must remain between the lines
    """
    if not data or len(data) < 12:
        return []

    highs = [_to_float(item.get('High_price', 0)) for item in data]
    lows = [_to_float(item.get('Low_price', 0)) for item in data]

    if peaks_idx is None or bottoms_idx is None:
        peaks_idx, bottoms_idx = _extract_flag_indices(data)

    if len(peaks_idx) < 2 or len(bottoms_idx) < 2:
        peaks_idx, bottoms_idx, _, _ = find_extrema_streaming(data)

    if len(peaks_idx) < 2 or len(bottoms_idx) < 2:
        return []

    candidates = []

    for peak_ptr in range(len(peaks_idx) - 1):
        peak_a = peaks_idx[peak_ptr]
        peak_b = peaks_idx[peak_ptr + 1]
        if peak_b - peak_a < 2:
            continue

        upper_a = highs[peak_a]
        upper_b = highs[peak_b]
        if upper_b > upper_a:
            continue

        for bottom_ptr in range(len(bottoms_idx) - 1):
            bottom_a = bottoms_idx[bottom_ptr]
            bottom_b = bottoms_idx[bottom_ptr + 1]
            if bottom_b - bottom_a < 2:
                continue

            lower_a = lows[bottom_a]
            lower_b = lows[bottom_b]
            if lower_b < lower_a:
                continue

            overlap_start = max(min(peak_a, peak_b), min(bottom_a, bottom_b))
            overlap_end = min(max(peak_a, peak_b), max(bottom_a, bottom_b))
            if overlap_start >= overlap_end:
                continue

            start_idx = min(peak_a, bottom_a)
            end_idx = max(peak_b, bottom_b)
            span = end_idx - start_idx
            if span < min_span:
                continue

            apex_idx = _compute_apex_idx(
                (peak_a, upper_a),
                (peak_b, upper_b),
                (bottom_a, lower_a),
                (bottom_b, lower_b),
            )
            if apex_idx is None or apex_idx <= end_idx:
                continue
            if apex_idx > end_idx + max(10, span * 2.5):
                continue

            upper_start = _line_value_at(peak_a, upper_a, peak_b, upper_b, start_idx)
            upper_end = _line_value_at(peak_a, upper_a, peak_b, upper_b, end_idx)
            lower_start = _line_value_at(bottom_a, lower_a, bottom_b, lower_b, start_idx)
            lower_end = _line_value_at(bottom_a, lower_a, bottom_b, lower_b, end_idx)

            width_start = upper_start - lower_start
            width_end = upper_end - lower_end
            if width_start <= 0 or width_end <= 0:
                continue
            if width_end >= width_start * 0.82:
                continue

            avg_bar_range = sum(highs[i] - lows[i] for i in range(start_idx, end_idx + 1)) / max(1, span + 1)
            tolerance = max(avg_bar_range * 0.55, width_start * 0.08)
            triangle_type = _classify_triangle(upper_a, upper_b, lower_a, lower_b, avg_bar_range)

            inside_count = 0
            total_count = 0
            for idx in range(start_idx, end_idx + 1):
                upper_line = _line_value_at(peak_a, upper_a, peak_b, upper_b, idx)
                lower_line = _line_value_at(bottom_a, lower_a, bottom_b, lower_b, idx)
                total_count += 1
                if highs[idx] <= upper_line + tolerance and lows[idx] >= lower_line - tolerance:
                    inside_count += 1

            inside_ratio = inside_count / max(1, total_count)
            if inside_ratio < 0.72:
                continue

            upper_touch_count = 0
            for idx in peaks_idx:
                if idx < start_idx or idx > end_idx:
                    continue
                upper_line = _line_value_at(peak_a, upper_a, peak_b, upper_b, idx)
                if abs(highs[idx] - upper_line) <= tolerance:
                    upper_touch_count += 1

            lower_touch_count = 0
            for idx in bottoms_idx:
                if idx < start_idx or idx > end_idx:
                    continue
                lower_line = _line_value_at(bottom_a, lower_a, bottom_b, lower_b, idx)
                if abs(lows[idx] - lower_line) <= tolerance:
                    lower_touch_count += 1

            if upper_touch_count < 2 or lower_touch_count < 2:
                continue

            display_end_idx = min(len(data) - 1, max(end_idx, int(round(apex_idx))))
            score = (
                (1.0 - (width_end / width_start)) * 100.0
                + inside_ratio * 10.0
                + upper_touch_count
                + lower_touch_count
            )

            upper_line = {
                'start_idx': start_idx,
                'end_idx': display_end_idx,
                'start_price': _line_value_at(peak_a, upper_a, peak_b, upper_b, start_idx),
                'end_price': _line_value_at(peak_a, upper_a, peak_b, upper_b, display_end_idx),
                'anchor_a_idx': peak_a,
                'anchor_b_idx': peak_b,
                'anchor_a_price': upper_a,
                'anchor_b_price': upper_b,
            }
            lower_line = {
                'start_idx': start_idx,
                'end_idx': display_end_idx,
                'start_price': _line_value_at(bottom_a, lower_a, bottom_b, lower_b, start_idx),
                'end_price': _line_value_at(bottom_a, lower_a, bottom_b, lower_b, display_end_idx),
                'anchor_a_idx': bottom_a,
                'anchor_b_idx': bottom_b,
                'anchor_a_price': lower_a,
                'anchor_b_price': lower_b,
            }
            breakout = _detect_breakout(
                data,
                highs,
                lows,
                [_to_float(item.get('Close_price', 0)) for item in data],
                upper_line,
                lower_line,
                end_idx,
                apex_idx,
                tolerance,
            )

            candidates.append({
                'start_idx': start_idx,
                'end_idx': end_idx,
                'display_end_idx': display_end_idx,
                'triangle_type': triangle_type,
                'apex_idx': apex_idx,
                'inside_ratio': inside_ratio,
                'width_start': width_start,
                'width_end': width_end,
                'upper_touches': upper_touch_count,
                'lower_touches': lower_touch_count,
                'score': score,
                'upper_line': upper_line,
                'lower_line': lower_line,
                'polygon': [
                    {
                        'idx': start_idx,
                        'price': _line_value_at(peak_a, upper_a, peak_b, upper_b, start_idx),
                    },
                    {
                        'idx': display_end_idx,
                        'price': _line_value_at(peak_a, upper_a, peak_b, upper_b, display_end_idx),
                    },
                    {
                        'idx': display_end_idx,
                        'price': _line_value_at(bottom_a, lower_a, bottom_b, lower_b, display_end_idx),
                    },
                    {
                        'idx': start_idx,
                        'price': _line_value_at(bottom_a, lower_a, bottom_b, lower_b, start_idx),
                    },
                ],
                'peak_anchor_idx': peak_b,
                'bottom_anchor_idx': bottom_b,
                'breakout': breakout,
                'start_time': _get_ts(data, start_idx),
                'end_time': _get_ts(data, end_idx),
            })

    if not candidates:
        return []

    candidates.sort(key=lambda item: (-item['score'], item['start_idx'], item['end_idx']))
    selected = []
    used_ranges = []

    for candidate in candidates:
        if not allow_overlap:
            overlaps_existing = False
            for used_start, used_end in used_ranges:
                overlap = min(candidate['end_idx'], used_end) - max(candidate['start_idx'], used_start)
                if overlap > 0 and overlap >= 0.6 * min(candidate['end_idx'] - candidate['start_idx'], used_end - used_start):
                    overlaps_existing = True
                    break
            if overlaps_existing:
                continue

        selected.append(candidate)
        used_ranges.append((candidate['start_idx'], candidate['end_idx']))
        if len(selected) >= max_patterns:
            break

    selected.sort(key=lambda item: (-item['end_idx'], -item['start_idx']))
    return selected

