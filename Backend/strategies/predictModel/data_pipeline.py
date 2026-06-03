from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd


FEATURES = ["log_open", "log_high", "log_low", "log_ret1", "log_volume", "RSI_norm"]
RAW_PRICE_COLUMNS = ["Open_price", "High_price", "Low_price", "Close_price"]
TARGET_NAMES = ["Open", "High", "Low", "Close"]


@dataclass(frozen=True)
class SequenceBundle:
    x: np.ndarray
    y: np.ndarray
    base_close: np.ndarray
    target_times: np.ndarray
    signal_times: np.ndarray
    feature_names: Sequence[str]


def to_float_series(series: pd.Series) -> pd.Series:
    if series.dtype == object:
        series = (
            series.astype(str)
            .str.replace("$", "", regex=False)
            .str.replace(",", "", regex=False)
            .str.replace("%", "", regex=False)
            .str.strip()
        )
    return pd.to_numeric(series, errors="coerce")


def compute_rsi(close: pd.Series, period: int = 14) -> pd.Series:
    delta = close.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.rolling(period).mean()
    avg_loss = loss.rolling(period).mean()
    rs = avg_gain / (avg_loss + 1e-9)
    return 100 - (100 / (1 + rs))


def candles_to_frame(candles: Iterable[Dict[str, Any]]) -> pd.DataFrame:
    rows = list(candles or [])
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows)
    if "Date" not in df.columns:
        df["Date"] = df.get("Open_time", df.get("timestamp"))
    return clean_ohlcv_frame(df)


def load_ohlcv_file(path: str | Path) -> pd.DataFrame:
    file_path = Path(path)
    if file_path.suffix.lower() in {".xlsx", ".xls"}:
        df = pd.read_excel(file_path)
    elif file_path.suffix.lower() == ".csv":
        df = pd.read_csv(file_path)
    else:
        raise ValueError(f"Unsupported data file: {file_path}")
    return clean_ohlcv_frame(df)


def clean_ohlcv_frame(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    time_col = None
    for candidate in ("Date", "Open_time", "timestamp", "time"):
        if candidate in out.columns:
            time_col = candidate
            break
    if time_col is None:
        raise ValueError("Input data needs Date, Open_time, timestamp, or time column.")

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
    out = out.rename(columns={k: v for k, v in rename_map.items() if k in out.columns and v not in out.columns})
    out["Date"] = pd.to_datetime(out[time_col], errors="coerce")

    required = RAW_PRICE_COLUMNS + ["Volume"]
    missing = [col for col in required if col not in out.columns]
    if missing:
        raise ValueError(f"Missing required columns: {missing}")

    numeric_cols = set(required) | {
        "Quote_asset_vol",
        "Taker_buy_base_asset_vol",
        "Taker_buy_quote_asset_vol",
        "Avg_price",
        "Open_Interest",
        "Funding_Rate",
    }
    for col in numeric_cols:
        if col in out.columns:
            out[col] = to_float_series(out[col])

    out = out.dropna(subset=["Date", *RAW_PRICE_COLUMNS]).sort_values("Date")
    out = out.drop_duplicates(subset=["Date"], keep="last").set_index("Date")
    return out


def build_feature_frame(df: pd.DataFrame) -> pd.DataFrame:
    data = df.copy()
    eps = 1e-12
    if "RSI" not in data.columns:
        data["RSI"] = compute_rsi(data["Close_price"])

    data["log_open"] = np.log((data["Open_price"] + eps) / (data["Close_price"] + eps))
    data["log_high"] = np.log((data["High_price"] + eps) / (data["Close_price"] + eps))
    data["log_low"] = np.log((data["Low_price"] + eps) / (data["Close_price"] + eps))
    data["log_ret1"] = np.log((data["Close_price"] + eps) / (data["Close_price"].shift(1) + eps))
    data["log_volume"] = np.log(data["Volume"].clip(lower=0) + 1.0)
    data["RSI_norm"] = (data["RSI"] - 50.0) / 50.0
    return data[FEATURES + RAW_PRICE_COLUMNS].dropna().copy()


def make_sequences_multi_ohlc_logrel(
    feature_df: pd.DataFrame,
    *,
    window: int,
    horizon: int,
) -> SequenceBundle:
    eps = 1e-12
    x_values = feature_df[FEATURES].values.astype(np.float32)
    opens = feature_df["Open_price"].values.astype(np.float32)
    highs = feature_df["High_price"].values.astype(np.float32)
    lows = feature_df["Low_price"].values.astype(np.float32)
    closes = feature_df["Close_price"].values.astype(np.float32)
    times = feature_df.index

    x_seq: List[np.ndarray] = []
    y_seq: List[np.ndarray] = []
    base_close: List[float] = []
    target_times: List[Any] = []
    signal_times: List[Any] = []

    for t in range(window - 1, len(feature_df) - horizon):
        x_seq.append(x_values[t - window + 1 : t + 1])
        base = closes[t]
        future_idx = np.arange(t + 1, t + 1 + horizon)
        target = np.stack(
            [
                np.log((opens[future_idx] + eps) / (base + eps)),
                np.log((highs[future_idx] + eps) / (base + eps)),
                np.log((lows[future_idx] + eps) / (base + eps)),
                np.log((closes[future_idx] + eps) / (base + eps)),
            ],
            axis=1,
        )
        y_seq.append(target.reshape(-1))
        base_close.append(float(base))
        target_times.append(times[future_idx])
        signal_times.append(times[t])

    return SequenceBundle(
        x=np.array(x_seq, dtype=np.float32),
        y=np.array(y_seq, dtype=np.float32),
        base_close=np.array(base_close, dtype=np.float32),
        target_times=np.array(target_times, dtype=object),
        signal_times=np.array(signal_times, dtype=object),
        feature_names=tuple(FEATURES),
    )


def time_split(bundle: SequenceBundle, train_ratio: float = 0.70, val_ratio: float = 0.15) -> Dict[str, slice]:
    n = len(bundle.x)
    train_end = int(n * train_ratio)
    val_end = int(n * (train_ratio + val_ratio))
    return {
        "train": slice(0, train_end),
        "val": slice(train_end, val_end),
        "test": slice(val_end, n),
    }


def reconstruct_usd(y_logrel: np.ndarray, base_close: np.ndarray, horizon: int) -> Dict[str, np.ndarray]:
    y3 = y_logrel.reshape(-1, horizon, 4)
    base = base_close.reshape(-1, 1)
    return {
        "Open": base * np.exp(y3[:, :, 0]),
        "High": base * np.exp(y3[:, :, 1]),
        "Low": base * np.exp(y3[:, :, 2]),
        "Close": base * np.exp(y3[:, :, 3]),
    }
