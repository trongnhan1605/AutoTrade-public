"""Audit normalized MARKET_CANDLES coverage and basic gaps."""
from __future__ import annotations

import argparse
import sys
from datetime import timedelta
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from DB import connect_to_sql_server


def interval_delta(interval: str) -> timedelta | None:
    if interval.endswith('m'):
        return timedelta(minutes=int(interval[:-1]))
    if interval.endswith('h'):
        return timedelta(hours=int(interval[:-1]))
    if interval.endswith('d'):
        return timedelta(days=int(interval[:-1]))
    if interval.endswith('w'):
        return timedelta(weeks=int(interval[:-1]))
    if interval == '1M':
        return None
    return None


def audit_group(cursor, provider: str, symbol: str, interval: str, sample_gaps: int) -> dict:
    cursor.execute(
        """
        SELECT [open_time]
        FROM [dbo].[MARKET_CANDLES]
        WHERE [provider] = ? AND [symbol] = ? AND [interval] = ?
        ORDER BY [open_time] ASC
        """,
        provider,
        symbol,
        interval,
    )
    times = [row[0] for row in cursor.fetchall()]
    delta = interval_delta(interval)
    gaps = []
    duplicate_count = 0
    if times:
        previous = times[0]
        seen = {previous}
        for current in times[1:]:
            if current in seen:
                duplicate_count += 1
            seen.add(current)
            if delta is not None:
                expected = previous + delta
                if current > expected:
                    missing = int((current - expected) / delta)
                    gaps.append({
                        'after': previous,
                        'before': current,
                        'missing': missing,
                    })
            previous = current
    return {
        'provider': provider,
        'symbol': symbol,
        'interval': interval,
        'rows': len(times),
        'first': times[0] if times else None,
        'last': times[-1] if times else None,
        'duplicates': duplicate_count,
        'gap_count': len(gaps),
        'gap_samples': gaps[:sample_gaps],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description='Audit MARKET_CANDLES by provider/symbol/interval.')
    parser.add_argument('--provider')
    parser.add_argument('--symbol')
    parser.add_argument('--interval')
    parser.add_argument('--sample-gaps', type=int, default=3)
    args = parser.parse_args()

    conn = connect_to_sql_server()
    if conn is None:
        raise RuntimeError('Cannot connect to database')
    cursor = None
    try:
        cursor = conn.cursor()
        where = []
        params = []
        if args.provider:
            where.append('[provider] = ?')
            params.append(args.provider.lower())
        if args.symbol:
            where.append('[symbol] = ?')
            params.append(args.symbol.upper())
        if args.interval:
            where.append('[interval] = ?')
            params.append(args.interval)
        where_sql = f"WHERE {' AND '.join(where)}" if where else ''
        cursor.execute(
            f"""
            SELECT [provider], [symbol], [interval], COUNT(*) AS row_count
            FROM [dbo].[MARKET_CANDLES]
            {where_sql}
            GROUP BY [provider], [symbol], [interval]
            ORDER BY [provider], [symbol],
                CASE [interval]
                    WHEN '5m' THEN 1 WHEN '15m' THEN 2 WHEN '1h' THEN 3
                    WHEN '4h' THEN 4 WHEN '1d' THEN 5 WHEN '1w' THEN 6
                    WHEN '1M' THEN 7 ELSE 99
                END
            """,
            params,
        )
        groups = [(row[0], row[1], row[2]) for row in cursor.fetchall()]
        for provider, symbol, interval in groups:
            item = audit_group(cursor, provider, symbol, interval, args.sample_gaps)
            print(
                f"{provider:7} {symbol:10} {interval:3} rows={item['rows']:<8} "
                f"first={item['first']} last={item['last']} "
                f"duplicates={item['duplicates']} gaps={item['gap_count']}"
            )
            for gap in item['gap_samples']:
                print(f"  gap after={gap['after']} before={gap['before']} missing={gap['missing']}")
        return 0
    finally:
        if cursor is not None:
            cursor.close()
        conn.close()


if __name__ == '__main__':
    raise SystemExit(main())
