"""Reset live dashboard data so the managed trading flow starts clean.

This script only targets live-operation tables. It does not remove chart data,
research outputs, or backtest results.
"""
from __future__ import annotations

import argparse

from utils.db.database import get_db


def _delete_all_rows(table_name: str) -> bool:
    query = f"""
    IF EXISTS (
        SELECT 1 FROM INFORMATION_SCHEMA.TABLES
        WHERE TABLE_NAME = ?
    )
    BEGIN
        DELETE FROM [{table_name}]
    END
    """
    return get_db().execute_write(query, (table_name,))


def main() -> int:
    parser = argparse.ArgumentParser(description='Reset live dashboard data tables')
    parser.add_argument(
        '--keep-strategy-presets',
        action='store_true',
        help='Deprecated: live strategies are loaded from Backend/strategies/live, not LIVE_STRATEGY_PRESETS',
    )
    parser.add_argument(
        '--keep-audit-logs',
        action='store_true',
        help='Keep rows in ADMIN_AUDIT_LOGS',
    )
    parser.add_argument(
        '--keep-order-snapshots',
        action='store_true',
        help='Keep rows in BINANCE_FUTURES_ORDERS',
    )
    args = parser.parse_args()

    tables = [
        'LIVE_BOT_EVENTS',
        'LIVE_BOT_INSTANCES',
        'EXCHANGE_ACCOUNTS',
    ]

    if not args.keep_audit_logs:
        tables.append('ADMIN_AUDIT_LOGS')
    if not args.keep_order_snapshots:
        tables.append('BINANCE_FUTURES_ORDERS')

    print('Resetting live dashboard tables...')
    for table_name in tables:
        _delete_all_rows(table_name)
        print(f'  - cleared {table_name}')

    print('Live dashboard reset completed.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
