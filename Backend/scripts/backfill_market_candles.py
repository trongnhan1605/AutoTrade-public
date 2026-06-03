"""Backfill normalized MARKET_CANDLES for Binance, BingX, and Bitget.

Default target is research/dev DB via root .env.dev when run from a terminal.
Use --provider/--symbol/--interval to backfill smaller slices.
"""
from __future__ import annotations

import argparse
import calendar
import lzma
import os
import struct
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, Iterable, List

import pandas as pd
import requests

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from repositories.market_candle_repository import MarketCandleRepository, SUPPORTED_MARKET_INTERVALS
from services.bingx_standard_futures_client import BingXStandardFuturesClient
from utils.time_utils import hcm_naive_to_utc_timestamp_ms, utc_ms_to_hcm_naive

BINANCE_URL = 'https://fapi.binance.com/fapi/v1/klines'
BITGET_URL = 'https://api.bitget.com/api/v2/mix/market/history-candles'
DUKASCOPY_URL = 'https://datafeed.dukascopy.com/datafeed'
EODHD_BASE_URL = 'https://eodhd.com/api'

PROVIDER_SOURCE_SYMBOLS = {
    ('binance', 'BTCUSDT'): 'BTCUSDT',
    ('binance', 'XAUUSDT'): 'XAUUSDT',
    ('bingx', 'BTCUSDT'): 'BTCUSDT',
    ('bingx', 'XAUUSDT'): 'GOLD(XAU)-USDT',
    ('bitget', 'BTCUSDT'): 'BTCUSDT',
    ('bitget', 'XAUUSDT'): 'XAUUSDT',
}


def get_json_with_retry(url: str, *, params: Dict, timeout: int = 20, attempts: int = 5):
    last_error = None
    for attempt in range(attempts):
        try:
            response = requests.get(url, params=params, timeout=timeout)
            response.raise_for_status()
            return response.json()
        except requests.RequestException as exc:
            last_error = exc
            if attempt == attempts - 1:
                raise
            time.sleep(min(10, 1 + attempt * 2))
    raise RuntimeError(f'HTTP request failed: {last_error}')


def parse_dt(value: str) -> datetime:
    return datetime.fromisoformat(value.strip())


def interval_delta(interval: str) -> timedelta:
    if interval.endswith('m'):
        return timedelta(minutes=int(interval[:-1]))
    if interval.endswith('h'):
        return timedelta(hours=int(interval[:-1]))
    if interval.endswith('d'):
        return timedelta(days=int(interval[:-1]))
    if interval.endswith('w'):
        return timedelta(weeks=int(interval[:-1]))
    if interval == '1M':
        return timedelta(days=31)
    raise ValueError(f'Unsupported interval: {interval}')


def add_interval(value: datetime, interval: str) -> datetime:
    if interval == '1M':
        year = value.year + (1 if value.month == 12 else 0)
        month = 1 if value.month == 12 else value.month + 1
        day = min(value.day, calendar.monthrange(year, month)[1])
        return value.replace(year=year, month=month, day=day)
    return value + interval_delta(interval)


def normalize_symbol(symbol: str) -> str:
    token = ''.join(ch for ch in str(symbol or '').upper() if ch.isalnum())
    if token in {'GOLDXAUUSDT', 'XAUUSD'}:
        return 'XAUUSDT'
    return token or 'BTCUSDT'


def to_market_rows(provider: str, symbol: str, source_symbol: str, interval: str, rows: Iterable[Dict]) -> List[Dict]:
    result = []
    for row in rows:
        open_time = row.get('Open_time') or row.get('open_time')
        close_time = row.get('Close_time') or row.get('close_time') or add_interval(open_time, interval)
        open_price = row.get('Open_price') if 'Open_price' in row else row.get('open_price')
        high_price = row.get('High_price') if 'High_price' in row else row.get('high_price')
        low_price = row.get('Low_price') if 'Low_price' in row else row.get('low_price')
        close_price = row.get('Close_price') if 'Close_price' in row else row.get('close_price')
        if open_time is None or open_price is None or high_price is None or low_price is None or close_price is None:
            continue
        result.append({
            'provider': provider,
            'symbol': symbol,
            'source_symbol': source_symbol,
            'interval': interval,
            'open_time': open_time,
            'close_time': close_time,
            'open_price': float(open_price),
            'high_price': float(high_price),
            'low_price': float(low_price),
            'close_price': float(close_price),
            'volume': float(row.get('Volume') or row.get('volume') or 0.0),
            'quote_volume': row.get('Quote_asset_vol') or row.get('quote_volume'),
            'number_of_trades': row.get('Number_of_trades') or row.get('number_of_trades'),
            'taker_buy_base_volume': row.get('Taker_buy_base_asset_vol') or row.get('taker_buy_base_volume'),
            'taker_buy_quote_volume': row.get('Taker_buy_quote_asset_vol') or row.get('taker_buy_quote_volume'),
            'avg_price': row.get('Avg_price') or ((float(high_price) + float(low_price)) / 2),
        })
    return result


def fetch_binance_klines(symbol: str, interval: str, start: datetime, end: datetime) -> List[Dict]:
    rows = []
    cursor_ms = hcm_naive_to_utc_timestamp_ms(start)
    end_ms = hcm_naive_to_utc_timestamp_ms(end)
    while cursor_ms and end_ms and cursor_ms < end_ms:
        payload = get_json_with_retry(BINANCE_URL, params={
            'symbol': symbol,
            'interval': interval,
            'startTime': cursor_ms,
            'endTime': end_ms,
            'limit': 1500,
        }, timeout=20)
        if not payload:
            break
        for item in payload:
            open_time = utc_ms_to_hcm_naive(int(item[0]))
            close_time = utc_ms_to_hcm_naive(int(item[6]))
            rows.append({
                'Open_time': open_time,
                'Close_time': close_time,
                'Open_price': float(item[1]),
                'High_price': float(item[2]),
                'Low_price': float(item[3]),
                'Close_price': float(item[4]),
                'Volume': float(item[5]),
                'Quote_asset_vol': float(item[7]),
                'Number_of_trades': int(item[8]),
                'Taker_buy_base_asset_vol': float(item[9]),
                'Taker_buy_quote_asset_vol': float(item[10]),
                'Avg_price': (float(item[2]) + float(item[3])) / 2,
            })
        if len(payload) < 1500:
            break
        cursor_ms = int(payload[-1][6]) + 1
        time.sleep(0.05)
    return rows


def fetch_bingx_klines(source_symbol: str, interval: str, start: datetime, end: datetime) -> List[Dict]:
    client = BingXStandardFuturesClient(api_key='', api_secret='')
    rows = []
    cursor = start
    step = interval_delta(interval) * 1000
    while cursor < end:
        batch_end = min(cursor + step, end)
        fetched = client.fetch_klines(
            source_symbol,
            interval,
            hcm_naive_to_utc_timestamp_ms(cursor),
            hcm_naive_to_utc_timestamp_ms(batch_end),
            limit=1000,
        )
        rows.extend(fetched)
        cursor = batch_end
        time.sleep(0.05)
    return rows


def bitget_granularity(interval: str) -> str:
    return {
        '5m': '5m',
        '15m': '15m',
        '1h': '1H',
        '4h': '4H',
        '1d': '1D',
        '1w': '1W',
        '1M': '1M',
    }[interval]


def fetch_bitget_klines(source_symbol: str, interval: str, start: datetime, end: datetime) -> List[Dict]:
    rows = []
    payload = get_json_with_retry(BITGET_URL, params={
        'productType': 'usdt-futures',
        'symbol': source_symbol,
        'granularity': bitget_granularity(interval),
        'startTime': hcm_naive_to_utc_timestamp_ms(start),
        'endTime': hcm_naive_to_utc_timestamp_ms(end),
        'limit': 200,
    }, timeout=20)
    if payload.get('code') != '00000':
        raise RuntimeError(f"Bitget API error: {payload.get('msg') or payload}")
    for item in payload.get('data') or []:
        open_time = utc_ms_to_hcm_naive(int(item[0]))
        open_price = float(item[1])
        high_price = float(item[2])
        low_price = float(item[3])
        close_price = float(item[4])
        rows.append({
            'Open_time': open_time,
            'Close_time': add_interval(open_time, interval),
            'Open_price': open_price,
            'High_price': high_price,
            'Low_price': low_price,
            'Close_price': close_price,
            'Volume': float(item[5]) if len(item) > 5 else 0.0,
            'Quote_asset_vol': float(item[6]) if len(item) > 6 else 0.0,
            'Avg_price': (high_price + low_price) / 2,
        })
    return rows


def bitget_batch_span(interval: str) -> timedelta:
    if interval in {'1d', '1w', '1M'}:
        return timedelta(days=30)
    return interval_delta(interval) * 200


def dukascopy_tick_url(source_symbol: str, hour: datetime) -> str:
    month_zero_based = hour.month - 1
    return (
        f'{DUKASCOPY_URL}/{source_symbol}/'
        f'{hour.year:04d}/{month_zero_based:02d}/{hour.day:02d}/{hour.hour:02d}h_ticks.bi5'
    )


def fetch_dukascopy_hour_ticks(source_symbol: str, hour: datetime) -> pd.DataFrame:
    url = dukascopy_tick_url(source_symbol, hour)
    for attempt in range(3):
        try:
            response = requests.get(url, timeout=40)
            if response.status_code == 404:
                return pd.DataFrame()
            response.raise_for_status()
            if not response.content:
                return pd.DataFrame()
            raw = lzma.decompress(response.content)
            ticks = []
            for offset in range(0, len(raw), 20):
                chunk = raw[offset:offset + 20]
                if len(chunk) < 20:
                    continue
                ms, ask, bid, ask_vol, bid_vol = struct.unpack('>IIIff', chunk)
                ts = hour + timedelta(milliseconds=int(ms))
                price = ((ask + bid) / 2) / 1000.0
                ticks.append((ts, price, float(ask_vol) + float(bid_vol)))
            return pd.DataFrame(ticks, columns=['timestamp', 'price', 'volume'])
        except Exception:
            if attempt == 2:
                raise
            time.sleep(1 + attempt)
    return pd.DataFrame()


def aggregate_ticks(ticks: pd.DataFrame, interval: str) -> List[Dict]:
    if ticks.empty:
        return []
    rule = {
        '5m': '5min',
        '15m': '15min',
        '1h': '1h',
        '4h': '4h',
        '1d': '1D',
        '1w': '1W-MON',
        '1M': 'MS',
    }[interval]
    frame = ticks.copy()
    frame = frame.set_index(pd.DatetimeIndex(frame['timestamp']))
    grouped = frame.resample(rule, label='left', closed='left').agg({
        'price': ['first', 'max', 'min', 'last'],
        'volume': 'sum',
    }).dropna()
    result = []
    for index, row in grouped.iterrows():
        open_time = index.to_pydatetime().replace(tzinfo=None)
        result.append({
            'Open_time': open_time,
            'Close_time': add_interval(open_time, interval),
            'Open_price': float(row[('price', 'first')]),
            'High_price': float(row[('price', 'max')]),
            'Low_price': float(row[('price', 'min')]),
            'Close_price': float(row[('price', 'last')]),
            'Volume': float(row[('volume', 'sum')]),
            'Avg_price': (float(row[('price', 'max')]) + float(row[('price', 'min')])) / 2,
        })
    return result

def aggregate_price_frame(frame: pd.DataFrame, interval: str) -> List[Dict]:
    if frame.empty:
        return []
    rule = {
        '15m': '15min',
        '4h': '4h',
    }[interval]
    work = frame.copy()
    work = work.set_index(pd.DatetimeIndex(work['Open_time']))
    grouped = work.resample(rule, label='left', closed='left').agg({
        'Open_price': 'first',
        'High_price': 'max',
        'Low_price': 'min',
        'Close_price': 'last',
        'Volume': 'sum',
    }).dropna()
    rows = []
    for index, row in grouped.iterrows():
        open_time = index.to_pydatetime().replace(tzinfo=None)
        rows.append({
            'Open_time': open_time,
            'Close_time': add_interval(open_time, interval),
            'Open_price': float(row['Open_price']),
            'High_price': float(row['High_price']),
            'Low_price': float(row['Low_price']),
            'Close_price': float(row['Close_price']),
            'Volume': float(row['Volume']),
            'Avg_price': (float(row['High_price']) + float(row['Low_price'])) / 2,
        })
    return rows

def fetch_eodhd_intraday(source_symbol: str, interval: str, start: datetime, end: datetime, api_key: str) -> List[Dict]:
    response = requests.get(f'{EODHD_BASE_URL}/intraday/{source_symbol}', params={
        'api_token': api_key,
        'fmt': 'json',
        'interval': interval,
        'from': int(start.timestamp()),
        'to': int(end.timestamp()),
    }, timeout=60)
    response.raise_for_status()
    payload = response.json()
    if isinstance(payload, dict) and payload.get('error'):
        raise RuntimeError(str(payload.get('error')))
    rows = []
    for item in payload if isinstance(payload, list) else []:
        raw_time = item.get('datetime') or item.get('date')
        if not raw_time:
            continue
        open_time = datetime.fromisoformat(str(raw_time).replace('Z', '').replace(' ', 'T'))
        rows.append({
            'Open_time': open_time,
            'Close_time': add_interval(open_time, interval),
            'Open_price': float(item.get('open')),
            'High_price': float(item.get('high')),
            'Low_price': float(item.get('low')),
            'Close_price': float(item.get('close')),
            'Volume': float(item.get('volume') or 0.0),
            'Avg_price': (float(item.get('high')) + float(item.get('low'))) / 2,
        })
    return rows

def fetch_eodhd_eod(source_symbol: str, interval: str, start: datetime, end: datetime, api_key: str) -> List[Dict]:
    period = {'1d': 'd', '1w': 'w', '1M': 'm'}[interval]
    response = requests.get(f'{EODHD_BASE_URL}/eod/{source_symbol}', params={
        'api_token': api_key,
        'fmt': 'json',
        'period': period,
        'from': start.strftime('%Y-%m-%d'),
        'to': end.strftime('%Y-%m-%d'),
    }, timeout=60)
    response.raise_for_status()
    payload = response.json()
    if isinstance(payload, dict) and payload.get('error'):
        raise RuntimeError(str(payload.get('error')))
    rows = []
    for item in payload if isinstance(payload, list) else []:
        raw_date = item.get('date')
        if not raw_date:
            continue
        open_time = datetime.fromisoformat(str(raw_date))
        rows.append({
            'Open_time': open_time,
            'Close_time': add_interval(open_time, interval),
            'Open_price': float(item.get('open')),
            'High_price': float(item.get('high')),
            'Low_price': float(item.get('low')),
            'Close_price': float(item.get('close')),
            'Volume': float(item.get('volume') or 0.0),
            'Avg_price': (float(item.get('high')) + float(item.get('low'))) / 2,
        })
    return rows

def fetch_eodhd_rows(source_symbol: str, interval: str, start: datetime, end: datetime, api_key: str) -> List[Dict]:
    if not api_key:
        raise RuntimeError('EODHD_API_KEY is required for provider=eodhd')
    if interval in {'5m', '1h'}:
        return fetch_eodhd_intraday(source_symbol, interval, start, end, api_key)
    if interval == '15m':
        base = fetch_eodhd_intraday(source_symbol, '5m', start, end, api_key)
        return aggregate_price_frame(pd.DataFrame(base), '15m')
    if interval == '4h':
        base = fetch_eodhd_intraday(source_symbol, '1h', start, end, api_key)
        return aggregate_price_frame(pd.DataFrame(base), '4h')
    if interval in {'1d', '1w', '1M'}:
        return fetch_eodhd_eod(source_symbol, interval, start, end, api_key)
    raise ValueError(f'Unsupported EODHD interval: {interval}')


def fetch_dukascopy_ticks(source_symbol: str, start: datetime, end: datetime) -> pd.DataFrame:
    chunks = []
    cursor = start.replace(minute=0, second=0, microsecond=0)
    while cursor < end:
        try:
            frame = fetch_dukascopy_hour_ticks(source_symbol, cursor)
            if not frame.empty:
                chunks.append(frame)
        except Exception as exc:
            print(f'[WARN] Dukascopy {source_symbol} {cursor}: {exc}')
        cursor += timedelta(hours=1)
    if not chunks:
        return pd.DataFrame()
    return pd.concat(chunks, ignore_index=True)


def chunk_ranges(start: datetime, end: datetime, days: int):
    cursor = start
    while cursor < end:
        batch_end = min(cursor + timedelta(days=days), end)
        yield cursor, batch_end
        cursor = batch_end


def backfill_provider(
    repo: MarketCandleRepository,
    provider: str,
    symbol: str,
    intervals: List[str],
    start: datetime,
    end: datetime,
    eodhd_api_key: str = '',
    quiet: bool = False,
) -> None:
    source_symbol = PROVIDER_SOURCE_SYMBOLS.get((provider, symbol), symbol)
    repo.upsert_source(
        provider=provider,
        symbol=symbol,
        source_symbol=source_symbol,
        asset_class='commodity' if symbol == 'XAUUSDT' else 'crypto',
        description=f'{provider} {source_symbol} normalized as {symbol}',
    )

    if provider == 'dukascopy':
        provider_saved = 0
        for batch_start, batch_end in chunk_ranges(start, end, days=7):
            ticks = fetch_dukascopy_ticks(source_symbol, batch_start, batch_end)
            if ticks.empty:
                if not quiet:
                    print(f'[SKIP] {provider} {symbol} {batch_start} -> {batch_end}: no ticks')
                continue
            for interval in intervals:
                rows = to_market_rows(provider, symbol, source_symbol, interval, aggregate_ticks(ticks, interval))
                saved = repo.upsert_candles(rows)
                provider_saved += saved
                if not quiet:
                    print(f'[OK] {provider} {symbol} {interval} {batch_start.date()}->{batch_end.date()} rows={saved}')
        if quiet:
            print(f'[OK] {provider} {symbol} total_rows={provider_saved}')
        return

    if provider == 'eodhd':
        provider_saved = 0
        for interval in intervals:
            batch_days = 30 if interval in {'5m', '15m', '1h', '4h'} else 365
            for batch_start, batch_end in chunk_ranges(start, end, days=batch_days):
                fetched = fetch_eodhd_rows(source_symbol, interval, batch_start, batch_end, eodhd_api_key)
                rows = to_market_rows(provider, symbol, source_symbol, interval, fetched)
                saved = repo.upsert_candles(rows)
                provider_saved += saved
                if not quiet:
                    print(f'[OK] {provider} {symbol} {interval} {batch_start.date()}->{batch_end.date()} rows={saved}')
        if quiet:
            print(f'[OK] {provider} {symbol} total_rows={provider_saved}')
        return

    fetchers = {
        'binance': fetch_binance_klines,
        'bingx': fetch_bingx_klines,
        'bitget': fetch_bitget_klines,
    }
    fetcher = fetchers.get(provider)
    if fetcher is None:
        raise ValueError(f'Unsupported provider: {provider}')
    provider_saved = 0
    for interval in intervals:
        interval_saved = 0
        if provider == 'bitget':
            batch_span = bitget_batch_span(interval)
            batch_start = start
            ranges = []
            while batch_start < end:
                batch_end = min(batch_start + batch_span, end)
                ranges.append((batch_start, batch_end))
                batch_start = batch_end
        else:
            ranges = list(chunk_ranges(start, end, days=30))
        for batch_start, batch_end in ranges:
            fetched = fetcher(source_symbol, interval, batch_start, batch_end)
            rows = to_market_rows(provider, symbol, source_symbol, interval, fetched)
            saved = repo.upsert_candles(rows)
            interval_saved += saved
            provider_saved += saved
            if not quiet:
                print(f'[OK] {provider} {symbol} {interval} {batch_start.date()}->{batch_end.date()} rows={saved}')
        if quiet:
            print(f'[OK] {provider} {symbol} {interval} rows={interval_saved}')
    if quiet:
        print(f'[OK] {provider} {symbol} total_rows={provider_saved}')


def main() -> int:
    parser = argparse.ArgumentParser(description='Backfill normalized market candles.')
    parser.add_argument('--provider', choices=['binance', 'bingx', 'bitget', 'all'], default='all')
    parser.add_argument('--symbol', default='XAUUSDT')
    parser.add_argument('--start', default='2015-01-01')
    parser.add_argument('--end', default=datetime.now().strftime('%Y-%m-%d'))
    parser.add_argument('--interval', action='append', choices=SUPPORTED_MARKET_INTERVALS)
    parser.add_argument('--eodhd-api-key', default=os.getenv('EODHD_API_KEY', ''))
    parser.add_argument('--quiet', action='store_true')
    args = parser.parse_args()

    symbol = normalize_symbol(args.symbol)
    intervals = args.interval or list(SUPPORTED_MARKET_INTERVALS)
    start = parse_dt(args.start)
    end = parse_dt(args.end)
    providers = ['binance', 'bingx', 'bitget'] if args.provider == 'all' else [args.provider]

    repo = MarketCandleRepository()
    repo.ensure_schema()
    for provider in providers:
        if (provider, symbol) not in PROVIDER_SOURCE_SYMBOLS:
            print(f'[SKIP] provider={provider} symbol={symbol} not configured')
            continue
        backfill_provider(repo, provider, symbol, intervals, start, end, eodhd_api_key=args.eodhd_api_key, quiet=args.quiet)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
