from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path
import sys
from typing import Any, Dict, List, Tuple

import numpy as np
import pandas as pd

BACKEND_DIR = Path(__file__).resolve().parents[2]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from DB import get_chart_data
from strategies.predictModel.data_pipeline import (
    FEATURES,
    build_feature_frame,
    candles_to_frame,
    make_sequences_multi_ohlc_logrel,
    reconstruct_usd,
    time_split,
)
from strategies.predictModel.Model import MODEL_BUILDERS
from strategies.predictModel.modeling import require_ml


PROVIDER = "binance"
SYMBOL = "BTCUSDT"
SIGNAL_INTERVAL = "1h"
WINDOW = 72
HORIZON = 12
REPORT_PREFIX = "predict_model_benchmark_close_12h"


@dataclass(frozen=True)
class BenchmarkConfig:
    provider: str = PROVIDER
    symbol: str = SYMBOL
    signal_interval: str = SIGNAL_INTERVAL
    window: int = WINDOW
    horizon: int = HORIZON
    epochs: int = 20
    batch_size: int = 256
    patience: int = 4
    scale_y: bool = False
    models: Tuple[str, ...] = tuple(MODEL_BUILDERS.keys())


def _report_dir() -> Path:
    path = Path(__file__).resolve().parent / "reports"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _load_bundle(config: BenchmarkConfig):
    candles = get_chart_data(provider=config.provider, interval=config.signal_interval, symbol=config.symbol)
    frame = candles_to_frame(candles)
    features = build_feature_frame(frame)
    bundle = make_sequences_multi_ohlc_logrel(features, window=config.window, horizon=config.horizon)
    splits = time_split(bundle)
    return features, bundle, splits


def _scale_x(x_train: np.ndarray, x_val: np.ndarray, x_test: np.ndarray):
    from sklearn.preprocessing import StandardScaler

    scaler = StandardScaler()
    scaler.fit(x_train.reshape(-1, x_train.shape[-1]))

    def transform(x: np.ndarray) -> np.ndarray:
        return scaler.transform(x.reshape(-1, x.shape[-1])).reshape(x.shape).astype(np.float32)

    return transform(x_train), transform(x_val), transform(x_test)


def _scale_y(y_train: np.ndarray, y_val: np.ndarray, y_test: np.ndarray):
    from sklearn.preprocessing import StandardScaler

    scaler = StandardScaler()
    scaler.fit(y_train)

    def transform(y: np.ndarray) -> np.ndarray:
        return scaler.transform(y).astype(np.float32)

    def inverse(y: np.ndarray) -> np.ndarray:
        return scaler.inverse_transform(y).astype(np.float32)

    return transform(y_train), transform(y_val), transform(y_test), inverse


def _close_target(y: np.ndarray, horizon: int) -> np.ndarray:
    return y.reshape(-1, horizon, 4)[:, :, 3].astype(np.float32)


def _usd_close_from_logrel(y_close_logrel: np.ndarray, base_close: np.ndarray) -> np.ndarray:
    return base_close.reshape(-1, 1) * np.exp(y_close_logrel)


def _metrics_by_step(name: str, pred_logrel: np.ndarray, true_logrel: np.ndarray, base_close: np.ndarray) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    pred = _usd_close_from_logrel(pred_logrel, base_close)
    true = _usd_close_from_logrel(true_logrel, base_close)
    rows: List[Dict[str, Any]] = []
    for step in range(pred.shape[1]):
        err = pred[:, step] - true[:, step]
        rows.append(
            {
                "model": name,
                "target": "Close",
                "step": step + 1,
                "mae": float(np.mean(np.abs(err))),
                "rmse": float(np.sqrt(np.mean(err * err))),
            }
        )
    summary = {
        "model": name,
        "close_avg_mae": float(np.mean([r["mae"] for r in rows])),
        "close_avg_rmse": float(np.mean([r["rmse"] for r in rows])),
    }
    return rows, summary


def run_benchmark(config: BenchmarkConfig) -> Dict[str, Any]:
    tf, callbacks, _, _, _ = require_ml()
    _, bundle, splits = _load_bundle(config)

    x_train, x_val, x_test = bundle.x[splits["train"]], bundle.x[splits["val"]], bundle.x[splits["test"]]
    y_train = _close_target(bundle.y[splits["train"]], config.horizon)
    y_val = _close_target(bundle.y[splits["val"]], config.horizon)
    y_test = _close_target(bundle.y[splits["test"]], config.horizon)
    base_test = bundle.base_close[splits["test"]]

    x_train_s, x_val_s, x_test_s = _scale_x(x_train, x_val, x_test)
    if config.scale_y:
        y_train_model, y_val_model, _, inverse_y = _scale_y(y_train, y_val, y_test)
    else:
        y_train_model, y_val_model = y_train, y_val

        def inverse_y(y: np.ndarray) -> np.ndarray:
            return y.astype(np.float32)

    detail_rows: List[Dict[str, Any]] = []
    summaries: List[Dict[str, Any]] = []

    rw_rows, rw_summary = _metrics_by_step("RandomWalk", np.zeros_like(y_test), y_test, base_test)
    detail_rows.extend(rw_rows)
    summaries.append(rw_summary)

    for name in config.models:
        if name not in MODEL_BUILDERS:
            raise ValueError(f"Unknown model '{name}'. Available: {sorted(MODEL_BUILDERS)}")
        builder = MODEL_BUILDERS[name]
        tf.keras.backend.clear_session()
        model = builder(config.window, len(FEATURES), config.horizon)
        history = model.fit(
            x_train_s,
            y_train_model,
            validation_data=(x_val_s, y_val_model),
            epochs=config.epochs,
            batch_size=config.batch_size,
            verbose=2,
            callbacks=[
                callbacks.EarlyStopping(monitor="val_loss", patience=config.patience, restore_best_weights=True),
                callbacks.ReduceLROnPlateau(monitor="val_loss", factor=0.5, patience=2, min_lr=1e-5),
            ],
        )
        pred = inverse_y(model.predict(x_test_s, batch_size=config.batch_size, verbose=0))
        rows, summary = _metrics_by_step(name, pred, y_test, base_test)
        summary["epochs_ran"] = len(history.history.get("loss", []))
        summary["best_val_loss"] = float(min(history.history.get("val_loss", [np.nan])))
        detail_rows.extend(rows)
        summaries.append(summary)

    summary_df = pd.DataFrame(summaries)
    baseline_mae = float(summary_df.loc[summary_df["model"] == "RandomWalk", "close_avg_mae"].iloc[0])
    baseline_rmse = float(summary_df.loc[summary_df["model"] == "RandomWalk", "close_avg_rmse"].iloc[0])
    summary_df["mae_impr_vs_rw_pct"] = (baseline_mae - summary_df["close_avg_mae"]) / baseline_mae * 100.0
    summary_df["rmse_impr_vs_rw_pct"] = (baseline_rmse - summary_df["close_avg_rmse"]) / baseline_rmse * 100.0
    summary_df = summary_df.sort_values("close_avg_mae")

    report_dir = _report_dir()
    summary_path = report_dir / f"{REPORT_PREFIX}_summary.csv"
    detail_path = report_dir / f"{REPORT_PREFIX}_by_step.csv"
    json_path = report_dir / f"{REPORT_PREFIX}.json"
    summary_df.to_csv(summary_path, index=False)
    pd.DataFrame(detail_rows).to_csv(detail_path, index=False)
    result = {
        "config": config.__dict__,
        "samples": {
            "train": int(len(x_train)),
            "val": int(len(x_val)),
            "test": int(len(x_test)),
        },
        "summary_path": str(summary_path),
        "detail_path": str(detail_path),
        "summary": summary_df.to_dict("records"),
    }
    json_path.write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark close forecasting models on BTCUSDT 1h")
    parser.add_argument("--provider", default=PROVIDER)
    parser.add_argument("--symbol", default=SYMBOL)
    parser.add_argument("--signal-interval", default=SIGNAL_INTERVAL)
    parser.add_argument("--epochs", type=int, default=20)
    parser.add_argument("--batch-size", type=int, default=256)
    parser.add_argument("--patience", type=int, default=4)
    parser.add_argument(
        "--scale-y",
        action="store_true",
        help="Fit target scaler on train only, then inverse predictions before USD metrics.",
    )
    parser.add_argument(
        "--models",
        default=",".join(MODEL_BUILDERS.keys()),
        help=f"Comma-separated model names. Available: {','.join(MODEL_BUILDERS.keys())}",
    )
    args = parser.parse_args()
    result = run_benchmark(
        BenchmarkConfig(
            provider=args.provider,
            symbol=args.symbol,
            signal_interval=args.signal_interval,
            epochs=args.epochs,
            batch_size=args.batch_size,
            patience=args.patience,
            scale_y=args.scale_y,
            models=tuple(name.strip() for name in args.models.split(",") if name.strip()),
        )
    )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
