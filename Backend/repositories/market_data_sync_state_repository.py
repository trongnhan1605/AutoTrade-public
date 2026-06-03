from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from utils.db.database import get_db
from utils.time_utils import hcm_now_naive


class MarketDataSyncStateRepository:
    TABLE_NAME = 'MARKET_DATA_SYNC_STATE'

    def __init__(self, db=None):
        self.db = db or get_db()
        self._ready = False

    def ensure_table(self) -> None:
        if self._ready:
            return
        self.db.execute_write(f'''
        IF NOT EXISTS (
            SELECT 1
            FROM INFORMATION_SCHEMA.TABLES
            WHERE TABLE_NAME = '{self.TABLE_NAME}'
        )
        BEGIN
            CREATE TABLE [{self.TABLE_NAME}] (
                [Provider] NVARCHAR(32) NOT NULL,
                [Symbol] NVARCHAR(32) NOT NULL,
                [Interval] NVARCHAR(16) NOT NULL,
                [LastSlot] NVARCHAR(64) NULL,
                [LastStatus] NVARCHAR(32) NOT NULL,
                [LastRows] INT NOT NULL CONSTRAINT [DF_MARKET_DATA_SYNC_STATE_LastRows] DEFAULT 0,
                [LastError] NVARCHAR(MAX) NULL,
                [LastStartedAt] DATETIME NULL,
                [LastFinishedAt] DATETIME NULL,
                [UpdatedAt] DATETIME NOT NULL CONSTRAINT [DF_MARKET_DATA_SYNC_STATE_UpdatedAt] DEFAULT (DATEADD(hour, 7, SYSUTCDATETIME())),
                CONSTRAINT [PK_MARKET_DATA_SYNC_STATE] PRIMARY KEY ([Provider], [Symbol], [Interval])
            )
        END
        ''')
        self._ready = True

    def upsert_state(
        self,
        *,
        provider: str,
        symbol: str,
        interval: str,
        slot: Optional[str],
        status: str,
        rows: int = 0,
        error: Optional[str] = None,
        started_at: Optional[datetime] = None,
        finished_at: Optional[datetime] = None,
    ) -> bool:
        self.ensure_table()
        provider_value = str(provider or '').lower()
        symbol_value = str(symbol or '').upper()
        interval_value = str(interval or '')
        status_value = str(status or 'UNKNOWN').upper()
        now = hcm_now_naive()
        started_value = started_at or now
        finished_value = finished_at or now
        updated_value = hcm_now_naive()
        self.db.execute_write(f'''
        MERGE [{self.TABLE_NAME}] AS target
        USING (
            SELECT
                ? AS [Provider],
                ? AS [Symbol],
                ? AS [Interval],
                ? AS [LastSlot],
                ? AS [LastStatus],
                ? AS [LastRows],
                ? AS [LastError],
                ? AS [LastStartedAt],
                ? AS [LastFinishedAt]
        ) AS source
        ON (
            target.[Provider] = source.[Provider]
            AND target.[Symbol] = source.[Symbol]
            AND target.[Interval] = source.[Interval]
        )
        WHEN MATCHED THEN UPDATE SET
            [LastSlot] = source.[LastSlot],
            [LastStatus] = source.[LastStatus],
            [LastRows] = source.[LastRows],
            [LastError] = source.[LastError],
            [LastStartedAt] = source.[LastStartedAt],
            [LastFinishedAt] = source.[LastFinishedAt],
            [UpdatedAt] = ?
        WHEN NOT MATCHED THEN INSERT (
            [Provider], [Symbol], [Interval], [LastSlot], [LastStatus],
            [LastRows], [LastError], [LastStartedAt], [LastFinishedAt], [UpdatedAt]
        ) VALUES (
            source.[Provider], source.[Symbol], source.[Interval], source.[LastSlot], source.[LastStatus],
            source.[LastRows], source.[LastError], source.[LastStartedAt], source.[LastFinishedAt], ?
        );
        ''', (
            provider_value,
            symbol_value,
            interval_value,
            slot,
            status_value,
            int(rows or 0),
            error,
            started_value,
            finished_value,
            updated_value,
            updated_value,
        ))
        return True

    def get_state(self, *, provider: str, symbol: str, interval: str) -> Optional[Dict[str, Any]]:
        self.ensure_table()
        rows = self.db.execute_query(f'''
        SELECT TOP 1
            [Provider] AS provider,
            [Symbol] AS symbol,
            [Interval] AS interval,
            [LastSlot] AS last_slot,
            [LastStatus] AS last_status,
            [LastRows] AS last_rows,
            [LastError] AS last_error,
            [LastStartedAt] AS last_started_at,
            [LastFinishedAt] AS last_finished_at,
            [UpdatedAt] AS updated_at
        FROM [{self.TABLE_NAME}]
        WHERE [Provider] = ? AND [Symbol] = ? AND [Interval] = ?
        ''', (str(provider or '').lower(), str(symbol or '').upper(), str(interval or '')))
        return self._serialize_row(rows[0]) if rows else None

    def list_states(self) -> List[Dict[str, Any]]:
        self.ensure_table()
        rows = self.db.execute_query(f'''
        SELECT
            [Provider] AS provider,
            [Symbol] AS symbol,
            [Interval] AS interval,
            [LastSlot] AS last_slot,
            [LastStatus] AS last_status,
            [LastRows] AS last_rows,
            [LastError] AS last_error,
            [LastStartedAt] AS last_started_at,
            [LastFinishedAt] AS last_finished_at,
            [UpdatedAt] AS updated_at
        FROM [{self.TABLE_NAME}]
        ORDER BY [Provider], [Symbol], [Interval]
        ''')
        return [self._serialize_row(row) for row in rows]

    @staticmethod
    def _serialize_row(row: Dict[str, Any]) -> Dict[str, Any]:
        def serialize(value):
            return value.isoformat() if hasattr(value, 'isoformat') else value

        return {
            'provider': row.get('provider'),
            'symbol': row.get('symbol'),
            'interval': row.get('interval'),
            'last_slot': row.get('last_slot'),
            'last_status': row.get('last_status'),
            'last_rows': row.get('last_rows') or 0,
            'last_error': row.get('last_error'),
            'last_started_at': serialize(row.get('last_started_at')),
            'last_finished_at': serialize(row.get('last_finished_at')),
            'updated_at': serialize(row.get('updated_at')),
        }
