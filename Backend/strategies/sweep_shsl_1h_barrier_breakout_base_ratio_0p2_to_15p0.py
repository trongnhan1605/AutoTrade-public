from __future__ import annotations

from pathlib import Path
import sys

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from strategies import sweep_shsl_1h_barrier_breakout_base_ratio_0p2_to_10p0 as sweep


sweep.SWEEP_END_PCT = 15.0
sweep.OUTPUT_STEM = 'shsl_1h_barrier_breakout_trailing_v1_base_ratio_sweep_0p2_to_15p0_2019_2026'


if __name__ == '__main__':
    sweep.main()
