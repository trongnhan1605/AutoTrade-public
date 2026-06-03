from __future__ import annotations

from services.market_indicator_service import MarketIndicatorService


class IndicatorRuntimeSupport:
    def __init__(self, *, log_print=print):
        self.log_print = log_print
        self.service = MarketIndicatorService()

    def update_indicators_for_provider(self, provider, intervals, capture, symbol='BTCUSDT'):
        for interval in list(intervals or []):
            capture.add(f"[INDICATOR] Updating {provider} {symbol} {interval}")
            count = self.service.compute_and_store(
                provider=provider,
                symbol=symbol,
                interval=interval,
            )
            capture.add(f"[INDICATOR] Saved {count} rows for {provider} {symbol} {interval}")
