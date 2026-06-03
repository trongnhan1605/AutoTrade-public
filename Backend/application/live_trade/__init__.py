"""Application layer for live-trade dashboard and bot management."""

__all__ = ['LiveTradeContext', 'LiveTradeCommandService', 'LiveTradeQueryService']


def __getattr__(name):
    if name == 'LiveTradeContext':
        from application.live_trade.context import LiveTradeContext
        return LiveTradeContext
    if name == 'LiveTradeCommandService':
        from application.live_trade.commands import LiveTradeCommandService
        return LiveTradeCommandService
    if name == 'LiveTradeQueryService':
        from application.live_trade.queries import LiveTradeQueryService
        return LiveTradeQueryService
    raise AttributeError(name)
