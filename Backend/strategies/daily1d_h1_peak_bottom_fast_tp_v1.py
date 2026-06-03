from __future__ import annotations

from pathlib import Path
import sys
from typing import Any, Dict

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from strategies import daily1d_h1_peak_bottom_barrier_requote_trailing_v1_base_5p8 as base


STRATEGY_NAME = 'Daily1D_H1_PeakBottom_FastTP_V1'
REPORT_PREFIX = 'daily1d_h1_peak_bottom_fast_tp_v1'
PROVIDER = 'binance'
START_DATE = base.START_DATE
END_DATE = base.END_DATE
BASE_RATIO = 0.024
TP_R_MULTIPLE = 2.0


def run_strategy(
    *,
    start_date: str = START_DATE,
    end_date: str = END_DATE,
    provider: str = PROVIDER,
    base_ratio: float = BASE_RATIO,
    tp_r_multiple: float = TP_R_MULTIPLE,
    keep_events: bool = False,
) -> Dict[str, Any]:
    result = base.run_strategy(
        start_date=start_date,
        end_date=end_date,
        provider=provider,
        base_ratio=base_ratio,
        tp_r_multiple=tp_r_multiple,
        keep_events=keep_events,
    )
    result['strategy'] = STRATEGY_NAME
    result['strategy_name'] = STRATEGY_NAME
    result['summary']['strategy'] = STRATEGY_NAME
    for trade in result.get('trades') or []:
        trade['strategy'] = STRATEGY_NAME
    result['meta'].update({
        'provider': provider,
        'profile': 'daily_fast_tp_v1',
        'profile_note': 'Daily peak/bottom H1 requote profile with faster 2R target before trailing extension, intended to test whether quicker realization improves stability.',
        'tp_r_multiple': tp_r_multiple,
    })
    return result
