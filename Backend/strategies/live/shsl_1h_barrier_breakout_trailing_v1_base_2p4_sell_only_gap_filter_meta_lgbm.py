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
from backtesting.engine import _to_float
from strategies.predictModel.meta_label_lightgbm import (
    build_timeframe_feature_frames,
    combine_features_at_time,
    setup_static_features,
)
from strategies.shsl_1h_barrier_breakout_trailing_v1_base_2p0 import (
    EXECUTION_INTERVAL as INTRABAR_INTERVAL,
    SIGNAL_INTERVAL,
)
from strategies.shsl_1h_barrier_breakout_trailing_v1_base_2p4_sell_only_gap_filter import (
    BASE_RATIO,
    MIN_BREAK_GAP_RATIO,
)
from strategies.shsl_4h_barrier_requote_trailing_v1 import (
    BARRIER_MAX_PRICE_GAP_RATIO,
    ORDER_NOTIONAL_USD,
    ROUND_TRIP_FEE_BPS,
    SYMBOL,
    TP_R_MULTIPLE,
)
from strategies.live.shsl_1h_live_common import evaluate_shsl_1h_breakout_signal

STRATEGY_NAME = 'SHSL_1H_Barrier_Breakout_Trailing_V1_Base_2p4_SELL_Only_Gap_Filter_Meta_LGBM_Live'
STRATEGY_KEY = 'SHSL_1H_BARRIER_BREAKOUT_TRAILING_V1_BASE_2P4_SELL_ONLY_GAP_FILTER_META_LGBM'
DISPLAY_NAME = 'SHSL 1H Barrier Breakout Base 2.4 SELL Meta-LGBM'
REPORT_PREFIX = 'shsl_1h_barrier_breakout_trailing_v1_base_2p4_sell_only_gap_filter_meta_lgbm_live'
PROVIDER = 'bingx'
LIVE_MODE = True
IS_LIVE_READY = True
IS_ACTIVE = True
MIN_BREAKOUT_DISTANCE_PCT = MIN_BREAK_GAP_RATIO * 100.0
META_LGBM_THRESHOLD = 0.50
MODEL_PATH = (
    STRATEGIES_DIR
    / 'predictModel'
    / 'artifacts'
    / 'meta_label_lightgbm'
    / 'shsl_1h_barrier_breakout_trailing_v1_base_2p4_sell_only_gap_filter_5m_timeline_pnl_1725_wr_59_23_meta_lgbm.joblib'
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
    result = evaluate_shsl_1h_breakout_signal(
        candles_1h,
        strategy_name=STRATEGY_NAME,
        base_ratio=base_ratio,
        tp_r_multiple=tp_r_multiple,
        barrier_max_gap_ratio=BARRIER_MAX_PRICE_GAP_RATIO,
        entry_filter=False,
        allowed_side='SELL',
        min_breakout_distance_pct=MIN_BREAKOUT_DISTANCE_PCT,
    )
    result.setdefault('live_state', {})
    result['live_state']['strategy_profile'] = 'live_meta_lgbm'
    result['live_state']['live_mode'] = LIVE_MODE
    result['live_state']['provider_override'] = PROVIDER
    result['live_state']['order_notional_usd'] = order_notional_usd
    result['live_state']['round_trip_fee_bps'] = round_trip_fee_bps
    result['live_state']['allowed_side'] = 'SELL'
    result['live_state']['min_breakout_distance_pct'] = MIN_BREAKOUT_DISTANCE_PCT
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
