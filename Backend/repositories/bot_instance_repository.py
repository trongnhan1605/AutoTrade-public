"""Repository for live bot assignments."""
from __future__ import annotations

from typing import Dict, List, Optional

from models.entities import BotInstance
from repositories.base_repository import BaseRepository
from utils.time_utils import hcm_now_naive


class BotInstanceRepository(BaseRepository):
    def __init__(self):
        self.table_name = 'LIVE_BOT_INSTANCES'
        super().__init__(self.table_name)
        self._ensure_table_exists()

    def _ensure_table_exists(self):
        query = f"""
        IF NOT EXISTS (
            SELECT 1 FROM INFORMATION_SCHEMA.TABLES
            WHERE TABLE_NAME = ?
        )
        BEGIN
            CREATE TABLE [{self.table_name}] (
                [bot_id] NVARCHAR(50) PRIMARY KEY,
                [operator_user_id] NVARCHAR(50) NULL,
                [account_id] NVARCHAR(50) NOT NULL,
                [strategy_key] NVARCHAR(100) NOT NULL,
                [symbol] NVARCHAR(20) NOT NULL DEFAULT 'BTCUSDT',
                [mode] NVARCHAR(20) NOT NULL DEFAULT 'LIVE',
                [status] NVARCHAR(20) NOT NULL DEFAULT 'READY',
                [allocated_capital_usd] FLOAT NOT NULL DEFAULT 0,
                [notes] NVARCHAR(500),
                [config_json] NVARCHAR(MAX),
                [started_at] DATETIME,
                [stopped_at] DATETIME,
                [last_heartbeat] DATETIME,
                [archived_at] DATETIME NULL,
                [created_at] DATETIME DEFAULT (DATEADD(hour, 7, SYSUTCDATETIME())),
                [updated_at] DATETIME DEFAULT (DATEADD(hour, 7, SYSUTCDATETIME()))
            )
        END
        """
        self.db.execute_write(query, (self.table_name,))
        self.db.execute_write(f"""
        IF COL_LENGTH('{self.table_name}', 'operator_user_id') IS NULL
        BEGIN
            ALTER TABLE [{self.table_name}] ADD [operator_user_id] NVARCHAR(50) NULL
        END
        """)
        self.db.execute_write(f"""
        IF COL_LENGTH('{self.table_name}', 'archived_at') IS NULL
        BEGIN
            ALTER TABLE [{self.table_name}] ADD [archived_at] DATETIME NULL
        END
        """)

    def create_bot(self, data: Dict) -> bool:
        payload = dict(data)
        now = hcm_now_naive()
        payload.setdefault('created_at', now)
        payload['updated_at'] = now
        return self.insert(payload)

    def update_bot(self, bot_id: str, data: Dict) -> bool:
        payload = dict(data)
        payload['updated_at'] = hcm_now_naive()
        return self.update('bot_id', bot_id, payload)

    def get_by_bot_id(self, bot_id: str) -> Optional[BotInstance]:
        row = self.get_by_id('bot_id', bot_id)
        return self._map_to_bot(row) if row else None

    def get_all_bots(self, include_archived: bool = False) -> List[BotInstance]:
        query = f"SELECT * FROM [{self.table_name}]"
        if not include_archived:
            query += " WHERE [archived_at] IS NULL"
        query += " ORDER BY [created_at] DESC"
        rows = self.db.execute_query(query)
        return [self._map_to_bot(row) for row in rows]

    def get_by_status(self, status: str, include_archived: bool = False) -> List[BotInstance]:
        query = f"SELECT * FROM [{self.table_name}] WHERE [status] = ?"
        params = [status]
        if not include_archived:
            query += " AND [archived_at] IS NULL"
        query += " ORDER BY [created_at] DESC"
        rows = self.db.execute_query(query, tuple(params))
        return [self._map_to_bot(row) for row in rows]

    def get_bots_for_user(self, operator_user_id: str, status: Optional[str] = None, include_archived: bool = False) -> List[BotInstance]:
        query = f"SELECT * FROM [{self.table_name}] WHERE [operator_user_id] = ?"
        params = [operator_user_id]
        if status:
            query += " AND [status] = ?"
            params.append(status)
        if not include_archived:
            query += " AND [archived_at] IS NULL"
        query += " ORDER BY [created_at] DESC"
        rows = self.db.execute_query(query, tuple(params))
        return [self._map_to_bot(row) for row in rows]

    def get_active_for_account(self, account_id: str) -> List[BotInstance]:
        query = f"""
        SELECT * FROM [{self.table_name}]
        WHERE [account_id] = ? AND [status] IN ('READY', 'RUNNING', 'ERROR', 'STOPPING')
        ORDER BY [created_at] DESC
        """
        rows = self.db.execute_query(query, (account_id,))
        return [self._map_to_bot(row) for row in rows]

    def assign_operator_to_unowned_bots(self, default_operator_user_id: str) -> bool:
        query = f"""
        UPDATE bots
        SET bots.[operator_user_id] = COALESCE(accounts.[operator_user_id], ?)
        FROM [{self.table_name}] bots
        LEFT JOIN [EXCHANGE_ACCOUNTS] accounts ON accounts.[account_id] = bots.[account_id]
        WHERE bots.[operator_user_id] IS NULL
        """
        return self.db.execute_write(query, (default_operator_user_id,))

    def _map_to_bot(self, row: Dict) -> BotInstance:
        bot = BotInstance(
            bot_id=row.get('bot_id'),
            account_id=row.get('account_id'),
            strategy_key=row.get('strategy_key'),
            operator_user_id=row.get('operator_user_id'),
            symbol=row.get('symbol', 'BTCUSDT'),
            mode=row.get('mode', 'LIVE'),
            status=row.get('status', 'READY'),
            allocated_capital_usd=float(row.get('allocated_capital_usd') or 0.0),
            notes=row.get('notes'),
            config_json=row.get('config_json'),
        )
        bot.started_at = row.get('started_at')
        bot.stopped_at = row.get('stopped_at')
        bot.last_heartbeat = row.get('last_heartbeat')
        bot.archived_at = row.get('archived_at')
        bot.created_at = row.get('created_at')
        bot.updated_at = row.get('updated_at')
        return bot
