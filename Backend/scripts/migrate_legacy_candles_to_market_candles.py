"""Copy legacy candle tables into normalized MARKET_CANDLES."""
from __future__ import annotations

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from DB import connect_to_sql_server, get_table_columns
from repositories.market_candle_repository import MarketCandleRepository


LEGACY_SOURCES = [
    {
        'table': 'BTCUSDT_FUTURE',
        'provider': 'binance',
        'symbol': 'BTCUSDT',
        'source_symbol': 'BTCUSDT',
        'market_type': 'perpetual',
        'asset_class': 'crypto',
    },
    {
        'table': 'XAUUSDT_FUTURE',
        'provider': 'binance',
        'symbol': 'XAUUSDT',
        'source_symbol': 'XAUUSDT',
        'market_type': 'perpetual',
        'asset_class': 'commodity',
    },
    {
        'table': 'BTCUSDT_BINGX_FUTURE',
        'provider': 'bingx',
        'symbol': 'BTCUSDT',
        'source_symbol': 'BTCUSDT',
        'market_type': 'perpetual',
        'asset_class': 'crypto',
    },
    {
        'table': 'XAUUSDT_BINGX_FUTURE',
        'provider': 'bingx',
        'symbol': 'XAUUSDT',
        'source_symbol': 'GOLD(XAU)-USDT',
        'market_type': 'perpetual',
        'asset_class': 'commodity',
    },
]


def _table_exists(cursor, table_name: str) -> bool:
    cursor.execute("SELECT OBJECT_ID(?)", f"dbo.{table_name}")
    return cursor.fetchone()[0] is not None


def _col_expr(columns, name, fallback='NULL'):
    return f'[{name}]' if name in columns else fallback


def migrate_source(cursor, source) -> int:
    table_name = source['table']
    if not _table_exists(cursor, table_name):
        print(f'[SKIP] {table_name}: table not found')
        return 0

    columns = get_table_columns(cursor, table_name)
    open_interest_col = 'OpenInterest' if 'OpenInterest' in columns else 'Open_Interest'
    funding_rate_col = 'FundingRate' if 'FundingRate' in columns else 'Funding_Rate'
    open_interest_expr = _col_expr(columns, open_interest_col, 'NULL')
    funding_rate_expr = _col_expr(columns, funding_rate_col, 'NULL')

    sql = f"""
        ;WITH legacy_rows AS (
            SELECT
                CAST(? AS NVARCHAR(30)) AS [provider],
                CAST(? AS NVARCHAR(40)) AS [symbol],
                CAST(? AS NVARCHAR(80)) AS [source_symbol],
                CAST(? AS NVARCHAR(20)) AS [market_type],
                [Interval] AS [interval],
                [Open_time] AS [open_time],
                [Close_time] AS [close_time],
                [Open_price] AS [open_price],
                [High_price] AS [high_price],
                [Low_price] AS [low_price],
                [Close_price] AS [close_price],
                [Volume] AS [volume],
                {_col_expr(columns, 'Quote_asset_vol')} AS [quote_volume],
                {_col_expr(columns, 'Number_of_trades')} AS [number_of_trades],
                {_col_expr(columns, 'Taker_buy_base_asset_vol')} AS [taker_buy_base_volume],
                {_col_expr(columns, 'Taker_buy_quote_asset_vol')} AS [taker_buy_quote_volume],
                {open_interest_expr} AS [open_interest],
                {funding_rate_expr} AS [funding_rate],
                {_col_expr(columns, 'Avg_price', '(([High_price] + [Low_price]) / 2.0)')} AS [avg_price],
                {_col_expr(columns, 'IsPeak', '0')} AS [is_peak],
                {_col_expr(columns, 'IsBottom', '0')} AS [is_bottom],
                {_col_expr(columns, 'IsSH', '0')} AS [is_sh],
                {_col_expr(columns, 'IsSL', '0')} AS [is_sl]
            FROM [dbo].[{table_name}]
            WHERE [Open_time] IS NOT NULL AND [Interval] IS NOT NULL
        ),
        src AS (
            SELECT *
            FROM (
                SELECT
                    *,
                    ROW_NUMBER() OVER (
                        PARTITION BY [provider], [symbol], [market_type], [interval], [open_time]
                        ORDER BY [close_time] DESC
                    ) AS rn
                FROM legacy_rows
            ) ranked
            WHERE rn = 1
        )
        MERGE [dbo].[MARKET_CANDLES] AS target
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
                [is_peak] = src.[is_peak],
                [is_bottom] = src.[is_bottom],
                [is_sh] = src.[is_sh],
                [is_sl] = src.[is_sl],
                [updated_at] = SYSUTCDATETIME()
        WHEN NOT MATCHED THEN
            INSERT (
                [provider], [symbol], [source_symbol], [market_type], [interval], [open_time], [close_time],
                [open_price], [high_price], [low_price], [close_price], [volume],
                [quote_volume], [number_of_trades], [taker_buy_base_volume],
                [taker_buy_quote_volume], [open_interest], [funding_rate], [avg_price],
                [is_peak], [is_bottom], [is_sh], [is_sl]
            )
            VALUES (
                src.[provider], src.[symbol], src.[source_symbol], src.[market_type], src.[interval], src.[open_time], src.[close_time],
                src.[open_price], src.[high_price], src.[low_price], src.[close_price], src.[volume],
                src.[quote_volume], src.[number_of_trades], src.[taker_buy_base_volume],
                src.[taker_buy_quote_volume], src.[open_interest], src.[funding_rate], src.[avg_price],
                src.[is_peak], src.[is_bottom], src.[is_sh], src.[is_sl]
            );
    """
    cursor.execute(sql, source['provider'], source['symbol'], source['source_symbol'], source['market_type'])
    cursor.execute(f"SELECT COUNT(*) FROM [dbo].[{table_name}]")
    row = cursor.fetchone()
    count = int(row[0] or 0) if row else 0
    print(f"[OK] migrated {table_name} -> {source['provider']} {source['symbol']} source_rows={count}")
    return count


def main() -> int:
    repo = MarketCandleRepository()
    repo.ensure_schema()
    for source in LEGACY_SOURCES:
        repo.upsert_source(
            provider=source['provider'],
            symbol=source['symbol'],
            source_symbol=source['source_symbol'],
            market_type=source['market_type'],
            asset_class=source['asset_class'],
            description=f"{source['provider']} {source['source_symbol']} migrated from {source['table']}",
        )

    conn = connect_to_sql_server()
    if conn is None:
        raise RuntimeError('Cannot connect to database')
    cursor = None
    try:
        cursor = conn.cursor()
        total = 0
        for source in LEGACY_SOURCES:
            total += migrate_source(cursor, source)
        conn.commit()
        print(f'[DONE] legacy source rows scanned: {total}')
        return 0
    finally:
        if cursor is not None:
            cursor.close()
        conn.close()


if __name__ == '__main__':
    raise SystemExit(main())
