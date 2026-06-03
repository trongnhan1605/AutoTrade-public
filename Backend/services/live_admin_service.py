"""Admin operations for live dashboard state."""
from __future__ import annotations

from typing import List

from utils.db.database import get_db


class LiveAdminService:
    def __init__(self):
        self.db = get_db()

    @staticmethod
    def reset_targets() -> List[str]:
        return [
            'LIVE_BOT_EVENTS',
            'LIVE_BOT_INSTANCES',
            'EXCHANGE_ACCOUNTS',
            'ADMIN_AUDIT_LOGS',
            'ExchangeOrders',
            'BINANCE_FUTURES_ORDERS',
            'BinanceFuturesOrders',
        ]

    def clear_live_data(self) -> List[str]:
        cleared = []
        for table_name in self.reset_targets():
            query = f"""
            IF EXISTS (
                SELECT 1 FROM INFORMATION_SCHEMA.TABLES
                WHERE TABLE_NAME = ?
            )
            BEGIN
                DELETE FROM [{table_name}]
            END
            """
            self.db.execute_write(query, (table_name,))
            cleared.append(table_name)
        return cleared
