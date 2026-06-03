"""Repository for normalized multi-provider market candles.

This table is the forward path for research/backtest data across many
providers, market types, and symbols.
"""
from __future__ import annotations

from datetime import datetime
from typing import Dict, Iterable, List, Optional

from DB import connect_to_sql_server

SUPPORTED_MARKET_INTERVALS = ('5m', '15m', '1h', '4h', '1d', '1w', '1M')
DEFAULT_MARKET_TYPE = 'perpetual'


class MarketCandleRepository:
    table_name = 'MARKET_CANDLES'

    def ensure_schema(self) -> None:
        conn = connect_to_sql_server()
        if conn is None:
            raise RuntimeError('Cannot connect to database')
        cursor = None
        try:
            cursor = conn.cursor()
            cursor.execute(f"""
                IF OBJECT_ID(N'dbo.{self.table_name}', N'U') IS NULL
                BEGIN
                    CREATE TABLE [dbo].[{self.table_name}] (
                        [provider] NVARCHAR(30) NOT NULL,
                        [symbol] NVARCHAR(40) NOT NULL,
                        [source_symbol] NVARCHAR(80) NULL,
                        [market_type] NVARCHAR(20) NOT NULL DEFAULT 'perpetual',
                        [interval] NVARCHAR(10) NOT NULL,
                        [open_time] DATETIME2 NOT NULL,
                        [close_time] DATETIME2 NULL,
                        [open_price] FLOAT NULL,
                        [high_price] FLOAT NULL,
                        [low_price] FLOAT NULL,
                        [close_price] FLOAT NULL,
                        [volume] FLOAT NULL,
                        [quote_volume] FLOAT NULL,
                        [number_of_trades] INT NULL,
                        [taker_buy_base_volume] FLOAT NULL,
                        [taker_buy_quote_volume] FLOAT NULL,
                        [open_interest] FLOAT NULL,
                        [funding_rate] FLOAT NULL,
                        [avg_price] FLOAT NULL,
                        [is_peak] BIT NOT NULL DEFAULT 0,
                        [is_bottom] BIT NOT NULL DEFAULT 0,
                        [is_sh] BIT NOT NULL DEFAULT 0,
                        [is_sl] BIT NOT NULL DEFAULT 0,
                        [created_at] DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME(),
                        [updated_at] DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME(),
                        CONSTRAINT [PK_MARKET_CANDLES] PRIMARY KEY CLUSTERED
                            ([provider], [symbol], [market_type], [interval], [open_time])
                    )
                END
            """)
            cursor.execute("""
                IF COL_LENGTH('MARKET_CANDLES', 'market_type') IS NULL
                BEGIN
                    ALTER TABLE [dbo].[MARKET_CANDLES]
                    ADD [market_type] NVARCHAR(20) NOT NULL
                        CONSTRAINT [DF_MARKET_CANDLES_market_type] DEFAULT 'perpetual'
                        WITH VALUES
                END
            """)
            for column_name in ('open_interest', 'funding_rate'):
                cursor.execute(f"""
                    IF COL_LENGTH('MARKET_CANDLES', '{column_name}') IS NULL
                    BEGIN
                        ALTER TABLE [dbo].[MARKET_CANDLES] ADD [{column_name}] FLOAT NULL
                    END
                """)
            cursor.execute("""
                IF EXISTS (
                    SELECT 1
                    FROM sys.key_constraints
                    WHERE [name] = N'PK_MARKET_CANDLES'
                      AND parent_object_id = OBJECT_ID(N'dbo.MARKET_CANDLES')
                )
                AND NOT EXISTS (
                    SELECT 1
                    FROM sys.index_columns ic
                    JOIN sys.columns c
                      ON c.object_id = ic.object_id
                     AND c.column_id = ic.column_id
                    WHERE ic.object_id = OBJECT_ID(N'dbo.MARKET_CANDLES')
                      AND ic.index_id = (
                          SELECT unique_index_id
                          FROM sys.key_constraints
                          WHERE [name] = N'PK_MARKET_CANDLES'
                            AND parent_object_id = OBJECT_ID(N'dbo.MARKET_CANDLES')
                      )
                      AND c.[name] = N'market_type'
                )
                BEGIN
                    ALTER TABLE [dbo].[MARKET_CANDLES] DROP CONSTRAINT [PK_MARKET_CANDLES]
                    ALTER TABLE [dbo].[MARKET_CANDLES] ADD CONSTRAINT [PK_MARKET_CANDLES]
                        PRIMARY KEY CLUSTERED ([provider], [symbol], [market_type], [interval], [open_time])
                END
            """)
            cursor.execute("""
                IF NOT EXISTS (
                    SELECT 1 FROM sys.indexes
                    WHERE name = N'IX_MARKET_CANDLES_LOOKUP'
                      AND object_id = OBJECT_ID(N'dbo.MARKET_CANDLES')
                )
                BEGIN
                    CREATE INDEX [IX_MARKET_CANDLES_LOOKUP]
                    ON [dbo].[MARKET_CANDLES] ([provider], [symbol], [market_type], [interval], [open_time])
                    INCLUDE ([close_time], [open_price], [high_price], [low_price], [close_price], [volume])
                END
            """)
            cursor.execute("""
                IF OBJECT_ID(N'dbo.MARKET_DATA_SOURCES', N'U') IS NULL
                BEGIN
                    CREATE TABLE [dbo].[MARKET_DATA_SOURCES] (
                        [provider] NVARCHAR(30) NOT NULL,
                        [symbol] NVARCHAR(40) NOT NULL,
                        [source_symbol] NVARCHAR(80) NOT NULL,
                        [market_type] NVARCHAR(20) NOT NULL DEFAULT 'perpetual',
                        [asset_class] NVARCHAR(30) NULL,
                        [description] NVARCHAR(200) NULL,
                        [is_active] BIT NOT NULL DEFAULT 1,
                        [created_at] DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME(),
                        [updated_at] DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME(),
                        CONSTRAINT [PK_MARKET_DATA_SOURCES] PRIMARY KEY CLUSTERED
                            ([provider], [symbol], [market_type])
                    )
                END
            """)
            cursor.execute("""
                IF COL_LENGTH('MARKET_DATA_SOURCES', 'market_type') IS NULL
                BEGIN
                    ALTER TABLE [dbo].[MARKET_DATA_SOURCES]
                    ADD [market_type] NVARCHAR(20) NOT NULL
                        CONSTRAINT [DF_MARKET_DATA_SOURCES_market_type] DEFAULT 'perpetual'
                        WITH VALUES
                END
            """)
            cursor.execute("""
                IF EXISTS (
                    SELECT 1
                    FROM sys.key_constraints
                    WHERE [name] = N'PK_MARKET_DATA_SOURCES'
                      AND parent_object_id = OBJECT_ID(N'dbo.MARKET_DATA_SOURCES')
                )
                AND NOT EXISTS (
                    SELECT 1
                    FROM sys.index_columns ic
                    JOIN sys.columns c
                      ON c.object_id = ic.object_id
                     AND c.column_id = ic.column_id
                    WHERE ic.object_id = OBJECT_ID(N'dbo.MARKET_DATA_SOURCES')
                      AND ic.index_id = (
                          SELECT unique_index_id
                          FROM sys.key_constraints
                          WHERE [name] = N'PK_MARKET_DATA_SOURCES'
                            AND parent_object_id = OBJECT_ID(N'dbo.MARKET_DATA_SOURCES')
                      )
                      AND c.[name] = N'market_type'
                )
                BEGIN
                    ALTER TABLE [dbo].[MARKET_DATA_SOURCES] DROP CONSTRAINT [PK_MARKET_DATA_SOURCES]
                    ALTER TABLE [dbo].[MARKET_DATA_SOURCES] ADD CONSTRAINT [PK_MARKET_DATA_SOURCES]
                        PRIMARY KEY CLUSTERED ([provider], [symbol], [market_type])
                END
            """)
            conn.commit()
        finally:
            if cursor is not None:
                cursor.close()
            conn.close()

    def upsert_source(
        self,
        *,
        provider: str,
        symbol: str,
        source_symbol: str,
        market_type: str = DEFAULT_MARKET_TYPE,
        asset_class: str = 'crypto',
        description: str = '',
    ) -> None:
        self.ensure_schema()
        conn = connect_to_sql_server()
        if conn is None:
            raise RuntimeError('Cannot connect to database')
        cursor = None
        try:
            cursor = conn.cursor()
            cursor.execute("""
                MERGE [dbo].[MARKET_DATA_SOURCES] AS target
                USING (SELECT ? AS provider, ? AS symbol, ? AS market_type) AS src
                    ON target.[provider] = src.[provider]
                   AND target.[symbol] = src.[symbol]
                   AND target.[market_type] = src.[market_type]
                WHEN MATCHED THEN
                    UPDATE SET
                        [source_symbol] = ?,
                        [asset_class] = ?,
                        [description] = ?,
                        [is_active] = 1,
                        [updated_at] = SYSUTCDATETIME()
                WHEN NOT MATCHED THEN
                    INSERT ([provider], [symbol], [market_type], [source_symbol], [asset_class], [description])
                    VALUES (?, ?, ?, ?, ?, ?);
            """, (
                provider, symbol, market_type,
                source_symbol, asset_class, description,
                provider, symbol, market_type, source_symbol, asset_class, description,
            ))
            conn.commit()
        finally:
            if cursor is not None:
                cursor.close()
            conn.close()

    def upsert_candles(self, candles: Iterable[Dict]) -> int:
        rows = [self._normalize_row(row) for row in candles]
        rows = [row for row in rows if row is not None]
        if not rows:
            return 0

        self.ensure_schema()
        conn = connect_to_sql_server()
        if conn is None:
            raise RuntimeError('Cannot connect to database')
        cursor = None
        try:
            cursor = conn.cursor()
            cursor.fast_executemany = True
            cursor.execute("""
                IF OBJECT_ID('tempdb..#MarketCandleStage') IS NOT NULL
                    DROP TABLE #MarketCandleStage
            """)
            cursor.execute("""
                CREATE TABLE #MarketCandleStage (
                    [provider] NVARCHAR(30) NOT NULL,
                    [symbol] NVARCHAR(40) NOT NULL,
                    [source_symbol] NVARCHAR(80) NULL,
                    [market_type] NVARCHAR(20) NOT NULL,
                    [interval] NVARCHAR(10) NOT NULL,
                    [open_time] DATETIME2 NOT NULL,
                    [close_time] DATETIME2 NULL,
                    [open_price] FLOAT NULL,
                    [high_price] FLOAT NULL,
                    [low_price] FLOAT NULL,
                    [close_price] FLOAT NULL,
                    [volume] FLOAT NULL,
                    [quote_volume] FLOAT NULL,
                    [number_of_trades] INT NULL,
                    [taker_buy_base_volume] FLOAT NULL,
                    [taker_buy_quote_volume] FLOAT NULL,
                    [open_interest] FLOAT NULL,
                    [funding_rate] FLOAT NULL,
                    [avg_price] FLOAT NULL
                )
            """)
            cursor.executemany("""
                INSERT INTO #MarketCandleStage (
                    [provider], [symbol], [source_symbol], [market_type], [interval], [open_time], [close_time],
                    [open_price], [high_price], [low_price], [close_price], [volume],
                    [quote_volume], [number_of_trades], [taker_buy_base_volume],
                    [taker_buy_quote_volume], [open_interest], [funding_rate], [avg_price]
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, rows)
            cursor.execute(f"""
                ;WITH src AS (
                    SELECT *
                    FROM (
                        SELECT *,
                               ROW_NUMBER() OVER (
                                   PARTITION BY [provider], [symbol], [market_type], [interval], [open_time]
                                   ORDER BY [close_time] DESC
                               ) AS rn
                        FROM #MarketCandleStage
                    ) ranked
                    WHERE rn = 1
                )
                MERGE [dbo].[{self.table_name}] AS target
                USING src
                    ON target.[provider] = src.[provider]
                   AND target.[symbol] = src.[symbol]
                   AND target.[market_type] = src.[market_type]
                   AND target.[interval] = src.[interval]
                   AND target.[open_time] = src.[open_time]
                WHEN MATCHED THEN
                    UPDATE SET
                        [source_symbol] = src.[source_symbol],
                        [market_type] = src.[market_type],
                        [close_time] = src.[close_time],
                        [open_price] = src.[open_price],
                        [high_price] = src.[high_price],
                        [low_price] = src.[low_price],
                        [close_price] = src.[close_price],
                        [volume] = src.[volume],
                        [quote_volume] = src.[quote_volume],
                        [number_of_trades] = src.[number_of_trades],
                        [taker_buy_base_volume] = src.[taker_buy_base_volume],
                        [taker_buy_quote_volume] = src.[taker_buy_quote_volume],
                        [open_interest] = src.[open_interest],
                        [funding_rate] = src.[funding_rate],
                        [avg_price] = src.[avg_price],
                        [updated_at] = SYSUTCDATETIME()
                WHEN NOT MATCHED THEN
                    INSERT (
                        [provider], [symbol], [source_symbol], [market_type], [interval], [open_time], [close_time],
                        [open_price], [high_price], [low_price], [close_price], [volume],
                        [quote_volume], [number_of_trades], [taker_buy_base_volume],
                        [taker_buy_quote_volume], [open_interest], [funding_rate], [avg_price]
                    )
                    VALUES (
                        src.[provider], src.[symbol], src.[source_symbol], src.[market_type], src.[interval],
                        src.[open_time], src.[close_time], src.[open_price], src.[high_price],
                        src.[low_price], src.[close_price], src.[volume], src.[quote_volume],
                        src.[number_of_trades], src.[taker_buy_base_volume],
                        src.[taker_buy_quote_volume], src.[open_interest], src.[funding_rate], src.[avg_price]
                    );
            """)
            conn.commit()
            return len(rows)
        finally:
            if cursor is not None:
                try:
                    cursor.execute("""
                        IF OBJECT_ID('tempdb..#MarketCandleStage') IS NOT NULL
                            DROP TABLE #MarketCandleStage
                    """)
                except Exception:
                    pass
                cursor.close()
            conn.close()

    def get_candles(
        self,
        *,
        provider: str,
        symbol: str,
        interval: str,
        market_type: str = DEFAULT_MARKET_TYPE,
        start_date: Optional[datetime] = None,
        end_date: Optional[datetime] = None,
        limit: Optional[int] = None,
    ) -> List[Dict]:
        self.ensure_schema()
        conn = connect_to_sql_server()
        if conn is None:
            raise RuntimeError('Cannot connect to database')
        cursor = None
        try:
            cursor = conn.cursor()
            where = ['[provider] = ?', '[symbol] = ?', '[market_type] = ?', '[interval] = ?']
            params: List = [provider.lower(), symbol.upper(), market_type, interval]
            if start_date is not None:
                where.append('[open_time] >= ?')
                params.append(start_date)
            if end_date is not None:
                where.append('[open_time] <= ?')
                params.append(end_date)
            top = ''
            order = 'ASC'
            if limit:
                top = f'TOP {int(limit)}'
                order = 'DESC'
            query = f"""
                SELECT {top}
                    [open_time], [close_time], [open_price], [high_price], [low_price],
                    [close_price], [volume], [interval], [is_peak], [is_bottom], [is_sh], [is_sl]
                FROM [dbo].[{self.table_name}]
                WHERE {' AND '.join(where)}
                ORDER BY [open_time] {order}
            """
            cursor.execute(query, params)
            rows = cursor.fetchall()
            if limit:
                rows = list(reversed(rows))
            return [
                {
                    'timestamp': row[0],
                    'Close_time': row[1],
                    'Open_price': row[2],
                    'High_price': row[3],
                    'Low_price': row[4],
                    'Close_price': row[5],
                    'Volume': row[6],
                    'Interval': row[7],
                    'IsPeak': bool(row[8]),
                    'IsBottom': bool(row[9]),
                    'IsSH': bool(row[10]),
                    'IsSL': bool(row[11]),
                }
                for row in rows
            ]
        finally:
            if cursor is not None:
                cursor.close()
            conn.close()

    @staticmethod
    def _normalize_row(row: Dict) -> Optional[tuple]:
        try:
            provider = str(row.get('provider') or '').lower()
            symbol = str(row.get('symbol') or '').upper()
            interval = str(row.get('interval') or '')
            open_time = row.get('open_time')
        except AttributeError:
            return None
        if not provider or not symbol or not interval or open_time is None:
            return None
        return (
            provider,
            symbol,
            row.get('source_symbol') or symbol,
            row.get('market_type') or DEFAULT_MARKET_TYPE,
            interval,
            open_time,
            row.get('close_time'),
            row.get('open_price'),
            row.get('high_price'),
            row.get('low_price'),
            row.get('close_price'),
            row.get('volume'),
            row.get('quote_volume'),
            row.get('number_of_trades'),
            row.get('taker_buy_base_volume'),
            row.get('taker_buy_quote_volume'),
            row.get('open_interest'),
            row.get('funding_rate'),
            row.get('avg_price'),
        )
