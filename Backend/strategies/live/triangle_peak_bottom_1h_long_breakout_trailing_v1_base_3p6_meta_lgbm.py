from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
import sys
from typing import Any, Dict, List

import pandas as pd

BACKEND_DIR = Path(__file__).resolve().parents[2]
STRATEGIES_DIR = Path(__file__).resolve().parents[1]

for path in (BACKEND_DIR, STRATEGIES_DIR):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from DB import get_chart_data
from backtesting.engine import _to_dt, _to_float
from strategies.predictModel.meta_label_lightgbm import (
    build_timeframe_feature_frames,
    combine_features_at_time,
    setup_static_features,
)
from strategies.shsl_4h_barrier_requote_trailing_v1 import (
    ORDER_NOTIONAL_USD,
    ROUND_TRIP_FEE_BPS,
    SYMBOL,
)
from strategies.triangle_peak_bottom_1h_long_breakout_trailing_v1_base_3p6_meta_lgbm import (
    BASE_RATIO,
    EXECUTION_INTERVAL as INTRABAR_INTERVAL,
    SIGNAL_INTERVAL,
    STRATEGY_NAME as RESEARCH_STRATEGY_NAME,
    TP_R_MULTIPLE,
    TrianglePeakBottomLongBreakoutAdapter,
)

STRATEGY_NAME = f'{RESEARCH_STRATEGY_NAME}_Live'
STRATEGY_KEY = 'TRIANGLE_PEAK_BOTTOM_1H_LONG_BREAKOUT_TRAILING_V1_BASE_3P6_META_LGBM'
DISPLAY_NAME = 'Triangle Peak/Bottom 1H LONG Base 3.6 Meta-LGBM'
REPORT_PREFIX = 'triangle_peak_bottom_1h_long_breakout_trailing_v1_base_3p6_meta_lgbm_live'
PROVIDER = 'bingx'
LIVE_MODE = True
IS_LIVE_READY = True
IS_ACTIVE = True
META_LGBM_THRESHOLD = 0.50
MODEL_PATH = (
    STRATEGIES_DIR
    / 'predictModel'
    / 'artifacts'
    / 'meta_label_lightgbm'
    / 'triangle_peak_bottom_1h_long_breakout_trailing_v1_base_3p6_5m_timeline_pnl_2377_wr_29_52_meta_lgbm.joblib'
)


@lru_cache(maxsize=1)
def _model_bundle() -> Dict[str, Any]:
    import joblib

    if sys.platform != 'win32':
        import pathlib

        pathlib.WindowsPath = pathlib.PosixPath
    return joblib.load(MODEL_PATH)


@lru_cache(maxsize=4)
def _feature_frames(provider: str, symbol: str):
    return build_timeframe_feature_frames(provider, symbol)


def _completed_signal_time(adapter: TrianglePeakBottomLongBreakoutAdapter, idx: int):
    return adapter._candle_close_time(idx)


def _latest_triangle_intent(candles_1h: List[Dict[str, Any]], base_ratio: float, tp_r_multiple: float):
    candles = sorted(candles_1h or [], key=lambda item: _to_dt(item.get('timestamp')) or _to_dt(item.get('Open_time')))
    if len(candles) < 4:
        return None, {
            'reason': 'NOT_ENOUGH_CANDLES',
            'signal_interval': SIGNAL_INTERVAL,
            'base_ratio': base_ratio,
            'tp_r_multiple': tp_r_multiple,
        }
    adapter = TrianglePeakBottomLongBreakoutAdapter(
        candles,
        base_ratio=base_ratio,
        tp_r_multiple=tp_r_multiple,
    )
    decision_idx = len(adapter.candles) - 1
    latest_intent = None
    for idx in range(1, decision_idx + 1):
        latest_intent = adapter._process_closed_candle(idx, has_open_position=False)
        adapter.signals_processed += 1
    signal_time = _completed_signal_time(adapter, decision_idx)
    live_state = {
        'signal_interval': SIGNAL_INTERVAL,
        'last_completed_1h_time': None if adapter.times[decision_idx] is None else adapter.times[decision_idx].isoformat(),
        'signal_time': None if signal_time is None else signal_time.isoformat(),
        'base_ratio': base_ratio,
        'tp_r_multiple': tp_r_multiple,
        'confirmed_peaks': len(adapter.peaks),
        'confirmed_bottoms': len(adapter.bottoms),
        'triangles_created': adapter.triangles_created,
        'reason': 'NO_TRIANGLE_LONG_BREAKOUT_SIGNAL',
    }
    if latest_intent is not None:
        latest_intent['decision_idx'] = decision_idx
        live_state['reason'] = 'TRIANGLE_LONG_BREAKOUT_SIGNAL'
        live_state['side'] = latest_intent.get('side')
        live_state['entry_price'] = latest_intent.get('entry_price')
    return latest_intent, live_state


def _apply_meta_lgbm_filter(result: Dict[str, Any], provider: str, symbol: str) -> Dict[str, Any]:
    pending_order = result.get('pending_order')
    live_state = result.setdefault('live_state', {})
    live_state['meta_lgbm_threshold'] = META_LGBM_THRESHOLD
    live_state['meta_lgbm_model_path'] = str(MODEL_PATH)
    if not pending_order:
        live_state['meta_lgbm_reason'] = 'NO_PENDING_ORDER'
        return result

    bundle = _model_bundle()
    static = setup_static_features(
        side=str(pending_order.get('side') or '').upper(),
        setup_entry_price=_to_float(pending_order.get('setup_entry_price', pending_order.get('entry_price'))),
        base_ratio=_to_float(pending_order.get('base_ratio')) or BASE_RATIO,
        tp_r_multiple=_to_float(pending_order.get('tp_r_multiple')) or TP_R_MULTIPLE,
        signal_line=dict(pending_order.get('signal_line') or {}),
    )
    row = combine_features_at_time(static, pending_order.get('signal_time'), _feature_frames(provider, symbol))
    x = pd.DataFrame([row]).reindex(columns=list(bundle['feature_cols']))
    if x.isna().any(axis=None):
        result['pending_order'] = None
        live_state['reason'] = 'META_LGBM_FILTER_REJECTED'
        live_state['meta_lgbm_reason'] = 'missing_features'
        return result
    p_win = float(bundle['model'].predict_proba(x)[0, 1])
    live_state['meta_lgbm_p_win'] = round(p_win, 6)
    if p_win < META_LGBM_THRESHOLD:
        result['pending_order'] = None
        live_state['reason'] = 'META_LGBM_FILTER_REJECTED'
        live_state['meta_lgbm_reason'] = 'below_threshold'
        return result
    pending_order['meta_lgbm_p_win'] = p_win
    live_state['meta_lgbm_reason'] = 'passed'
    return result


def evaluate_live_signal_only(
    candles_1h: List[Dict[str, Any]],
    order_notional_usd: float = ORDER_NOTIONAL_USD,
    round_trip_fee_bps: float = ROUND_TRIP_FEE_BPS,
    base_ratio: float = BASE_RATIO,
    tp_r_multiple: float = TP_R_MULTIPLE,
) -> Dict[str, Any]:
    pending_order, live_state = _latest_triangle_intent(candles_1h, base_ratio, tp_r_multiple)
    live_state.update({
        'strategy_profile': 'live_triangle_meta_lgbm',
        'live_mode': LIVE_MODE,
        'provider_override': PROVIDER,
        'order_notional_usd': order_notional_usd,
        'round_trip_fee_bps': round_trip_fee_bps,
        'allowed_side': 'BUY',
    })
    result = {
        'strategy_name': STRATEGY_NAME,
        'pending_order': pending_order,
        'open_position': None,
        'live_state': live_state,
    }
    return _apply_meta_lgbm_filter(result, PROVIDER, SYMBOL)


def evaluate_live_state(
    candles_1h: List[Dict[str, Any]],
    candles_5m: List[Dict[str, Any]] | None = None,
    order_notional_usd: float = ORDER_NOTIONAL_USD,
    round_trip_fee_bps: float = ROUND_TRIP_FEE_BPS,
    base_ratio: float = BASE_RATIO,
    tp_r_multiple: float = TP_R_MULTIPLE,
) -> Dict[str, Any]:
    return evaluate_live_signal_only(
        candles_1h,
        order_notional_usd=order_notional_usd,
        round_trip_fee_bps=round_trip_fee_bps,
        base_ratio=base_ratio,
        tp_r_multiple=tp_r_multiple,
    )


def main() -> None:
    candles_1h = get_chart_data(symbol=SYMBOL, interval=SIGNAL_INTERVAL, provider=PROVIDER, include_flags=False)
    result = evaluate_live_signal_only(candles_1h)
    output_path = Path(__file__).with_name(f'{REPORT_PREFIX}.json')
    output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print('strategy=', STRATEGY_NAME)
    print('provider=', PROVIDER)
    print('output=', output_path)
    print('live_state=', json.dumps(result.get('live_state', {}), ensure_ascii=False))
    print('pending_order=', json.dumps(result.get('pending_order'), ensure_ascii=False))


if __name__ == '__main__':
    main()
