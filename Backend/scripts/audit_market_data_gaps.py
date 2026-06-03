"""Persist MARKET_CANDLES gap audit results with expected closure labels."""
from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta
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
    return None


def ensure_table(cursor) -> None:
    cursor.execute("""
        IF OBJECT_ID(N'dbo.MARKET_DATA_GAP_AUDIT', N'U') IS NULL
        BEGIN
            CREATE TABLE [dbo].[MARKET_DATA_GAP_AUDIT] (
                [provider] NVARCHAR(30) NOT NULL,
                [symbol] NVARCHAR(40) NOT NULL,
                [market_type] NVARCHAR(20) NOT NULL,
                [interval] NVARCHAR(10) NOT NULL,
                [gap_after] DATETIME2 NOT NULL,
                [gap_before] DATETIME2 NOT NULL,
                [missing_candles] INT NOT NULL,
                [classification] NVARCHAR(40) NOT NULL,
                [reason] NVARCHAR(200) NULL,
                [created_at] DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME(),
                [updated_at] DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME(),
                CONSTRAINT [PK_MARKET_DATA_GAP_AUDIT] PRIMARY KEY CLUSTERED
                    ([provider], [symbol], [market_type], [interval], [gap_after], [gap_before])
            )
        END
    """)


def iter_missing_times(after: datetime, before: datetime, interval: str):
    delta = interval_delta(interval)
    if delta is None:
        return
    current = after + delta
    while current < before:
        yield current
        current += delta


def classify_gap(symbol: str, interval: str, after: datetime, before: datetime) -> tuple[str, str]:
    if symbol.upper() != 'XAUUSDT':
        return 'needs_backfill_review', 'non-gold symbol'

    missing = list(iter_missing_times(after, before, interval))
    if not missing:
        return 'needs_backfill_review', 'monthly or unsupported interval'

    weekend_missing = [ts for ts in missing if ts.weekday() in {5, 6}]
    if weekend_missing and len(weekend_missing) >= max(1, int(len(missing) * 0.5)):
        return 'expected_market_closed', 'weekend gold market closure'

    duration = before - after
    if duration <= timedelta(hours=8):
        early_hours = [ts for ts in missing if ts.hour in {3, 4, 5, 6}]
        if len(early_hours) >= max(1, int(len(missing) * 0.8)):
            return 'expected_market_closed', 'daily gold session break'

    if interval in {'1d', '1w'} and weekend_missing:
        return 'expected_market_closed', 'higher-timeframe weekend closure'

    return 'needs_backfill_review', 'gap occurs inside expected trading window'


def audit_group(cursor, provider: str, symbol: str, market_type: str, interval: str) -> list[dict]:
    cursor.execute("""
        SELECT [open_time]
        FROM [dbo].[MARKET_CANDLES]
        WHERE [provider] = ? AND [symbol] = ? AND [market_type] = ? AND [interval] = ?
        ORDER BY [open_time] ASC
    """, provider, symbol, market_type, interval)
    times = [row[0] for row in cursor.fetchall()]
    delta = interval_delta(interval)
    if not times or delta is None:
        return []
    gaps = []
    previous = times[0]
    for current in times[1:]:
        expected = previous + delta
        if current > expected:
            missing = int((current - expected) / delta)
            classification, reason = classify_gap(symbol, interval, previous, current)
            gaps.append({
                'provider': provider,
                'symbol': symbol,
                'market_type': market_type,
                'interval': interval,
                'gap_after': previous,
                'gap_before': current,
                'missing_candles': missing,
                'classification': classification,
                'reason': reason,
            })
        previous = current
    return gaps


def persist_gaps(cursor, gaps: list[dict]) -> None:
    for gap in gaps:
        cursor.execute("""
            MERGE [dbo].[MARKET_DATA_GAP_AUDIT] AS target
            USING (
                SELECT ? AS [provider], ? AS [symbol], ? AS [market_type], ? AS [interval],
                       ? AS [gap_after], ? AS [gap_before]
            ) AS src
            ON target.[provider] = src.[provider]
               AND target.[symbol] = src.[symbol]
               AND target.[market_type] = src.[market_type]
               AND target.[interval] = src.[interval]
               AND target.[gap_after] = src.[gap_after]
               AND target.[gap_before] = src.[gap_before]
            WHEN MATCHED THEN
                UPDATE SET
                    [missing_candles] = ?,
                    [classification] = ?,
                    [reason] = ?,
                    [updated_at] = SYSUTCDATETIME()
            WHEN NOT MATCHED THEN
                INSERT (
                    [provider], [symbol], [market_type], [interval], [gap_after], [gap_before],
                    [missing_candles], [classification], [reason]
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
        """, (
            gap['provider'], gap['symbol'], gap['market_type'], gap['interval'],
            gap['gap_after'], gap['gap_before'],
            gap['missing_candles'], gap['classification'], gap['reason'],
            gap['provider'], gap['symbol'], gap['market_type'], gap['interval'],
            gap['gap_after'], gap['gap_before'], gap['missing_candles'],
            gap['classification'], gap['reason'],
        ))


def main() -> int:
    parser = argparse.ArgumentParser(description='Audit MARKET_CANDLES gaps and persist classifications.')
    parser.add_argument('--provider', required=True)
    parser.add_argument('--symbol', required=True)
    parser.add_argument('--market-type', default='perpetual')
    parser.add_argument('--interval', action='append')
    args = parser.parse_args()

    provider = args.provider.lower()
    symbol = args.symbol.upper()
    market_type = args.market_type.lower()

    conn = connect_to_sql_server()
    if conn is None:
        raise RuntimeError('Cannot connect to database')
    cursor = None
    try:
        cursor = conn.cursor()
        ensure_table(cursor)
        if args.interval:
            intervals = args.interval
        else:
            cursor.execute("""
                SELECT DISTINCT [interval]
                FROM [dbo].[MARKET_CANDLES]
                WHERE [provider] = ? AND [symbol] = ? AND [market_type] = ?
            """, provider, symbol, market_type)
            intervals = [row[0] for row in cursor.fetchall()]

        cursor.execute("""
            DELETE FROM [dbo].[MARKET_DATA_GAP_AUDIT]
            WHERE [provider] = ? AND [symbol] = ? AND [market_type] = ?
        """, provider, symbol, market_type)

        all_gaps = []
        for interval in intervals:
            all_gaps.extend(audit_group(cursor, provider, symbol, market_type, interval))
        persist_gaps(cursor, all_gaps)
        conn.commit()

        summary = {}
        for gap in all_gaps:
            key = (gap['interval'], gap['classification'])
            summary[key] = summary.get(key, 0) + 1
        for key in sorted(summary):
            print(f'{key[0]} {key[1]} gaps={summary[key]}')
        print(f'[DONE] persisted gaps={len(all_gaps)} provider={provider} symbol={symbol} market_type={market_type}')
        return 0
    finally:
        if cursor is not None:
            cursor.close()
        conn.close()


if __name__ == '__main__':
    raise SystemExit(main())
