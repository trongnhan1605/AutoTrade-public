"""Repository for exchange order ledger rows scoped to live bots."""
from __future__ import annotations

import json
from typing import Dict, List, Optional

from models.entities import LiveBotExchangeOrder
from repositories.base_repository import BaseRepository
from utils.time_utils import hcm_now_naive


ACTIVE_LIFECYCLE_STATUSES = {
    'PENDING_SUBMIT',
    'OPEN',
    'PLACED',
    'WORKING',
    'PENDING_CANCEL',
}


class LiveBotExchangeOrderRepository(BaseRepository):
    def __init__(self):
        self.table_name = 'LIVE_BOT_EXCHANGE_ORDERS'
        super().__init__(self.table_name)
        self._ensure_table_exists()

    def _ensure_table_exists(self) -> None:
        query = f"""
        IF NOT EXISTS (
            SELECT 1 FROM INFORMATION_SCHEMA.TABLES
            WHERE TABLE_NAME = ?
        )
        BEGIN
            CREATE TABLE [{self.table_name}] (
                [record_id] INT PRIMARY KEY IDENTITY(1,1),
                [bot_id] NVARCHAR(50) NOT NULL,
                [account_id] NVARCHAR(50) NOT NULL,
                [symbol] NVARCHAR(20) NOT NULL,
                [order_role] NVARCHAR(20) NOT NULL,
                [order_group_id] NVARCHAR(80) NOT NULL,
                [client_order_id] NVARCHAR(80) NOT NULL UNIQUE,
                [exchange_order_id] BIGINT NULL,
                [position_side] NVARCHAR(20) NULL,
                [side] NVARCHAR(10) NULL,
                [order_type] NVARCHAR(30) NULL,
                [lifecycle_status] NVARCHAR(30) NOT NULL DEFAULT 'PENDING_SUBMIT',
                [exchange_status] NVARCHAR(30) NULL,
                [trigger_price] FLOAT NULL,
                [price] FLOAT NULL,
                [quantity] FLOAT NULL,
                [source_state] NVARCHAR(40) NULL,
                [metadata_json] NVARCHAR(MAX) NULL,
                [created_at] DATETIME DEFAULT (DATEADD(hour, 7, SYSUTCDATETIME())),
                [updated_at] DATETIME DEFAULT (DATEADD(hour, 7, SYSUTCDATETIME()))
            )
        END
        """
        self.db.execute_write(query, (self.table_name,))

    def upsert_order(self, payload: Dict) -> bool:
        client_order_id = payload.get('client_order_id')
        if not client_order_id:
            raise ValueError('client_order_id is required')
        existing = self.get_by_client_order_id(client_order_id)
        prepared = self._prepare_payload(payload)
        if existing:
            prepared['updated_at'] = hcm_now_naive()
            return self.update('client_order_id', client_order_id, prepared)
        now = hcm_now_naive()
        prepared.setdefault('created_at', now)
        prepared.setdefault('updated_at', now)
        return self.insert(prepared)

    def get_by_client_order_id(self, client_order_id: str) -> Optional[LiveBotExchangeOrder]:
        row = self.get_by_id('client_order_id', client_order_id)
        return self._map_row(row) if row else None

    def list_active_for_bot(self, bot_id: str) -> List[LiveBotExchangeOrder]:
        placeholders = ','.join('?' for _ in ACTIVE_LIFECYCLE_STATUSES)
        query = f"""
        SELECT * FROM [{self.table_name}]
        WHERE [bot_id] = ?
          AND [lifecycle_status] IN ({placeholders})
        ORDER BY [updated_at] DESC, [record_id] DESC
        """
        rows = self.db.execute_query(query, (bot_id, *ACTIVE_LIFECYCLE_STATUSES))
        return [self._map_row(row) for row in rows]

    def list_active_for_group(self, bot_id: str, order_group_id: str) -> List[LiveBotExchangeOrder]:
        placeholders = ','.join('?' for _ in ACTIVE_LIFECYCLE_STATUSES)
        query = f"""
        SELECT * FROM [{self.table_name}]
        WHERE [bot_id] = ?
          AND [order_group_id] = ?
          AND [lifecycle_status] IN ({placeholders})
        ORDER BY [updated_at] DESC, [record_id] DESC
        """
        rows = self.db.execute_query(query, (bot_id, order_group_id, *ACTIVE_LIFECYCLE_STATUSES))
        return [self._map_row(row) for row in rows]

    def get_latest_group_for_bot(self, bot_id: str) -> Optional[str]:
        query = f"""
        SELECT TOP 1 [order_group_id]
        FROM [{self.table_name}]
        WHERE [bot_id] = ?
        ORDER BY [updated_at] DESC, [record_id] DESC
        """
        rows = self.db.execute_query(query, (bot_id,))
        return rows[0].get('order_group_id') if rows else None

    def mark_group_inactive(self, bot_id: str, order_group_id: str, lifecycle_status: str) -> bool:
        query = f"""
        UPDATE [{self.table_name}]
        SET [lifecycle_status] = ?, [updated_at] = ?
        WHERE [bot_id] = ? AND [order_group_id] = ? AND [lifecycle_status] IN ({','.join('?' for _ in ACTIVE_LIFECYCLE_STATUSES)})
        """
        params = (lifecycle_status, hcm_now_naive(), bot_id, order_group_id, *ACTIVE_LIFECYCLE_STATUSES)
        return self.db.execute_write(query, params)

    def mark_stale_protection_orders_inactive(
        self,
        bot_id: str,
        order_group_id: str,
        keep_client_order_ids: List[str],
        lifecycle_status: str = 'REPLACED',
    ) -> bool:
        keep_ids = [str(item).strip() for item in keep_client_order_ids or [] if str(item or '').strip()]
        if not keep_ids:
            return False

        active_placeholders = ','.join('?' for _ in ACTIVE_LIFECYCLE_STATUSES)
        keep_placeholders = ','.join('?' for _ in keep_ids)
        query = f"""
        UPDATE [{self.table_name}]
        SET [lifecycle_status] = ?, [source_state] = ?, [updated_at] = ?
        WHERE [bot_id] = ?
          AND [order_group_id] = ?
          AND [order_role] IN ('STOP_LOSS', 'TAKE_PROFIT')
          AND [lifecycle_status] IN ({active_placeholders})
          AND [client_order_id] NOT IN ({keep_placeholders})
        """
        params = (
            lifecycle_status,
            'PROTECTION_REPLACED',
            hcm_now_naive(),
            bot_id,
            order_group_id,
            *ACTIVE_LIFECYCLE_STATUSES,
            *keep_ids,
        )
        return self.db.execute_write(query, params)

    def mark_stale_protection_orders_for_bot_inactive(
        self,
        bot_id: str,
        keep_client_order_ids: List[str],
        lifecycle_status: str = 'REPLACED',
    ) -> bool:
        keep_ids = [str(item).strip() for item in keep_client_order_ids or [] if str(item or '').strip()]
        if not keep_ids:
            return False

        active_placeholders = ','.join('?' for _ in ACTIVE_LIFECYCLE_STATUSES)
        keep_placeholders = ','.join('?' for _ in keep_ids)
        query = f"""
        UPDATE [{self.table_name}]
        SET [lifecycle_status] = ?, [source_state] = ?, [updated_at] = ?
        WHERE [bot_id] = ?
          AND [order_role] IN ('STOP_LOSS', 'TAKE_PROFIT')
          AND [lifecycle_status] IN ({active_placeholders})
          AND [client_order_id] NOT IN ({keep_placeholders})
        """
        params = (
            lifecycle_status,
            'PROTECTION_REPLACED',
            hcm_now_naive(),
            bot_id,
            *ACTIVE_LIFECYCLE_STATUSES,
            *keep_ids,
        )
        return self.db.execute_write(query, params)

    @staticmethod
    def _prepare_payload(payload: Dict) -> Dict:
        prepared = dict(payload)
        metadata = prepared.get('metadata_json')
        if metadata is not None and not isinstance(metadata, str):
            prepared['metadata_json'] = json.dumps(metadata, ensure_ascii=False)
        return prepared

    @staticmethod
    def _map_row(row: Dict) -> LiveBotExchangeOrder:
        item = LiveBotExchangeOrder(
            record_id=row.get('record_id'),
            bot_id=row.get('bot_id'),
            account_id=row.get('account_id'),
            symbol=row.get('symbol'),
            order_role=row.get('order_role'),
            order_group_id=row.get('order_group_id'),
            client_order_id=row.get('client_order_id'),
        )
        item.exchange_order_id = row.get('exchange_order_id')
        item.position_side = row.get('position_side')
        item.side = row.get('side')
        item.order_type = row.get('order_type')
        item.lifecycle_status = row.get('lifecycle_status')
        item.exchange_status = row.get('exchange_status')
        item.trigger_price = row.get('trigger_price')
        item.price = row.get('price')
        item.quantity = row.get('quantity')
        item.source_state = row.get('source_state')
        item.metadata_json = row.get('metadata_json')
        item.created_at = row.get('created_at')
        item.updated_at = row.get('updated_at')
        return item
