from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path
import sys
from typing import Any, Dict, List, Sequence, Tuple

import numpy as np
import pandas as pd

BACKEND_DIR = Path(__file__).resolve().parents[2]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from DB import get_chart_data
from strategies.predictModel.Model.lightgbm_meta import build_lightgbm_meta_classifier

PROVIDER = "binance"
SYMBOL = "BTCUSDT"
DEFAULT_REPORT = (
    Path(__file__).resolve().parents[1]
    / "reports"
    / "shsl_1h_barrier_breakout_trailing_v1_base_2p6_buy_only_gap_filter_5m_timeline_pnl_2290_wr_28_78.json"
)


@dataclass(frozen=True)
class MetaLabelConfig:
    report_path: Path = DEFAULT_REPORT
    provider: str = PROVIDER
    symbol: str = SYMBOL
    train_ratio: float = 0.70
    random_state: int = 42


EXCLUDED_MODEL_COLUMNS = {"trade_id", "entry_time", "exit_time", "side", "exit_reason", "label", "net_pnl", "r_multiple"}


def _output_dir() -> Path:
    path = Path(__file__).resolve().parent / "reports" / "meta_label_lightgbm"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _artifact_dir() -> Path:
    path = Path(__file__).resolve().parent / "artifacts" / "meta_label_lightgbm"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _parse_time(value: Any) -> pd.Timestamp:
    ts = pd.to_datetime(value, errors="coerce")
    if pd.isna(ts):
        return pd.NaT
    if getattr(ts, "tzinfo", None) is not None:
        ts = ts.tz_convert("Asia/Saigon").tz_localize(None)
    return ts


def _to_float(value: Any, default: float = np.nan) -> float:
    try:
        if value is None:
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _candles_to_close_frame(candles: Sequence[Dict[str, Any]]) -> pd.DataFrame:
    df = pd.DataFrame(list(candles or []))
    if df.empty:
        raise ValueError("No candles returned from database.")
    time_col = "Close_time" if "Close_time" in df.columns else "timestamp"
    rename_map = {
        "Open": "Open_price",
        "High": "High_price",
        "Low": "Low_price",
        "Close": "Close_price",
        "open": "Open_price",
        "high": "High_price",
        "low": "Low_price",
        "close": "Close_price",
        "volume": "Volume",
    }
    df = df.rename(columns={k: v for k, v in rename_map.items() if k in df.columns and v not in df.columns})
    required = ["Open_price", "High_price", "Low_price", "Close_price", "Volume"]
    missing = [col for col in required if col not in df.columns]
    if missing:
        raise ValueError(f"Missing candle columns: {missing}")
    df["time"] = pd.to_datetime(df[time_col], errors="coerce")
    if getattr(df["time"].dt, "tz", None) is not None:
        df["time"] = df["time"].dt.tz_convert("Asia/Saigon").dt.tz_localize(None)
    for col in required:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    return df.dropna(subset=["time", *required]).sort_values("time").drop_duplicates("time").set_index("time")


def _rsi(close: pd.Series, period: int = 14) -> pd.Series:
    delta = close.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.rolling(period, min_periods=period).mean()
    avg_loss = loss.rolling(period, min_periods=period).mean()
    rs = avg_gain / (avg_loss + 1e-12)
    return 100.0 - (100.0 / (1.0 + rs))


def _rolling_slope_log(close: pd.Series, window: int) -> pd.Series:
    x = np.arange(window, dtype=np.float64)
    x = x - x.mean()
    denom = float(np.sum(x * x))

    def slope(values: np.ndarray) -> float:
        y = np.log(np.maximum(values.astype(np.float64), 1e-12))
        y = y - y.mean()
        return float(np.sum(x * y) / denom)

    return close.rolling(window, min_periods=window).apply(slope, raw=True)


def _timeframe_features(frame: pd.DataFrame, prefix: str, slope_window: int, range_window: int) -> pd.DataFrame:
    out = pd.DataFrame(index=frame.index)
    close = frame["Close_price"]
    high = frame["High_price"]
    low = frame["Low_price"]
    open_ = frame["Open_price"]
    volume = frame["Volume"]

    prev_close = close.shift(1)
    tr = pd.concat([(high - low), (high - prev_close).abs(), (low - prev_close).abs()], axis=1).max(axis=1)
    atr = tr.rolling(14, min_periods=14).mean()
    log_vol = np.log(volume.clip(lower=0) + 1.0)
    vol_mean = log_vol.rolling(48, min_periods=20).mean()
    vol_std = log_vol.rolling(48, min_periods=20).std()
    ret = np.log(close / close.shift(1))
    ret_std = ret.rolling(48, min_periods=20).std()
    atr_pct = atr / close
    atr_q33 = atr_pct.rolling(200, min_periods=60).quantile(0.33)
    atr_q66 = atr_pct.rolling(200, min_periods=60).quantile(0.66)

    out[f"{prefix}_rsi14"] = _rsi(close)
    out[f"{prefix}_atr_pct"] = atr_pct
    out[f"{prefix}_volume_z"] = (log_vol - vol_mean) / (vol_std + 1e-12)
    out[f"{prefix}_range_pct"] = (high - low) / close
    out[f"{prefix}_body_pct"] = (close - open_) / close
    out[f"{prefix}_ret1"] = ret
    out[f"{prefix}_ret_std48"] = ret_std
    out[f"{prefix}_trend_slope"] = _rolling_slope_log(close, slope_window)
    out[f"{prefix}_ema_fast_slow_pct"] = (close.ewm(span=12, adjust=False).mean() - close.ewm(span=26, adjust=False).mean()) / close
    out[f"{prefix}_dist_to_roll_high"] = (high.rolling(range_window, min_periods=range_window).max() - close) / close
    out[f"{prefix}_dist_to_roll_low"] = (close - low.rolling(range_window, min_periods=range_window).min()) / close
    out[f"{prefix}_vol_regime"] = np.select([atr_pct <= atr_q33, atr_pct >= atr_q66], [0.0, 2.0], default=1.0)
    return out.replace([np.inf, -np.inf], np.nan)


def build_timeframe_feature_frames(provider: str = PROVIDER, symbol: str = SYMBOL) -> Dict[str, pd.DataFrame]:
    candles_1h = get_chart_data(provider=provider, interval="1h", symbol=symbol, include_flags=False)
    candles_4h = get_chart_data(provider=provider, interval="4h", symbol=symbol, include_flags=False)
    candles_1d = get_chart_data(provider=provider, interval="1d", symbol=symbol, include_flags=False)
    return {
        "h1": _timeframe_features(_candles_to_close_frame(candles_1h), "h1", 24, 72),
        "h4": _timeframe_features(_candles_to_close_frame(candles_4h), "h4", 20, 42),
        "d1": _timeframe_features(_candles_to_close_frame(candles_1d), "d1", 20, 90),
    }


def _initial_trade_prices(side: str, setup_entry_price: float, base_ratio: float, tp_r_multiple: float) -> Tuple[float, float]:
    if side == "BUY":
        return setup_entry_price * (1.0 - base_ratio), setup_entry_price * (1.0 + base_ratio * tp_r_multiple)
    if side == "SELL":
        return setup_entry_price * (1.0 + base_ratio), setup_entry_price * (1.0 - base_ratio * tp_r_multiple)
    return np.nan, np.nan


def setup_static_features(
    *,
    side: str,
    setup_entry_price: float,
    base_ratio: float,
    tp_r_multiple: float,
    signal_line: Dict[str, Any],
) -> Dict[str, float]:
    side = str(side or "").upper()
    side_sign = 1.0 if side == "BUY" else -1.0 if side == "SELL" else 0.0
    initial_stop_price, initial_take_profit_price = _initial_trade_prices(side, setup_entry_price, base_ratio, tp_r_multiple)
    break_level = _to_float(signal_line.get("display_end_price", signal_line.get("price2")))
    anchor_a_idx = _to_float(signal_line.get("anchor_a_idx", signal_line.get("x1")))
    anchor_b_idx = _to_float(signal_line.get("anchor_b_idx", signal_line.get("x2")))
    display_end_idx = _to_float(signal_line.get("display_end_idx"))
    price1 = _to_float(signal_line.get("price1", signal_line.get("y1")))
    price2 = _to_float(signal_line.get("price2", signal_line.get("y2")))
    return {
        "side_sign": side_sign,
        "entry_price": setup_entry_price,
        "initial_stop_price": initial_stop_price,
        "initial_take_profit_price": initial_take_profit_price,
        "base_ratio": base_ratio,
        "tp_r_multiple": tp_r_multiple,
        "barrier_size": abs(setup_entry_price - initial_stop_price) / max(setup_entry_price, 1e-12),
        "tp_distance": abs(initial_take_profit_price - setup_entry_price) / max(setup_entry_price, 1e-12),
        "risk_reward": abs(initial_take_profit_price - setup_entry_price) / max(abs(setup_entry_price - initial_stop_price), 1e-12),
        "break_level": break_level,
        "gap_filter_value": side_sign * (setup_entry_price - break_level) / max(setup_entry_price, 1e-12),
        "entry_distance": abs(setup_entry_price - break_level) / max(setup_entry_price, 1e-12),
        "barrier_line_slope": (price2 - price1) / max(abs(anchor_b_idx - anchor_a_idx), 1e-12),
        "barrier_line_slope_pct": ((price2 - price1) / max(price1, 1e-12)) / max(abs(anchor_b_idx - anchor_a_idx), 1e-12),
        "barrier_age_bars": display_end_idx - anchor_b_idx,
        "barrier_anchor_gap_pct": abs(price1 - price2) / max(setup_entry_price, 1e-12),
    }


def combine_features_at_time(
    static_features: Dict[str, float],
    entry_time: Any,
    timeframe_features: Dict[str, pd.DataFrame],
) -> Dict[str, float]:
    row = dict(static_features)
    ts = _parse_time(entry_time)
    for features in timeframe_features.values():
        eligible = features.loc[features.index <= ts]
        latest = eligible.iloc[-1] if not eligible.empty else None
        for col in features.columns:
            row[col] = np.nan if latest is None else float(latest[col])
    return row


def feature_columns(dataset: pd.DataFrame) -> List[str]:
    return [col for col in dataset.columns if col not in EXCLUDED_MODEL_COLUMNS]


def _load_report_trades(path: Path) -> Tuple[Dict[str, Any], pd.DataFrame]:
    data = json.loads(path.read_text(encoding="utf-8"))
    rows: List[Dict[str, Any]] = []
    for idx, trade in enumerate(data.get("trades") or []):
        meta = trade.get("meta") or {}
        line = meta.get("signal_line") or {}
        fill_entry_price = _to_float(trade.get("entry_price"))
        setup_entry_price = _to_float(meta.get("setup_entry_price"), fill_entry_price)
        base_ratio = _to_float(meta.get("base_ratio"))
        tp_r_multiple = _to_float(meta.get("tp_r_multiple"))
        side = str(trade.get("side") or "").upper()
        setup_features = setup_static_features(
            side=side,
            setup_entry_price=setup_entry_price,
            base_ratio=base_ratio,
            tp_r_multiple=tp_r_multiple,
            signal_line=line,
        )
        net_pnl = _to_float(trade.get("net_pnl", trade.get("pnl")))
        rows.append(
            {
                "trade_id": idx,
                "entry_time": _parse_time(trade.get("entry_time")),
                "exit_time": _parse_time(trade.get("exit_time")),
                "side": side,
                "net_pnl": net_pnl,
                "label": 1 if net_pnl > 0 else 0,
                "r_multiple": _to_float(trade.get("r_multiple")),
                "exit_reason": trade.get("exit_reason"),
                **setup_features,
            }
        )
    trades = pd.DataFrame(rows).dropna(subset=["entry_time", "entry_price", "net_pnl"]).sort_values("entry_time")
    return data, trades


def build_meta_label_dataset(config: MetaLabelConfig) -> pd.DataFrame:
    _, trades = _load_report_trades(config.report_path)
    feature_frames = build_timeframe_feature_frames(config.provider, config.symbol)

    dataset = trades.copy()
    for features in feature_frames.values():
        dataset = pd.merge_asof(
            dataset.sort_values("entry_time"),
            features.reset_index().rename(columns={"time": "feature_time"}),
            left_on="entry_time",
            right_on="feature_time",
            direction="backward",
        )
        dataset = dataset.drop(columns=["feature_time"])

    feature_cols = feature_columns(dataset)
    dataset[feature_cols] = dataset[feature_cols].astype(float)
    return dataset.replace([np.inf, -np.inf], np.nan).dropna(subset=feature_cols + ["label", "net_pnl"]).reset_index(drop=True)


def _classification_metrics(y_true: np.ndarray, y_prob: np.ndarray, threshold: float = 0.5) -> Dict[str, float]:
    from sklearn.metrics import accuracy_score, average_precision_score, f1_score, precision_score, recall_score, roc_auc_score

    y_pred = (y_prob >= threshold).astype(int)
    metrics = {
        "accuracy": float(accuracy_score(y_true, y_pred)),
        "precision": float(precision_score(y_true, y_pred, zero_division=0)),
        "recall": float(recall_score(y_true, y_pred, zero_division=0)),
        "f1": float(f1_score(y_true, y_pred, zero_division=0)),
        "avg_precision": float(average_precision_score(y_true, y_prob)),
    }
    if len(np.unique(y_true)) == 2:
        metrics["roc_auc"] = float(roc_auc_score(y_true, y_prob))
    else:
        metrics["roc_auc"] = float("nan")
    return metrics


def _pnl_summary(pnl: pd.Series) -> Dict[str, float]:
    pnl = pnl.astype(float)
    gross_profit = float(pnl[pnl > 0].sum())
    gross_loss = float(-pnl[pnl <= 0].sum())
    return {
        "trades": int(len(pnl)),
        "win_rate": float((pnl > 0).mean() * 100.0) if len(pnl) else 0.0,
        "net_pnl": float(pnl.sum()),
        "avg_pnl": float(pnl.mean()) if len(pnl) else 0.0,
        "profit_factor": float(gross_profit / gross_loss) if gross_loss > 0 else float("inf"),
    }


def _threshold_sweep(test_df: pd.DataFrame, y_prob: np.ndarray) -> pd.DataFrame:
    rows = []
    rows.append({"threshold": "all", **_pnl_summary(test_df["net_pnl"])})
    for threshold in np.arange(0.40, 0.81, 0.05):
        keep = y_prob >= threshold
        summary = _pnl_summary(test_df.loc[keep, "net_pnl"])
        summary["kept_pct"] = float(keep.mean() * 100.0)
        rows.append({"threshold": round(float(threshold), 2), **summary})
    return pd.DataFrame(rows)


def walk_forward_validate(
    dataset: pd.DataFrame,
    *,
    n_folds: int = 5,
    min_train: int = 120,
    threshold: float = 0.50,
    random_state: int = 42,
) -> Tuple[pd.DataFrame, pd.DataFrame]:
    feature_cols = feature_columns(dataset)
    n = len(dataset)
    remaining = n - min_train
    if remaining <= 0:
        raise ValueError(f"Need more than min_train={min_train} rows, got {n}.")
    fold_size = max(1, remaining // n_folds)
    fold_rows: List[Dict[str, Any]] = []
    pred_rows: List[pd.DataFrame] = []
    for fold in range(n_folds):
        train_end = min_train + fold * fold_size
        test_end = n if fold == n_folds - 1 else min(n, train_end + fold_size)
        if test_end <= train_end:
            continue
        train_df = dataset.iloc[:train_end].copy()
        test_df = dataset.iloc[train_end:test_end].copy()
        if train_df["label"].nunique() < 2 or test_df["label"].nunique() < 2:
            continue
        model = build_lightgbm_meta_classifier(random_state=random_state + fold)
        model.fit(train_df[feature_cols], train_df["label"])
        y_prob = model.predict_proba(test_df[feature_cols])[:, 1]
        metrics = _classification_metrics(test_df["label"].to_numpy(), y_prob, threshold=threshold)
        kept = y_prob >= threshold
        row = {
            "fold": fold + 1,
            "train_start": str(train_df["entry_time"].iloc[0]),
            "train_end": str(train_df["entry_time"].iloc[-1]),
            "test_start": str(test_df["entry_time"].iloc[0]),
            "test_end": str(test_df["entry_time"].iloc[-1]),
            "train_trades": int(len(train_df)),
            "test_trades": int(len(test_df)),
            "test_positive_rate": float(test_df["label"].mean()),
            **metrics,
            "baseline_net_pnl": _pnl_summary(test_df["net_pnl"])["net_pnl"],
            "baseline_win_rate": _pnl_summary(test_df["net_pnl"])["win_rate"],
            "filtered_trades": int(kept.sum()),
            "filtered_kept_pct": float(kept.mean() * 100.0),
            **{f"filtered_{k}": v for k, v in _pnl_summary(test_df.loc[kept, "net_pnl"]).items()},
        }
        fold_rows.append(row)
        scored = test_df[["trade_id", "entry_time", "side", "net_pnl", "label"]].copy()
        scored["fold"] = fold + 1
        scored["p_win"] = y_prob
        scored["kept"] = kept
        pred_rows.append(scored)
    return pd.DataFrame(fold_rows), pd.concat(pred_rows, ignore_index=True) if pred_rows else pd.DataFrame()


def train_and_test(config: MetaLabelConfig) -> Dict[str, Any]:
    import joblib

    dataset = build_meta_label_dataset(config)
    split_idx = int(len(dataset) * config.train_ratio)
    train_df = dataset.iloc[:split_idx].copy()
    test_df = dataset.iloc[split_idx:].copy()
    feature_cols = feature_columns(dataset)

    model = build_lightgbm_meta_classifier(random_state=config.random_state)
    model.fit(train_df[feature_cols], train_df["label"])
    train_prob = model.predict_proba(train_df[feature_cols])[:, 1]
    test_prob = model.predict_proba(test_df[feature_cols])[:, 1]

    output_dir = _output_dir()
    artifact_dir = _artifact_dir()
    stem = config.report_path.stem
    dataset_path = output_dir / f"{stem}_meta_dataset.csv"
    metrics_path = output_dir / f"{stem}_meta_lgbm_metrics.json"
    threshold_path = output_dir / f"{stem}_meta_lgbm_threshold_sweep.csv"
    feature_path = output_dir / f"{stem}_meta_lgbm_feature_importance.csv"
    model_path = artifact_dir / f"{stem}_meta_lgbm.joblib"

    threshold_df = _threshold_sweep(test_df, test_prob)
    importance_df = pd.DataFrame(
        {
            "feature": feature_cols,
            "importance": model.feature_importances_,
        }
    ).sort_values("importance", ascending=False)
    scored_test = test_df[["trade_id", "entry_time", "side", "net_pnl", "label"]].copy()
    scored_test["p_win"] = test_prob
    scored_test_path = output_dir / f"{stem}_meta_lgbm_test_predictions.csv"

    dataset.to_csv(dataset_path, index=False)
    threshold_df.to_csv(threshold_path, index=False)
    importance_df.to_csv(feature_path, index=False)
    scored_test.to_csv(scored_test_path, index=False)
    joblib.dump({"model": model, "feature_cols": feature_cols, "config": config.__dict__}, model_path)

    result = {
        "config": {
            "report_path": str(config.report_path),
            "provider": config.provider,
            "symbol": config.symbol,
            "train_ratio": config.train_ratio,
        },
        "samples": {
            "dataset": int(len(dataset)),
            "train": int(len(train_df)),
            "test": int(len(test_df)),
            "train_positive_rate": float(train_df["label"].mean()),
            "test_positive_rate": float(test_df["label"].mean()),
        },
        "train_metrics": _classification_metrics(train_df["label"].to_numpy(), train_prob),
        "test_metrics": _classification_metrics(test_df["label"].to_numpy(), test_prob),
        "baseline_test_pnl": _pnl_summary(test_df["net_pnl"]),
        "paths": {
            "dataset": str(dataset_path),
            "metrics": str(metrics_path),
            "threshold_sweep": str(threshold_path),
            "feature_importance": str(feature_path),
            "test_predictions": str(scored_test_path),
            "model": str(model_path),
        },
        "threshold_sweep": threshold_df.to_dict("records"),
        "top_features": importance_df.head(20).to_dict("records"),
    }
    metrics_path.write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return result


def run_walk_forward(
    config: MetaLabelConfig,
    *,
    n_folds: int = 5,
    min_train: int = 120,
    threshold: float = 0.50,
) -> Dict[str, Any]:
    dataset = build_meta_label_dataset(config)
    folds_df, predictions_df = walk_forward_validate(
        dataset,
        n_folds=n_folds,
        min_train=min_train,
        threshold=threshold,
        random_state=config.random_state,
    )
    output_dir = _output_dir()
    stem = config.report_path.stem
    folds_path = output_dir / f"{stem}_meta_lgbm_walk_forward_folds.csv"
    predictions_path = output_dir / f"{stem}_meta_lgbm_walk_forward_predictions.csv"
    metrics_path = output_dir / f"{stem}_meta_lgbm_walk_forward_metrics.json"
    folds_df.to_csv(folds_path, index=False)
    predictions_df.to_csv(predictions_path, index=False)
    baseline_pnl = float(folds_df["baseline_net_pnl"].sum()) if not folds_df.empty else 0.0
    filtered_pnl = float(folds_df["filtered_net_pnl"].sum()) if not folds_df.empty else 0.0
    result = {
        "config": {
            "report_path": str(config.report_path),
            "provider": config.provider,
            "symbol": config.symbol,
            "n_folds": n_folds,
            "min_train": min_train,
            "threshold": threshold,
        },
        "samples": {
            "dataset": int(len(dataset)),
            "validated_trades": int(folds_df["test_trades"].sum()) if not folds_df.empty else 0,
            "folds": int(len(folds_df)),
        },
        "aggregate": {
            "mean_roc_auc": float(folds_df["roc_auc"].mean()) if not folds_df.empty else float("nan"),
            "mean_avg_precision": float(folds_df["avg_precision"].mean()) if not folds_df.empty else float("nan"),
            "baseline_net_pnl": baseline_pnl,
            "filtered_net_pnl": filtered_pnl,
            "pnl_delta": filtered_pnl - baseline_pnl,
            "filtered_trades": int(folds_df["filtered_trades"].sum()) if not folds_df.empty else 0,
        },
        "paths": {
            "folds": str(folds_path),
            "predictions": str(predictions_path),
            "metrics": str(metrics_path),
        },
        "folds": folds_df.to_dict("records"),
    }
    metrics_path.write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Train/test LightGBM meta-label filter for SHSL trade reports.")
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    parser.add_argument("--provider", default=PROVIDER)
    parser.add_argument("--symbol", default=SYMBOL)
    parser.add_argument("--train-ratio", type=float, default=0.70)
    parser.add_argument("--random-state", type=int, default=42)
    parser.add_argument("--mode", choices=("holdout", "walk-forward"), default="holdout")
    parser.add_argument("--folds", type=int, default=5)
    parser.add_argument("--min-train", type=int, default=120)
    parser.add_argument("--threshold", type=float, default=0.50)
    args = parser.parse_args()
    config = MetaLabelConfig(
        report_path=args.report,
        provider=args.provider,
        symbol=args.symbol,
        train_ratio=args.train_ratio,
        random_state=args.random_state,
    )
    if args.mode == "walk-forward":
        result = run_walk_forward(
            config,
            n_folds=args.folds,
            min_train=args.min_train,
            threshold=args.threshold,
        )
    else:
        result = train_and_test(config)
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()
