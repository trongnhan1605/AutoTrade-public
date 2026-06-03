"""Smoke test SQL Server connectivity using AutoTrade DB_* environment variables."""
from __future__ import annotations

import os
import sys
from argparse import ArgumentParser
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


def main() -> int:
    parser = ArgumentParser(description="Smoke test AutoTrade SQL Server connectivity.")
    parser.add_argument(
        "--expect-db",
        help="Fail if the connected database name does not match this value.",
    )
    args = parser.parse_args()

    try:
        with pyodbc.connect(_connection_string(), timeout=10) as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT
                    DB_NAME() AS db_name,
                    SUSER_SNAME() AS login_name,
                    (SELECT COUNT(*) FROM sys.tables) AS table_count
                """
            )
            row = cursor.fetchone()
            if args.expect_db and row.db_name != args.expect_db:
                print({
                    "ok": False,
                    "error": "unexpected_database",
                    "expected": args.expect_db,
                    "actual": row.db_name,
                    "login_name": row.login_name,
                }, file=sys.stderr)
                return 2
            print({
                "ok": True,
                "db_name": row.db_name,
                "login_name": row.login_name,
                "table_count": row.table_count,
            })
            return 0
    except Exception as exc:
        print({"ok": False, "error": str(exc)}, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
