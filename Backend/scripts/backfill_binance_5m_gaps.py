from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
import sys
from typing import Iterable, List, Optional

import pandas as pd

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from DB import connect_to_sql_server
from Model.Binance import fetch_btc_data_binance, fetch_funding_history
from repositories.market_candle_repository import MarketCandleRepository


SYMBOL = 'BTCUSDT'
DEFAULT_INTERVAL = '5m'
BINANCE_KLINES_URL = 'https://fapi.binance.com/fapi/v1/klines'
MAX_CANDLES_PER_REQUEST = 1000


@dataclass(frozen=True)
class GapWindow:
    index: int
    start: datetime
    end: datetime
    missing_candles: int
    kind: str

    def to_dict(self) -> dict:
        return {
            'index': self.index,
            'start': self.start.isoformat(sep=' '),
            'end': self.end.isoformat(sep=' '),
            'missing_candles': self.missing_candles,
            'kind': self.kind,
        }


def log(msg: str) -> None:
    print(msg, flush=True)


def interval_delta(interval: str) -> timedelta:
    if interval == '5m':
        return timedelta(minutes=5)
    if interval == '15m':
        return timedelta(minutes=15)
    raise ValueError(f'Unsupported interval: {interval}')


def gap_batch_span(interval: str) -> timedelta:
    return interval_delta(interval) * MAX_CANDLES_PER_REQUEST


def next_ts(dt: datetime, interval: str) -> datetime:
    return dt + interval_delta(interval)


def parse_dt(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    return datetime.fromisoformat(value.replace('Z', ''))


def load_interval_times(
    interval: str = DEFAULT_INTERVAL,
    start: Optional[datetime] = None,
    end: Optional[datetime] = None,
) -> List[datetime]:
    conn = connect_to_sql_server()
    if conn is None:
        raise RuntimeError('DB connection failed')
    try:
        cursor = conn.cursor()
        query = f'''
            SELECT [open_time]
            FROM [dbo].[MARKET_CANDLES]
            WHERE [provider] = 'binance' AND [symbol] = ? AND [interval] = ?
        '''
        params: List[object] = [SYMBOL, interval]
        if start is not None:
            query += ' AND [open_time] >= ?'
            params.append(start)
        if end is not None:
            query += ' AND [open_time] <= ?'
            params.append(end)
        query += ' ORDER BY [open_time] ASC'
        cursor.execute(query, params)
        return [row[0] for row in cursor.fetchall() if row and row[0] is not None]
    finally:
        conn.close()


def detect_gaps(
    interval: str = DEFAULT_INTERVAL,
    start: Optional[datetime] = None,
    end: Optional[datetime] = None,
) -> List[GapWindow]:
    log(f'[AUDIT] Auditing MARKET_CANDLES provider=binance symbol={SYMBOL} interval={interval} start={start} end={end}')
    times = load_interval_times(interval=interval, start=start, end=end)
    if not times:
        log('[WARN] No candles found in selected range')
        if start is not None and end is not None and start <= end:
            delta = interval_delta(interval)
            missing = int((end - start) / delta) + 1
            gaps = [GapWindow(1, start, end + delta, missing, 'empty_range_gap')]
            log(f'[AUDIT] Treating empty selected range as gap | missing={missing}')
            return gaps
        return []

    effective_start = start or times[0]
    effective_end = end or times[-1]
    delta = interval_delta(interval)
    gaps: List[GapWindow] = []

    if times[0] > effective_start:
        missing = int((times[0] - effective_start) / delta)
        gaps.append(GapWindow(len(gaps) + 1, effective_start, times[0], missing, 'leading_gap'))

    prev = times[0]
    for current in times[1:]:
        expected = next_ts(prev, interval)
        if current > expected:
            missing = int((current - expected) / delta)
            gaps.append(GapWindow(len(gaps) + 1, expected, current, missing, 'internal_gap'))
        prev = current

    expected_tail = next_ts(times[-1], interval)
    if expected_tail <= effective_end:
        missing = int((effective_end - expected_tail) / delta) + 1
        gaps.append(GapWindow(len(gaps) + 1, expected_tail, effective_end + delta, missing, 'trailing_gap'))

    log(f'[AUDIT] Found {len(gaps)} gap(s)')
    return gaps


def fetch_and_save_range(interval: str, start: datetime, end: datetime) -> dict:
    log(f'[FETCHING BINANCE {interval}] from {start} to {end}...')
    rows = fetch_btc_data_binance(BINANCE_KLINES_URL, start, end, interval)
    if not rows:
        log(f'[WARN] No rows returned for {start} -> {end}')
        return {
            'start': start.isoformat(sep=' '),
            'end': end.isoformat(sep=' '),
        'rows_saved': 0,
        }

    df = pd.DataFrame(rows).sort_values('timestamp')
    df['timestamp'] = pd.to_datetime(df['timestamp']).astype('datetime64[ns]')
    funding = fetch_funding_history(SYMBOL, start, end)
    if not funding.empty:
        funding = funding.copy()
        funding['timestamp'] = pd.to_datetime(funding['timestamp']).astype('datetime64[ns]')
        df = pd.merge_asof(
            df,
            funding.sort_values('timestamp'),
            on='timestamp',
            direction='backward',
        )
    else:
        df['FundingRate'] = 0.0

    df['FundingRate'] = df['FundingRate'].fillna(0.0)
    df['OpenInterest'] = 0.0
    repo = MarketCandleRepository()
    repo.upsert_source(
        provider='binance',
        symbol=SYMBOL,
        source_symbol=SYMBOL,
        asset_class='crypto',
        description='Binance USDT-M BTC futures',
    )
    saved = repo.upsert_candles([
        {
            'provider': 'binance',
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
            'open_interest': row.get('OpenInterest', row.get('Open_Interest')),
            'funding_rate': row.get('FundingRate', row.get('Funding_Rate')),
            'avg_price': row.get('Avg_price'),
        }
        for _, row in df.iterrows()
    ])
    log(f'[DB] Saved Binance {interval}: {saved} rows')
    return {
        'start': start.isoformat(sep=' '),
        'end': end.isoformat(sep=' '),
        'rows_saved': int(saved),
    }


def backfill_gap(interval: str, gap: GapWindow, position: int, total: int) -> dict:
    log(
        f'\n=== [{position}/{total}] Fill gap {gap.index} ==='
    )
    log(f'Gap type: {gap.kind}')
    log(f'Missing candles: {gap.missing_candles}')
    log(f'Window: {gap.start} -> {gap.end}')
    cursor = gap.start
    chunks = 0
    rows_saved = 0
    chunk_results: List[dict] = []
    batch_span = gap_batch_span(interval)
    estimated_chunks = max(1, int((gap.end - gap.start) / batch_span) + (1 if (gap.end - gap.start) % batch_span else 0))
    while cursor < gap.end:
        chunk_end = min(cursor + batch_span, gap.end)
        log(f'[Chunk {chunks + 1}/{estimated_chunks}] {cursor} -> {chunk_end}')
        result = fetch_and_save_range(interval, cursor, chunk_end)
        chunk_results.append(result)
        rows_saved += int(result['rows_saved'])
        chunks += 1
        log(f'Progress: chunks={chunks}/{estimated_chunks} | rows_saved={rows_saved}')
        cursor = chunk_end
    log(f'[DONE] Gap {gap.index} completed | chunks={chunks} | rows_saved={rows_saved}')
    return {
        **gap.to_dict(),
        'chunks': chunks,
        'rows_saved': rows_saved,
        'chunk_results': chunk_results,
    }


def parse_gap_indexes(value: str) -> List[int]:
    indexes: List[int] = []
    for part in (value or '').split(','):
        part = part.strip()
        if not part:
            continue
        indexes.append(int(part))
    return indexes


def select_gaps(
    all_gaps: Iterable[GapWindow],
    gap_indexes: Optional[List[int]] = None,
) -> List[GapWindow]:
    all_gaps = list(all_gaps)
    if not gap_indexes:
        return all_gaps
    wanted = set(gap_indexes)
    return [gap for gap in all_gaps if gap.index in wanted]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description='Audit and backfill Binance BTCUSDT gaps from DB.')
    subparsers = parser.add_subparsers(dest='command', required=True)

    audit_parser = subparsers.add_parser('audit', help='Audit gaps in MARKET_CANDLES Binance BTCUSDT data.')
    audit_parser.add_argument('--interval', default=DEFAULT_INTERVAL, choices=['5m', '15m'], help='Interval to audit')
    audit_parser.add_argument('--start', help='Inclusive start datetime, e.g. 2021-01-01T00:00:00')
    audit_parser.add_argument('--end', help='Inclusive end datetime, e.g. 2026-04-23T23:55:00')

    fill_parser = subparsers.add_parser('fill', help='Backfill selected MARKET_CANDLES Binance BTCUSDT gaps.')
    fill_parser.add_argument('--interval', default=DEFAULT_INTERVAL, choices=['5m', '15m'], help='Interval to backfill')
    fill_parser.add_argument('--start', help='Audit/backfill window start')
    fill_parser.add_argument('--end', help='Audit/backfill window end')
    fill_parser.add_argument(
        '--gap-indexes',
        help='Comma-separated gap indexes from audit output, e.g. 1,3',
    )
    fill_parser.add_argument(
        '--limit-gaps',
        type=int,
        default=None,
        help='Optional max number of selected gaps to process after filtering.',
    )
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    interval = getattr(args, 'interval', DEFAULT_INTERVAL)
    start = parse_dt(getattr(args, 'start', None))
    end = parse_dt(getattr(args, 'end', None))

    gaps = detect_gaps(interval=interval, start=start, end=end)

    if args.command == 'audit':
        log(f'Intervals: {interval}')
        for gap in gaps:
            log(
                f"Gap {gap.index}: {gap.kind} | "
                f"{gap.start} -> {gap.end} | missing={gap.missing_candles}"
            )
        payload = {
            'interval': interval,
            'start': start.isoformat(sep=' ') if start else None,
            'end': end.isoformat(sep=' ') if end else None,
            'gap_count': len(gaps),
            'gaps': [gap.to_dict() for gap in gaps],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return

    if not gaps:
        log('[WARN] No gaps found in selected range')
        print(json.dumps({'interval': interval, 'selected_gaps': [], 'results': []}, ensure_ascii=False, indent=2))
        return

    selected = select_gaps(gaps, parse_gap_indexes(args.gap_indexes) if args.gap_indexes else None)
    if args.limit_gaps is not None:
        selected = selected[:args.limit_gaps]

    if not selected:
        log('[WARN] No gaps matched the provided filters')
        print(json.dumps({'interval': interval, 'selected_gaps': [], 'results': []}, ensure_ascii=False, indent=2))
        return

    log(f'Job started for binance')
    log(f'Intervals: {interval}')
    log(f'Selected gaps: {len(selected)}')
    log(f'Binance interval sync plan: {interval}')
    for gap in selected:
        log(
            f"Gap {gap.index}: {gap.kind} | "
            f"{gap.start} -> {gap.end} | missing={gap.missing_candles}"
        )

    results = [backfill_gap(interval, gap, idx, len(selected)) for idx, gap in enumerate(selected, start=1)]
    log(f'\n[DONE] Binance {interval} gap backfill completed')
    payload = {
        'interval': interval,
        'selected_gaps': [gap.to_dict() for gap in selected],
        'results': results,
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
