from __future__ import annotations

from typing import List, Optional, Tuple


def compute_rsi(values: List[float], length: int) -> List[Optional[float]]:
    result: List[Optional[float]] = [None] * len(values)
    if len(values) <= length:
        return result

    gains = []
    losses = []
    for i in range(1, length + 1):
        delta = values[i] - values[i - 1]
        gains.append(max(delta, 0.0))
        losses.append(max(-delta, 0.0))

    avg_gain = sum(gains) / length
    avg_loss = sum(losses) / length
    result[length] = 100.0 if avg_loss == 0 else 100.0 - (100.0 / (1.0 + (avg_gain / avg_loss)))

    for i in range(length + 1, len(values)):
        delta = values[i] - values[i - 1]
        gain = max(delta, 0.0)
        loss = max(-delta, 0.0)
        avg_gain = ((avg_gain * (length - 1)) + gain) / length
        avg_loss = ((avg_loss * (length - 1)) + loss) / length
        result[i] = 100.0 if avg_loss == 0 else 100.0 - (100.0 / (1.0 + (avg_gain / avg_loss)))
    return result


def ema_series(values: List[float], period: int) -> List[float]:
    alpha = 2.0 / (period + 1.0)
    result: List[float] = []
    ema_value = None
    for value in values:
        ema_value = value if ema_value is None else ema_value + alpha * (value - ema_value)
        result.append(ema_value)
    return result


def macd_components(values: List[float], fast: int, slow: int, signal: int) -> Tuple[List[float], List[float], List[float]]:
    fast_series = ema_series(values, fast)
    slow_series = ema_series(values, slow)
    macd_line = [fast_value - slow_value for fast_value, slow_value in zip(fast_series, slow_series)]
    signal_series = ema_series(macd_line, signal)
    hist = [macd_value - signal_value for macd_value, signal_value in zip(macd_line, signal_series)]
    return macd_line, signal_series, hist


# Backward-compatible aliases for old research scripts.
_compute_rsi = compute_rsi
_ema_series = ema_series
_macd_components = macd_components
