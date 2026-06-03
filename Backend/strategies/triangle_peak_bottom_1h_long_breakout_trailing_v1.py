from __future__ import annotations

import argparse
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
from strategies.shsl_1h_barrier_breakout_trailing_v1_base_2p0 import _validate_basic_no_lookahead
from strategies.shsl_4h_barrier_requote_trailing_v1 import (
    ORDER_NOTIONAL_USD,
    PROVIDER,
    ROUND_TRIP_FEE_BPS,
    SYMBOL,
    _iso,
)

STRATEGY_NAME = "Triangle_PeakBottom_1H_Long_Breakout_Trailing_V1"
REPORT_PREFIX = "triangle_peak_bottom_1h_long_breakout_trailing_v1"
START_DATE = "2019-01-01"
END_DATE = "2026-05-23"
SIGNAL_INTERVAL = "1h"
EXECUTION_INTERVAL = "5m"
SIGNAL_DELTA = timedelta(hours=1)
BASE_RATIO = 0.003
TP_R_MULTIPLE = 3.0
MIN_TRIANGLE_SPAN_BARS = 8
MAX_APEX_EXTENSION_MULTIPLE = 3.0
MAX_BREAKOUT_BARS_AFTER_APEX = 6


def _line_value_at(line: Dict[str, Any], idx: int) -> float:
    x1 = int(line.get("x1", 0) or 0)
    x2 = int(line.get("x2", x1) or x1)
    y1 = _to_float(line.get("y1"))
    y2 = _to_float(line.get("y2"))
    if x2 == x1:
        return y2
    return y1 + ((y2 - y1) * ((idx - x1) / (x2 - x1)))


def _compute_apex_idx(upper: Dict[str, Any], lower: Dict[str, Any]) -> Optional[float]:
    ux1, ux2 = int(upper["x1"]), int(upper["x2"])
    lx1, lx2 = int(lower["x1"]), int(lower["x2"])
    if ux1 == ux2 or lx1 == lx2:
        return None
    upper_slope = (_to_float(upper["y2"]) - _to_float(upper["y1"])) / (ux2 - ux1)
    lower_slope = (_to_float(lower["y2"]) - _to_float(lower["y1"])) / (lx2 - lx1)
    if abs(upper_slope - lower_slope) < 1e-12:
        return None
    upper_intercept = _to_float(upper["y1"]) - upper_slope * ux1
    lower_intercept = _to_float(lower["y1"]) - lower_slope * lx1
    return (lower_intercept - upper_intercept) / (upper_slope - lower_slope)


class TrianglePeakBottomLongBreakoutAdapter:
    strategy_name = STRATEGY_NAME

    def __init__(
        self,
        candles_1h: List[Dict[str, Any]],
        *,
        base_ratio: float = BASE_RATIO,
        tp_r_multiple: float = TP_R_MULTIPLE,
    ) -> None:
        self.candles = sorted(candles_1h, key=lambda item: _to_dt(item.get("timestamp")) or datetime.min)
        self.times = [_to_dt(item.get("timestamp")) for item in self.candles]
        self.close_times = [_to_dt(item.get("Close_time")) for item in self.candles]
        self.highs = [_to_float(item.get("High_price")) for item in self.candles]
        self.lows = [_to_float(item.get("Low_price")) for item in self.candles]
        self.closes = [_to_float(item.get("Close_price")) for item in self.candles]
        self.base_ratio = base_ratio
        self.tp_r_multiple = tp_r_multiple
        self.next_idx = 1
        self.swing_state = "SEARCH_PEAK"
        self.candidate_swing: Optional[int] = 0
        self.peaks: List[Dict[str, Any]] = []
        self.bottoms: List[Dict[str, Any]] = []
        self.active_triangle: Optional[Dict[str, Any]] = None
        self.events: List[Dict[str, Any]] = []
        self.triangles: List[Dict[str, Any]] = []
        self.next_triangle_id = 1
        self.signals_processed = 0
        self.triangles_created = 0
        self.triangles_replaced = 0
        self.triangles_expired = 0
        self.long_breakouts = 0
        self.skipped_not_breakout = 0

    def on_time(self, current_time: datetime, has_open_position: bool) -> List[Dict[str, Any]]:
        intents: List[Dict[str, Any]] = []
        while self.next_idx < len(self.candles) - 1:
            signal_time = self._candle_close_time(self.next_idx)
            if signal_time is None:
                self.next_idx += 1
                continue
            if signal_time > current_time:
                break
            intent = self._process_closed_candle(self.next_idx, has_open_position)
            self.signals_processed += 1
            if intent is not None:
                intents.append(intent)
            self.next_idx += 1
        return intents

    def _candle_close_time(self, idx: int) -> Optional[datetime]:
        if 0 <= idx < len(self.close_times) and self.close_times[idx] is not None:
            return self.close_times[idx]
        if idx + 1 < len(self.times):
            return self.times[idx + 1]
        return None

    def _min_index(self, start: int, end: int) -> int:
        best = start
        for pos in range(start + 1, end + 1):
            if self.lows[pos] < self.lows[best]:
                best = pos
        return best

    def _max_index(self, start: int, end: int) -> int:
        best = start
        for pos in range(start + 1, end + 1):
            if self.highs[pos] > self.highs[best]:
                best = pos
        return best

    def _record_extrema(self, kind: str, idx: int, confirmed_at_idx: int) -> Dict[str, Any]:
        price = self.highs[idx] if kind == "Peak" else self.lows[idx]
        return {
            "type": kind,
            "idx": idx,
            "time": _iso(self.times[idx]),
            "price": price,
            "confirmed_at_idx": confirmed_at_idx,
            "confirmed_at_time": _iso(self._candle_close_time(confirmed_at_idx)),
        }

    def _update_peak_bottom(self, idx: int) -> Optional[Dict[str, Any]]:
        if self.candidate_swing is None:
            self.candidate_swing = idx
        high = self.highs[idx]
        low = self.lows[idx]
        close = self.closes[idx]
        if self.swing_state == "SEARCH_PEAK":
            if high > self.highs[self.candidate_swing]:
                self.candidate_swing = idx
            elif close < self.lows[self.candidate_swing]:
                peak_idx = self.candidate_swing
                item = self._record_extrema("Peak", peak_idx, idx)
                self.peaks.append(item)
                self.swing_state = "SEARCH_BOTTOM"
                self.candidate_swing = self._min_index(peak_idx, idx)
                self.events.append({"time": item["confirmed_at_time"], "type": "PEAK_CONFIRMED", **item})
                return item
            return None
        if low < self.lows[self.candidate_swing]:
            self.candidate_swing = idx
        elif close > self.highs[self.candidate_swing]:
            bottom_idx = self.candidate_swing
            item = self._record_extrema("Bottom", bottom_idx, idx)
            self.bottoms.append(item)
            self.swing_state = "SEARCH_PEAK"
            self.candidate_swing = self._max_index(bottom_idx, idx)
            self.events.append({"time": item["confirmed_at_time"], "type": "BOTTOM_CONFIRMED", **item})
            return item
        return None

    def _build_triangle(self, decision_idx: int) -> Optional[Dict[str, Any]]:
        if len(self.peaks) < 2 or len(self.bottoms) < 2:
            return None
        peak_a, peak_b = self.peaks[-2]["idx"], self.peaks[-1]["idx"]
        bottom_a, bottom_b = self.bottoms[-2]["idx"], self.bottoms[-1]["idx"]
        if peak_b <= peak_a or bottom_b <= bottom_a:
            return None
        if self.highs[peak_b] >= self.highs[peak_a]:
            return None
        if self.lows[bottom_b] <= self.lows[bottom_a]:
            return None
        start_idx = min(peak_a, bottom_a)
        end_idx = max(peak_b, bottom_b)
        span = end_idx - start_idx
        if span < MIN_TRIANGLE_SPAN_BARS or end_idx > decision_idx:
            return None
        upper = {
            "kind": "upper_triangle_peak_peak",
            "x1": peak_a,
            "y1": self.highs[peak_a],
            "time1": _iso(self.times[peak_a]),
            "x2": peak_b,
            "y2": self.highs[peak_b],
            "time2": _iso(self.times[peak_b]),
            "anchor_a_idx": peak_a,
            "anchor_a_time": _iso(self.times[peak_a]),
            "anchor_a_price": self.highs[peak_a],
            "anchor_b_idx": peak_b,
            "anchor_b_time": _iso(self.times[peak_b]),
            "anchor_b_price": self.highs[peak_b],
            "price1": self.highs[peak_a],
            "price2": self.highs[peak_b],
        }
        lower = {
            "kind": "lower_triangle_bottom_bottom",
            "x1": bottom_a,
            "y1": self.lows[bottom_a],
            "time1": _iso(self.times[bottom_a]),
            "x2": bottom_b,
            "y2": self.lows[bottom_b],
            "time2": _iso(self.times[bottom_b]),
            "anchor_a_idx": bottom_a,
            "anchor_a_time": _iso(self.times[bottom_a]),
            "anchor_a_price": self.lows[bottom_a],
            "anchor_b_idx": bottom_b,
            "anchor_b_time": _iso(self.times[bottom_b]),
            "anchor_b_price": self.lows[bottom_b],
            "price1": self.lows[bottom_a],
            "price2": self.lows[bottom_b],
        }
        apex_idx = _compute_apex_idx(upper, lower)
        if apex_idx is None or apex_idx <= end_idx:
            return None
        if apex_idx > end_idx + max(10.0, span * MAX_APEX_EXTENSION_MULTIPLE):
            return None
        upper_start = _line_value_at(upper, start_idx)
        lower_start = _line_value_at(lower, start_idx)
        upper_end = _line_value_at(upper, end_idx)
        lower_end = _line_value_at(lower, end_idx)
        width_start = upper_start - lower_start
        width_end = upper_end - lower_end
        if width_start <= 0 or width_end <= 0 or width_end >= width_start:
            return None
        display_end_idx = min(len(self.candles) - 1, max(end_idx, int(round(apex_idx))))
        for line in (upper, lower):
            line["display_start_idx"] = start_idx
            line["display_start_time"] = _iso(self.times[start_idx])
            line["display_end_idx"] = display_end_idx
            line["display_end_time"] = _iso(self.times[display_end_idx])
            line["display_end_price"] = round(_line_value_at(line, display_end_idx), 6)
        return {
            "triangle_id": self.next_triangle_id,
            "start_idx": start_idx,
            "end_idx": end_idx,
            "created_at_idx": decision_idx,
            "active_from_idx": decision_idx + 1,
            "apex_idx": apex_idx,
            "width_start": width_start,
            "width_end": width_end,
            "upper_line": upper,
            "lower_line": lower,
        }

    def _activate_new_triangle(self, triangle: Dict[str, Any], signal_time: datetime) -> None:
        if self.active_triangle is not None:
            old = dict(self.active_triangle)
            old["status"] = "replaced_by_newer_triangle"
            self.triangles.append(old)
            self.triangles_replaced += 1
        self.active_triangle = triangle
        self.next_triangle_id += 1
        self.triangles_created += 1
        self.events.append(
            {
                "time": _iso(signal_time),
                "type": "TRIANGLE_CONFIRMED",
                "triangle_id": triangle["triangle_id"],
                "upper_line": triangle["upper_line"],
                "lower_line": triangle["lower_line"],
                "apex_idx": round(float(triangle["apex_idx"]), 4),
            }
        )

    def _process_closed_candle(self, decision_idx: int, has_open_position: bool) -> Optional[Dict[str, Any]]:
        signal_time = self._candle_close_time(decision_idx)
        if signal_time is None:
            return None
        intent = None
        if not has_open_position and self.active_triangle is not None:
            intent = self._maybe_breakout(decision_idx, signal_time)
        new_extrema = self._update_peak_bottom(decision_idx)
        if new_extrema is not None:
            triangle = self._build_triangle(decision_idx)
            if triangle is not None:
                self._activate_new_triangle(triangle, signal_time)
        return intent

    def _maybe_breakout(self, decision_idx: int, signal_time: datetime) -> Optional[Dict[str, Any]]:
        triangle = self.active_triangle
        assert triangle is not None
        if decision_idx < int(triangle["active_from_idx"]):
            return None
        if decision_idx > int(round(float(triangle["apex_idx"]))) + MAX_BREAKOUT_BARS_AFTER_APEX:
            expired = dict(triangle)
            expired["status"] = "expired_no_breakout"
            self.triangles.append(expired)
            self.active_triangle = None
            self.triangles_expired += 1
            return None
        close_price = self.closes[decision_idx]
        previous_close = self.closes[decision_idx - 1] if decision_idx > 0 else close_price
        upper_value = _line_value_at(triangle["upper_line"], decision_idx)
        previous_upper = _line_value_at(triangle["upper_line"], decision_idx - 1)
        if not (previous_close <= previous_upper and close_price > upper_value):
            self.skipped_not_breakout += 1
            return None
        entry_price = close_price
        stop_price = entry_price * (1.0 - self.base_ratio)
        take_profit_price = entry_price * (1.0 + self.base_ratio * self.tp_r_multiple)
        signal_line = dict(triangle["upper_line"])
        signal_line["display_end_idx"] = decision_idx
        signal_line["display_end_time"] = _iso(signal_time)
        signal_line["display_end_price"] = round(upper_value, 6)
        triangle_lines = {
            "upper_line": signal_line,
            "lower_line": triangle["lower_line"],
            "apex_idx": triangle["apex_idx"],
            "width_start": triangle["width_start"],
            "width_end": triangle["width_end"],
        }
        self.long_breakouts += 1
        finalized = dict(triangle)
        finalized["status"] = "breakout_up_entered"
        finalized["breakout"] = {"idx": decision_idx, "time": _iso(signal_time), "price": round(entry_price, 4)}
        self.triangles.append(finalized)
        self.active_triangle = None
        self.events.append(
            {
                "time": _iso(signal_time),
                "type": "TRIANGLE_LONG_BREAKOUT_SIGNAL",
                "triangle_id": triangle["triangle_id"],
                "side": "BUY",
                "entry_price": round(entry_price, 4),
                "break_level": round(upper_value, 4),
                "previous_close": round(previous_close, 4),
                "close": round(close_price, 4),
                "stop_price": round(stop_price, 4),
                "take_profit_price": round(take_profit_price, 4),
                "base_ratio": self.base_ratio,
                "tp_r_multiple": self.tp_r_multiple,
                "signal_line": signal_line,
            }
        )
        return {
            "order_type": "TRIANGLE_PEAK_BOTTOM_LONG_BREAKOUT_MARKET",
            "side": "BUY",
            "triangle_id": triangle["triangle_id"],
            "triangle_type": "converging_peak_bottom",
            "triangle_lines": triangle_lines,
            "breakout_direction": "up",
            "signal_time": _iso(signal_time),
            "created_time": _iso(signal_time),
            "active_from": _iso(signal_time),
            "expires_at": _iso(signal_time + SIGNAL_DELTA),
            "entry_price": entry_price,
            "stop_price": stop_price,
            "take_profit_price": take_profit_price,
            "execution_type": "MARKET",
            "setup_entry_price": entry_price,
            "base_ratio": self.base_ratio,
            "tp_r_multiple": self.tp_r_multiple,
            "signal_line": signal_line,
            "status": "PENDING",
        }

    def drain_events(self) -> List[Dict[str, Any]]:
        events = list(self.events)
        self.events = []
        return events

    def summary(self) -> Dict[str, Any]:
        return {
            "signals_processed": self.signals_processed,
            "confirmed_peaks": len(self.peaks),
            "confirmed_bottoms": len(self.bottoms),
            "triangles_created": self.triangles_created,
            "triangles_replaced": self.triangles_replaced,
            "triangles_expired": self.triangles_expired,
            "long_breakouts": self.long_breakouts,
            "skipped_not_breakout": self.skipped_not_breakout,
            "base_ratio": self.base_ratio,
            "tp_r_multiple": self.tp_r_multiple,
            "strategy_mode": "peak_bottom_triangle_long_breakout",
        }


def run_strategy_5m_simulation(
    candles_1h: List[Dict[str, Any]],
    candles_5m: List[Dict[str, Any]],
    *,
    order_notional_usd: float = ORDER_NOTIONAL_USD,
    round_trip_fee_bps: float = ROUND_TRIP_FEE_BPS,
    base_ratio: float = BASE_RATIO,
    tp_r_multiple: float = TP_R_MULTIPLE,
    provider: str = PROVIDER,
    keep_events: bool = False,
) -> Dict[str, Any]:
    adapter = TrianglePeakBottomLongBreakoutAdapter(
        candles_1h,
        base_ratio=base_ratio,
        tp_r_multiple=tp_r_multiple,
    )
    result = TimelineBacktestEngine(
        adapter,
        candles_5m,
        execution_interval=EXECUTION_INTERVAL,
        order_notional_usd=order_notional_usd,
        round_trip_fee_bps=round_trip_fee_bps,
        base_ratio=base_ratio,
        tp_r_multiple=tp_r_multiple,
        trace_execution="none",
    ).run()
    result["strategy_name"] = STRATEGY_NAME
    result["strategy"] = STRATEGY_NAME
    result["summary"]["strategy"] = STRATEGY_NAME
    result["triangles"] = adapter.triangles
    for trade in result.get("trades") or []:
        trade["strategy"] = STRATEGY_NAME
    result.setdefault("meta", {}).update(
        {
            "provider": provider,
            "symbol": SYMBOL,
            "signal_interval": SIGNAL_INTERVAL,
            "execution_interval": EXECUTION_INTERVAL,
            "fill_assumption": "Triangle breakout is confirmed after a completed 1h candle close. BUY entry is MARKET at the next 5m execution candle open.",
            "triangle_rule": "Use two consecutive confirmed Peaks for the upper line and two consecutive confirmed Bottoms for the lower line. Upper line must slope down, lower line must slope up, and both lines must converge to a future apex.",
            "order_rule": "Long only when completed 1h close crosses above the projected upper triangle line.",
            "risk_rule": "Initial stop is entry - R, take profit is entry + 3R; TimelineBacktestEngine applies R-step trailing STL.",
            "base_ratio": base_ratio,
            "tp_r_multiple": tp_r_multiple,
        }
    )
    result["meta"]["validation"] = _validate_basic_no_lookahead(result)
    if not keep_events:
        result["events"] = []
        result["pending_orders"] = []
    return result


def run_strategy(
    *,
    start_date: str = START_DATE,
    end_date: str = END_DATE,
    provider: str = PROVIDER,
    base_ratio: float = BASE_RATIO,
    keep_events: bool = False,
) -> Dict[str, Any]:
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
    if not candles_1h or not candles_5m:
        raise SystemExit("Missing 1h or 5m candles for requested range.")
    result = run_strategy_5m_simulation(
        candles_1h,
        candles_5m,
        base_ratio=base_ratio,
        provider=provider,
        keep_events=keep_events,
    )
    result.setdefault("meta", {}).update(
        {
            "requested_start_date": start_date,
            "requested_end_date": end_date,
            "actual_1h_start": candles_1h[0].get("timestamp"),
            "actual_1h_end": candles_1h[-1].get("timestamp"),
            "actual_5m_start": candles_5m[0].get("timestamp"),
            "actual_5m_end": candles_5m[-1].get("timestamp"),
        }
    )
    return result


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run 1H Peak/Bottom converging triangle long breakout strategy.")
    parser.add_argument("--start-date", default=START_DATE)
    parser.add_argument("--end-date", default=END_DATE)
    parser.add_argument("--provider", default=PROVIDER)
    parser.add_argument("--base-ratio", type=float, default=BASE_RATIO)
    parser.add_argument("--keep-events", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    result = run_strategy(
        start_date=args.start_date,
        end_date=args.end_date,
        provider=args.provider,
        base_ratio=args.base_ratio,
        keep_events=args.keep_events,
    )
    report_dir = Path(__file__).resolve().parent / "reports"
    report_dir.mkdir(parents=True, exist_ok=True)
    pnl_token = int(round(_to_float(result["summary"]["net_profit"])))
    win_rate_token = f"{_to_float(result['summary']['win_rate']):.2f}".replace(".", "_")
    ratio_token = f"{args.base_ratio * 100:.1f}".replace(".", "p")
    output_path = report_dir / f"{REPORT_PREFIX}_base_{ratio_token}_5m_timeline_pnl_{pnl_token}_wr_{win_rate_token}.json"
    output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print("output=", output_path)
    print("summary=", json.dumps(result["summary"], ensure_ascii=False))


if __name__ == "__main__":
    main()
