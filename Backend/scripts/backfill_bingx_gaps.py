from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
import sys
from typing import Dict, List, Optional

import pandas as pd

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from DB import connect_to_sql_server
from repositories.market_candle_repository import MarketCandleRepository
from services.bingx_standard_futures_client import BingXStandardFuturesClient
from utils.time_utils import hcm_naive_to_utc_timestamp_ms


SYMBOL = 'BTCUSDT'
AUDIT_START = datetime(2020, 4, 1)
AUDIT_END = datetime(2026, 4, 21, 23, 59, 59)


@dataclass(frozen=True)
class GapTarget:
    interval: str
    start: datetime
    end: datetime
    kind: str


GAP_TARGETS: List[GapTarget] = [
    GapTarget('15m', datetime(2020, 4, 1, 0, 0, 0), datetime(2020, 4, 8, 17, 0, 0), 'leading_gap'),
    GapTarget('15m', datetime(2020, 6, 30, 23, 0, 0), datetime(2020, 6, 30, 23, 30, 0), 'internal_gap'),
    GapTarget('15m', datetime(2025, 2, 25, 15, 45, 0), datetime(2025, 2, 26, 0, 0, 0), 'internal_gap'),
    GapTarget('15m', datetime(2025, 3, 13, 14, 30, 0), datetime(2025, 6, 9, 12, 30, 0), 'internal_gap'),
    GapTarget('1h', datetime(2020, 4, 1, 0, 0, 0), datetime(2020, 4, 8, 17, 0, 0), 'leading_gap'),
    GapTarget('4h', datetime(2020, 4, 1, 0, 0, 0), datetime(2020, 4, 8, 19, 0, 0), 'leading_gap'),
    GapTarget('1d', datetime(2020, 4, 1, 0, 0, 0), datetime(2020, 4, 8, 7, 0, 0), 'leading_gap'),
    GapTarget('1w', datetime(2020, 4, 1, 0, 0, 0), datetime(2020, 4, 6, 7, 0, 0), 'leading_gap'),
    GapTarget('1M', datetime(2020, 4, 1, 0, 0, 0), datetime(2020, 4, 1, 7, 0, 0), 'leading_gap'),
]


def interval_delta(interval: str) -> timedelta:
    if interval == '15m':
        return timedelta(minutes=15)
    if interval == '1h':
        return timedelta(hours=1)
    if interval == '4h':
        return timedelta(hours=4)
    if interval == '1d':
        return timedelta(days=1)
    if interval == '1w':
        return timedelta(weeks=1)
    if interval == '1M':
        return timedelta(days=31)
    raise ValueError(f'Unsupported interval: {interval}')


def chunk_span(interval: str, limit: int = 900) -> timedelta:
    return interval_delta(interval) * limit


def fetch_gap(client: BingXStandardFuturesClient, gap: GapTarget, limit: int = 900) -> Dict[str, object]:
    cursor = gap.start
    rows_total = 0
    batches = 0
    while cursor < gap.end:
        end = min(cursor + chunk_span(gap.interval, limit), gap.end)
        rows = client.fetch_klines(
            symbol=SYMBOL,
            interval=gap.interval,
            start_ms=hcm_naive_to_utc_timestamp_ms(cursor),
            end_ms=hcm_naive_to_utc_timestamp_ms(end),
            limit=limit,
        )
        batches += 1
        if rows:
            df = pd.DataFrame(rows)
            repo = MarketCandleRepository()
            repo.upsert_source(
                provider='bingx',
                symbol=SYMBOL,
                source_symbol=SYMBOL,
                asset_class='crypto',
                description='BingX BTCUSDT standard futures',
            )
            saved = repo.upsert_candles([
                {
                    'provider': 'bingx',
                    'symbol': SYMBOL,
                    'source_symbol': SYMBOL,
                    'interval': row.get('Interval'),
                    'open_time': row.get('Open_time'),
                    'close_time': row.get('Close_time'),
                    'open_price': row.get('Open_price'),
                    'high_price': row.get('High_price'),
                    'low_price': row.get('Low_price'),
                    'close_price': row.get('Close_price'),
                    'volume': row.get('Volume'),
                    'quote_volume': row.get('Quote_asset_vol'),
                    'number_of_trades': row.get('Number_of_trades'),
                    'taker_buy_base_volume': row.get('Taker_buy_base_asset_vol'),
                    'taker_buy_quote_volume': row.get('Taker_buy_quote_asset_vol'),
                    'avg_price': row.get('Avg_price'),
                }
                for _, row in df.iterrows()
            ])
            rows_total += saved
        cursor = end
    return {
        'interval': gap.interval,
        'start': gap.start.isoformat(sep=' '),
        'end': gap.end.isoformat(sep=' '),
        'kind': gap.kind,
        'batches': batches,
        'rows_saved': rows_total,
    }


def next_ts(dt: datetime, interval: str) -> datetime:
    if interval == '1M':
        year = dt.year + (dt.month // 12)
        month = 1 if dt.month == 12 else dt.month + 1
        return dt.replace(year=year, month=month, day=1)
    return dt + interval_delta(interval)


def audit_interval(interval: str, start: datetime, end: datetime) -> Dict[str, object]:
    conn = connect_to_sql_server()
    if conn is None:
        raise RuntimeError('DB connection failed')
    try:
        cursor = conn.cursor()
        cursor.execute(
            f'''
            SELECT [open_time]
            FROM [dbo].[MARKET_CANDLES]
            WHERE [provider] = 'bingx' AND [symbol] = ? AND [interval] = ?
              AND [open_time] >= ? AND [open_time] <= ?
            ORDER BY [open_time] ASC
            ''',
            (SYMBOL, interval, start, end),
        )
        rows = cursor.fetchall()
    finally:
        conn.close()

    times = [row[0] for row in rows if row and row[0] is not None]
    gaps: List[Dict[str, object]] = []
    if not times:
        gaps.append({
            'start': start.isoformat(sep=' '),
            'end': end.isoformat(sep=' '),
            'kind': 'full_gap',
        })
        return {'interval': interval, 'count': 0, 'first': None, 'last': None, 'gaps': gaps}

    if times[0] > start:
        gaps.append({
            'start': start.isoformat(sep=' '),
            'end': times[0].isoformat(sep=' '),
            'kind': 'leading_gap',
        })

    prev = times[0]
    for current in times[1:]:
        expected = next_ts(prev, interval)
        if current > expected:
            gaps.append({
                'start': expected.isoformat(sep=' '),
                'end': current.isoformat(sep=' '),
                'kind': 'internal_gap',
            })
        prev = current

    expected_tail = next_ts(times[-1], interval)
    if expected_tail <= end:
        gaps.append({
            'start': expected_tail.isoformat(sep=' '),
            'end': end.isoformat(sep=' '),
            'kind': 'trailing_gap',
        })

    return {
        'interval': interval,
        'count': len(times),
        'first': times[0].isoformat(sep=' '),
        'last': times[-1].isoformat(sep=' '),
        'gaps': gaps,
    }


def main() -> None:
    client = BingXStandardFuturesClient(api_key='', api_secret='')
    backfill_results = [fetch_gap(client, gap) for gap in GAP_TARGETS]
    audits = [
        audit_interval(interval, AUDIT_START, AUDIT_END)
        for interval in ['15m', '1h', '4h', '1d', '1w', '1M']
    ]
    print(json.dumps({'backfill_results': backfill_results, 'audits': audits}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
