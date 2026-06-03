"""Route module registration helpers."""

from .backtest_routes import register_backtest_routes
from .chart_routes import register_chart_routes
from .fetch_routes import register_fetch_routes
from .manual_order_routes import register_manual_order_routes

__all__ = [
    'register_backtest_routes',
    'register_chart_routes',
    'register_fetch_routes',
    'register_manual_order_routes',
]
