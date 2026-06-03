"""Rename legacy account tables after EXCHANGE_ACCOUNTS migration."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from DB import connect_to_sql_server


LEGACY_TABLES = ['BINGX_MANAGED_ACCOUNTS', 'BINANCE_MANAGED_ACCOUNTS']


def _table_exists(cursor, table_name: str) -> bool:
    cursor.execute("SELECT OBJECT_ID(?)", f"dbo.{table_name}")
    return cursor.fetchone()[0] is not None


def main() -> int:
    parser = argparse.ArgumentParser(description='Rename legacy account tables to ARCHIVE_*.')
    parser.add_argument('--execute', action='store_true')
    args = parser.parse_args()

    conn = connect_to_sql_server()
    if conn is None:
        raise RuntimeError('Cannot connect to database')
    cursor = None
    try:
        cursor = conn.cursor()
        for table_name in LEGACY_TABLES:
            archive_name = f'ARCHIVE_{table_name}'
            if not _table_exists(cursor, table_name):
                print(f'[SKIP] {table_name}: not found')
                continue
            if _table_exists(cursor, archive_name):
                print(f'[SKIP] {table_name}: {archive_name} already exists')
                continue
            print(f'[PLAN] rename dbo.{table_name} -> dbo.{archive_name}')
            if args.execute:
                cursor.execute("EXEC sp_rename ?, ?", f'dbo.{table_name}', archive_name)
                print(f'[OK] renamed dbo.{table_name} -> dbo.{archive_name}')
        if args.execute:
            conn.commit()
        else:
            print('[DRY-RUN] pass --execute to apply')
        return 0
    finally:
        if cursor is not None:
            cursor.close()
        conn.close()


if __name__ == '__main__':
    raise SystemExit(main())
