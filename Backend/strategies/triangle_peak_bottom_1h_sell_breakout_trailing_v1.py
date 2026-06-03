from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from DB import get_chart_data
from backtesting.engine import TimelineBacktestEngine, _to_float
from strategies.shsl_1h_barrier_breakout_trailing_v1_base_2p0 import _validate_basic_no_lookahead
from strategies.shsl_4h_barrier_requote_trailing_v1 import (
    ORDER_NOTIONAL_USD,
    PROVIDER,
    ROUND_TRIP_FEE_BPS,
    SYMBOL,
    _iso,
)
from strategies.triangle_peak_bottom_1h_long_breakout_trailing_v1 import (
    BASE_RATIO,
    END_DATE,
    EXECUTION_INTERVAL,
    MAX_BREAKOUT_BARS_AFTER_APEX,
    SIGNAL_DELTA,
    SIGNAL_INTERVAL,
    START_DATE,
    TP_R_MULTIPLE,
    TrianglePeakBottomLongBreakoutAdapter,
    _line_value_at,
)

STRATEGY_NAME = "Triangle_PeakBottom_1H_Sell_Breakout_Trailing_V1"
REPORT_PREFIX = "triangle_peak_bottom_1h_sell_breakout_trailing_v1"


class TrianglePeakBottomSellBreakoutAdapter(TrianglePeakBottomLongBreakoutAdapter):
    strategy_name = STRATEGY_NAME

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
        lower_value = _line_value_at(triangle["lower_line"], decision_idx)
        previous_lower = _line_value_at(triangle["lower_line"], decision_idx - 1)
        if not (previous_close >= previous_lower and close_price < lower_value):
            self.skipped_not_breakout += 1
            return None

        entry_price = close_price
        stop_price = entry_price * (1.0 + self.base_ratio)
        take_profit_price = entry_price * (1.0 - self.base_ratio * self.tp_r_multiple)
        signal_line = dict(triangle["lower_line"])
        signal_line["display_end_idx"] = decision_idx
        signal_line["display_end_time"] = _iso(signal_time)
        signal_line["display_end_price"] = round(lower_value, 6)
        triangle_lines = {
            "upper_line": triangle["upper_line"],
            "lower_line": signal_line,
            "apex_idx": triangle["apex_idx"],
            "width_start": triangle["width_start"],
            "width_end": triangle["width_end"],
        }

        self.long_breakouts += 1
        finalized = dict(triangle)
        finalized["status"] = "breakout_down_entered"
        finalized["breakout"] = {"idx": decision_idx, "time": _iso(signal_time), "price": round(entry_price, 4)}
        self.triangles.append(finalized)
        self.active_triangle = None
        self.events.append(
            {
                "time": _iso(signal_time),
                "type": "TRIANGLE_SELL_BREAKOUT_SIGNAL",
                "triangle_id": triangle["triangle_id"],
                "side": "SELL",
                "entry_price": round(entry_price, 4),
                "break_level": round(lower_value, 4),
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
            "order_type": "TRIANGLE_PEAK_BOTTOM_SELL_BREAKOUT_MARKET",
            "side": "SELL",
            "triangle_id": triangle["triangle_id"],
            "triangle_type": "converging_peak_bottom",
            "triangle_lines": triangle_lines,
            "breakout_direction": "down",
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

    def summary(self) -> Dict[str, Any]:
        summary = super().summary()
        summary.update(
            {
                "strategy_mode": "peak_bottom_triangle_sell_breakout",
                "sell_breakouts": summary.pop("long_breakouts", 0),
                "long_breakouts": 0,
            }
        )
        return summary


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
    adapter = TrianglePeakBottomSellBreakoutAdapter(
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
            "fill_assumption": "Triangle breakout is confirmed after a completed 1h candle close. SELL entry is MARKET at the next 5m execution candle open.",
            "triangle_rule": "Use two consecutive confirmed Peaks for the upper line and two consecutive confirmed Bottoms for the lower line. Upper line must slope down, lower line must slope up, and both lines must converge to a future apex.",
            "order_rule": "Sell only when completed 1h close crosses below the projected lower triangle line.",
            "risk_rule": "Initial stop is entry + R, take profit is entry - 3R; TimelineBacktestEngine applies R-step trailing STL.",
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
    parser = argparse.ArgumentParser(description="Run 1H Peak/Bottom converging triangle sell breakout strategy.")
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
