"""Remove normalized market data for providers outside the allowed list."""
from __future__ import annotations

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from DB import connect_to_sql_server


ALLOWED_PROVIDERS = ('binance', 'bingx', 'bitget')


def _placeholders(values):
    return ', '.join('?' for _ in values)


def main() -> int:
    conn = connect_to_sql_server()
    if conn is None:
        raise RuntimeError('Cannot connect to database')

    cursor = None
    try:
        cursor = conn.cursor()
        params = list(ALLOWED_PROVIDERS)
        provider_list = _placeholders(params)

        deleted_candles = 0
        cursor.execute("SELECT OBJECT_ID(N'dbo.MARKET_CANDLES', N'U')")
        if cursor.fetchone()[0]:
            cursor.execute(
                f"DELETE FROM [dbo].[MARKET_CANDLES] WHERE LOWER([provider]) NOT IN ({provider_list})",
                params,
            )
            deleted_candles = cursor.rowcount if cursor.rowcount and cursor.rowcount > 0 else 0

        deleted_sources = 0
        cursor.execute("SELECT OBJECT_ID(N'dbo.MARKET_DATA_SOURCES', N'U')")
        if cursor.fetchone()[0]:
            cursor.execute(
                f"DELETE FROM [dbo].[MARKET_DATA_SOURCES] WHERE LOWER([provider]) NOT IN ({provider_list})",
                params,
            )
            deleted_sources = cursor.rowcount if cursor.rowcount and cursor.rowcount > 0 else 0

        conn.commit()
        print(f'Allowed providers: {", ".join(ALLOWED_PROVIDERS)}')
        print(f'Deleted MARKET_CANDLES rows: {deleted_candles}')
        print(f'Deleted MARKET_DATA_SOURCES rows: {deleted_sources}')
        return 0
    finally:
        if cursor is not None:
            cursor.close()
        conn.close()


if __name__ == '__main__':
    raise SystemExit(main())
