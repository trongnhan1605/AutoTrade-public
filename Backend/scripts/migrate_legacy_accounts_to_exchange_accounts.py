"""Copy legacy exchange account tables into EXCHANGE_ACCOUNTS."""
from __future__ import annotations

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from DB import connect_to_sql_server
from repositories.exchange_account_repository import ExchangeAccountRepository


LEGACY_ACCOUNT_TABLES = [
    ('BINGX_MANAGED_ACCOUNTS', 'BINGX'),
    ('BINANCE_MANAGED_ACCOUNTS', 'BINANCE'),
]


def _table_exists(cursor, table_name: str) -> bool:
    cursor.execute("SELECT OBJECT_ID(?)", f"dbo.{table_name}")
    return cursor.fetchone()[0] is not None


def migrate_table(cursor, table_name: str, exchange: str) -> int:
    if not _table_exists(cursor, table_name):
        print(f'[SKIP] {table_name}: not found')
        return 0
    cursor.execute(f"""
        MERGE [dbo].[EXCHANGE_ACCOUNTS] AS target
        USING (
            SELECT
                [account_id],
                [operator_user_id],
                UPPER(COALESCE(NULLIF([exchange], ''), ?)) AS [exchange],
                [account_name],
                [api_key],
                [api_secret],
                [is_testnet],
                [is_active],
                [allocated_capital_usd],
                [max_risk_per_trade_pct],
                [max_daily_loss_pct],
                [notes],
                [created_at],
                [updated_at]
            FROM [dbo].[{table_name}]
        ) AS src
            ON target.[account_id] = src.[account_id]
        WHEN MATCHED THEN
            UPDATE SET
                [operator_user_id] = src.[operator_user_id],
                [exchange] = src.[exchange],
                [account_name] = src.[account_name],
                [api_key] = src.[api_key],
                [api_secret] = src.[api_secret],
                [is_testnet] = src.[is_testnet],
                [is_active] = src.[is_active],
                [allocated_capital_usd] = src.[allocated_capital_usd],
                [max_risk_per_trade_pct] = src.[max_risk_per_trade_pct],
                [max_daily_loss_pct] = src.[max_daily_loss_pct],
                [notes] = src.[notes],
                [updated_at] = COALESCE(src.[updated_at], DATEADD(hour, 7, SYSUTCDATETIME()))
        WHEN NOT MATCHED THEN
            INSERT (
                [account_id], [operator_user_id], [exchange], [account_name], [api_key], [api_secret],
                [is_testnet], [is_active], [allocated_capital_usd], [max_risk_per_trade_pct],
                [max_daily_loss_pct], [notes], [created_at], [updated_at]
            )
            VALUES (
                src.[account_id], src.[operator_user_id], src.[exchange], src.[account_name], src.[api_key], src.[api_secret],
                src.[is_testnet], src.[is_active], src.[allocated_capital_usd], src.[max_risk_per_trade_pct],
                src.[max_daily_loss_pct], src.[notes],
                COALESCE(src.[created_at], DATEADD(hour, 7, SYSUTCDATETIME())),
                COALESCE(src.[updated_at], DATEADD(hour, 7, SYSUTCDATETIME()))
            );
    """, exchange)
    cursor.execute(f"SELECT COUNT(*) FROM [dbo].[{table_name}]")
    row = cursor.fetchone()
    count = int(row[0] or 0) if row else 0
    print(f'[OK] migrated {table_name} rows={count}')
    return count


def main() -> int:
    ExchangeAccountRepository()._ensure_table_exists()
    conn = connect_to_sql_server()
    if conn is None:
        raise RuntimeError('Cannot connect to database')
    cursor = None
    try:
        cursor = conn.cursor()
        total = 0
        for table_name, exchange in LEGACY_ACCOUNT_TABLES:
            total += migrate_table(cursor, table_name, exchange)
        conn.commit()
        print(f'[DONE] legacy account rows scanned: {total}')
        return 0
    finally:
        if cursor is not None:
            cursor.close()
        conn.close()


if __name__ == '__main__':
    raise SystemExit(main())
