"""Repository for normalized multi-exchange account configuration."""
from __future__ import annotations

from typing import Dict, List, Optional

from models.entities import ManagedTradeAccount
from repositories.base_repository import BaseRepository
from utils.time_utils import hcm_now_naive


class ExchangeAccountRepository(BaseRepository):
    def __init__(self, exchange: Optional[str] = None):
        self.table_name = 'EXCHANGE_ACCOUNTS'
        self.exchange = str(exchange or '').upper() or None
        super().__init__(self.table_name)
        self._ensure_table_exists()

    def _ensure_table_exists(self):
        self.db.execute_write(f"""
        IF NOT EXISTS (
            SELECT 1 FROM INFORMATION_SCHEMA.TABLES
            WHERE TABLE_NAME = ?
        )
        BEGIN
            CREATE TABLE [{self.table_name}] (
                [account_id] NVARCHAR(50) PRIMARY KEY,
                [operator_user_id] NVARCHAR(50) NULL,
                [exchange] NVARCHAR(20) NOT NULL,
                [account_name] NVARCHAR(100) NOT NULL,
                [api_key] NVARCHAR(255) NOT NULL,
                [api_secret] NVARCHAR(255) NOT NULL,
                [is_testnet] BIT NOT NULL DEFAULT 0,
                [is_active] BIT NOT NULL DEFAULT 1,
                [allocated_capital_usd] FLOAT NOT NULL DEFAULT 0,
                [max_risk_per_trade_pct] FLOAT NOT NULL DEFAULT 1,
                [max_daily_loss_pct] FLOAT NOT NULL DEFAULT 5,
                [notes] NVARCHAR(500),
                [created_at] DATETIME DEFAULT (DATEADD(hour, 7, SYSUTCDATETIME())),
                [updated_at] DATETIME DEFAULT (DATEADD(hour, 7, SYSUTCDATETIME()))
            )
        END
        """, (self.table_name,))
        self.db.execute_write(f"""
        IF NOT EXISTS (
            SELECT 1 FROM sys.indexes
            WHERE name = N'IX_EXCHANGE_ACCOUNTS_EXCHANGE_ACTIVE'
              AND object_id = OBJECT_ID(N'dbo.{self.table_name}')
        )
        BEGIN
            CREATE INDEX [IX_EXCHANGE_ACCOUNTS_EXCHANGE_ACTIVE]
            ON [dbo].[{self.table_name}] ([exchange], [is_active])
        END
        """)
        self.db.execute_write(f"""
        IF COL_LENGTH('{self.table_name}', 'operator_user_id') IS NULL
        BEGIN
            ALTER TABLE [{self.table_name}] ADD [operator_user_id] NVARCHAR(50) NULL
        END
        """)

    def _exchange_where(self, where: Optional[str] = None) -> tuple[str, List]:
        clauses = []
        params = []
        if self.exchange:
            clauses.append('[exchange] = ?')
            params.append(self.exchange)
        if where:
            clauses.append(where)
        return (' AND '.join(clauses) if clauses else '1=1'), params

    def get_by_account_id(self, account_id: str) -> Optional[ManagedTradeAccount]:
        where, params = self._exchange_where('[account_id] = ?')
        params.append(account_id)
        rows = self.db.execute_query(f"SELECT * FROM [{self.table_name}] WHERE {where}", tuple(params))
        return self._map_to_account(rows[0]) if rows else None

    def get_active_accounts(self) -> List[ManagedTradeAccount]:
        where, params = self._exchange_where('[is_active] = 1')
        rows = self.db.execute_query(f"SELECT * FROM [{self.table_name}] WHERE {where} ORDER BY [created_at] DESC", tuple(params))
        return [self._map_to_account(row) for row in rows]

    def get_accounts_for_user(self, user_id: str, include_inactive: bool = False) -> List[ManagedTradeAccount]:
        where, params = self._exchange_where('[operator_user_id] = ?')
        params.append(user_id)
        if not include_inactive:
            where += ' AND [is_active] = 1'
        rows = self.db.execute_query(f"SELECT * FROM [{self.table_name}] WHERE {where} ORDER BY [created_at] DESC", tuple(params))
        return [self._map_to_account(row) for row in rows]

    def assign_operator_to_unowned_accounts(self, operator_user_id: str) -> bool:
        where, params = self._exchange_where('[operator_user_id] IS NULL')
        params.insert(0, operator_user_id)
        return self.db.execute_write(f"UPDATE [{self.table_name}] SET [operator_user_id] = ? WHERE {where}", tuple(params))

    def get_all_accounts(self) -> List[ManagedTradeAccount]:
        where, params = self._exchange_where()
        rows = self.db.execute_query(f"SELECT * FROM [{self.table_name}] WHERE {where} ORDER BY [created_at] DESC", tuple(params))
        return [self._map_to_account(row) for row in rows]

    def create_account(self, data: Dict) -> bool:
        payload = dict(data)
        payload['exchange'] = str(payload.get('exchange') or self.exchange or 'BINGX').upper()
        payload.setdefault('created_at', hcm_now_naive())
        payload['updated_at'] = hcm_now_naive()
        return self.insert(payload)

    def update_account(self, account_id: str, data: Dict) -> bool:
        payload = dict(data)
        if 'exchange' in payload and payload['exchange']:
            payload['exchange'] = str(payload['exchange']).upper()
        payload['updated_at'] = hcm_now_naive()
        return self.update('account_id', account_id, payload)

    def delete_account(self, account_id: str) -> bool:
        if self.exchange:
            return self.db.execute_write(
                f"DELETE FROM [{self.table_name}] WHERE [account_id] = ? AND [exchange] = ?",
                (account_id, self.exchange),
            )
        return self.delete('account_id', account_id)

    def _map_to_account(self, row: Dict) -> ManagedTradeAccount:
        account = ManagedTradeAccount(
            account_id=row.get('account_id'),
            operator_user_id=row.get('operator_user_id'),
            account_name=row.get('account_name'),
            exchange=row.get('exchange', self.exchange or 'BINGX'),
            api_key=row.get('api_key', ''),
            api_secret=row.get('api_secret', ''),
            is_testnet=bool(row.get('is_testnet')),
            is_active=bool(row.get('is_active')),
            allocated_capital_usd=float(row.get('allocated_capital_usd') or 0.0),
            max_risk_per_trade_pct=float(row.get('max_risk_per_trade_pct') or 0.0),
            max_daily_loss_pct=float(row.get('max_daily_loss_pct') or 0.0),
            notes=row.get('notes'),
        )
        account.created_at = row.get('created_at')
        account.updated_at = row.get('updated_at')
        return account
