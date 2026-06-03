from __future__ import annotations

import argparse
import importlib.util
import json
from datetime import datetime, timedelta
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from DB import get_chart_data
from backtesting.engine import TimelineBacktestEngine, _to_dt, _to_float
from strategies.shsl_1h_barrier_breakout_trailing_v1_base_2p0 import (
    EXCEL_HEADERS,
    EXCEL_SHEET_NAME,
    EXCEL_SUMMARY_NAME,
    _validate_basic_no_lookahead,
)
from strategies.shsl_4h_barrier_requote_trailing_v1 import (
    ORDER_NOTIONAL_USD,
    ROUND_TRIP_FEE_BPS,
    SYMBOL,
    _iso,
)


STRATEGY_NAME = 'MSNR_1H_Sweep_CHoCH_Retest_V1'
REPORT_PREFIX = 'msnr_1h_sweep_choch_retest_v1'
PROVIDER = 'bitget'
START_DATE = '2019-01-01'
END_DATE = '2026-05-23'
HTF_INTERVAL = '4h'
SIGNAL_INTERVAL = '1h'
EXECUTION_INTERVAL = '5m'
SIGNAL_DELTA = timedelta(hours=1)
DEFAULT_EXTREMA_METHOD = 'peak_bottom'
DEFAULT_FRACTAL_LOOKBACK = 2
DEFAULT_ZIGZAG_ATR_MULTIPLIER = 0.8
DEFAULT_ZIGZAG_PERCENT = 0.5
DEFAULT_TP_R_MULTIPLE = 2.0
MIN_RR = 1.4
MAX_RISK_RATIO = 0.035
SWEEP_BUFFER_ATR = 0.10
ZONE_TOUCH_ATR = 0.30


def _load_utils_file():
    utils_file = BACKEND_DIR / 'utils.py'
    spec = importlib.util.spec_from_file_location('autotrade_utils_file_for_msnr', utils_file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _sort_candles(candles: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return sorted(candles, key=lambda item: _to_dt(item.get('timestamp')) or datetime.min)


def _candle_close_time(candles: List[Dict[str, Any]], times: List[Optional[datetime]], idx: int) -> Optional[datetime]:
    if 0 <= idx < len(candles):
        close_time = _to_dt(candles[idx].get('Close_time'))
        if close_time is not None:
            return close_time
    if idx + 1 < len(times):
        return times[idx + 1]
    return None


def _atr(candles: List[Dict[str, Any]], idx: int, period: int = 14) -> float:
    if idx <= 0:
        return 0.0
    start = max(1, idx - period + 1)
    total = 0.0
    count = 0
    for pos in range(start, idx + 1):
        high = _to_float(candles[pos].get('High_price'))
        low = _to_float(candles[pos].get('Low_price'))
        prev_close = _to_float(candles[pos - 1].get('Close_price'))
        total += max(high - low, abs(high - prev_close), abs(low - prev_close))
        count += 1
    return total / max(1, count)


def _event_time(event: Dict[str, Any]) -> Optional[datetime]:
    return _to_dt(event.get('confirmed_at_time') or event.get('usable_at_time') or event.get('time'))


def _events_until(events: List[Dict[str, Any]], current_time: datetime) -> List[Dict[str, Any]]:
    return [event for event in events if (_event_time(event) is not None and _event_time(event) <= current_time)]


def _latest(events: List[Dict[str, Any]], kind: str) -> Optional[Dict[str, Any]]:
    filtered = [event for event in events if str(event.get('type') or '').lower() == kind.lower()]
    if not filtered:
        return None
    return max(filtered, key=lambda item: (_event_time(item) or datetime.min, int(item.get('idx') or 0)))


class MsnrSweepChochRetestAdapter:
    strategy_name = STRATEGY_NAME

    def __init__(
        self,
        candles_4h: List[Dict[str, Any]],
        candles_1h: List[Dict[str, Any]],
        *,
        extrema_method: str = DEFAULT_EXTREMA_METHOD,
        fractal_lookback: int = DEFAULT_FRACTAL_LOOKBACK,
        zigzag_atr_multiplier: float = DEFAULT_ZIGZAG_ATR_MULTIPLIER,
        zigzag_percent: float = DEFAULT_ZIGZAG_PERCENT,
        tp_r_multiple: float = DEFAULT_TP_R_MULTIPLE,
    ) -> None:
        self.candles_4h = _sort_candles(candles_4h)
        self.candles = _sort_candles(candles_1h)
        self.times = [_to_dt(item.get('timestamp')) for item in self.candles]
        self.highs = [_to_float(item.get('High_price')) for item in self.candles]
        self.lows = [_to_float(item.get('Low_price')) for item in self.candles]
        self.closes = [_to_float(item.get('Close_price')) for item in self.candles]
        self.extrema_method = extrema_method
        self.fractal_lookback = fractal_lookback
        self.zigzag_atr_multiplier = zigzag_atr_multiplier
        self.zigzag_percent = zigzag_percent
        self.tp_r_multiple = tp_r_multiple
        self.next_idx = 1
        self.events: List[Dict[str, Any]] = []
        self.used_zone_keys = set()
        self.signals_processed = 0
        self.skipped_no_trend = 0
        self.skipped_no_zone = 0
        self.skipped_no_sweep = 0
        self.skipped_no_choch = 0
        self.skipped_risk = 0
        self.long_signals = 0
        self.short_signals = 0

        utils_module = _load_utils_file()
        self.details_4h = utils_module.find_extrema_by_method(
            self.candles_4h,
            method=extrema_method,
            fractal_lookback=fractal_lookback,
            zigzag_atr_multiplier=zigzag_atr_multiplier,
            zigzag_percent=zigzag_percent,
        )
        self.details_1h = utils_module.find_extrema_by_method(
            self.candles,
            method=extrema_method,
            fractal_lookback=fractal_lookback,
            zigzag_atr_multiplier=zigzag_atr_multiplier,
            zigzag_percent=zigzag_percent,
        )
        self.events_4h = self._flatten_extrema_events(self.details_4h)
        self.events_1h = self._flatten_extrema_events(self.details_1h)

    @staticmethod
    def _flatten_extrema_events(details: Dict[str, List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
        events: List[Dict[str, Any]] = []
        for key in ('peaks', 'bottoms', 'sh', 'sl'):
            for item in details.get(key) or []:
                events.append(dict(item))
        events.sort(key=lambda item: (_event_time(item) or datetime.min, int(item.get('idx') or 0)))
        return events

    def on_time(self, current_time: datetime, has_open_position: bool) -> List[Dict[str, Any]]:
        intents: List[Dict[str, Any]] = []
        while self.next_idx < len(self.candles) - 1:
            signal_time = _candle_close_time(self.candles, self.times, self.next_idx)
            if signal_time is None:
                self.next_idx += 1
                continue
            if signal_time > current_time:
                break
            intent = self._process_closed_candle(self.next_idx, signal_time, has_open_position)
            self.signals_processed += 1
            if intent is not None:
                intents.append(intent)
            self.next_idx += 1
        return intents

    def _htf_trend(self, signal_time: datetime) -> str:
        events = _events_until(self.events_4h, signal_time)
        structural = [event for event in events if str(event.get('type') or '').lower() in {'sh', 'sl'}]
        if not structural:
            return 'neutral'
        latest = structural[-1]
        kind = str(latest.get('type') or '').lower()
        if kind == 'sl':
            return 'up'
        if kind == 'sh':
            return 'down'
        return 'neutral'

    def _support_resistance_context(self, signal_time: datetime) -> Dict[str, Optional[Dict[str, Any]]]:
        events = _events_until(self.events_1h, signal_time)
        support = _latest(events, 'SL') or _latest(events, 'Bottom')
        resistance = _latest(events, 'SH') or _latest(events, 'Peak')
        peak = _latest(events, 'Peak')
        bottom = _latest(events, 'Bottom')
        return {
            'support': support,
            'resistance': resistance,
            'peak': peak,
            'bottom': bottom,
        }

    def _process_closed_candle(self, idx: int, signal_time: datetime, has_open_position: bool) -> Optional[Dict[str, Any]]:
        if has_open_position or idx <= 0:
            return None
        trend = self._htf_trend(signal_time)
        if trend == 'neutral':
            self.skipped_no_trend += 1
            return None
        context = self._support_resistance_context(signal_time)
        atr = _atr(self.candles, idx)
        if trend == 'up':
            return self._maybe_long(idx, signal_time, context, atr)
        return self._maybe_short(idx, signal_time, context, atr)

    def _maybe_long(
        self,
        idx: int,
        signal_time: datetime,
        context: Dict[str, Optional[Dict[str, Any]]],
        atr: float,
    ) -> Optional[Dict[str, Any]]:
        support = context.get('support')
        peak = context.get('peak')
        resistance = context.get('resistance')
        if not support or not peak:
            self.skipped_no_zone += 1
            return None
        support_price = _to_float(support.get('price'))
        zone_touch = max(atr * ZONE_TOUCH_ATR, support_price * 0.001)
        swept = self.lows[idx] < support_price and self.closes[idx] > support_price and self.lows[idx] <= support_price + zone_touch
        if not swept:
            self.skipped_no_sweep += 1
            return None
        choch_price = _to_float(peak.get('price'))
        if self.closes[idx] <= choch_price:
            self.skipped_no_choch += 1
            return None
        entry = self.closes[idx]
        stop = self.lows[idx] - max(atr * SWEEP_BUFFER_ATR, entry * 0.0005)
        if stop <= 0 or entry <= stop:
            self.skipped_risk += 1
            return None
        risk_ratio = (entry - stop) / entry
        if risk_ratio <= 0 or risk_ratio > MAX_RISK_RATIO:
            self.skipped_risk += 1
            return None
        tp = entry + (entry - stop) * self.tp_r_multiple
        if resistance:
            resistance_price = _to_float(resistance.get('price'))
            if resistance_price > entry and (resistance_price - entry) / (entry - stop) >= MIN_RR:
                tp = resistance_price
        tp_multiple = (tp - entry) / max(entry - stop, 1e-9)
        zone_key = ('long', support.get('idx'), peak.get('idx'))
        if zone_key in self.used_zone_keys:
            return None
        self.used_zone_keys.add(zone_key)
        self.long_signals += 1
        return self._build_intent(
            idx,
            signal_time,
            side='BUY',
            entry=entry,
            stop=stop,
            tp=tp,
            base_ratio=risk_ratio,
            tp_r_multiple=tp_multiple,
            support=support,
            resistance=resistance,
            choch=peak,
            reason='HTF_UP_SUPPORT_SWEEP_CHOCH_UP',
        )

    def _maybe_short(
        self,
        idx: int,
        signal_time: datetime,
        context: Dict[str, Optional[Dict[str, Any]]],
        atr: float,
    ) -> Optional[Dict[str, Any]]:
        resistance = context.get('resistance')
        bottom = context.get('bottom')
        support = context.get('support')
        if not resistance or not bottom:
            self.skipped_no_zone += 1
            return None
        resistance_price = _to_float(resistance.get('price'))
        zone_touch = max(atr * ZONE_TOUCH_ATR, resistance_price * 0.001)
        swept = self.highs[idx] > resistance_price and self.closes[idx] < resistance_price and self.highs[idx] >= resistance_price - zone_touch
        if not swept:
            self.skipped_no_sweep += 1
            return None
        choch_price = _to_float(bottom.get('price'))
        if self.closes[idx] >= choch_price:
            self.skipped_no_choch += 1
            return None
        entry = self.closes[idx]
        stop = self.highs[idx] + max(atr * SWEEP_BUFFER_ATR, entry * 0.0005)
        if stop <= entry:
            self.skipped_risk += 1
            return None
        risk_ratio = (stop - entry) / entry
        if risk_ratio <= 0 or risk_ratio > MAX_RISK_RATIO:
            self.skipped_risk += 1
            return None
        tp = entry - (stop - entry) * self.tp_r_multiple
        if support:
            support_price = _to_float(support.get('price'))
            if support_price < entry and (entry - support_price) / (stop - entry) >= MIN_RR:
                tp = support_price
        tp_multiple = (entry - tp) / max(stop - entry, 1e-9)
        zone_key = ('short', resistance.get('idx'), bottom.get('idx'))
        if zone_key in self.used_zone_keys:
            return None
        self.used_zone_keys.add(zone_key)
        self.short_signals += 1
        return self._build_intent(
            idx,
            signal_time,
            side='SELL',
            entry=entry,
            stop=stop,
            tp=tp,
            base_ratio=risk_ratio,
            tp_r_multiple=tp_multiple,
            support=support,
            resistance=resistance,
            choch=bottom,
            reason='HTF_DOWN_RESISTANCE_SWEEP_CHOCH_DOWN',
        )

    def _build_intent(
        self,
        idx: int,
        signal_time: datetime,
        *,
        side: str,
        entry: float,
        stop: float,
        tp: float,
        base_ratio: float,
        tp_r_multiple: float,
        support: Optional[Dict[str, Any]],
        resistance: Optional[Dict[str, Any]],
        choch: Dict[str, Any],
        reason: str,
    ) -> Dict[str, Any]:
        event = {
            'time': _iso(signal_time),
            'type': 'MSNR_SIGNAL',
            'decision_idx': idx,
            'side': side,
            'reason': reason,
            'entry_price': round(entry, 4),
            'stop_price': round(stop, 4),
            'take_profit_price': round(tp, 4),
            'base_ratio': round(base_ratio, 8),
            'tp_r_multiple': round(tp_r_multiple, 4),
            'support': support,
            'resistance': resistance,
            'choch': choch,
            'extrema_method': self.extrema_method,
        }
        self.events.append(event)
        return {
            'order_type': 'MSNR_SWEEP_CHOCH_MARKET',
            'side': side,
            'created_idx': idx,
            'decision_idx': idx,
            'signal_time': _iso(signal_time),
            'created_time': _iso(signal_time),
            'active_from': _iso(signal_time),
            'expires_at': _iso(signal_time + SIGNAL_DELTA),
            'entry_price': entry,
            'stop_price': stop,
            'take_profit_price': tp,
            'execution_type': 'MARKET',
            'setup_entry_price': entry,
            'base_ratio': base_ratio,
            'tp_r_multiple': tp_r_multiple,
            'status': 'PENDING',
            'signal_line': {
                'kind': 'msnr_choch_level',
                'x1': int(choch.get('idx') or idx),
                'x2': idx,
                'y1': _to_float(choch.get('price')),
                'y2': _to_float(choch.get('price')),
                'time1': choch.get('time'),
                'time2': _iso(signal_time),
                'anchor_a_idx': int(choch.get('idx') or idx),
                'anchor_b_idx': idx,
                'anchor_a_time': choch.get('time'),
                'anchor_b_time': _iso(signal_time),
                'anchor_a_price': _to_float(choch.get('price')),
                'anchor_b_price': _to_float(choch.get('price')),
            },
        }

    def drain_events(self) -> List[Dict[str, Any]]:
        events = list(self.events)
        self.events = []
        return events

    def summary(self) -> Dict[str, Any]:
        return {
            'strategy': STRATEGY_NAME,
            'strategy_mode': 'msnr_htf_bias_h1_sweep_choch',
            'htf_interval': HTF_INTERVAL,
            'signal_interval': SIGNAL_INTERVAL,
            'execution_interval': EXECUTION_INTERVAL,
            'extrema_method': self.extrema_method,
            'fractal_lookback': self.fractal_lookback,
            'zigzag_atr_multiplier': self.zigzag_atr_multiplier,
            'zigzag_percent': self.zigzag_percent,
            'tp_r_multiple_default': self.tp_r_multiple,
            'signals_processed': self.signals_processed,
            'long_signals': self.long_signals,
            'short_signals': self.short_signals,
            'skipped_no_trend': self.skipped_no_trend,
            'skipped_no_zone': self.skipped_no_zone,
            'skipped_no_sweep': self.skipped_no_sweep,
            'skipped_no_choch': self.skipped_no_choch,
            'skipped_risk': self.skipped_risk,
            'msnr_rule': 'H4 bias from latest SH/SL; H1 support/resistance sweep; close must break latest opposite swing as CHoCH/BOS; market entry after H1 close.',
        }


def _signal_markers_from_events(events: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    markers = []
    for event in events:
        if event.get('type') != 'MSNR_SIGNAL':
            continue
        markers.append({
            'time': event.get('time'),
            'marker_type': 'SIGNAL',
            'side': event.get('side'),
            'price': event.get('entry_price'),
            'label': 'MSNR',
            'reason': event.get('reason'),
        })
    return markers


def run_strategy_5m_simulation(
    candles_4h: List[Dict[str, Any]],
    candles_1h: List[Dict[str, Any]],
    candles_5m: List[Dict[str, Any]],
    *,
    provider: str = PROVIDER,
    extrema_method: str = DEFAULT_EXTREMA_METHOD,
    fractal_lookback: int = DEFAULT_FRACTAL_LOOKBACK,
    zigzag_atr_multiplier: float = DEFAULT_ZIGZAG_ATR_MULTIPLIER,
    zigzag_percent: float = DEFAULT_ZIGZAG_PERCENT,
    tp_r_multiple: float = DEFAULT_TP_R_MULTIPLE,
    keep_events: bool = False,
) -> Dict[str, Any]:
    adapter = MsnrSweepChochRetestAdapter(
        candles_4h,
        candles_1h,
        extrema_method=extrema_method,
        fractal_lookback=fractal_lookback,
        zigzag_atr_multiplier=zigzag_atr_multiplier,
        zigzag_percent=zigzag_percent,
        tp_r_multiple=tp_r_multiple,
    )
    result = TimelineBacktestEngine(
        adapter,
        candles_5m,
        execution_interval=EXECUTION_INTERVAL,
        order_notional_usd=ORDER_NOTIONAL_USD,
        round_trip_fee_bps=ROUND_TRIP_FEE_BPS,
        base_ratio=0.01,
        tp_r_multiple=tp_r_multiple,
        trace_execution='none',
    ).run()
    events = result.get('events') or []
    result['signal_markers'] = _signal_markers_from_events(events)
    result['strategy_name'] = STRATEGY_NAME
    result['strategy'] = STRATEGY_NAME
    result['summary']['strategy'] = STRATEGY_NAME
    for trade in result.get('trades') or []:
        trade['strategy'] = STRATEGY_NAME
    result.setdefault('meta', {}).update({
        'provider': provider,
        'symbol': SYMBOL,
        'signal_interval': SIGNAL_INTERVAL,
        'execution_interval': EXECUTION_INTERVAL,
        'htf_interval': HTF_INTERVAL,
        'extrema_method': extrema_method,
        'fractal_lookback': fractal_lookback,
        'zigzag_atr_multiplier': zigzag_atr_multiplier,
        'zigzag_percent': zigzag_percent,
        'fill_assumption': 'MSNR signal is confirmed only after a completed 1h candle close. Entry is MARKET at the next 5m execution candle open.',
        'stop_rule': 'Long STL below sweep low plus ATR buffer; Short STL above sweep high plus ATR buffer. Engine converts dynamic stop distance to base_ratio at fill.',
        'take_profit_rule': 'TP uses opposite SNR if reward >= min RR; otherwise default 2R from dynamic STL.',
        'live_target_provider': 'bingx',
        'backtest_provider_note': 'This run uses Bitget BTCUSDT data for research before BingX futures live promotion.',
    })
    result['meta']['validation'] = _validate_basic_no_lookahead(result)
    if not keep_events:
        result['events'] = []
        result['pending_orders'] = []
    return result


def run_strategy(
    *,
    start_date: str = START_DATE,
    end_date: str = END_DATE,
    provider: str = PROVIDER,
    extrema_method: str = DEFAULT_EXTREMA_METHOD,
    fractal_lookback: int = DEFAULT_FRACTAL_LOOKBACK,
    zigzag_atr_multiplier: float = DEFAULT_ZIGZAG_ATR_MULTIPLIER,
    zigzag_percent: float = DEFAULT_ZIGZAG_PERCENT,
    tp_r_multiple: float = DEFAULT_TP_R_MULTIPLE,
    keep_events: bool = False,
) -> Dict[str, Any]:
    candles_4h = get_chart_data(symbol=SYMBOL, interval=HTF_INTERVAL, start_date=start_date, end_date=end_date, provider=provider, include_flags=False)
    candles_1h = get_chart_data(symbol=SYMBOL, interval=SIGNAL_INTERVAL, start_date=start_date, end_date=end_date, provider=provider, include_flags=False)
    candles_5m = get_chart_data(symbol=SYMBOL, interval=EXECUTION_INTERVAL, start_date=start_date, end_date=end_date, provider=provider, include_flags=False)
    if not candles_4h or not candles_1h or not candles_5m:
        raise SystemExit(f'Missing {HTF_INTERVAL}, {SIGNAL_INTERVAL}, or {EXECUTION_INTERVAL} candles for provider={provider}.')
    result = run_strategy_5m_simulation(
        candles_4h,
        candles_1h,
        candles_5m,
        provider=provider,
        extrema_method=extrema_method,
        fractal_lookback=fractal_lookback,
        zigzag_atr_multiplier=zigzag_atr_multiplier,
        zigzag_percent=zigzag_percent,
        tp_r_multiple=tp_r_multiple,
        keep_events=keep_events,
    )
    result['meta'].update({
        'requested_start_date': start_date,
        'requested_end_date': end_date,
        'actual_4h_start': candles_4h[0].get('timestamp'),
        'actual_4h_end': candles_4h[-1].get('timestamp'),
        'actual_1h_start': candles_1h[0].get('timestamp'),
        'actual_1h_end': candles_1h[-1].get('timestamp'),
        'actual_5m_start': candles_5m[0].get('timestamp'),
        'actual_5m_end': candles_5m[-1].get('timestamp'),
    })
    return result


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
        f"MSNR Bitget backtest, live target BingX; extrema={meta.get('extrema_method')}.",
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

    if [cell.value for cell in sheet[1]] != EXCEL_HEADERS:
        for col_idx, header in enumerate(EXCEL_HEADERS, start=1):
            sheet.cell(row=1, column=col_idx, value=header)

    row = _excel_row(result, report_path, Path(__file__).resolve())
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
    parser = argparse.ArgumentParser(description='Run MSNR H4 bias + H1 sweep/CHoCH strategy on Bitget BTCUSDT.')
    parser.add_argument('--start-date', default=START_DATE)
    parser.add_argument('--end-date', default=END_DATE)
    parser.add_argument('--provider', default=PROVIDER)
    parser.add_argument('--extrema-method', default=DEFAULT_EXTREMA_METHOD, choices=['peak_bottom', 'fractal', 'zigzag'])
    parser.add_argument('--fractal-lookback', type=int, default=DEFAULT_FRACTAL_LOOKBACK)
    parser.add_argument('--zigzag-atr-multiplier', type=float, default=DEFAULT_ZIGZAG_ATR_MULTIPLIER)
    parser.add_argument('--zigzag-percent', type=float, default=DEFAULT_ZIGZAG_PERCENT)
    parser.add_argument('--tp-r-multiple', type=float, default=DEFAULT_TP_R_MULTIPLE)
    parser.add_argument('--keep-events', action='store_true')
    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    result = run_strategy(
        start_date=args.start_date,
        end_date=args.end_date,
        provider=args.provider,
        extrema_method=args.extrema_method,
        fractal_lookback=args.fractal_lookback,
        zigzag_atr_multiplier=args.zigzag_atr_multiplier,
        zigzag_percent=args.zigzag_percent,
        tp_r_multiple=args.tp_r_multiple,
        keep_events=args.keep_events,
    )
    report_dir = Path(__file__).resolve().parent / 'reports'
    report_dir.mkdir(parents=True, exist_ok=True)
    pnl_token = int(round(_to_float(result['summary']['net_profit'])))
    win_rate_token = f"{_to_float(result['summary']['win_rate']):.2f}".replace('.', '_')
    method_token = args.extrema_method.replace('_', '')
    output_path = report_dir / f'{REPORT_PREFIX}_{method_token}_{args.provider}_BTCUSDT_5m_timeline_pnl_{pnl_token}_wr_{win_rate_token}.json'
    output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    excel_path = _write_excel_summary(result, output_path)
    print('output=', output_path)
    print('excel=', excel_path)
    print('summary=', json.dumps(result['summary'], ensure_ascii=False))


if __name__ == '__main__':
    main()
