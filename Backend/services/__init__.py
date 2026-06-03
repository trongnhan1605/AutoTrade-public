"""Services package with lazy exports to avoid circular imports."""

__all__ = [
    'FetchService',
    'OrderService',
    'ExtremaService',
    'BacktestService',
    'JobService',
    'LiveTradeService',
    'LiveBotRuntimeManager',
    'get_live_bot_runtime_manager',
    'AuthService',
]


def __getattr__(name):
    if name == 'FetchService':
        from services.fetch_service import FetchService
        return FetchService
    if name == 'OrderService':
        from services.order_service import OrderService
        return OrderService
    if name == 'ExtremaService':
        from services.extrema_service import ExtremaService
        return ExtremaService
    if name == 'BacktestService':
        from services.backtest_service import BacktestService
        return BacktestService
    if name == 'JobService':
        from services.job_service import JobService
        return JobService
    if name == 'LiveTradeService':
        from services.live_trade_service import LiveTradeService
        return LiveTradeService
    if name == 'LiveBotRuntimeManager':
        from services.live_bot_runtime import LiveBotRuntimeManager
        return LiveBotRuntimeManager
    if name == 'get_live_bot_runtime_manager':
        from services.live_bot_runtime import get_live_bot_runtime_manager
        return get_live_bot_runtime_manager
    if name == 'AuthService':
        from services.auth_service import AuthService
        return AuthService
    raise AttributeError(name)
