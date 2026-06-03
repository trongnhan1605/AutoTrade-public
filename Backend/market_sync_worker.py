#!/usr/bin/env python3
from __future__ import annotations

import builtins
import logging
import os
import sys

from config import create_fetch_status
from Model.Binance import fetch_all_price_binance_future_data
from Model.BingX import fetch_all_price_bingx_future_data
from Model.Bitget import fetch_all_price_bitget_future_data
from services.extrema_runtime import ExtremaRuntimeSupport
from services.fetch_job_runtime import FetchJobRuntime
from services.indicator_runtime import IndicatorRuntimeSupport
from services.market_sync_scheduler import DEFAULT_INTERVALS, DEFAULT_PROVIDERS, DEFAULT_SYMBOLS, MarketSyncScheduler


def print(*args, **kwargs):
    kwargs.setdefault('flush', True)
    return builtins.print(*args, **kwargs)


def _csv_env(name: str, default):
    raw = os.getenv(name)
    values = raw.split(',') if raw else default
    return tuple(str(item).strip() for item in values if str(item).strip())


def _sync_orders_noop(**_kwargs):
    return {'ok': True, 'saved': 0}


def main() -> int:
    logging.basicConfig(
        level=os.getenv('MARKET_SYNC_LOG_LEVEL', 'INFO').upper(),
        format='%(asctime)s %(levelname)s %(name)s %(message)s',
    )
    try:
        sys.stdout.reconfigure(line_buffering=True)
        sys.stderr.reconfigure(line_buffering=True)
    except Exception:
        pass

    extrema_runtime = ExtremaRuntimeSupport(log_print=print)
    indicator_runtime = IndicatorRuntimeSupport(log_print=print)
    fetch_runtime = FetchJobRuntime(
        fetch_status=create_fetch_status(),
        fetch_all_price_binance_future_data=fetch_all_price_binance_future_data,
        fetch_all_price_bingx_future_data=fetch_all_price_bingx_future_data,
        fetch_all_price_bitget_future_data=fetch_all_price_bitget_future_data,
        update_extrema_for_provider=extrema_runtime.update_extrema_for_provider,
        update_indicators_for_provider=indicator_runtime.update_indicators_for_provider,
        sync_binance_orders_from_exchange=_sync_orders_noop,
        log_print=print,
    )
    fetch_runtime.start_worker()

    scheduler = MarketSyncScheduler(
        fetch_runtime=fetch_runtime,
        providers=_csv_env('MARKET_SYNC_PROVIDERS', DEFAULT_PROVIDERS),
        symbols=_csv_env('MARKET_SYNC_SYMBOLS', DEFAULT_SYMBOLS),
        intervals=_csv_env('MARKET_SYNC_INTERVALS', DEFAULT_INTERVALS),
        poll_seconds=int(os.getenv('MARKET_SYNC_JOB_POLL_SECONDS', '2')),
        overlap_candles=int(os.getenv('MARKET_SYNC_OVERLAP_CANDLES', '3')),
    )
    scheduler.run_forever()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
