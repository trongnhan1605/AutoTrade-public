import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from datetime import datetime, timedelta
import pandas as pd
from hashlib import sha256
from env_loader import load_autotrade_env
from utils import *
from DB import *
import builtins
from repositories.market_candle_repository import MarketCandleRepository
from utils.time_utils import hcm_naive_to_utc_timestamp_ms, hcm_now_naive, utc_ms_to_hcm_naive


DEFAULT_FETCH_START = datetime(2026, 2, 1, 0, 0, 0)


def print(*args, **kwargs):
    kwargs.setdefault('flush', True)
    return builtins.print(*args, **kwargs)

load_autotrade_env()

SUPPORTED_FETCH_INTERVALS = ["5m", "15m", "1h", "4h", "1d", "1w", "1M"]

DEFAULT_TIMEOUT = 15
_session = requests.Session()
_retry = Retry(
    total=3,
    connect=3,
    read=3,
    backoff_factor=0.5,
    status_forcelist=[429, 500, 502, 503, 504],
    allowed_methods=["GET"]
)
_adapter = HTTPAdapter(max_retries=_retry)
_session.mount("https://", _adapter)
_session.mount("http://", _adapter)

def _http_get(url, params=None, timeout=DEFAULT_TIMEOUT):
    return _session.get(url, params=params, timeout=timeout)


def _binance_market_rows_from_df(df, symbol):
    canonical_symbol = canonical_market_symbol(symbol)
    rows = []
    for _, row in df.iterrows():
        high_price = row.get('High_price')
        low_price = row.get('Low_price')
        rows.append({
            'provider': 'binance',
            'symbol': canonical_symbol,
            'source_symbol': canonical_symbol,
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
            'open_interest': row.get('OpenInterest', row.get('Open_Interest')),
            'funding_rate': row.get('FundingRate', row.get('Funding_Rate')),
            'avg_price': row.get('Avg_price') or ((float(high_price) + float(low_price)) / 2),
        })
    return rows

def fetch_open_interest_history(symbol, period, start_date, end_date):
    """
    Fetch historical Open Interest from Binance (max ~30 days).
    """
    url = "https://fapi.binance.com/futures/data/openInterestHist"
    params = {
        "symbol": symbol,
        "period": period,
        "startTime": hcm_naive_to_utc_timestamp_ms(start_date),
        "endTime": hcm_naive_to_utc_timestamp_ms(end_date),
        "limit": 500
    }

    try:
        resp = _http_get(url, params=params)
        if resp.status_code != 200:
            print(f"Warning: Could not fetch OI history: {resp.status_code}")
            return pd.DataFrame()

        data = resp.json()
        df = pd.DataFrame(data)
        if df.empty:
            return df

        # Convert timestamp to microsecond precision UTC+7 (same as klines)
        df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True).dt.tz_convert("Etc/GMT-7").dt.tz_localize(None).astype("datetime64[us]")
        df["OpenInterest"] = df["sumOpenInterest"].astype(float)
        return df[["timestamp", "OpenInterest"]]
    except Exception as e:
        print(f"Error fetching OI history: {e}")
        return pd.DataFrame()

def fetch_funding_history(symbol, start_date, end_date):
    """
    Fetch historical Funding Rate.
    """
    url = "https://fapi.binance.com/fapi/v1/fundingRate"
    params = {
        "symbol": symbol,
        "startTime": hcm_naive_to_utc_timestamp_ms(start_date),
        "endTime": hcm_naive_to_utc_timestamp_ms(end_date),
        "limit": 1000
    }

    try:
        resp = _http_get(url, params=params)
        if resp.status_code != 200:
            print(f"Warning: Could not fetch Funding history: {resp.status_code}")
            return pd.DataFrame()

        data = resp.json()
        df = pd.DataFrame(data)
        if df.empty:
            return df

        # Convert timestamp to microsecond precision UTC+7 (same as klines)
        df["timestamp"] = pd.to_datetime(df["fundingTime"], unit="ms", utc=True).dt.tz_convert("Etc/GMT-7").dt.tz_localize(None).astype("datetime64[us]")
        df["FundingRate"] = df["fundingRate"].astype(float)
        return df[["timestamp", "FundingRate"]]
    except Exception as e:
        print(f"Error fetching Funding history: {e}")
        return pd.DataFrame()

def fetch_btc_data_binance(url, start_date, end_date, interval, symbol="BTCUSDT"):
    """
    Fetch klines data from Binance with pagination (max 1000 per request).
    Optimized to get data faster by fetching multiple candles per request.
    """
    import time
    
    # Interval in minutes (for pagination calculation)
    interval_map = {
        '1m': 1, '5m': 5, '15m': 15, '30m': 30,
        '1h': 60, '2h': 120, '4h': 240, '6h': 360, '8h': 480, '12h': 720,
        '1d': 1440, '3d': 4320, '1w': 10080, '1M': 43200
    }
    
    interval_minutes = interval_map.get(interval, 60)
    all_rows = []
    
    try:
        current_time = hcm_naive_to_utc_timestamp_ms(start_date)
        end_time = hcm_naive_to_utc_timestamp_ms(end_date)
        max_candles_per_request = 1000  # Binance limit
        
        while current_time < end_time:
            params = {
                'symbol': symbol,
                'interval': interval,
                'startTime': current_time,
                'endTime': end_time,
                'limit': max_candles_per_request  # Max allowed by Binance
            }
            
            response = _http_get(url, params=params)
            if response.status_code != 200:
                print(f"Failed to fetch klines: {response.status_code}")
                break
            
            data = response.json()
            if not data:
                break
            
            # Process each candle
            for e in data:
                open_time = utc_ms_to_hcm_naive(e[0])
                close_time = utc_ms_to_hcm_naive(e[6])
                all_rows.append({
                    "timestamp": pd.Timestamp(open_time).as_unit("us"),
                    "Open_time": open_time,
                    "Open_price": float(e[1]),
                    "High_price": float(e[2]),
                    "Low_price": float(e[3]),
                    "Close_price": float(e[4]),
                    "Volume": float(e[5]),
                    "Close_time": close_time,
                    "Quote_asset_vol": float(e[7]),
                    "Number_of_trades": int(e[8]),
                    "Taker_buy_base_asset_vol": float(e[9]),
                    "Taker_buy_quote_asset_vol": float(e[10]),
                    "Ignore": float(e[11]),
                    "Symbol": symbol,
                    "Interval": interval,
                    "Avg_price": (float(e[2]) + float(e[3])) / 2
                })
            
            # Move to next batch - use last candle's time + interval
            if len(data) < max_candles_per_request:
                break  # Got less than max, means we reached the end
            
            # Update current_time to last candle's close time + 1 ms
            current_time = int(data[-1][6]) + 1
            
            # Rate limiting - be respectful to Binance API
            time.sleep(0.1)
        
        return all_rows
    except Exception as e:
        print(f"Error fetching klines: {e}")
        return []
    
def fetch_all_price_binance_future_data(start_date=None, log_callback=None, progress_callback=None, intervals=None, symbol="BTCUSDT"):
    """
    Fetch all BTC/USDT Future data from Binance.

    If `intervals` is provided, only those intervals are synced.
    """
    def log_msg(msg):
        print(msg)
        if log_callback:
            try:
                log_callback(msg)
            except:
                pass

    def update_progress(current, total):
        if progress_callback and total > 0:
            try:
                pct = min(100, int((current / total) * 100))
                progress_callback(pct)
            except:
                pass

    symbol = canonical_market_symbol(symbol)
    candle_repo = MarketCandleRepository()
    candle_repo.upsert_source(
        provider='binance',
        symbol=symbol,
        source_symbol=symbol,
        asset_class='commodity' if symbol == 'XAUUSDT' else 'crypto',
        description=f'Binance USDT-M {symbol} futures',
    )

    if start_date is None:
        latest_db_time = get_latest_candle_time_any('binance', symbol=symbol)
        if latest_db_time is not None:
            start_date = latest_db_time
            start_source = 'db'
        else:
            start_date = DEFAULT_FETCH_START
            start_source = 'default'
    else:
        start_source = 'request'
    end_date = hcm_now_naive()

    url = "https://fapi.binance.com/fapi/v1/klines"
    selected_intervals = list(intervals or ["15m", "1h", "4h", "1d", "1w", "1M"])

    # Calculate batch size from the smallest selected interval to stay under Binance limits.
    interval_to_minutes = {
        '5m': 5,
        '15m': 15,
        '1h': 60,
        '4h': 240,
        '1d': 1440,
        '1w': 10080,
        '1M': 43200,
    }
    smallest_interval = min(selected_intervals, key=lambda value: interval_to_minutes.get(value, 15))
    max_candles_per_request = 1000
    batch_size_minutes = max_candles_per_request * interval_to_minutes.get(smallest_interval, 15)
    batch_size_hours = batch_size_minutes / 60
    batch_size_days = max(1, int(batch_size_hours / 24))

    log_msg("[CONFIG] Batch Configuration:")
    log_msg(f"   Max candles/request: {max_candles_per_request}")
    log_msg(f"   Batch size: {batch_size_days} days (~{batch_size_hours} hours)")
    log_msg(f"   Symbol: {symbol}")
    log_msg(f"   Intervals: {', '.join(selected_intervals)}")
    log_msg(f"   Start source: {start_source}")
    log_msg(f"\n[START] Starting Binance fetch from {start_date} to {end_date}")

    total_days = max(1, (end_date - start_date).days)
    total_batches = max(1, (total_days + batch_size_days - 1) // batch_size_days)

    batch_num = 0
    while start_date < end_date:
        batch_num += 1
        batch_end = start_date + timedelta(days=batch_size_days)
        if batch_end > end_date:
            batch_end = end_date

        update_progress(batch_num - 1, total_batches)
        log_msg(f"\n[Batch {batch_num}/{total_batches}] {start_date.date()} to {batch_end.date()}")

        try:
            log_msg("  [FETCH] Funding rate...")
            df_funding = fetch_funding_history(symbol, start_date, batch_end)
            if not df_funding.empty:
                log_msg(f"     [OK] Got {len(df_funding)} funding records")
            else:
                log_msg("     [WARN] No funding data (will set to 0.0)")
                df_funding = pd.DataFrame()

            for interval in selected_intervals:
                log_msg(f"  [FETCH] {interval}...")

                price_data = fetch_btc_data_binance(url, start_date, batch_end, interval, symbol=symbol)
                if not price_data:
                    log_msg(f"     [WARN] No price data for {interval}")
                    continue

                df_price = pd.DataFrame(price_data)
                log_msg(f"     [OK] Got {len(df_price)} candles for {interval}")

                df = df_price.sort_values("timestamp")

                if not df_funding.empty:
                    df = pd.merge_asof(
                        df,
                        df_funding.sort_values("timestamp"),
                        on="timestamp",
                        direction="backward"
                    )
                    log_msg("     [OK] Merged funding rate")
                else:
                    df["FundingRate"] = 0.0

                df["OpenInterest"] = 0.0
                df["FundingRate"] = df["FundingRate"].fillna(0.0)
                df["OpenInterest"] = df["OpenInterest"].fillna(0.0)

                saved = candle_repo.upsert_candles(_binance_market_rows_from_df(df, symbol))
                log_msg(f"     [OK] Saved {saved} records to MARKET_CANDLES")

        except Exception as e:
            log_msg(f"  [ERROR] Error in batch: {e}")

        start_date = batch_end
        update_progress(batch_num, total_batches)

    log_msg(f"\n[OK] Fetch completed. Last update: {end_date}")
    update_progress(total_batches, total_batches)
