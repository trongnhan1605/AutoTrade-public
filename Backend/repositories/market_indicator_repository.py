from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional

from DB import DEFAULT_MARKET_TYPE, canonical_market_symbol
from utils.db.database import get_db
from utils.time_utils import hcm_now_naive


class MarketIndicatorRepository:
    TABLE_NAME = 'MARKET_INDICATORS'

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
            CREATE TABLE [dbo].[{self.TABLE_NAME}] (
                [provider] NVARCHAR(32) NOT NULL,
                [symbol] NVARCHAR(32) NOT NULL,
                [market_type] NVARCHAR(32) NOT NULL CONSTRAINT [DF_MARKET_INDICATORS_market_type] DEFAULT 'perpetual',
                [interval] NVARCHAR(16) NOT NULL,
                [open_time] DATETIME2 NOT NULL,
                [ema_51] FLOAT NULL,
                [ema_89] FLOAT NULL,
                [ema_200] FLOAT NULL,
                [rsi_24] FLOAT NULL,
                [macd_dif] FLOAT NULL,
                [macd_dea] FLOAT NULL,
                [macd] FLOAT NULL,
                [updated_at] DATETIME2 NOT NULL CONSTRAINT [DF_MARKET_INDICATORS_updated_at] DEFAULT (DATEADD(hour, 7, SYSUTCDATETIME())),
                CONSTRAINT [PK_MARKET_INDICATORS] PRIMARY KEY CLUSTERED ([provider], [symbol], [market_type], [interval], [open_time])
            )
        END
        ''')
        self._ready = True

    def upsert_many(
        self,
        *,
        provider: str,
        symbol: str,
        interval: str,
        rows: Iterable[Dict[str, Any]],
        market_type: str = DEFAULT_MARKET_TYPE,
    ) -> int:
        self.ensure_table()
        provider_value = str(provider or '').lower()
        symbol_value = canonical_market_symbol(symbol)
        interval_value = str(interval or '')
        market_type_value = market_type or DEFAULT_MARKET_TYPE
        updated_at = hcm_now_naive()
        values = []
        for row in rows:
            open_time = row.get('open_time')
            if open_time is None:
                continue
            values.append((
                provider_value,
                symbol_value,
                market_type_value,
                interval_value,
                open_time,
                row.get('ema_51'),
                row.get('ema_89'),
                row.get('ema_200'),
                row.get('rsi_24'),
                row.get('macd_dif'),
                row.get('macd_dea'),
                row.get('macd'),
                updated_at,
            ))
        if not values:
            return 0
        self.db.execute_write_batch(f'''
        MERGE [dbo].[{self.TABLE_NAME}] AS target
        USING (
            SELECT
                ? AS [provider], ? AS [symbol], ? AS [market_type], ? AS [interval], ? AS [open_time],
                ? AS [ema_51], ? AS [ema_89], ? AS [ema_200], ? AS [rsi_24],
                ? AS [macd_dif], ? AS [macd_dea], ? AS [macd], ? AS [updated_at]
        ) AS source
        ON (
            target.[provider] = source.[provider]
            AND target.[symbol] = source.[symbol]
            AND target.[market_type] = source.[market_type]
            AND target.[interval] = source.[interval]
            AND target.[open_time] = source.[open_time]
        )
        WHEN MATCHED THEN UPDATE SET
            [ema_51] = source.[ema_51],
            [ema_89] = source.[ema_89],
            [ema_200] = source.[ema_200],
            [rsi_24] = source.[rsi_24],
            [macd_dif] = source.[macd_dif],
            [macd_dea] = source.[macd_dea],
            [macd] = source.[macd],
            [updated_at] = source.[updated_at]
        WHEN NOT MATCHED THEN INSERT (
            [provider], [symbol], [market_type], [interval], [open_time],
            [ema_51], [ema_89], [ema_200], [rsi_24], [macd_dif], [macd_dea], [macd], [updated_at]
        ) VALUES (
            source.[provider], source.[symbol], source.[market_type], source.[interval], source.[open_time],
            source.[ema_51], source.[ema_89], source.[ema_200], source.[rsi_24],
            source.[macd_dif], source.[macd_dea], source.[macd], source.[updated_at]
        );
        ''', values)
        return len(values)

    def list_for_range(
        self,
        *,
        provider: str,
        symbol: str,
        interval: str,
        start_date: Optional[datetime] = None,
        end_date: Optional[datetime] = None,
        limit: Optional[int] = None,
        market_type: str = DEFAULT_MARKET_TYPE,
    ) -> List[Dict[str, Any]]:
        self.ensure_table()
        where = ['[provider] = ?', '[symbol] = ?', '[market_type] = ?', '[interval] = ?']
        params: List[Any] = [str(provider or '').lower(), canonical_market_symbol(symbol), market_type or DEFAULT_MARKET_TYPE, str(interval or '')]
        if start_date is not None:
            where.append('[open_time] >= ?')
            params.append(start_date)
        if end_date is not None:
            where.append('[open_time] <= ?')
            params.append(end_date)
        top_clause = ''
        order = 'ASC'
        if limit:
            top_clause = f'TOP {int(limit)}'
            order = 'DESC'
        rows = self.db.execute_query(f'''
        SELECT {top_clause}
            [open_time], [ema_51], [ema_89], [ema_200], [rsi_24],
            [macd_dif], [macd_dea], [macd]
        FROM [dbo].[{self.TABLE_NAME}]
        WHERE {' AND '.join(where)}
        ORDER BY [open_time] {order}
        ''', tuple(params))
        if limit:
            rows = list(reversed(rows))
        return [
            {
                'timestamp': self._serialize_time(row.get('open_time')),
                'ema_51': row.get('ema_51'),
                'ema_89': row.get('ema_89'),
                'ema_200': row.get('ema_200'),
                'rsi_24': row.get('rsi_24'),
                'macd_dif': row.get('macd_dif'),
                'macd_dea': row.get('macd_dea'),
                'macd': row.get('macd'),
            }
            for row in rows
        ]

    @staticmethod
    def _serialize_time(value):
        return value.isoformat() if hasattr(value, 'isoformat') else value
