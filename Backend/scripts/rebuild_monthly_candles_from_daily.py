"""Rebuild 1M MARKET_CANDLES rows from existing 1d candles."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from DB import connect_to_sql_server


def rebuild_monthly(provider: str, symbol: str, market_type: str = 'perpetual') -> int:
    conn = connect_to_sql_server()
    if conn is None:
        raise RuntimeError('Cannot connect to database')
    cursor = None
    try:
        cursor = conn.cursor()
        cursor.execute("""
            DELETE FROM [dbo].[MARKET_CANDLES]
            WHERE [provider] = ? AND [symbol] = ? AND [market_type] = ? AND [interval] = '1M'
        """, provider, symbol, market_type)
        cursor.execute("""
            ;WITH daily AS (
                SELECT
                    [provider],
                    [symbol],
                    [source_symbol],
                    [market_type],
                    DATEFROMPARTS(YEAR([open_time]), MONTH([open_time]), 1) AS month_start,
                    [open_time],
                    [close_time],
                    [open_price],
                    [high_price],
                    [low_price],
                    [close_price],
                    [volume],
                    [quote_volume],
                    [number_of_trades],
                    [taker_buy_base_volume],
                    [taker_buy_quote_volume],
                    [open_interest],
                    [funding_rate],
                    [avg_price]
                FROM [dbo].[MARKET_CANDLES]
                WHERE [provider] = ?
                  AND [symbol] = ?
                  AND [market_type] = ?
                  AND [interval] = '1d'
            ),
            grouped AS (
                SELECT
                    [provider],
                    [symbol],
                    MAX([source_symbol]) AS [source_symbol],
                    [market_type],
                    CAST(MIN([month_start]) AS DATETIME2) AS [open_time],
                    MAX([close_time]) AS [close_time],
                    MAX([high_price]) AS [high_price],
                    MIN([low_price]) AS [low_price],
                    SUM(COALESCE([volume], 0)) AS [volume],
                    SUM(COALESCE([quote_volume], 0)) AS [quote_volume],
                    SUM(COALESCE([number_of_trades], 0)) AS [number_of_trades],
                    SUM(COALESCE([taker_buy_base_volume], 0)) AS [taker_buy_base_volume],
                    SUM(COALESCE([taker_buy_quote_volume], 0)) AS [taker_buy_quote_volume],
                    AVG([open_interest]) AS [open_interest],
                    AVG([funding_rate]) AS [funding_rate],
                    AVG([avg_price]) AS [avg_price],
                    [month_start]
                FROM daily
                GROUP BY [provider], [symbol], [market_type], [month_start]
            ),
            first_rows AS (
                SELECT [month_start], [open_price]
                FROM (
                    SELECT [month_start], [open_price],
                           ROW_NUMBER() OVER (PARTITION BY [month_start] ORDER BY [open_time] ASC) AS rn
                    FROM daily
                ) ranked
                WHERE rn = 1
            ),
            last_rows AS (
                SELECT [month_start], [close_price]
                FROM (
                    SELECT [month_start], [close_price],
                           ROW_NUMBER() OVER (PARTITION BY [month_start] ORDER BY [open_time] DESC) AS rn
                    FROM daily
                ) ranked
                WHERE rn = 1
            )
            INSERT INTO [dbo].[MARKET_CANDLES] (
                [provider], [symbol], [source_symbol], [market_type], [interval],
                [open_time], [close_time], [open_price], [high_price], [low_price],
                [close_price], [volume], [quote_volume], [number_of_trades],
                [taker_buy_base_volume], [taker_buy_quote_volume], [open_interest],
                [funding_rate], [avg_price]
            )
            SELECT
                g.[provider], g.[symbol], g.[source_symbol], g.[market_type], '1M',
                g.[open_time], g.[close_time], f.[open_price], g.[high_price], g.[low_price],
                l.[close_price], g.[volume], g.[quote_volume], g.[number_of_trades],
                g.[taker_buy_base_volume], g.[taker_buy_quote_volume], g.[open_interest],
                g.[funding_rate], g.[avg_price]
            FROM grouped g
            JOIN first_rows f ON f.[month_start] = g.[month_start]
            JOIN last_rows l ON l.[month_start] = g.[month_start]
        """, provider, symbol, market_type)
        inserted = cursor.rowcount if cursor.rowcount and cursor.rowcount > 0 else 0
        conn.commit()
        return inserted
    finally:
        if cursor is not None:
            cursor.close()
        conn.close()


def main() -> int:
    parser = argparse.ArgumentParser(description='Rebuild monthly candles from daily candles.')
    parser.add_argument('--provider', required=True)
    parser.add_argument('--symbol', required=True)
    parser.add_argument('--market-type', default='perpetual')
    args = parser.parse_args()
    inserted = rebuild_monthly(args.provider.lower(), args.symbol.upper(), args.market_type.lower())
    print(f'[OK] rebuilt 1M provider={args.provider.lower()} symbol={args.symbol.upper()} rows={inserted}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
