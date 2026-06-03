"""
AutoTrade API Routes
Central place for all API endpoints
"""
import os
import builtins
from Model.Binance import fetch_all_price_binance_future_data
from Model.BingX import fetch_all_price_bingx_future_data
from Model.Bitget import fetch_all_price_bitget_future_data
from route_modules import (
    register_backtest_routes,
    register_chart_routes,
    register_fetch_routes,
    register_manual_order_routes,
)
from services.binance_manual_support import BinanceManualOrderSupport
from services.extrema_runtime import ExtremaRuntimeSupport
from services.fetch_job_runtime import FetchJobRuntime
from services.indicator_runtime import IndicatorRuntimeSupport


def print(*args, **kwargs):
    kwargs.setdefault('flush', True)
    return builtins.print(*args, **kwargs)

def init_routes(app, fetch_status, status_capture, backend_dir):
    """Initialize all API routes"""
    from controllers.live_trade_controller import LiveTradeController, create_live_trade_routes
    from controllers.auth_controller import AuthController, create_auth_routes

    from DB import ensure_binance_futures_orders_table
    from DB import upsert_binance_futures_order
    from config import get_config
    ensure_binance_futures_orders_table()

    auth_controller = AuthController()
    live_trade_controller = LiveTradeController()
    create_auth_routes(app, auth_controller)
    create_live_trade_routes(app, live_trade_controller)

    extrema_runtime = ExtremaRuntimeSupport(log_print=print)
    indicator_runtime = IndicatorRuntimeSupport(log_print=print)
    binance_support = BinanceManualOrderSupport(
        get_config=get_config,
        ensure_orders_table=ensure_binance_futures_orders_table,
        upsert_order=upsert_binance_futures_order,
        log_print=print,
    )
    fetch_job_runtime = FetchJobRuntime(
        fetch_status=fetch_status,
        fetch_all_price_binance_future_data=fetch_all_price_binance_future_data,
        fetch_all_price_bingx_future_data=fetch_all_price_bingx_future_data,
        fetch_all_price_bitget_future_data=fetch_all_price_bitget_future_data,
        update_extrema_for_provider=extrema_runtime.update_extrema_for_provider,
        update_indicators_for_provider=indicator_runtime.update_indicators_for_provider,
        sync_binance_orders_from_exchange=binance_support.sync_orders_from_exchange,
        log_print=print,
    )
    fetch_job_runtime.start_worker()

    register_fetch_routes(
        app,
        backend_dir=backend_dir,
        jobs=fetch_job_runtime.jobs,
        job_queue=fetch_job_runtime.job_queue,
        queue_cv=fetch_job_runtime.queue_cv,
        enqueue_fetch_job=fetch_job_runtime.enqueue_fetch_job,
        serialize_job=fetch_job_runtime.serialize_job,
        get_default_status_payload=fetch_job_runtime.get_default_status_payload,
        select_status_job_locked=fetch_job_runtime.select_status_job_locked,
    )

    register_chart_routes(app, status_capture=status_capture)

    register_manual_order_routes(
        app,
        safe_float=binance_support.safe_float,
        normalize_qty=binance_support.normalize_qty,
        place_binance_limit_order=binance_support.place_limit_order,
        sync_binance_orders_from_exchange=binance_support.sync_orders_from_exchange,
    )
    register_backtest_routes(app)
    
    print("[OK] Routes initialized")
