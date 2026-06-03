"""Compatibility wrapper for BingX accounts backed by EXCHANGE_ACCOUNTS."""
from __future__ import annotations

from repositories.exchange_account_repository import ExchangeAccountRepository


class BingXAccountRepository(ExchangeAccountRepository):
    def __init__(self):
        super().__init__('BINGX')
