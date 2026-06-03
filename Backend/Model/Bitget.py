from datetime import datetime, timedelta
import builtins
import socket

import requests
from requests.adapters import HTTPAdapter
import urllib3.util.connection as urllib3_connection
from urllib3.util.retry import Retry

from DB import canonical_market_symbol, get_latest_candle_time, get_latest_candle_time_any
from repositories.market_candle_repository import MarketCandleRepository
from utils.time_utils import hcm_naive_to_utc_timestamp_ms, hcm_now_naive, utc_ms_to_hcm_naive


DEFAULT_FETCH_START = datetime(2026, 2, 1, 0, 0, 0)
BITGET_BASE_URL = 'https://api.bitget.com'
BITGET_PRODUCT_TYPE = 'usdt-futures'
BITGET_MAX_CANDLES_PER_REQUEST = 200


def _force_ipv4():
    return socket.AF_INET


urllib3_connection.allowed_gai_family = _force_ipv4


def print(*args, **kwargs):
    kwargs.setdefault('flush', True)
    return builtins.print(*args, **kwargs)


_session = requests.Session()
_retry = Retry(
    total=3,
    connect=3,
    read=3,
    backoff_factor=0.5,
    status_forcelist=[429, 500, 502, 503, 504],
    allowed_methods=['GET'],
)
_adapter = HTTPAdapter(max_retries=_retry)
_session.mount('https://', _adapter)
_session.mount('http://', _adapter)


def _resolve_exchange_symbol(symbol):
    canonical = canonical_market_symbol(symbol)
    if canonical not in {'BTCUSDT', 'XAUUSDT'}:
        raise ValueError(f'{canonical} fetch is not enabled for Bitget')
    return canonical


def _interval_to_minutes(interval):
    return {
        '5m': 5,
        '15m': 15,
        '1h': 60,
        '4h': 240,
        '1d': 1440,
        '1w': 10080,
        '1M': 43200,
    }.get(interval, 15)


def _resolve_granularity(interval):
    mapping = {
        '5m': '5m',
        '15m': '15m',
        '1h': '1H',
        '4h': '4H',
        '1d': '1D',
        '1w': '1W',
        '1M': '1M',
    }
    if interval not in mapping:
        raise ValueError(f'Unsupported Bitget interval: {interval}')
    return mapping[interval]


def _resolve_interval_start_date(interval, start_date, symbol='XAUUSDT'):
    if start_date is not None:
        return start_date, 'request'

    latest_interval_time = get_latest_candle_time('bitget', interval, symbol=symbol)
    if latest_interval_time is not None:
        return latest_interval_time, f'db:{interval}'

    latest_db_time = get_latest_candle_time_any('bitget', symbol=symbol)
    if latest_db_time is not None:
        return latest_db_time, 'db:any'

    return DEFAULT_FETCH_START, 'default'


def _parse_bitget_candle(row, *, provider, symbol, source_symbol, interval):
    open_ms = int(row[0])
    open_time = utc_ms_to_hcm_naive(open_ms)
    close_time = open_time + timedelta(minutes=_interval_to_minutes(interval))
    open_price = float(row[1])
    high_price = float(row[2])
    low_price = float(row[3])
    close_price = float(row[4])
    volume = float(row[5]) if len(row) > 5 and row[5] is not None else 0.0
    quote_volume = float(row[6]) if len(row) > 6 and row[6] is not None else 0.0
    return {
        'provider': provider,
        'symbol': symbol,
        'source_symbol': source_symbol,
        'interval': interval,
        'open_time': open_time,
        'close_time': close_time,
        'open_price': open_price,
        'high_price': high_price,
        'low_price': low_price,
        'close_price': close_price,
        'volume': volume,
        'quote_volume': quote_volume,
        'avg_price': (high_price + low_price) / 2,
    }


def fetch_bitget_interval_data(interval, start_date=None, log_callback=None, progress_callback=None, symbol='XAUUSDT'):
    def log_msg(msg):
        print(msg)
        if log_callback:
            try:
                log_callback(msg)
            except Exception:
                pass

    def update_progress(current, total):
        if progress_callback and total > 0:
            try:
                progress_callback(min(100, int((current / total) * 100)))
            except Exception:
                pass

    canonical_symbol = canonical_market_symbol(symbol)
    source_symbol = _resolve_exchange_symbol(canonical_symbol)
    granularity = _resolve_granularity(interval)
    start_date, start_source = _resolve_interval_start_date(interval, start_date, symbol=canonical_symbol)
    end_date = hcm_now_naive()

    repo = MarketCandleRepository()
    repo.upsert_source(
        provider='bitget',
        symbol=canonical_symbol,
        source_symbol=source_symbol,
        asset_class='commodity' if canonical_symbol == 'XAUUSDT' else 'crypto',
        description=f'Bitget USDT futures {canonical_symbol} perpetual',
    )

    interval_minutes = _interval_to_minutes(interval)
    batch_span = timedelta(minutes=BITGET_MAX_CANDLES_PER_REQUEST * interval_minutes)
    total_seconds = max(1.0, (end_date - start_date).total_seconds())
    total_batches = max(1, int((total_seconds + batch_span.total_seconds() - 1) // batch_span.total_seconds()))

    log_msg(f'Batch Configuration for Bitget {canonical_symbol} {interval}:')
    log_msg(f'   Max candles/request: {BITGET_MAX_CANDLES_PER_REQUEST}')
    log_msg(f'   Batch size: {batch_span}')
    log_msg(f'   Start source: {start_source}')
    log_msg(f'\nStarting Bitget {interval} fetch from {start_date} to {end_date}')

    cursor = start_date
    batch_num = 0
    endpoint = f'{BITGET_BASE_URL}/api/v2/mix/market/history-candles'

    while cursor < end_date:
        batch_num += 1
        batch_end = min(cursor + batch_span, end_date)
        update_progress(batch_num - 1, total_batches)
        log_msg(f'\n[Batch {batch_num}/{total_batches}] {cursor} to {batch_end}')

        params = {
            'productType': BITGET_PRODUCT_TYPE,
            'symbol': source_symbol,
            'granularity': granularity,
            'startTime': hcm_naive_to_utc_timestamp_ms(cursor),
            'endTime': hcm_naive_to_utc_timestamp_ms(batch_end),
            'limit': BITGET_MAX_CANDLES_PER_REQUEST,
        }
        try:
            response = _session.get(endpoint, params=params, timeout=15)
            response.raise_for_status()
            payload = response.json()
            if payload.get('code') != '00000':
                raise RuntimeError(f"Bitget API error: {payload.get('msg') or payload}")

            rows = payload.get('data') or []
            candles = [
                _parse_bitget_candle(
                    row,
                    provider='bitget',
                    symbol=canonical_symbol,
                    source_symbol=source_symbol,
                    interval=interval,
                )
                for row in rows
            ]
            saved = repo.upsert_candles(candles)
            log_msg(f'  Saved {saved} {canonical_symbol} {interval} records to MARKET_CANDLES')
        except Exception as exc:
            log_msg(f'  Error in Bitget {interval} batch: {exc}')

        cursor = batch_end
        update_progress(batch_num, total_batches)

    log_msg(f'\n{interval} fetch completed. Last update: {end_date}')
    update_progress(total_batches, total_batches)


def fetch_all_price_bitget_future_data(start_date=None, log_callback=None, progress_callback=None, intervals=None, symbol='XAUUSDT'):
    selected_intervals = list(intervals or ['15m'])
    canonical_symbol = canonical_market_symbol(symbol)
    if canonical_symbol not in {'BTCUSDT', 'XAUUSDT'}:
        raise ValueError(f'{canonical_symbol} fetch is not enabled for Bitget')

    def log_msg(msg):
        print(msg)
        if log_callback:
            try:
                log_callback(msg)
            except Exception:
                pass

    log_msg(f"Bitget {canonical_symbol} interval sync plan: {', '.join(selected_intervals)}")
    for index, interval in enumerate(selected_intervals, start=1):
        log_msg(f'\n=== [{index}/{len(selected_intervals)}] Sync {interval} ===')
        fetch_bitget_interval_data(
            interval=interval,
            start_date=start_date,
            log_callback=log_callback,
            progress_callback=progress_callback,
            symbol=canonical_symbol,
        )
