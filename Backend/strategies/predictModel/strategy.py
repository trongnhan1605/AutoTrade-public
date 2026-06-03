from __future__ import annotations

import argparse
import json
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
import sys
from typing import Any, Dict, Optional

import numpy as np
import pandas as pd

BACKEND_DIR = Path(__file__).resolve().parents[2]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from DB import get_chart_data
from strategies.predictModel import STRATEGY_NAME
from strategies.predictModel.data_pipeline import (
    FEATURES,
    build_feature_frame,
    candles_to_frame,
    load_ohlcv_file,
    make_sequences_multi_ohlc_logrel,
    reconstruct_usd,
    time_split,
)
from strategies.predictModel.modeling import (
    build_ae_liteformer_forecaster,
    build_conv_autoencoder_multivar,
    require_ml,
)


REPORT_PREFIX = "predict_model_ae_liteformer_12h_v1"
PROVIDER = "binance"
SYMBOL = "BTCUSDT"
SIGNAL_INTERVAL = "1h"
WINDOW = 72
HORIZON = 12


@dataclass(frozen=True)
class PredictModelConfig:
    provider: str = PROVIDER
    symbol: str = SYMBOL
    signal_interval: str = SIGNAL_INTERVAL
    window: int = WINDOW
    horizon: int = HORIZON
    epochs_ae: int = 25
    epochs_forecast: int = 60
    batch_size: int = 64
    latent_dim: int = 32
    d_model: int = 128
    n_heads: int = 8
    n_layers: int = 4
    d_ff: int = 512
    dropout: float = 0.1


def _artifact_dir(config: PredictModelConfig) -> Path:
    path = Path(__file__).resolve().parent / "artifacts" / config.provider / config.symbol
    path.mkdir(parents=True, exist_ok=True)
    return path


def _report_dir() -> Path:
    path = Path(__file__).resolve().parent / "reports"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _to_dt(value: Any) -> Optional[datetime]:
    if isinstance(value, datetime):
        return value
    if pd.isna(value) or value is None:
        return None
    try:
        return pd.to_datetime(value).to_pydatetime()
    except Exception:
        return None


def _load_signal_frame(config: PredictModelConfig, data_file: Optional[str] = None) -> pd.DataFrame:
    if data_file:
        return load_ohlcv_file(data_file)
    candles = get_chart_data(provider=config.provider, interval=config.signal_interval, symbol=config.symbol)
    return candles_to_frame(candles)


def _prepare_bundle(config: PredictModelConfig, data_file: Optional[str] = None):
    df = _load_signal_frame(config, data_file=data_file)
    features = build_feature_frame(df)
    bundle = make_sequences_multi_ohlc_logrel(features, window=config.window, horizon=config.horizon)
    if len(bundle.x) < 100:
        raise ValueError(f"Not enough sequences for train/test: {len(bundle.x)}")
    return df, features, bundle


def train_model(config: PredictModelConfig, data_file: Optional[str] = None) -> Dict[str, Any]:
    _, callbacks, _, _, _ = require_ml()
    from sklearn.preprocessing import StandardScaler
    import joblib

    _, _, bundle = _prepare_bundle(config, data_file=data_file)
    splits = time_split(bundle)

    x_train, y_train = bundle.x[splits["train"]], bundle.y[splits["train"]]
    x_val, y_val = bundle.x[splits["val"]], bundle.y[splits["val"]]
    x_test, y_test = bundle.x[splits["test"]], bundle.y[splits["test"]]

    x_scaler = StandardScaler()
    y_scaler = StandardScaler()
    x_scaler.fit(x_train.reshape(-1, x_train.shape[-1]))
    y_scaler.fit(y_train)

    def scale_x(x: np.ndarray) -> np.ndarray:
        flat = x.reshape(-1, x.shape[-1])
        return x_scaler.transform(flat).reshape(x.shape)

    x_train_s, x_val_s, x_test_s = scale_x(x_train), scale_x(x_val), scale_x(x_test)
    y_train_s, y_val_s = y_scaler.transform(y_train), y_scaler.transform(y_val)

    ae, encoder = build_conv_autoencoder_multivar(
        config.window,
        len(FEATURES),
        latent_dim=config.latent_dim,
        dropout=config.dropout,
    )
    ae.fit(
        x_train_s,
        x_train_s,
        validation_data=(x_val_s, x_val_s),
        epochs=config.epochs_ae,
        batch_size=config.batch_size,
        verbose=1,
        callbacks=[
            callbacks.EarlyStopping(monitor="val_loss", patience=5, restore_best_weights=True),
            callbacks.ReduceLROnPlateau(monitor="val_loss", factor=0.5, patience=2, min_lr=1e-5),
        ],
    )

    encoder.trainable = False
    model = build_ae_liteformer_forecaster(
        ae_encoder=encoder,
        window=config.window,
        n_features=len(FEATURES),
        horizon=config.horizon,
        latent_dim=config.latent_dim,
        d_model=config.d_model,
        n_heads=config.n_heads,
        n_layers=config.n_layers,
        d_ff=config.d_ff,
        dropout=config.dropout,
    )
    history = model.fit(
        x_train_s,
        y_train_s,
        validation_data=(x_val_s, y_val_s),
        epochs=config.epochs_forecast,
        batch_size=config.batch_size,
        verbose=1,
        callbacks=[
            callbacks.EarlyStopping(monitor="val_loss", patience=8, restore_best_weights=True),
            callbacks.ReduceLROnPlateau(monitor="val_loss", factor=0.5, patience=3, min_lr=1e-5),
        ],
    )

    artifact_dir = _artifact_dir(config)
    paths = {
        "autoencoder": str(artifact_dir / f"ae_{config.window}_{config.horizon}.keras"),
        "model": str(artifact_dir / f"ae_liteformer_{config.window}_{config.horizon}.keras"),
        "x_scaler": str(artifact_dir / f"x_scaler_{config.window}_{config.horizon}.pkl"),
        "y_scaler": str(artifact_dir / f"y_scaler_{config.window}_{config.horizon}.pkl"),
        "config": str(artifact_dir / "config.json"),
    }
    ae.save(paths["autoencoder"])
    model.save(paths["model"])
    joblib.dump(x_scaler, paths["x_scaler"])
    joblib.dump(y_scaler, paths["y_scaler"])
    Path(paths["config"]).write_text(json.dumps(asdict(config), indent=2), encoding="utf-8")

    test_loss = model.evaluate(x_test_s, y_scaler.transform(y_test), verbose=0)
    return {
        "strategy": STRATEGY_NAME,
        "artifacts": paths,
        "samples": {"train": len(x_train), "val": len(x_val), "test": len(x_test)},
        "final_train_loss": float(history.history["loss"][-1]),
        "final_val_loss": float(history.history["val_loss"][-1]),
        "test_eval": [float(v) for v in (test_loss if isinstance(test_loss, list) else [test_loss])],
    }


def _load_artifacts(config: PredictModelConfig):
    _, _, _, models, _ = require_ml()
    import joblib

    artifact_dir = _artifact_dir(config)
    model_path = artifact_dir / f"ae_liteformer_{config.window}_{config.horizon}.keras"
    x_scaler_path = artifact_dir / f"x_scaler_{config.window}_{config.horizon}.pkl"
    y_scaler_path = artifact_dir / f"y_scaler_{config.window}_{config.horizon}.pkl"
    if not model_path.exists() or not x_scaler_path.exists() or not y_scaler_path.exists():
        raise FileNotFoundError(f"Missing model artifacts in {artifact_dir}. Run train first.")
    return models.load_model(model_path), joblib.load(x_scaler_path), joblib.load(y_scaler_path)


def predict_sequences(config: PredictModelConfig, data_file: Optional[str] = None, split: str = "test") -> pd.DataFrame:
    """Return model forecasts for strategy backtests outside predictModel."""
    _, _, bundle = _prepare_bundle(config, data_file=data_file)
    splits = time_split(bundle)
    sample_slice = splits[split] if split in splits else slice(0, len(bundle.x))
    x = bundle.x[sample_slice]
    base_close = bundle.base_close[sample_slice]
    signal_times = bundle.signal_times[sample_slice]
    target_times = bundle.target_times[sample_slice]

    model, x_scaler, y_scaler = _load_artifacts(config)
    x_s = x_scaler.transform(x.reshape(-1, x.shape[-1])).reshape(x.shape)
    pred_scaled = model.predict(x_s, verbose=0)
    pred_rel = y_scaler.inverse_transform(pred_scaled)
    pred_usd = reconstruct_usd(pred_rel, base_close, config.horizon)

    rows = []
    for i in range(len(x)):
        for step in range(config.horizon):
            rows.append(
                {
                    "signal_time": pd.Timestamp(signal_times[i]).isoformat(),
                    "target_time": pd.Timestamp(target_times[i][step]).isoformat(),
                    "step": step + 1,
                    "base_close": float(base_close[i]),
                    "Predicted Open": float(pred_usd["Open"][i, step]),
                    "Predicted High": float(pred_usd["High"][i, step]),
                    "Predicted Low": float(pred_usd["Low"][i, step]),
                    "Predicted Close": float(pred_usd["Close"][i, step]),
                }
            )
    return pd.DataFrame(rows)


def test_model(config: PredictModelConfig, data_file: Optional[str] = None) -> Dict[str, Any]:
    _, _, bundle = _prepare_bundle(config, data_file=data_file)
    splits = time_split(bundle)
    x_test = bundle.x[splits["test"]]
    y_test = bundle.y[splits["test"]]
    base_test = bundle.base_close[splits["test"]]

    model, x_scaler, y_scaler = _load_artifacts(config)
    x_test_s = x_scaler.transform(x_test.reshape(-1, x_test.shape[-1])).reshape(x_test.shape)
    pred_scaled = model.predict(x_test_s, verbose=0)
    pred_rel = y_scaler.inverse_transform(pred_scaled)
    pred_usd = reconstruct_usd(pred_rel, base_test, config.horizon)
    true_usd = reconstruct_usd(y_test, base_test, config.horizon)

    rows = []
    for target in ("Open", "High", "Low", "Close"):
        for step in range(config.horizon):
            err = pred_usd[target][:, step] - true_usd[target][:, step]
            rows.append(
                {
                    "target": target,
                    "step": step + 1,
                    "mae": float(np.mean(np.abs(err))),
                    "rmse": float(np.sqrt(np.mean(err * err))),
                }
            )

    metrics_df = pd.DataFrame(rows)
    report_path = _report_dir() / f"{REPORT_PREFIX}_metrics.csv"
    metrics_df.to_csv(report_path, index=False)
    return {
        "strategy": STRATEGY_NAME,
        "samples": int(len(x_test)),
        "metrics_path": str(report_path),
        "close_avg_rmse": float(metrics_df[metrics_df["target"] == "Close"]["rmse"].mean()),
        "close_avg_mae": float(metrics_df[metrics_df["target"] == "Close"]["mae"].mean()),
        "metrics": rows,
    }


def _config_from_args(args: argparse.Namespace) -> PredictModelConfig:
    return PredictModelConfig(
        provider=args.provider,
        symbol=args.symbol,
        signal_interval=args.signal_interval,
        epochs_ae=args.epochs_ae,
        epochs_forecast=args.epochs_forecast,
        batch_size=args.batch_size,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="AE LiteFormer 12-candle forecast model train/test")
    parser.add_argument("command", choices=["train", "test"])
    parser.add_argument("--provider", default=PROVIDER)
    parser.add_argument("--symbol", default=SYMBOL)
    parser.add_argument("--signal-interval", default=SIGNAL_INTERVAL)
    parser.add_argument("--data-file", default=None)
    parser.add_argument("--epochs-ae", type=int, default=25)
    parser.add_argument("--epochs-forecast", type=int, default=60)
    parser.add_argument("--batch-size", type=int, default=64)
    args = parser.parse_args()

    config = _config_from_args(args)
    result = train_model(config, data_file=args.data_file) if args.command == "train" else test_model(config, data_file=args.data_file)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
