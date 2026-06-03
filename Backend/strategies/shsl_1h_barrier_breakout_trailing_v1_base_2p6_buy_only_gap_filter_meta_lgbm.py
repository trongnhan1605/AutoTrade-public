from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional

import pandas as pd

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from DB import get_chart_data
from backtesting.engine import TimelineBacktestEngine, _to_float
from strategies.predictModel.meta_label_lightgbm import (
    build_timeframe_feature_frames,
    combine_features_at_time,
    setup_static_features,
)
from strategies.shsl_1h_barrier_breakout_trailing_v1_base_2p0 import (
    END_DATE,
    EXECUTION_INTERVAL,
    SIGNAL_INTERVAL,
    START_DATE,
    _validate_basic_no_lookahead,
)
from strategies.shsl_1h_barrier_breakout_trailing_v1_base_2p6_buy_only_gap_filter import (
    BASE_RATIO,
    MIN_BREAK_GAP_RATIO,
    ShSl1hBarrierBreakoutBuyOnlyGapFilterAdapter,
)
from strategies.shsl_4h_barrier_requote_trailing_v1 import (
    BARRIER_MAX_PRICE_GAP_RATIO,
    ORDER_NOTIONAL_USD,
    PROVIDER,
    ROUND_TRIP_FEE_BPS,
    SYMBOL,
    TP_R_MULTIPLE,
    _iso,
)

STRATEGY_NAME = "SHSL_1H_Barrier_Breakout_Trailing_V1_Base_2p6_BUY_Only_Gap_Filter_Meta_LGBM"
REPORT_PREFIX = "shsl_1h_barrier_breakout_trailing_v1_base_2p6_buy_only_gap_filter_meta_lgbm"
DEFAULT_MODEL_PATH = (
    Path(__file__).resolve().parent
    / "predictModel"
    / "artifacts"
    / "meta_label_lightgbm"
    / "shsl_1h_barrier_breakout_trailing_v1_base_2p6_buy_only_gap_filter_5m_timeline_pnl_2290_wr_28_78_meta_lgbm.joblib"
)


class MetaLgbmFilterAdapter:
    strategy_name = STRATEGY_NAME

    def __init__(
        self,
        base_adapter: ShSl1hBarrierBreakoutBuyOnlyGapFilterAdapter,
        *,
        model_bundle: Dict[str, Any],
        feature_frames: Dict[str, pd.DataFrame],
        threshold: float,
    ) -> None:
        self.base_adapter = base_adapter
        self.model = model_bundle["model"]
        self.feature_cols = list(model_bundle["feature_cols"])
        self.feature_frames = feature_frames
        self.threshold = threshold
        self.events: List[Dict[str, Any]] = []
        self.filter_seen = 0
        self.filter_allowed = 0
        self.filter_rejected = 0
        self.filter_missing_features = 0

    def on_time(self, current_time, has_open_position: bool) -> List[Dict[str, Any]]:
        intents = self.base_adapter.on_time(current_time, has_open_position)
        allowed: List[Dict[str, Any]] = []
        for intent in intents:
            self.filter_seen += 1
            decision = self._score_intent(intent)
            event = {
                "time": intent.get("signal_time") or _iso(current_time),
                "type": "META_LGBM_FILTER_DECISION",
                "side": intent.get("side"),
                "entry_price": round(_to_float(intent.get("entry_price")), 4),
                "p_win": None if decision["p_win"] is None else round(float(decision["p_win"]), 6),
                "threshold": self.threshold,
                "allowed": decision["allowed"],
                "reason": decision["reason"],
            }
            self.events.append(event)
            if decision["allowed"]:
                self.filter_allowed += 1
                enriched = dict(intent)
                enriched["meta_lgbm_p_win"] = decision["p_win"]
                allowed.append(enriched)
            else:
                self.filter_rejected += 1
                if decision["reason"] == "missing_features":
                    self.filter_missing_features += 1
        return allowed

    def _score_intent(self, intent: Dict[str, Any]) -> Dict[str, Any]:
        static = setup_static_features(
            side=str(intent.get("side") or "").upper(),
            setup_entry_price=_to_float(intent.get("setup_entry_price", intent.get("entry_price"))),
            base_ratio=_to_float(intent.get("base_ratio")) or BASE_RATIO,
            tp_r_multiple=_to_float(intent.get("tp_r_multiple")) or TP_R_MULTIPLE,
            signal_line=dict(intent.get("signal_line") or {}),
        )
        row = combine_features_at_time(static, intent.get("signal_time"), self.feature_frames)
        x = pd.DataFrame([row]).reindex(columns=self.feature_cols)
        p_win = float(self.model.predict_proba(x)[0, 1])
        return {"allowed": p_win >= self.threshold, "p_win": p_win, "reason": "passed" if p_win >= self.threshold else "below_threshold"}

    def drain_events(self) -> List[Dict[str, Any]]:
        events = []
        drain = getattr(self.base_adapter, "drain_events", None)
        if callable(drain):
            events.extend(drain())
        events.extend(self.events)
        self.events = []
        return events

    def summary(self) -> Dict[str, Any]:
        summary = self.base_adapter.summary()
        summary.update(
            {
                "strategy": STRATEGY_NAME,
                "meta_lgbm_threshold": self.threshold,
                "meta_lgbm_filter_seen": self.filter_seen,
                "meta_lgbm_filter_allowed": self.filter_allowed,
                "meta_lgbm_filter_rejected": self.filter_rejected,
                "meta_lgbm_filter_missing_features": self.filter_missing_features,
                "meta_lgbm_note": "Research wrapper. Backtest is only unbiased if the model artifact was trained without future data for each tested signal.",
            }
        )
        return summary


def _load_model_bundle(model_path: Path) -> Dict[str, Any]:
    import joblib

    if not model_path.exists():
        raise FileNotFoundError(f"Missing meta-label model artifact: {model_path}")
    return joblib.load(model_path)


def run_strategy(
    *,
    start_date: str = START_DATE,
    end_date: str = END_DATE,
    provider: str = PROVIDER,
    threshold: float = 0.50,
    model_path: Path = DEFAULT_MODEL_PATH,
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

    base_adapter = ShSl1hBarrierBreakoutBuyOnlyGapFilterAdapter(
        candles_1h,
        base_ratio=BASE_RATIO,
        tp_r_multiple=TP_R_MULTIPLE,
        barrier_max_gap_ratio=BARRIER_MAX_PRICE_GAP_RATIO,
        min_break_gap_ratio=MIN_BREAK_GAP_RATIO,
    )
    adapter = MetaLgbmFilterAdapter(
        base_adapter,
        model_bundle=_load_model_bundle(model_path),
        feature_frames=build_timeframe_feature_frames(provider, SYMBOL),
        threshold=threshold,
    )
    engine = TimelineBacktestEngine(
        adapter,
        candles_5m,
        execution_interval=EXECUTION_INTERVAL,
        order_notional_usd=ORDER_NOTIONAL_USD,
        round_trip_fee_bps=ROUND_TRIP_FEE_BPS,
        base_ratio=BASE_RATIO,
        tp_r_multiple=TP_R_MULTIPLE,
        trace_execution="none",
    )
    result = engine.run()
    result["strategy_name"] = STRATEGY_NAME
    result["strategy"] = STRATEGY_NAME
    result["summary"]["strategy"] = STRATEGY_NAME
    for trade in result.get("trades") or []:
        trade["strategy"] = STRATEGY_NAME
    result.setdefault("meta", {}).update(
        {
            "provider": provider,
            "symbol": SYMBOL,
            "requested_start_date": start_date,
            "requested_end_date": end_date,
            "signal_interval": SIGNAL_INTERVAL,
            "execution_interval": EXECUTION_INTERVAL,
            "model_path": str(model_path),
            "meta_lgbm_threshold": threshold,
            "research_warning": "Do not treat this as live-valid unless the model was trained only on data before each signal.",
        }
    )
    if not keep_events:
        result["events"] = []
        result["pending_orders"] = []
    return result


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run SHSL base 2.6 BUY-only strategy with LightGBM meta-label filter.")
    parser.add_argument("--start-date", default=START_DATE)
    parser.add_argument("--end-date", default=END_DATE)
    parser.add_argument("--provider", default=PROVIDER)
    parser.add_argument("--threshold", type=float, default=0.50)
    parser.add_argument("--model-path", type=Path, default=DEFAULT_MODEL_PATH)
    parser.add_argument("--keep-events", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    result = run_strategy(
        start_date=args.start_date,
        end_date=args.end_date,
        provider=args.provider,
        threshold=args.threshold,
        model_path=args.model_path,
        keep_events=args.keep_events,
    )
    report_dir = Path(__file__).resolve().parent / "reports"
    report_dir.mkdir(parents=True, exist_ok=True)
    result["meta"]["validation"] = _validate_basic_no_lookahead(result)
    pnl_token = int(round(_to_float(result["summary"]["net_profit"])))
    win_rate_token = f"{_to_float(result['summary']['win_rate']):.2f}".replace(".", "_")
    threshold_token = str(args.threshold).replace(".", "p")
    output_path = report_dir / f"{REPORT_PREFIX}_thr_{threshold_token}_5m_timeline_pnl_{pnl_token}_wr_{win_rate_token}.json"
    output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print("output=", output_path)
    print("summary=", json.dumps(result["summary"], ensure_ascii=False))


if __name__ == "__main__":
    main()
