from __future__ import annotations

from pathlib import Path
import sys
from typing import Any, Dict

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from strategies import shsl_4h_barrier_breakout_trailing_v1 as base


STRATEGY_NAME = 'SHSL_4H_Breakout_Tight_Barrier_V1'
REPORT_PREFIX = 'shsl_4h_breakout_tight_barrier_v1'
PROVIDER = 'binance'
START_DATE = base.START_DATE
END_DATE = base.END_DATE
BASE_RATIO = 0.024
TP_R_MULTIPLE = base.TP_R_MULTIPLE
BARRIER_MAX_PRICE_GAP_RATIO = 0.10


def run_strategy(
    *,
    start_date: str = START_DATE,
    end_date: str = END_DATE,
    provider: str = PROVIDER,
    base_ratio: float = BASE_RATIO,
    tp_r_multiple: float = TP_R_MULTIPLE,
    barrier_max_gap_ratio: float = BARRIER_MAX_PRICE_GAP_RATIO,
    keep_events: bool = False,
) -> Dict[str, Any]:
    result = base.run_strategy(
        start_date=start_date,
        end_date=end_date,
        provider=provider,
        base_ratio=base_ratio,
        tp_r_multiple=tp_r_multiple,
        barrier_max_gap_ratio=barrier_max_gap_ratio,
        keep_events=keep_events,
    )
    result['strategy'] = STRATEGY_NAME
    result['strategy_name'] = STRATEGY_NAME
    result['summary']['strategy'] = STRATEGY_NAME
    for trade in result.get('trades') or []:
        trade['strategy'] = STRATEGY_NAME
    result['meta'].update({
        'provider': provider,
        'profile': 'tight_barrier_v1',
        'profile_note': '4H SH/SL barrier breakout with tighter max barrier price gap, designed to avoid wide/unstable SH-SH and SL-SL lines.',
        'barrier_max_gap_ratio': barrier_max_gap_ratio,
    })
    return result
