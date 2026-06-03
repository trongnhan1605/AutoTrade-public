"""Compatibility wrapper for Binance accounts backed by EXCHANGE_ACCOUNTS."""
from __future__ import annotations

from repositories.exchange_account_repository import ExchangeAccountRepository


class BinanceAccountRepository(ExchangeAccountRepository):
    def __init__(self):
        super().__init__('BINANCE')
