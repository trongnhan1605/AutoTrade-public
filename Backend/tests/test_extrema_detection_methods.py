from datetime import datetime, timedelta
import importlib.util
from pathlib import Path


UTILS_FILE = Path(__file__).resolve().parents[1] / 'utils.py'
spec = importlib.util.spec_from_file_location('autotrade_utils_file', UTILS_FILE)
autotrade_utils = importlib.util.module_from_spec(spec)
spec.loader.exec_module(autotrade_utils)

detect_fractal_extrema_detailed = autotrade_utils.detect_fractal_extrema_detailed
find_extrema_by_method = autotrade_utils.find_extrema_by_method


def _candle(idx, high, low, close=None):
    open_time = datetime(2025, 1, 1) + timedelta(hours=idx)
    return {
        'timestamp': open_time.isoformat(),
        'Open_price': close if close is not None else (high + low) / 2,
        'High_price': high,
        'Low_price': low,
        'Close_price': close if close is not None else (high + low) / 2,
        'Volume': 1,
    }


def test_fractal_extrema_confirms_after_right_lookback():
    candles = [
        _candle(0, 100, 95),
        _candle(1, 110, 96),
        _candle(2, 130, 97),
        _candle(3, 115, 94),
        _candle(4, 108, 93),
    ]

    details = detect_fractal_extrema_detailed(candles, lookback=2)

    assert [(item['idx'], item['confirmed_at_idx']) for item in details['peaks']] == [(2, 4)]


def test_find_extrema_by_method_accepts_default_peak_bottom():
    candles = [
        _candle(0, 100, 95, 99),
        _candle(1, 120, 110, 118),
        _candle(2, 112, 100, 101),
        _candle(3, 108, 90, 95),
        _candle(4, 118, 98, 117),
    ]

    details = find_extrema_by_method(candles)

    assert set(details.keys()) == {'peaks', 'bottoms', 'sh', 'sl'}
