from datetime import datetime, timedelta
import builtins

import pandas as pd

from DB import (
    canonical_market_symbol,
    get_latest_candle_time,
    get_latest_candle_time_any,
)
from repositories.market_candle_repository import MarketCandleRepository
from services.bingx_standard_futures_client import BingXStandardFuturesClient
from utils.time_utils import hcm_naive_to_utc_timestamp_ms, hcm_now_naive, to_hcm_naive


DEFAULT_FETCH_START = datetime(2026, 2, 1, 0, 0, 0)


def print(*args, **kwargs):
    kwargs.setdefault('flush', True)
    return builtins.print(*args, **kwargs)


def _resolve_exchange_symbol(symbol):
    canonical = canonical_market_symbol(symbol)
    if canonical == 'XAUUSDT':
        return 'GOLD(XAU)-USDT'
    return canonical


def _bingx_market_rows_from_df(df, canonical_symbol, exchange_symbol):
    rows = []
    for _, row in df.iterrows():
        high_price = row.get('High_price')
        low_price = row.get('Low_price')
        rows.append({
            'provider': 'bingx',
            'symbol': canonical_symbol,
            'source_symbol': exchange_symbol,
            'interval': row.get('Interval'),
            'open_time': row.get('Open_time'),
            'close_time': row.get('Close_time'),
            'open_price': row.get('Open_price'),
            'high_price': high_price,
            'low_price': low_price,
            'close_price': row.get('Close_price'),
            'volume': row.get('Volume'),
            'quote_volume': row.get('Quote_asset_vol'),
            'number_of_trades': row.get('Number_of_trades'),
            'taker_buy_base_volume': row.get('Taker_buy_base_asset_vol'),
            'taker_buy_quote_volume': row.get('Taker_buy_quote_asset_vol'),
            'avg_price': row.get('Avg_price') or ((float(high_price) + float(low_price)) / 2),
        })
    return rows

def _resolve_start_date(start_date, symbol='BTCUSDT'):
    if start_date is not None:
        return start_date, 'request'

    latest_db_time = get_latest_candle_time_any('bingx', symbol=symbol)
    if latest_db_time is not None:
        return latest_db_time, 'db'

    return DEFAULT_FETCH_START, 'default'


def _resolve_interval_start_date(interval, start_date, symbol='BTCUSDT'):
    if start_date is not None:
        return start_date, 'request'

    latest_interval_time = get_latest_candle_time('bingx', interval, symbol=symbol)
    if latest_interval_time is not None:
        return latest_interval_time, f'db:{interval}'

    latest_db_time = get_latest_candle_time_any('bingx', symbol=symbol)
    if latest_db_time is not None:
        return latest_db_time, 'db:any'

    return DEFAULT_FETCH_START, 'default'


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


def _format_hcm_dt(value):
    localized = to_hcm_naive(value)
    if localized is None:
        return str(value)
    return localized.strftime('%Y-%m-%d %H:%M:%S')


def _log_candle_rows(rows, log_msg):
    for index, row in enumerate(rows, start=1):
        log_msg(
            f"{index} - {_format_hcm_dt(row.get('Open_time'))} - "
            f"Open: {row.get('Open_price')} - "
            f"High: {row.get('High_price')} - "
            f"Low: {row.get('Low_price')} - "
            f"Close: {row.get('Close_price')} - "
            f"Volume: {row.get('Volume')}"
        )


def fetch_bingx_future_interval_data(interval, start_date=None, log_callback=None, progress_callback=None, symbol='BTCUSDT'):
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
                pct = min(100, int((current / total) * 100))
                progress_callback(pct)
            except Exception:
                pass

    canonical_symbol = canonical_market_symbol(symbol)
    exchange_symbol = _resolve_exchange_symbol(symbol)
    start_date, start_source = _resolve_interval_start_date(interval, start_date, symbol=canonical_symbol)
    end_date = hcm_now_naive()
    candle_repo = MarketCandleRepository()
    candle_repo.upsert_source(
        provider='bingx',
        symbol=canonical_symbol,
        source_symbol=exchange_symbol,
        asset_class='commodity' if canonical_symbol == 'XAUUSDT' else 'crypto',
        description=f'BingX {exchange_symbol} standard futures',
    )

    client = BingXStandardFuturesClient(api_key='', api_secret='')
    max_candles_per_request = 1000
    interval_minutes = _interval_to_minutes(interval)
    batch_size_minutes = max_candles_per_request * interval_minutes
    batch_size_hours = batch_size_minutes / 60
    batch_size_days = max(1, int(batch_size_hours / 24))

    log_msg(f'Batch Configuration for {canonical_symbol} {interval}:')
    log_msg(f'   Max candles/request: {max_candles_per_request}')
    log_msg(f'   Batch size: {batch_size_days} days (~{batch_size_hours} hours)')
    log_msg(f'   Start source: {start_source}')
    log_msg(f'\nStarting BingX {interval} fetch from {start_date} to {end_date}')

    total_days = max(1, (end_date - start_date).days)
    total_batches = max(1, (total_days + batch_size_days - 1) // batch_size_days)

    batch_num = 0
    cursor = start_date
    while cursor < end_date:
        batch_num += 1
        batch_end = min(cursor + timedelta(days=batch_size_days), end_date)

        update_progress(batch_num - 1, total_batches)
        log_msg(f'\n[Batch {batch_num}/{total_batches}] {cursor} to {batch_end}')
        log_msg(f'Fetching data from {cursor} to {batch_end}...')

        try:
            rows = client.fetch_klines(
                symbol=exchange_symbol,
                interval=interval,
                start_ms=hcm_naive_to_utc_timestamp_ms(cursor),
                end_ms=hcm_naive_to_utc_timestamp_ms(batch_end),
                limit=max_candles_per_request,
            )
            if not rows:
                log_msg(f'  No price data for {interval}')
            else:
                _log_candle_rows(rows, log_msg)
                df = pd.DataFrame(rows)
                df['Symbol'] = canonical_symbol
                saved = candle_repo.upsert_candles(_bingx_market_rows_from_df(df, canonical_symbol, exchange_symbol))
                log_msg(f'  Saved {saved} {canonical_symbol} {interval} records to MARKET_CANDLES')
        except Exception as exc:
            log_msg(f'  Error in {interval} batch: {exc}')

        cursor = batch_end
        update_progress(batch_num, total_batches)

    log_msg(f'\n{interval} fetch completed. Last update: {end_date}')
    update_progress(total_batches, total_batches)


def fetch_all_price_bingx_future_data(start_date=None, log_callback=None, progress_callback=None, intervals=None, symbol='BTCUSDT'):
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
                pct = min(100, int((current / total) * 100))
                progress_callback(pct)
            except Exception:
                pass

    selected_intervals = intervals or ['15m']
    canonical_symbol = canonical_market_symbol(symbol)
    log_msg(f"BingX {canonical_symbol} interval sync plan: {', '.join(selected_intervals)}")

    for index, interval in enumerate(selected_intervals, start=1):
        log_msg(f'\n=== [{index}/{len(selected_intervals)}] Sync {interval} ===')
        fetch_bingx_future_interval_data(
            interval=interval,
            start_date=start_date,
            log_callback=log_callback,
            progress_callback=progress_callback,
            symbol=canonical_symbol,
        )
