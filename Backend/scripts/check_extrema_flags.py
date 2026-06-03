"""Report stored Peak/Bottom/SH/SL flag counts for market data tables."""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pyodbc


BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from env_loader import load_autotrade_env  # noqa: E402


load_autotrade_env()


def _connection_string() -> str:
    driver = os.getenv("DB_DRIVER", "ODBC Driver 17 for SQL Server")
    server = os.getenv("DB_SERVER", ".")
    database = os.getenv("DB_NAME", "AutoTrade_Dev")
    user = os.getenv("DB_USER", "")
    password = os.getenv("DB_PASSWORD", "")
    encrypt = os.getenv("DB_ENCRYPT", "no")
    trust = os.getenv("DB_TRUST_SERVER_CERTIFICATE", "yes")

    parts = [
        f"DRIVER={{{driver}}}",
        f"SERVER={server}",
        f"DATABASE={database}",
        f"Encrypt={encrypt}",
        f"TrustServerCertificate={trust}",
    ]
    if user and password:
        parts.extend([f"UID={user}", f"PWD={password}"])
    else:
        parts.append("Trusted_Connection=yes")
    return ";".join(parts) + ";"


def _table_exists(cursor, table_name: str) -> bool:
    cursor.execute("SELECT OBJECT_ID(?)", f"dbo.{table_name}")
    return cursor.fetchone()[0] is not None


def main() -> int:
    try:
        with pyodbc.connect(_connection_string(), timeout=10) as conn:
            cursor = conn.cursor()
            if not _table_exists(cursor, "MARKET_CANDLES"):
                print({"table": "MARKET_CANDLES", "exists": False})
                return 0
            cursor.execute(
                """
                SELECT
                    [provider],
                    [symbol],
                    [interval],
                    COUNT(*) AS total_rows,
                    SUM(CASE WHEN [is_peak] = 1 THEN 1 ELSE 0 END) AS peaks,
                    SUM(CASE WHEN [is_bottom] = 1 THEN 1 ELSE 0 END) AS bottoms,
                    SUM(CASE WHEN [is_sh] = 1 THEN 1 ELSE 0 END) AS sh,
                    SUM(CASE WHEN [is_sl] = 1 THEN 1 ELSE 0 END) AS sl
                FROM [dbo].[MARKET_CANDLES]
                GROUP BY [provider], [symbol], [interval]
                ORDER BY [provider], [symbol], [interval]
                """
            )
            rows = cursor.fetchall()
            if not rows:
                print({"table": "MARKET_CANDLES", "exists": True, "rows": []})
                return 0
            for row in rows:
                print({
                    "table": "MARKET_CANDLES",
                    "provider": row.provider,
                    "symbol": row.symbol,
                    "interval": row.interval,
                    "total_rows": row.total_rows,
                    "peaks": row.peaks,
                    "bottoms": row.bottoms,
                    "sh": row.sh,
                    "sl": row.sl,
                })
            return 0
    except Exception as exc:
        print({"ok": False, "error": str(exc)}, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
