"""Database helpers: connection and save logic.
This module exposes `connect()` and `save_klines(klines, interval, symbol)`.
"""
import os
from env_loader import load_autotrade_env
load_autotrade_env()
import pyodbc
import json
from datetime import datetime
from utils.time_utils import format_hcm_iso

DEFAULT_MARKET_TYPE = 'perpetual'


_CANDLE_UPSERT_PROCS_READY = False
_CANDLE_LOOKUP_INDEXES_READY = False

BINANCE_CANDLE_TABLES = {
    'BTCUSDT': 'BTCUSDT_FUTURE',
    'XAUUSDT': 'XAUUSDT_FUTURE',
}

BINGX_CANDLE_TABLES = {
    'BTCUSDT': 'BTCUSDT_BINGX_FUTURE',
    'XAUUSDT': 'XAUUSDT_BINGX_FUTURE',
    'GOLDXAUUSDT': 'XAUUSDT_BINGX_FUTURE',
}

# MARKET_CANDLES is the active candle store. Legacy provider fallbacks stay
# disabled so reads/writes do not silently hit BTCUSDT_* tables.
LEGACY_CANDLE_PROVIDERS = set()

def normalize_symbol_token(symbol='BTCUSDT'):
    return ''.join(ch for ch in str(symbol or 'BTCUSDT').upper() if ch.isalnum())

def canonical_market_symbol(symbol='BTCUSDT'):
    token = normalize_symbol_token(symbol)
    if token in {'XAUUSDT', 'GOLDXAUUSDT'}:
        return 'XAUUSDT'
    return token or 'BTCUSDT'

def get_candle_table_name(provider=None, symbol='BTCUSDT'):
    provider_lower = (provider or '').lower()
    canonical_symbol = canonical_market_symbol(symbol)
    if provider_lower == 'bingx':
        return BINGX_CANDLE_TABLES.get(canonical_symbol, f'{canonical_symbol}_BINGX_FUTURE')
    return BINANCE_CANDLE_TABLES.get(canonical_symbol, f'{canonical_symbol}_FUTURE')

def _validate_table_name(table_name):
    if not table_name or any(not (ch.isalnum() or ch == '_') for ch in str(table_name)):
        raise ValueError(f'Invalid candle table name: {table_name}')
    return str(table_name)

# Kết nối SQL Server
def connect_to_sql_server():
    db_server = os.getenv('DB_SERVER', '.')
    db_name = os.getenv('DB_NAME', 'AutoTrade')
    db_user = os.getenv('DB_USER', '')
    db_password = os.getenv('DB_PASSWORD', '')
    driver = os.getenv('DB_DRIVER', 'ODBC Driver 17 for SQL Server')
    encrypt = os.getenv('DB_ENCRYPT', 'no')
    trust_server_certificate = os.getenv('DB_TRUST_SERVER_CERTIFICATE', 'yes')
    
    # Build connection string
    if db_user and db_password:
        conn_str = (
            f'DRIVER={{{driver}}};'
            f'SERVER={db_server};'
            f'DATABASE={db_name};'
            f'UID={db_user};'
            f'PWD={db_password};'
            f'Encrypt={encrypt};'
            f'TrustServerCertificate={trust_server_certificate};'
        )
    else:
        conn_str = (
            f'DRIVER={{{driver}}};'
            f'SERVER={db_server};'
            f'DATABASE={db_name};'
            f'Trusted_Connection=yes;'
            f'Encrypt={encrypt};'
            f'TrustServerCertificate={trust_server_certificate};'
        )
    try:
        conn = pyodbc.connect(conn_str)
        return conn
    except pyodbc.Error as e:
        print(f"DB connection error: {e}")
        return None

def get_table_columns(cursor, table_name):
    cursor.execute('''
        SELECT COLUMN_NAME
        FROM INFORMATION_SCHEMA.COLUMNS
        WHERE TABLE_NAME = ?
    ''', table_name)
    return {row[0] for row in cursor.fetchall()}


def _procedure_exists(cursor, proc_name):
    cursor.execute('''
        SELECT COUNT(*)
        FROM INFORMATION_SCHEMA.ROUTINES
        WHERE ROUTINE_NAME = ? AND ROUTINE_TYPE = 'PROCEDURE'
    ''', proc_name)
    row = cursor.fetchone()
    return bool(row and row[0])


def ensure_candle_lookup_indexes(cursor):
    global _CANDLE_LOOKUP_INDEXES_READY
    if _CANDLE_LOOKUP_INDEXES_READY:
        return

    index_specs = [
        ('BTCUSDT_FUTURE', 'IX_BTCUSDT_FUTURE_OpenTime_Interval'),
        ('XAUUSDT_FUTURE', 'IX_XAUUSDT_FUTURE_OpenTime_Interval'),
        ('BTCUSDT_BINGX_FUTURE', 'IX_BTCUSDT_BINGX_FUTURE_OpenTime_Interval'),
        ('XAUUSDT_BINGX_FUTURE', 'IX_XAUUSDT_BINGX_FUTURE_OpenTime_Interval'),
    ]
    for table_name, index_name in index_specs:
        cursor.execute('''
            IF OBJECT_ID(?, 'U') IS NOT NULL
               AND NOT EXISTS (
                    SELECT 1
                    FROM sys.indexes
                    WHERE name = ?
                      AND object_id = OBJECT_ID(?)
               )
            BEGIN
                DECLARE @sql NVARCHAR(MAX) =
                    N'CREATE INDEX [' + ? + N'] ON [dbo].[' + ? + N'] ([Open_time], [Interval])';
                EXEC sp_executesql @sql;
            END
        ''', f'dbo.{table_name}', index_name, f'dbo.{table_name}', index_name, table_name)
    _CANDLE_LOOKUP_INDEXES_READY = True


def ensure_candle_upsert_procedures(cursor):
    global _CANDLE_UPSERT_PROCS_READY
    if _CANDLE_UPSERT_PROCS_READY:
        return

    binance_columns = get_table_columns(cursor, 'BTCUSDT_FUTURE')
    open_interest_col = 'OpenInterest' if 'OpenInterest' in binance_columns else 'Open_Interest'
    funding_rate_col = 'FundingRate' if 'FundingRate' in binance_columns else 'Funding_Rate'

    if open_interest_col not in binance_columns or funding_rate_col not in binance_columns:
        raise RuntimeError('BTCUSDT_FUTURE missing OpenInterest/Open_Interest or FundingRate/Funding_Rate columns')

    bingx_proc_sql = '''
CREATE OR ALTER PROCEDURE spr_insert_btcusdt_bingx_future
    @Open_time DATETIME,
    @Open_price FLOAT,
    @High_price FLOAT,
    @Low_price FLOAT,
    @Close_price FLOAT,
    @Volume FLOAT,
    @Close_time DATETIME,
    @Symbol NVARCHAR(20),
    @Interval NVARCHAR(10),
    @Avg_price FLOAT
AS
BEGIN
    SET NOCOUNT ON;

    IF EXISTS (
        SELECT 1 FROM [BTCUSDT_BINGX_FUTURE]
        WHERE [Open_time] = @Open_time AND [Interval] = @Interval
    )
    BEGIN
        UPDATE [BTCUSDT_BINGX_FUTURE]
        SET
            [Open_price] = @Open_price,
            [High_price] = @High_price,
            [Low_price] = @Low_price,
            [Close_price] = @Close_price,
            [Volume] = @Volume,
            [Close_time] = @Close_time,
            [Symbol] = @Symbol,
            [Avg_price] = @Avg_price
        WHERE [Open_time] = @Open_time AND [Interval] = @Interval
    END
    ELSE
    BEGIN
        INSERT INTO [BTCUSDT_BINGX_FUTURE]
        (
            [Open_time], [Open_price], [High_price], [Low_price], [Close_price],
            [Volume], [Close_time], [Symbol], [Interval], [Avg_price]
        )
        VALUES
        (
            @Open_time, @Open_price, @High_price, @Low_price, @Close_price,
            @Volume, @Close_time, @Symbol, @Interval, @Avg_price
        )
    END
END
'''

    binance_proc_sql = f'''
CREATE OR ALTER PROCEDURE spr_insert_btcusdt_future
    @Open_time DATETIME,
    @Open_price FLOAT,
    @High_price FLOAT,
    @Low_price FLOAT,
    @Close_price FLOAT,
    @Volume FLOAT,
    @Close_time DATETIME,
    @Quote_asset_vol FLOAT,
    @Number_of_trades INT,
    @Taker_buy_base_asset_vol FLOAT,
    @Taker_buy_quote_asset_vol FLOAT,
    @Ignore FLOAT,
    @Symbol NVARCHAR(20),
    @Interval NVARCHAR(10),
    @Avg_price FLOAT,
    @OpenInterest FLOAT,
    @FundingRate FLOAT
AS
BEGIN
    SET NOCOUNT ON;

    IF EXISTS (
        SELECT 1 FROM [BTCUSDT_FUTURE]
        WHERE [Open_time] = @Open_time AND [Interval] = @Interval
    )
    BEGIN
        UPDATE [BTCUSDT_FUTURE]
        SET
            [Open_price] = @Open_price,
            [High_price] = @High_price,
            [Low_price] = @Low_price,
            [Close_price] = @Close_price,
            [Volume] = @Volume,
            [Close_time] = @Close_time,
            [Quote_asset_vol] = @Quote_asset_vol,
            [Number_of_trades] = @Number_of_trades,
            [Taker_buy_base_asset_vol] = @Taker_buy_base_asset_vol,
            [Taker_buy_quote_asset_vol] = @Taker_buy_quote_asset_vol,
            [Ignore] = @Ignore,
            [Symbol] = @Symbol,
            [Avg_price] = @Avg_price,
            [{open_interest_col}] = @OpenInterest,
            [{funding_rate_col}] = @FundingRate
        WHERE [Open_time] = @Open_time AND [Interval] = @Interval
    END
    ELSE
    BEGIN
        INSERT INTO [BTCUSDT_FUTURE]
        (
            [Open_time], [Open_price], [High_price], [Low_price], [Close_price],
            [Volume], [Close_time], [Quote_asset_vol], [Number_of_trades],
            [Taker_buy_base_asset_vol], [Taker_buy_quote_asset_vol], [Ignore],
            [Symbol], [Interval], [Avg_price], [{open_interest_col}], [{funding_rate_col}]
        )
        VALUES
        (
            @Open_time, @Open_price, @High_price, @Low_price, @Close_price,
            @Volume, @Close_time, @Quote_asset_vol, @Number_of_trades,
            @Taker_buy_base_asset_vol, @Taker_buy_quote_asset_vol, @Ignore,
            @Symbol, @Interval, @Avg_price, @OpenInterest, @FundingRate
        )
    END
END
'''

    cursor.execute(bingx_proc_sql)
    cursor.execute(binance_proc_sql)
    ensure_candle_lookup_indexes(cursor)
    _CANDLE_UPSERT_PROCS_READY = True

def ensure_extrema_columns(cursor, table_name):
    required_cols = ['IsPeak', 'IsBottom', 'IsSH', 'IsSL']
    existing_cols = get_table_columns(cursor, table_name)
    for col in required_cols:
        if col not in existing_cols:
            constraint_name = f'DF_{table_name}_{col}'
            cursor.execute(f'''
                ALTER TABLE [{table_name}]
                ADD [{col}] BIT NOT NULL CONSTRAINT [{constraint_name}] DEFAULT 0
            ''')

def ensure_bingx_candle_table(cursor, table_name):
    safe_table = _validate_table_name(table_name)
    cursor.execute(f'''
        IF OBJECT_ID(N'dbo.{safe_table}', N'U') IS NULL
        BEGIN
            CREATE TABLE [dbo].[{safe_table}] (
                [Open_time] datetime,
                [Open_price] float,
                [High_price] float,
                [Low_price] float,
                [Close_price] float,
                [Volume] float,
                [Close_time] datetime,
                [RSI] float,
                [Number_of_trades] int,
                [Taker_buy_base_asset_vol] float,
                [Taker_buy_quote_asset_vol] float,
                [Ignore] float,
                [Symbol] nvarchar(30),
                [Interval] nvarchar(10),
                [Avg_price] float,
                [IsPeak] bit DEFAULT ((0)),
                [IsBottom] bit DEFAULT ((0)),
                [IsSH] bit DEFAULT ((0)),
                [IsSL] bit DEFAULT ((0))
            )
        END
    ''')
    ensure_extrema_columns(cursor, safe_table)
    index_name = f'IX_{safe_table}_OpenTime_Interval'
    cursor.execute('''
        IF NOT EXISTS (
            SELECT 1
            FROM sys.indexes
            WHERE name = ?
              AND object_id = OBJECT_ID(?)
        )
        BEGIN
            DECLARE @sql NVARCHAR(MAX) =
                N'CREATE INDEX [' + ? + N'] ON [dbo].[' + ? + N'] ([Open_time], [Interval])';
            EXEC sp_executesql @sql;
        END
    ''', index_name, f'dbo.{safe_table}', index_name, safe_table)

def ensure_binance_candle_table(cursor, table_name):
    safe_table = _validate_table_name(table_name)
    cursor.execute(f'''
        IF OBJECT_ID(N'dbo.{safe_table}', N'U') IS NULL
        BEGIN
            CREATE TABLE [dbo].[{safe_table}] (
                [Open_time] datetime,
                [Open_price] float,
                [High_price] float,
                [Low_price] float,
                [Close_price] float,
                [Volume] float,
                [Close_time] datetime,
                [Quote_asset_vol] float,
                [Number_of_trades] int,
                [Taker_buy_base_asset_vol] float,
                [Taker_buy_quote_asset_vol] float,
                [Ignore] float,
                [Symbol] nvarchar(30),
                [Interval] nvarchar(10),
                [Avg_price] float,
                [Open_Interest] float,
                [Funding_Rate] float,
                [IsPeak] bit DEFAULT ((0)),
                [IsBottom] bit DEFAULT ((0)),
                [IsSH] bit DEFAULT ((0)),
                [IsSL] bit DEFAULT ((0))
            )
        END
    ''')
    ensure_extrema_columns(cursor, safe_table)
    index_name = f'IX_{safe_table}_OpenTime_Interval'
    cursor.execute('''
        IF NOT EXISTS (
            SELECT 1
            FROM sys.indexes
            WHERE name = ?
              AND object_id = OBJECT_ID(?)
        )
        BEGIN
            DECLARE @sql NVARCHAR(MAX) =
                N'CREATE INDEX [' + ? + N'] ON [dbo].[' + ? + N'] ([Open_time], [Interval])';
            EXEC sp_executesql @sql;
        END
    ''', index_name, f'dbo.{safe_table}', index_name, safe_table)

def drop_indicator_columns_all():
    indicator_cols = ['EMA200', 'EMA89', 'EMA34', 'RSI14', 'RSI21']
    conn = connect_to_sql_server()
    if conn is None:
        print("Cannot connect to DB to drop EMA/RSI columns.")
        return
    try:
        cursor = conn.cursor()
        for table_name in ['BTCUSDT_FUTURE', 'BTCUSDT_BINGX_FUTURE']:
            existing_cols = get_table_columns(cursor, table_name)
            for col in indicator_cols:
                if col in existing_cols:
                    cursor.execute(f'ALTER TABLE [{table_name}] DROP COLUMN [{col}]')
            conn.commit()
        print("Dropped EMA/RSI columns if they existed.")
    finally:
        cursor.close()
        conn.close()

def parse_timestamp(value):
    if isinstance(value, datetime):
        if value.tzinfo is not None:
            return value.replace(tzinfo=None)
        return value
    if not value:
        return None
    if isinstance(value, str):
        try:
            dt = datetime.fromisoformat(value.replace('Z', ''))
            if dt.tzinfo is not None:
                return dt.replace(tzinfo=None)
            return dt
        except ValueError:
            return None
    return None


def parse_date_bound(value, *, end_of_day=False):
    if isinstance(value, str) and value and 'T' not in value:
        try:
            parsed = datetime.strptime(value, '%Y-%m-%d')
            if end_of_day:
                return parsed.replace(hour=23, minute=59, second=59, microsecond=999999)
            return parsed
        except ValueError:
            return parse_timestamp(value)

    parsed = parse_timestamp(value)
    if parsed is not None and end_of_day and isinstance(value, str) and len(value) == 10:
        return parsed.replace(hour=23, minute=59, second=59, microsecond=999999)
    return parsed


def _format_timestamp(value):
    if not value:
        return ''
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return format_hcm_iso(value)
        return value.isoformat()
    return str(value)

def _get_market_candle_bound(provider, symbol='BTCUSDT', interval=None, aggregate='MAX', market_type=DEFAULT_MARKET_TYPE):
    conn = connect_to_sql_server()
    if conn is None:
        return None
    cursor = None
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT OBJECT_ID(N'dbo.MARKET_CANDLES', N'U')")
        if not cursor.fetchone()[0]:
            return None
        agg = 'MIN' if str(aggregate).upper() == 'MIN' else 'MAX'
        where = ['[provider] = ?', '[symbol] = ?', '[market_type] = ?']
        params = [(provider or 'binance').lower(), canonical_market_symbol(symbol), market_type]
        if interval:
            where.append('[interval] = ?')
            params.append(interval)
        cursor.execute(f'''
            SELECT {agg}([open_time])
            FROM [dbo].[MARKET_CANDLES]
            WHERE {' AND '.join(where)}
        ''', params)
        row = cursor.fetchone()
        return row[0] if row and row[0] else None
    finally:
        if cursor is not None:
            cursor.close()
        conn.close()

def _get_market_chart_data(symbol='BTCUSDT', interval='1h', start_date=None, end_date=None, limit=None, provider='binance', include_flags=False, market_type=DEFAULT_MARKET_TYPE):
    conn = connect_to_sql_server()
    if conn is None:
        return []
    cursor = None
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT OBJECT_ID(N'dbo.MARKET_CANDLES', N'U')")
        if not cursor.fetchone()[0]:
            return []
        where = ['[provider] = ?', '[symbol] = ?', '[market_type] = ?', '[interval] = ?']
        params = [(provider or 'binance').lower(), canonical_market_symbol(symbol), market_type, interval]
        start_dt = parse_date_bound(start_date)
        if start_dt is not None:
            where.append('[open_time] >= ?')
            params.append(start_dt)
        end_dt = parse_date_bound(end_date, end_of_day=True)
        if end_dt is not None:
            where.append('[open_time] <= ?')
            params.append(end_dt)
        limit_value = None
        if limit is not None:
            try:
                limit_value = int(limit)
            except (TypeError, ValueError):
                limit_value = None
            if limit_value is not None and limit_value <= 0:
                limit_value = None
        top_clause = f'TOP {limit_value}' if limit_value else ''
        order_by = 'DESC' if limit_value else 'ASC'
        flag_cols = ', [is_peak], [is_bottom], [is_sh], [is_sl]' if include_flags else ''
        cursor.execute(f'''
            SELECT {top_clause}
                [open_time], [close_time], [open_price], [high_price], [low_price],
                [close_price], [volume], [interval]{flag_cols}
            FROM [dbo].[MARKET_CANDLES]
            WHERE {' AND '.join(where)}
            ORDER BY [open_time] {order_by}
        ''', params)
        rows = cursor.fetchall()
        if limit_value:
            rows = list(reversed(rows))
        data = []
        for row in rows:
            item = {
                'timestamp': _format_timestamp(row[0]),
                'Close_time': _format_timestamp(row[1]),
                'Open_price': round(float(row[2]), 2) if row[2] else 0,
                'High_price': round(float(row[3]), 2) if row[3] else 0,
                'Low_price': round(float(row[4]), 2) if row[4] else 0,
                'Close_price': round(float(row[5]), 2) if row[5] else 0,
                'Volume': round(float(row[6]), 2) if row[6] else 0,
                'Interval': row[7] if row[7] else interval,
            }
            if include_flags and len(row) >= 12:
                item['IsPeak'] = bool(row[8])
                item['IsBottom'] = bool(row[9])
                item['IsSH'] = bool(row[10])
                item['IsSL'] = bool(row[11])
            data.append(item)
        return data
    finally:
        if cursor is not None:
            cursor.close()
        conn.close()


def get_latest_candle_time(provider, interval, symbol='BTCUSDT', market_type=DEFAULT_MARKET_TYPE):
    provider_lower = (provider or 'binance').lower()
    market_bound = _get_market_candle_bound(provider, symbol=symbol, interval=interval, aggregate='MAX', market_type=market_type)
    if market_bound is not None:
        return market_bound
    if provider_lower not in LEGACY_CANDLE_PROVIDERS:
        return None
    conn = connect_to_sql_server()
    if conn is None:
        return None
    try:
        cursor = conn.cursor()
        table_name = get_candle_table_name(provider, symbol)
        if provider_lower == 'bingx':
            ensure_bingx_candle_table(cursor, table_name)
        else:
            ensure_binance_candle_table(cursor, table_name)
        cursor.execute(f'''
            SELECT MAX([Open_time])
            FROM [{table_name}]
            WHERE [Interval] = ?
        ''', interval)
        row = cursor.fetchone()
        if not row:
            return None
        value = row[0]
        return value
    finally:
        cursor.close()
        conn.close()

def get_earliest_candle_time(provider, interval, symbol='BTCUSDT', market_type=DEFAULT_MARKET_TYPE):
    provider_lower = (provider or 'binance').lower()
    market_bound = _get_market_candle_bound(provider, symbol=symbol, interval=interval, aggregate='MIN', market_type=market_type)
    if market_bound is not None:
        return market_bound
    if provider_lower not in LEGACY_CANDLE_PROVIDERS:
        return None
    conn = connect_to_sql_server()
    if conn is None:
        return None
    try:
        cursor = conn.cursor()
        table_name = get_candle_table_name(provider, symbol)
        if provider_lower == 'bingx':
            ensure_bingx_candle_table(cursor, table_name)
        else:
            ensure_binance_candle_table(cursor, table_name)
        cursor.execute(f'''
            SELECT MIN([Open_time])
            FROM [{table_name}]
            WHERE [Interval] = ?
        ''', interval)
        row = cursor.fetchone()
        if not row:
            return None
        value = row[0]
        return value
    finally:
        cursor.close()
        conn.close()

def get_latest_candle_time_any(provider, symbol='BTCUSDT', market_type=DEFAULT_MARKET_TYPE):
    provider_lower = (provider or 'binance').lower()
    market_bound = _get_market_candle_bound(provider, symbol=symbol, aggregate='MAX', market_type=market_type)
    if market_bound is not None:
        return market_bound
    if provider_lower not in LEGACY_CANDLE_PROVIDERS:
        return None
    conn = connect_to_sql_server()
    if conn is None:
        return None
    try:
        cursor = conn.cursor()
        table_name = get_candle_table_name(provider, symbol)
        if provider_lower == 'bingx':
            ensure_bingx_candle_table(cursor, table_name)
        else:
            ensure_binance_candle_table(cursor, table_name)
        cursor.execute(f'''
            SELECT MAX([Open_time])
            FROM [{table_name}]
        ''')
        row = cursor.fetchone()
        if not row:
            return None
        value = row[0]
        return value
    finally:
        cursor.close()
        conn.close()

def get_earliest_candle_time_any(provider, symbol='BTCUSDT', market_type=DEFAULT_MARKET_TYPE):
    """Get earliest candle date stored in DB for provider"""
    provider_lower = (provider or 'binance').lower()
    market_bound = _get_market_candle_bound(provider, symbol=symbol, aggregate='MIN', market_type=market_type)
    if market_bound is not None:
        return market_bound
    if provider_lower not in LEGACY_CANDLE_PROVIDERS:
        return None
    conn = connect_to_sql_server()
    if conn is None:
        return None
    try:
        cursor = conn.cursor()
        table_name = get_candle_table_name(provider, symbol)
        if provider_lower == 'bingx':
            ensure_bingx_candle_table(cursor, table_name)
        else:
            ensure_binance_candle_table(cursor, table_name)
        cursor.execute(f'''
            SELECT MIN([Open_time])
            FROM [{table_name}]
        ''')
        row = cursor.fetchone()
        if not row:
            return None
        value = row[0]
        return value
    finally:
        cursor.close()
        conn.close()

def get_last_extrema_times(provider, interval, before_time=None, symbol='BTCUSDT', market_type=DEFAULT_MARKET_TYPE):
    conn = connect_to_sql_server()
    if conn is None:
        return {}
    try:
        cursor = conn.cursor()
        provider_lower = (provider or 'binance').lower()
        canonical_symbol = canonical_market_symbol(symbol)
        if provider_lower not in LEGACY_CANDLE_PROVIDERS:
            cursor.execute("SELECT OBJECT_ID(N'dbo.MARKET_CANDLES', N'U')")
            if not cursor.fetchone()[0]:
                return {}

            before_dt = parse_timestamp(before_time)

            def fetch_market_last(flag_col):
                query = f'''
                    SELECT TOP 1 [open_time]
                    FROM [dbo].[MARKET_CANDLES]
                    WHERE [{flag_col}] = 1
                      AND [provider] = ?
                      AND [symbol] = ?
                      AND [market_type] = ?
                      AND [interval] = ?
                '''
                params = [provider_lower, canonical_symbol, market_type, interval]
                if before_dt is not None:
                    query += ' AND [open_time] < ?'
                    params.append(before_dt)
                query += ' ORDER BY [open_time] DESC'
                cursor.execute(query, params)
                row = cursor.fetchone()
                return row[0] if row else None

            last_peak = fetch_market_last('is_peak')
            last_bottom = fetch_market_last('is_bottom')
            last_sh = fetch_market_last('is_sh')
            last_sl = fetch_market_last('is_sl')
            last_times = [t for t in [last_peak, last_bottom, last_sh, last_sl] if t]
            return {
                'last_peak': last_peak,
                'last_bottom': last_bottom,
                'last_sh': last_sh,
                'last_sl': last_sl,
                'last_flag': max(last_times) if last_times else None,
            }

        table_name = get_candle_table_name(provider, symbol)
        if provider_lower == 'bingx':
            ensure_bingx_candle_table(cursor, table_name)
        else:
            ensure_binance_candle_table(cursor, table_name)

        before_dt = parse_timestamp(before_time)

        def fetch_last(flag_col):
            query = f'''
                SELECT TOP 1 [Open_time]
                FROM [{table_name}]
                WHERE [{flag_col}] = 1 AND [Interval] = ?
            '''
            params = [interval]
            if before_dt is not None:
                query += ' AND [Open_time] < ?'
                params.append(before_dt)
            query += ' ORDER BY [Open_time] DESC'
            cursor.execute(query, params)
            row = cursor.fetchone()
            return row[0] if row else None

        last_peak = fetch_last('IsPeak')
        last_bottom = fetch_last('IsBottom')
        last_sh = fetch_last('IsSH')
        last_sl = fetch_last('IsSL')
        last_times = [t for t in [last_peak, last_bottom, last_sh, last_sl] if t]
        last_flag = max(last_times) if last_times else None

        return {
            'last_peak': last_peak,
            'last_bottom': last_bottom,
            'last_sh': last_sh,
            'last_sl': last_sl,
            'last_flag': last_flag
        }
    finally:
        cursor.close()
        conn.close()

def update_extrema_flags_incremental(data, peaks_idx, bottoms_idx, sh_idx, sl_idx, provider, interval, symbol='BTCUSDT', market_type=DEFAULT_MARKET_TYPE):
    conn = connect_to_sql_server()
    if conn is None:
        return

    try:
        cursor = conn.cursor()
        provider_lower = (provider or 'binance').lower()
        canonical_symbol = canonical_market_symbol(symbol)

        if provider_lower not in LEGACY_CANDLE_PROVIDERS:
            cursor.execute("SELECT OBJECT_ID(N'dbo.MARKET_CANDLES', N'U')")
            if not cursor.fetchone()[0]:
                return

            def update_market_flag(flag_col, indices):
                if not indices:
                    return
                updates = []
                for idx in indices:
                    if idx < 0 or idx >= len(data):
                        continue
                    ts = parse_timestamp(data[idx].get('timestamp'))
                    if ts is None:
                        continue
                    updates.append((1, provider_lower, canonical_symbol, market_type, interval, ts))
                if updates:
                    cursor.executemany(f'''
                        UPDATE [dbo].[MARKET_CANDLES]
                        SET [{flag_col}] = ?
                        WHERE [provider] = ? AND [symbol] = ? AND [market_type] = ? AND [interval] = ? AND [open_time] = ?
                    ''', updates)

            update_market_flag('is_peak', peaks_idx)
            update_market_flag('is_bottom', bottoms_idx)
            update_market_flag('is_sh', sh_idx)
            update_market_flag('is_sl', sl_idx)
            conn.commit()
            return

        table_name = get_candle_table_name(provider, symbol)

        if provider_lower == 'bingx':
            ensure_bingx_candle_table(cursor, table_name)
        else:
            ensure_binance_candle_table(cursor, table_name)

        def update_flag(flag_col, indices):
            if not indices:
                return
            updates = []
            for idx in indices:
                if idx < 0 or idx >= len(data):
                    continue
                ts = parse_timestamp(data[idx].get('timestamp'))
                if ts is None:
                    continue
                updates.append((1, ts, interval))
            if updates:
                cursor.executemany(f'''
                    UPDATE [{table_name}]
                    SET [{flag_col}] = ?
                    WHERE [Open_time] = ? AND [Interval] = ?
                ''', updates)

        update_flag('IsPeak', peaks_idx)
        update_flag('IsBottom', bottoms_idx)
        update_flag('IsSH', sh_idx)
        update_flag('IsSL', sl_idx)
        conn.commit()
    except pyodbc.Error as e:
        print("Error updating Peak/Bottom/SH/SL columns:", e)
        raise
    finally:
        cursor.close()
        conn.close()

def update_extrema_flags_full(data, peaks_idx, bottoms_idx, sh_idx, sl_idx, provider, interval, start_date=None, end_date=None, symbol='BTCUSDT', market_type=DEFAULT_MARKET_TYPE):
    conn = connect_to_sql_server()
    if conn is None:
        return

    try:
        cursor = conn.cursor()
        provider_lower = (provider or 'binance').lower()
        canonical_symbol = canonical_market_symbol(symbol)
        start_dt = parse_date_bound(start_date)
        end_dt = parse_date_bound(end_date, end_of_day=True)

        if provider_lower not in LEGACY_CANDLE_PROVIDERS:
            cursor.execute("SELECT OBJECT_ID(N'dbo.MARKET_CANDLES', N'U')")
            if not cursor.fetchone()[0]:
                return

            reset_where = '[provider] = ? AND [symbol] = ? AND [market_type] = ? AND [interval] = ?'
            reset_params = [provider_lower, canonical_symbol, market_type, interval]
            if start_dt is not None:
                reset_where += ' AND [open_time] >= ?'
                reset_params.append(start_dt)
            if end_dt is not None:
                reset_where += ' AND [open_time] <= ?'
                reset_params.append(end_dt)

            cursor.execute(f'''
                UPDATE [dbo].[MARKET_CANDLES]
                SET [is_peak] = 0, [is_bottom] = 0, [is_sh] = 0, [is_sl] = 0
                WHERE {reset_where}
            ''', reset_params)

            def update_market_flag(flag_col, indices):
                if not indices:
                    return
                updates = []
                for idx in indices:
                    if idx < 0 or idx >= len(data):
                        continue
                    ts = parse_timestamp(data[idx].get('timestamp'))
                    if ts is None:
                        continue
                    if start_dt is not None and ts < start_dt:
                        continue
                    if end_dt is not None and ts > end_dt:
                        continue
                    updates.append((1, provider_lower, canonical_symbol, market_type, interval, ts))
                if updates:
                    cursor.executemany(f'''
                        UPDATE [dbo].[MARKET_CANDLES]
                        SET [{flag_col}] = ?
                        WHERE [provider] = ? AND [symbol] = ? AND [market_type] = ? AND [interval] = ? AND [open_time] = ?
                    ''', updates)

            update_market_flag('is_peak', peaks_idx)
            update_market_flag('is_bottom', bottoms_idx)
            update_market_flag('is_sh', sh_idx)
            update_market_flag('is_sl', sl_idx)
            conn.commit()
            return

        table_name = get_candle_table_name(provider, symbol)

        if provider_lower == 'bingx':
            ensure_bingx_candle_table(cursor, table_name)
        else:
            ensure_binance_candle_table(cursor, table_name)

        reset_where = '[Interval] = ?'
        reset_params = [interval]

        if start_dt is not None:
            reset_where += ' AND [Open_time] >= ?'
            reset_params.append(start_dt)

        if end_dt is not None:
            reset_where += ' AND [Open_time] <= ?'
            reset_params.append(end_dt)

        cursor.execute(f'''
            UPDATE [{table_name}]
            SET [IsPeak] = 0, [IsBottom] = 0, [IsSH] = 0, [IsSL] = 0
            WHERE {reset_where}
        ''', reset_params)

        def update_flag(flag_col, indices):
            if not indices:
                return
            updates = []
            for idx in indices:
                if idx < 0 or idx >= len(data):
                    continue
                ts = parse_timestamp(data[idx].get('timestamp'))
                if ts is None:
                    continue
                if start_dt is not None and ts < start_dt:
                    continue
                if end_dt is not None and ts > end_dt:
                    continue
                updates.append((1, ts, interval))
            if updates:
                cursor.executemany(f'''
                    UPDATE [{table_name}]
                    SET [{flag_col}] = ?
                    WHERE [Open_time] = ? AND [Interval] = ?
                ''', updates)

        update_flag('IsPeak', peaks_idx)
        update_flag('IsBottom', bottoms_idx)
        update_flag('IsSH', sh_idx)
        update_flag('IsSL', sl_idx)
        conn.commit()
    except pyodbc.Error as e:
        print("Error updating all Peak/Bottom/SH/SL columns:", e)
        raise
    finally:
        cursor.close()
        conn.close()

def save_btcusdt_bingx_future_to_sql_server(df, table_name):
    raise RuntimeError('Legacy BingX candle tables are archived. Use MARKET_CANDLES via MarketCandleRepository.')
    conn = connect_to_sql_server()
    if conn is None:
        return
    
    try:
        cursor = conn.cursor()
        table_name = _validate_table_name(table_name)
        ensure_candle_upsert_procedures(cursor)
        ensure_bingx_candle_table(cursor, table_name)
        cursor.fast_executemany = True

        def add_bingx_interval(value, interval):
            if not isinstance(value, datetime):
                return value
            interval_value = str(interval or '')
            from datetime import timedelta

            if interval_value.endswith('m') and interval_value[:-1].isdigit():
                return value + timedelta(minutes=int(interval_value[:-1]))
            if interval_value.endswith('h') and interval_value[:-1].isdigit():
                return value + timedelta(hours=int(interval_value[:-1]))
            if interval_value.endswith('d') and interval_value[:-1].isdigit():
                return value + timedelta(days=int(interval_value[:-1]))
            if interval_value.endswith('w') and interval_value[:-1].isdigit():
                return value + timedelta(weeks=int(interval_value[:-1]))
            if interval_value == '1M':
                year = value.year + (1 if value.month == 12 else 0)
                month = 1 if value.month == 12 else value.month + 1
                return value.replace(year=year, month=month)
            return value

        def validate_bingx_hcm_open_time(value, interval):
            if not isinstance(value, datetime):
                return
            interval_value = str(interval or '')
            if interval_value == '4h' and value.hour not in {3, 7, 11, 15, 19, 23}:
                raise RuntimeError(f'BingX 4h Open_time must be HCM anchored, got {value}')
            if interval_value in {'1d', '1w', '1M'} and value.hour != 7:
                raise RuntimeError(f'BingX {interval_value} Open_time must be HCM 07:00 anchored, got {value}')

        rows = []
        for _, row in df.iterrows():
            interval = row.get('Interval', '1d')
            open_time = row.get('Open_time')
            validate_bingx_hcm_open_time(open_time, interval)
            close_time = row.get('Close_time') or add_bingx_interval(open_time, interval)
            rows.append((
                open_time,
                row.get('Open_price'),
                row.get('High_price'),
                row.get('Low_price'),
                row.get('Close_price'),
                row.get('Volume'),
                close_time,
                row.get('Symbol', 'BTCUSDT'),
                interval,
                row.get('Avg_price', 0.0),
            ))
        if rows:
            if table_name == 'BTCUSDT_BINGX_FUTURE':
                cursor.executemany('''
                    EXEC spr_insert_btcusdt_bingx_future
                        @Open_time=?,
                        @Open_price=?,
                        @High_price=?,
                        @Low_price=?,
                        @Close_price=?,
                        @Volume=?,
                        @Close_time=?,
                        @Symbol=?,
                        @Interval=?,
                        @Avg_price=?
                ''', rows)
                print(f"[DB] Saved via SP spr_insert_btcusdt_bingx_future: {len(rows)} rows")
            else:
                cursor.fast_executemany = False
                cursor.execute('''
                    IF OBJECT_ID('tempdb..#BingXCandleStage') IS NOT NULL
                        DROP TABLE #BingXCandleStage
                ''')
                cursor.execute('''
                    CREATE TABLE #BingXCandleStage (
                        [Open_time] DATETIME NOT NULL,
                        [Open_price] FLOAT NULL,
                        [High_price] FLOAT NULL,
                        [Low_price] FLOAT NULL,
                        [Close_price] FLOAT NULL,
                        [Volume] FLOAT NULL,
                        [Close_time] DATETIME NULL,
                        [Symbol] NVARCHAR(30) NULL,
                        [Interval] NVARCHAR(10) NOT NULL,
                        [Avg_price] FLOAT NULL
                    )
                ''')
                cursor.executemany('''
                    INSERT INTO #BingXCandleStage (
                        [Open_time], [Open_price], [High_price], [Low_price], [Close_price],
                        [Volume], [Close_time], [Symbol], [Interval], [Avg_price]
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ''', rows)
                cursor.execute('''
                    CREATE INDEX IX_BingXCandleStage_OpenTime_Interval
                    ON #BingXCandleStage ([Open_time], [Interval])
                ''')
                cursor.execute(f'''
                    ;WITH src AS (
                        SELECT *
                        FROM (
                            SELECT
                                *,
                                ROW_NUMBER() OVER (
                                    PARTITION BY [Open_time], [Interval]
                                    ORDER BY [Close_time] DESC
                                ) AS rn
                            FROM #BingXCandleStage
                        ) ranked
                        WHERE rn = 1
                    )
                    UPDATE tgt
                    SET
                        [Open_price] = src.[Open_price],
                        [High_price] = src.[High_price],
                        [Low_price] = src.[Low_price],
                        [Close_price] = src.[Close_price],
                        [Volume] = src.[Volume],
                        [Close_time] = src.[Close_time],
                        [Symbol] = src.[Symbol],
                        [Avg_price] = src.[Avg_price]
                    FROM [{table_name}] tgt
                    INNER JOIN src
                        ON tgt.[Open_time] = src.[Open_time]
                       AND tgt.[Interval] = src.[Interval]
                ''')
                updated_rows = cursor.rowcount if cursor.rowcount and cursor.rowcount > 0 else 0
                cursor.execute(f'''
                    ;WITH src AS (
                        SELECT *
                        FROM (
                            SELECT
                                *,
                                ROW_NUMBER() OVER (
                                    PARTITION BY [Open_time], [Interval]
                                    ORDER BY [Close_time] DESC
                                ) AS rn
                            FROM #BingXCandleStage
                        ) ranked
                        WHERE rn = 1
                    )
                    INSERT INTO [{table_name}] (
                        [Open_time], [Open_price], [High_price], [Low_price], [Close_price],
                        [Volume], [Close_time], [Symbol], [Interval], [Avg_price]
                    )
                    SELECT
                        src.[Open_time], src.[Open_price], src.[High_price], src.[Low_price], src.[Close_price],
                        src.[Volume], src.[Close_time], src.[Symbol], src.[Interval], src.[Avg_price]
                    FROM src
                    WHERE NOT EXISTS (
                        SELECT 1
                        FROM [{table_name}] tgt
                        WHERE tgt.[Open_time] = src.[Open_time]
                          AND tgt.[Interval] = src.[Interval]
                    )
                ''')
                inserted_rows = cursor.rowcount if cursor.rowcount and cursor.rowcount > 0 else 0
                print(
                    f"[DB] Bulk upsert {table_name}: input={len(rows)} "
                    f"updated={updated_rows} inserted={inserted_rows}"
                )
        conn.commit()

    except pyodbc.Error as e:
        print("DB save error:", e)
        raise
    finally:
        try:
            cursor.execute('''
                IF OBJECT_ID('tempdb..#BingXCandleStage') IS NOT NULL
                    DROP TABLE #BingXCandleStage
            ''')
        except Exception:
            pass
        cursor.close()
        conn.close()

# Lưu dữ liệu vào SQL Server
def save_btc_binance_future_to_sql_server(df, table_name):
    raise RuntimeError('Legacy Binance candle tables are archived. Use MARKET_CANDLES via MarketCandleRepository.')
    conn = connect_to_sql_server()
    if conn is None:
        return
    cursor = None
    
    try:
        cursor = conn.cursor()
        table_name = _validate_table_name(table_name)
        ensure_candle_upsert_procedures(cursor)
        ensure_binance_candle_table(cursor, table_name)
        cursor.fast_executemany = True
        rows = []
        for _, row in df.iterrows():
            rows.append((
                row.get('Open_time'),
                row.get('Open_price'),
                row.get('High_price'),
                row.get('Low_price'),
                row.get('Close_price'),
                row.get('Volume'),
                row.get('Close_time'),
                row.get('Quote_asset_vol'),
                row.get('Number_of_trades'),
                row.get('Taker_buy_base_asset_vol'),
                row.get('Taker_buy_quote_asset_vol'),
                row.get('Ignore'),
                row.get('Symbol', 'BTCUSDT'),
                row.get('Interval', '1d'),
                row.get('Avg_price', 0.0),
                row.get('OpenInterest', row.get('Open_Interest', 0.0)),
                row.get('FundingRate', row.get('Funding_Rate', 0.0)),
            ))
        if rows:
            cursor.fast_executemany = False
            binance_columns = get_table_columns(cursor, table_name)
            open_interest_col = 'OpenInterest' if 'OpenInterest' in binance_columns else 'Open_Interest'
            funding_rate_col = 'FundingRate' if 'FundingRate' in binance_columns else 'Funding_Rate'

            cursor.execute('''
                IF OBJECT_ID('tempdb..#BinanceCandleStage') IS NOT NULL
                    DROP TABLE #BinanceCandleStage
            ''')
            cursor.execute('''
                CREATE TABLE #BinanceCandleStage (
                    [Open_time] DATETIME NOT NULL,
                    [Open_price] FLOAT NULL,
                    [High_price] FLOAT NULL,
                    [Low_price] FLOAT NULL,
                    [Close_price] FLOAT NULL,
                    [Volume] FLOAT NULL,
                    [Close_time] DATETIME NULL,
                    [Quote_asset_vol] FLOAT NULL,
                    [Number_of_trades] INT NULL,
                    [Taker_buy_base_asset_vol] FLOAT NULL,
                    [Taker_buy_quote_asset_vol] FLOAT NULL,
                    [Ignore] FLOAT NULL,
                    [Symbol] NVARCHAR(20) NULL,
                    [Interval] NVARCHAR(10) NOT NULL,
                    [Avg_price] FLOAT NULL,
                    [OpenInterest] FLOAT NULL,
                    [FundingRate] FLOAT NULL
                )
            ''')
            cursor.executemany('''
                INSERT INTO #BinanceCandleStage (
                    [Open_time], [Open_price], [High_price], [Low_price], [Close_price],
                    [Volume], [Close_time], [Quote_asset_vol], [Number_of_trades],
                    [Taker_buy_base_asset_vol], [Taker_buy_quote_asset_vol], [Ignore],
                    [Symbol], [Interval], [Avg_price], [OpenInterest], [FundingRate]
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''', rows)
            cursor.execute('''
                CREATE INDEX IX_BinanceCandleStage_OpenTime_Interval
                ON #BinanceCandleStage ([Open_time], [Interval])
            ''')
            cursor.execute(f'''
                ;WITH src AS (
                    SELECT *
                    FROM (
                        SELECT
                            *,
                            ROW_NUMBER() OVER (
                                PARTITION BY [Open_time], [Interval]
                                ORDER BY [Close_time] DESC
                            ) AS rn
                        FROM #BinanceCandleStage
                    ) ranked
                    WHERE rn = 1
                )
                UPDATE tgt
                SET
                    [Open_price] = src.[Open_price],
                    [High_price] = src.[High_price],
                    [Low_price] = src.[Low_price],
                    [Close_price] = src.[Close_price],
                    [Volume] = src.[Volume],
                    [Close_time] = src.[Close_time],
                    [Quote_asset_vol] = src.[Quote_asset_vol],
                    [Number_of_trades] = src.[Number_of_trades],
                    [Taker_buy_base_asset_vol] = src.[Taker_buy_base_asset_vol],
                    [Taker_buy_quote_asset_vol] = src.[Taker_buy_quote_asset_vol],
                    [Ignore] = src.[Ignore],
                    [Symbol] = src.[Symbol],
                    [Avg_price] = src.[Avg_price],
                    [{open_interest_col}] = src.[OpenInterest],
                    [{funding_rate_col}] = src.[FundingRate]
                FROM [{table_name}] tgt
                INNER JOIN src
                    ON tgt.[Open_time] = src.[Open_time]
                   AND tgt.[Interval] = src.[Interval]
            ''')
            updated_rows = cursor.rowcount if cursor.rowcount and cursor.rowcount > 0 else 0
            cursor.execute(f'''
                ;WITH src AS (
                    SELECT *
                    FROM (
                        SELECT
                            *,
                            ROW_NUMBER() OVER (
                                PARTITION BY [Open_time], [Interval]
                                ORDER BY [Close_time] DESC
                            ) AS rn
                        FROM #BinanceCandleStage
                    ) ranked
                    WHERE rn = 1
                )
                INSERT INTO [{table_name}] (
                    [Open_time], [Open_price], [High_price], [Low_price], [Close_price],
                    [Volume], [Close_time], [Quote_asset_vol], [Number_of_trades],
                    [Taker_buy_base_asset_vol], [Taker_buy_quote_asset_vol], [Ignore],
                    [Symbol], [Interval], [Avg_price], [{open_interest_col}], [{funding_rate_col}]
                )
                SELECT
                    src.[Open_time], src.[Open_price], src.[High_price], src.[Low_price], src.[Close_price],
                    src.[Volume], src.[Close_time], src.[Quote_asset_vol], src.[Number_of_trades],
                    src.[Taker_buy_base_asset_vol], src.[Taker_buy_quote_asset_vol], src.[Ignore],
                    src.[Symbol], src.[Interval], src.[Avg_price], src.[OpenInterest], src.[FundingRate]
                FROM src
                WHERE NOT EXISTS (
                    SELECT 1
                    FROM [{table_name}] tgt
                    WHERE tgt.[Open_time] = src.[Open_time]
                      AND tgt.[Interval] = src.[Interval]
                )
            ''')
            inserted_rows = cursor.rowcount if cursor.rowcount and cursor.rowcount > 0 else 0
            print(
                f"[DB] Bulk upsert {table_name}: input={len(rows)} "
                f"updated={updated_rows} inserted={inserted_rows}"
            )
        conn.commit()

    except pyodbc.Error as e:
        print("DB save error:", e)
        raise
    finally:
        if cursor is not None:
            try:
                cursor.execute('''
                    IF OBJECT_ID('tempdb..#BinanceCandleStage') IS NOT NULL
                        DROP TABLE #BinanceCandleStage
                ''')
            except pyodbc.Error:
                pass
            cursor.close()
        conn.close()

# Fetch chart data from database
def get_chart_data(symbol='BTCUSDT', interval='1h', start_date=None, end_date=None, limit=None, provider=None, include_flags=False, market_type=DEFAULT_MARKET_TYPE):
    """Fetch candlestick data from database ordered by timestamp"""
    provider_lower = (provider or 'binance').lower()
    market_data = _get_market_chart_data(
        symbol=symbol,
        interval=interval,
        start_date=start_date,
        end_date=end_date,
        limit=limit,
        provider=provider_lower,
        include_flags=include_flags,
        market_type=market_type,
    )
    if market_data:
        return market_data
    if provider_lower not in LEGACY_CANDLE_PROVIDERS:
        return []

    conn = connect_to_sql_server()
    if conn is None:
        return []
    
    try:
        cursor = conn.cursor()
        
        # Query based on provider and market symbol.
        table_name = get_candle_table_name(provider, symbol)
        if (provider or '').lower() == 'bingx':
            ensure_bingx_candle_table(cursor, table_name)
        else:
            ensure_binance_candle_table(cursor, table_name)
        
        # Build WHERE clause with date range
        where_clause = '[Interval] = ?'
        params = [interval]
        
        if start_date:
            try:
                if isinstance(start_date, str):
                    start_dt = datetime.fromisoformat(start_date) if 'T' in start_date else datetime.strptime(start_date, '%Y-%m-%d')
                else:
                    start_dt = start_date
                where_clause += ' AND [Open_time] >= ?'
                params.append(start_dt)
            except:
                pass
        
        if end_date:
            try:
                if isinstance(end_date, str):
                    end_dt = datetime.fromisoformat(end_date) if 'T' in end_date else datetime.strptime(end_date, '%Y-%m-%d')
                    end_dt = end_dt.replace(hour=23, minute=59, second=59)
                else:
                    end_dt = end_date
                where_clause += ' AND [Open_time] <= ?'
                params.append(end_dt)
            except:
                pass
        
        limit_value = None
        if limit is not None:
            try:
                limit_value = int(limit)
            except (TypeError, ValueError):
                limit_value = None
            if limit_value is not None and limit_value <= 0:
                limit_value = None

        top_clause = f'TOP {limit_value}' if limit_value else ''
        order_by = 'DESC' if limit_value else 'ASC'

        select_cols = [
            '[Open_time] as timestamp',
            '[Close_time]',
            '[Open_price]',
            '[High_price]',
            '[Low_price]',
            '[Close_price]',
            '[Volume]',
            '[Interval]'
        ]
        extra_cols = []
        flag_cols = []
        if include_flags:
            columns = get_table_columns(cursor, table_name)
            flag_cols = [col for col in ['IsPeak', 'IsBottom', 'IsSH', 'IsSL'] if col in columns]
            extra_cols = flag_cols
            for col in extra_cols:
                select_cols.append(f'[{col}]')

        select_clause = ',\n                '.join(select_cols)
        query = f'''
            SELECT {top_clause}
                {select_clause}
            FROM {table_name}
            WHERE {where_clause}
            ORDER BY [Open_time] {order_by}
        '''
        
        cursor.execute(query, params)
        rows = cursor.fetchall()
        if limit_value:
            rows = list(reversed(rows))
        
        # Convert to list of dicts
        data = []
        for row in rows:
            timestamp_value = row[0]
            close_time_value = row[1]
            base = {
                'timestamp': _format_timestamp(timestamp_value),
                'Close_time': _format_timestamp(close_time_value),
                'Open_price': round(float(row[2]), 2) if row[2] else 0,
                'High_price': round(float(row[3]), 2) if row[3] else 0,
                'Low_price': round(float(row[4]), 2) if row[4] else 0,
                'Close_price': round(float(row[5]), 2) if row[5] else 0,
                'Volume': round(float(row[6]), 2) if row[6] else 0,
                'Interval': row[7] if row[7] else interval
            }
            offset = 8
            if include_flags and extra_cols:
                for idx, col in enumerate(extra_cols):
                    value = row[offset + idx]
                    base[col] = bool(value)
            data.append(base)
        
        return data
        
    except pyodbc.Error as e:
        print(f"Error fetching chart data: {e}")
        return []
    finally:
        cursor.close()
        conn.close()

def ensure_exchange_orders_table():
    conn = connect_to_sql_server()
    if conn is None:
        return False
    try:
        cursor = conn.cursor()
        cursor.execute('''
            IF NOT EXISTS (
                SELECT * FROM sysobjects
                WHERE name='ExchangeOrders' AND xtype='U'
            )
            BEGIN
                CREATE TABLE [dbo].[ExchangeOrders](
                    [Id] INT IDENTITY(1,1) PRIMARY KEY,
                    [OrderId] BIGINT NOT NULL UNIQUE,
                    [Exchange] NVARCHAR(20) NULL,
                    [AccountId] NVARCHAR(50) NULL,
                    [BotId] NVARCHAR(50) NULL,
                    [PositionId] NVARCHAR(50) NULL,
                    [OrderRole] NVARCHAR(30) NULL,
                    [Symbol] NVARCHAR(20) NULL,
                    [Status] NVARCHAR(30) NULL,
                    [ClientOrderId] NVARCHAR(100) NULL,
                    [Price] FLOAT NULL,
                    [AvgPrice] FLOAT NULL,
                    [OrigQty] FLOAT NULL,
                    [ExecutedQty] FLOAT NULL,
                    [CumQuote] FLOAT NULL,
                    [TimeInForce] NVARCHAR(20) NULL,
                    [Type] NVARCHAR(30) NULL,
                    [ReduceOnly] BIT NULL,
                    [ClosePosition] BIT NULL,
                    [Side] NVARCHAR(10) NULL,
                    [PositionSide] NVARCHAR(20) NULL,
                    [StopPrice] FLOAT NULL,
                    [WorkingType] NVARCHAR(30) NULL,
                    [PriceProtect] BIT NULL,
                    [OrigType] NVARCHAR(30) NULL,
                    [Time] BIGINT NULL,
                    [UpdateTime] BIGINT NULL,
                    [Source] NVARCHAR(120) NULL,
                    [RawResponse] NVARCHAR(MAX) NULL,
                    [CreatedAt] DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME(),
                    [UpdatedAt] DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME()
                )
            END
        ''')
        cursor.execute('''
            IF EXISTS (
                SELECT * FROM sysobjects
                WHERE name='BinanceFuturesOrders' AND xtype='U'
            )
            BEGIN
                INSERT INTO [ExchangeOrders](
                    [OrderId], [Exchange], [Symbol], [Status], [ClientOrderId],
                    [Price], [AvgPrice], [OrigQty], [ExecutedQty], [CumQuote],
                    [TimeInForce], [Type], [ReduceOnly], [ClosePosition], [Side],
                    [PositionSide], [StopPrice], [WorkingType], [PriceProtect], [OrigType],
                    [Time], [UpdateTime], [Source], [RawResponse], [CreatedAt], [UpdatedAt]
                )
                SELECT
                    old.[OrderId],
                    CASE
                        WHEN old.[Source] LIKE '%BINGX%' THEN 'BINGX'
                        ELSE 'BINANCE'
                    END,
                    old.[Symbol], old.[Status], old.[ClientOrderId],
                    old.[Price], old.[AvgPrice], old.[OrigQty], old.[ExecutedQty], old.[CumQuote],
                    old.[TimeInForce], old.[Type], old.[ReduceOnly], old.[ClosePosition], old.[Side],
                    old.[PositionSide], old.[StopPrice], old.[WorkingType], old.[PriceProtect], old.[OrigType],
                    old.[Time], old.[UpdateTime], old.[Source], old.[RawResponse], old.[CreatedAt], old.[UpdatedAt]
                FROM [BinanceFuturesOrders] old
                WHERE NOT EXISTS (
                    SELECT 1 FROM [ExchangeOrders] neo WHERE neo.[OrderId] = old.[OrderId]
                )
            END
        ''')
        cursor.execute('''
            IF COL_LENGTH('ExchangeOrders', 'Exchange') IS NULL
                ALTER TABLE [ExchangeOrders] ADD [Exchange] NVARCHAR(20) NULL
            IF COL_LENGTH('ExchangeOrders', 'AccountId') IS NULL
                ALTER TABLE [ExchangeOrders] ADD [AccountId] NVARCHAR(50) NULL
            IF COL_LENGTH('ExchangeOrders', 'BotId') IS NULL
                ALTER TABLE [ExchangeOrders] ADD [BotId] NVARCHAR(50) NULL
            IF COL_LENGTH('ExchangeOrders', 'PositionId') IS NULL
                ALTER TABLE [ExchangeOrders] ADD [PositionId] NVARCHAR(50) NULL
            IF COL_LENGTH('ExchangeOrders', 'OrderRole') IS NULL
                ALTER TABLE [ExchangeOrders] ADD [OrderRole] NVARCHAR(30) NULL
        ''')
        cursor.execute('''
            IF EXISTS (
                SELECT 1
                FROM INFORMATION_SCHEMA.COLUMNS
                WHERE TABLE_NAME = 'ExchangeOrders' AND COLUMN_NAME = 'Source'
            )
            BEGIN
                ALTER TABLE [ExchangeOrders] ALTER COLUMN [Source] NVARCHAR(120) NULL
            END
        ''')
        conn.commit()
        return True
    except Exception as e:
        print(f"Error creating ExchangeOrders table: {e}")
        return False
    finally:
        cursor.close()
        conn.close()

def ensure_binance_futures_orders_table():
    return ensure_exchange_orders_table()


def _infer_exchange_from_order_payload(order_payload, source):
    source_text = str(source or '').upper()
    if 'BINGX' in source_text:
        return 'BINGX'
    if 'BINANCE' in source_text:
        return 'BINANCE'
    symbol = str((order_payload or {}).get('symbol') or '')
    if '-' in symbol:
        return 'BINGX'
    return 'BINANCE'


def upsert_exchange_order(order_payload, source='SYNC', exchange=None, account_id=None, bot_id=None, position_id=None, order_role=None):
    conn = connect_to_sql_server()
    if conn is None:
        return False
    try:
        cursor = conn.cursor()

        def as_float(value):
            try:
                if value is None or value == '':
                    return None
                return float(value)
            except Exception:
                return None

        def as_bit(value):
            if value is None:
                return None
            if isinstance(value, bool):
                return 1 if value else 0
            text = str(value).strip().lower()
            if text in ('true', '1', 'yes'):
                return 1
            if text in ('false', '0', 'no'):
                return 0
            return None

        order_id = order_payload.get('orderId')
        if order_id is None:
            return False
        exchange_value = str(exchange or _infer_exchange_from_order_payload(order_payload, source) or '').upper() or None

        cursor.execute('''
            IF EXISTS (SELECT 1 FROM [ExchangeOrders] WHERE [OrderId] = ?)
            BEGIN
                UPDATE [ExchangeOrders]
                SET
                    [Exchange] = ?,
                    [AccountId] = ?,
                    [BotId] = ?,
                    [PositionId] = ?,
                    [OrderRole] = ?,
                    [Symbol] = ?,
                    [Status] = ?,
                    [ClientOrderId] = ?,
                    [Price] = ?,
                    [AvgPrice] = ?,
                    [OrigQty] = ?,
                    [ExecutedQty] = ?,
                    [CumQuote] = ?,
                    [TimeInForce] = ?,
                    [Type] = ?,
                    [ReduceOnly] = ?,
                    [ClosePosition] = ?,
                    [Side] = ?,
                    [PositionSide] = ?,
                    [StopPrice] = ?,
                    [WorkingType] = ?,
                    [PriceProtect] = ?,
                    [OrigType] = ?,
                    [Time] = ?,
                    [UpdateTime] = ?,
                    [Source] = ?,
                    [RawResponse] = ?,
                    [UpdatedAt] = SYSUTCDATETIME()
                WHERE [OrderId] = ?
            END
            ELSE
            BEGIN
                INSERT INTO [ExchangeOrders](
                    [OrderId], [Exchange], [AccountId], [BotId], [PositionId], [OrderRole],
                    [Symbol], [Status], [ClientOrderId],
                    [Price], [AvgPrice], [OrigQty], [ExecutedQty], [CumQuote],
                    [TimeInForce], [Type], [ReduceOnly], [ClosePosition], [Side],
                    [PositionSide], [StopPrice], [WorkingType], [PriceProtect], [OrigType],
                    [Time], [UpdateTime], [Source], [RawResponse]
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            END
        ''',
        order_id,
        exchange_value,
        account_id,
        bot_id,
        position_id or order_payload.get('positionId') or order_payload.get('positionID'),
        order_role,
        order_payload.get('symbol'),
        order_payload.get('status'),
        order_payload.get('clientOrderId') or order_payload.get('clientOrderID'),
        as_float(order_payload.get('price')),
        as_float(order_payload.get('avgPrice')),
        as_float(order_payload.get('origQty') or order_payload.get('quantity')),
        as_float(order_payload.get('executedQty')),
        as_float(order_payload.get('cumQuote')),
        order_payload.get('timeInForce'),
        order_payload.get('type'),
        as_bit(order_payload.get('reduceOnly')),
        as_bit(order_payload.get('closePosition')),
        order_payload.get('side'),
        order_payload.get('positionSide'),
        as_float(order_payload.get('stopPrice')),
        order_payload.get('workingType'),
        as_bit(order_payload.get('priceProtect')),
        order_payload.get('origType'),
        order_payload.get('time'),
        order_payload.get('updateTime'),
        source,
        json.dumps(order_payload, ensure_ascii=False),
        order_id,
        order_id,
        exchange_value,
        account_id,
        bot_id,
        position_id or order_payload.get('positionId') or order_payload.get('positionID'),
        order_role,
        order_payload.get('symbol'),
        order_payload.get('status'),
        order_payload.get('clientOrderId') or order_payload.get('clientOrderID'),
        as_float(order_payload.get('price')),
        as_float(order_payload.get('avgPrice')),
        as_float(order_payload.get('origQty') or order_payload.get('quantity')),
        as_float(order_payload.get('executedQty')),
        as_float(order_payload.get('cumQuote')),
        order_payload.get('timeInForce'),
        order_payload.get('type'),
        as_bit(order_payload.get('reduceOnly')),
        as_bit(order_payload.get('closePosition')),
        order_payload.get('side'),
        order_payload.get('positionSide'),
        as_float(order_payload.get('stopPrice')),
        order_payload.get('workingType'),
        as_bit(order_payload.get('priceProtect')),
        order_payload.get('origType'),
        order_payload.get('time'),
        order_payload.get('updateTime'),
        source,
        json.dumps(order_payload, ensure_ascii=False)
        )
        conn.commit()
        return True
    except Exception as e:
        print(f"Error upserting exchange order: {e}")
        return False
    finally:
        cursor.close()
        conn.close()

def upsert_binance_futures_order(order_payload, source='SYNC', **kwargs):
    return upsert_exchange_order(order_payload, source=source, **kwargs)


def list_exchange_orders(limit=100, symbol=None, exchange=None):
    conn = connect_to_sql_server()
    if conn is None:
        return []
    try:
        cursor = conn.cursor()
        try:
            limit_value = max(1, min(1000, int(limit)))
        except Exception:
            limit_value = 100

        where_clauses = []
        params = []
        if symbol:
            where_clauses.append('[Symbol] = ?')
            params.append(symbol)
        if exchange:
            where_clauses.append('[Exchange] = ?')
            params.append(str(exchange).upper())
        where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ''
        cursor.execute(f'''
            SELECT TOP {limit_value}
                [OrderId], [Exchange], [AccountId], [BotId], [PositionId], [OrderRole],
                [Symbol], [Status], [ClientOrderId], [Price], [AvgPrice],
                [OrigQty], [ExecutedQty], [CumQuote], [TimeInForce], [Type], [ReduceOnly],
                [ClosePosition], [Side], [PositionSide], [StopPrice], [WorkingType], [PriceProtect],
                [OrigType], [Time], [UpdateTime], [Source], [CreatedAt], [UpdatedAt]
            FROM [ExchangeOrders]
            {where_sql}
            ORDER BY [UpdateTime] DESC, [OrderId] DESC
        ''', params)

        rows = cursor.fetchall()
        items = []
        for row in rows:
            items.append({
                'orderId': row[0],
                'exchange': row[1],
                'accountId': row[2],
                'botId': row[3],
                'positionId': row[4],
                'orderRole': row[5],
                'symbol': row[6],
                'status': row[7],
                'clientOrderId': row[8],
                'price': float(row[9]) if row[9] is not None else None,
                'avgPrice': float(row[10]) if row[10] is not None else None,
                'origQty': float(row[11]) if row[11] is not None else None,
                'executedQty': float(row[12]) if row[12] is not None else None,
                'cumQuote': float(row[13]) if row[13] is not None else None,
                'timeInForce': row[14],
                'type': row[15],
                'reduceOnly': bool(row[16]) if row[16] is not None else None,
                'closePosition': bool(row[17]) if row[17] is not None else None,
                'side': row[18],
                'positionSide': row[19],
                'stopPrice': float(row[20]) if row[20] is not None else None,
                'workingType': row[21],
                'priceProtect': bool(row[22]) if row[22] is not None else None,
                'origType': row[23],
                'time': row[24],
                'updateTime': row[25],
                'source': row[26],
                'createdAt': _format_timestamp(row[27]),
                'updatedAt': _format_timestamp(row[28])
            })
        return items
    except Exception as e:
        print(f"Error listing exchange orders: {e}")
        return []
    finally:
        cursor.close()
        conn.close()


def list_binance_futures_orders(limit=100, symbol=None, exchange=None):
    return list_exchange_orders(limit=limit, symbol=symbol, exchange=exchange or 'BINANCE')


def ensure_backtest_tables():
    conn = connect_to_sql_server()
    if conn is None:
        return False
    try:
        cursor = conn.cursor()
        cursor.execute('''
            IF NOT EXISTS (
                SELECT * FROM sysobjects
                WHERE name='StrategyBacktestRuns' AND xtype='U'
            )
            BEGIN
                CREATE TABLE [dbo].[StrategyBacktestRuns](
                    [Id] INT IDENTITY(1,1) PRIMARY KEY,
                    [StrategyName] NVARCHAR(100) NOT NULL,
                    [VersionName] NVARCHAR(100) NULL,
                    [Provider] NVARCHAR(30) NULL,
                    [Symbol] NVARCHAR(30) NULL,
                    [StartDate] DATETIME2 NULL,
                    [EndDate] DATETIME2 NULL,
                    [BiasInterval] NVARCHAR(10) NULL,
                    [SignalInterval] NVARCHAR(10) NULL,
                    [TotalSetups] INT NOT NULL DEFAULT 0,
                    [SkippedSetups] INT NOT NULL DEFAULT 0,
                    [TotalTrades] INT NOT NULL DEFAULT 0,
                    [WinTrades] INT NOT NULL DEFAULT 0,
                    [LossTrades] INT NOT NULL DEFAULT 0,
                    [WinRate] FLOAT NOT NULL DEFAULT 0,
                    [GrossProfit] FLOAT NOT NULL DEFAULT 0,
                    [GrossLoss] FLOAT NOT NULL DEFAULT 0,
                    [NetProfit] FLOAT NOT NULL DEFAULT 0,
                    [ProfitFactor] FLOAT NOT NULL DEFAULT 0,
                    [MaxDrawdown] FLOAT NOT NULL DEFAULT 0,
                    [ModeSwitches] INT NOT NULL DEFAULT 0,
                    [MetaJson] NVARCHAR(MAX) NULL,
                    [ParamsJson] NVARCHAR(MAX) NULL,
                    [CreatedAt] DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME()
                )
            END
        ''')
        cursor.execute('''
            IF NOT EXISTS (
                SELECT * FROM sysobjects
                WHERE name='StrategyBacktestTrades' AND xtype='U'
            )
            BEGIN
                CREATE TABLE [dbo].[StrategyBacktestTrades](
                    [Id] INT IDENTITY(1,1) PRIMARY KEY,
                    [RunId] INT NOT NULL,
                    [StrategyName] NVARCHAR(100) NOT NULL,
                    [Mode] NVARCHAR(10) NOT NULL,
                    [Side] NVARCHAR(10) NOT NULL,
                    [SplitNo] INT NOT NULL,
                    [SignalTime] DATETIME2 NULL,
                    [SignalIndex] INT NULL,
                    [EntryPrice] FLOAT NOT NULL,
                    [StopPrice] FLOAT NOT NULL,
                    [TakeProfitPrice] FLOAT NOT NULL,
                    [ExitTime] DATETIME2 NULL,
                    [ExitIndex] INT NULL,
                    [ExitPrice] FLOAT NOT NULL,
                    [ExitReason] NVARCHAR(60) NULL,
                    [OrderNotionalUsd] FLOAT NULL,
                    [Quantity] FLOAT NULL,
                    [PnlPrice] FLOAT NULL,
                    [Pnl] FLOAT NOT NULL,
                    [RMultiple] FLOAT NOT NULL,
                    [MetaJson] NVARCHAR(MAX) NULL,
                    [CreatedAt] DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME()
                )
            END
        ''')

        # Auto-add missing columns if table already exists with older schema.
        run_columns = {
            'VersionName': 'NVARCHAR(100) NULL',
            'Provider': 'NVARCHAR(30) NULL',
            'Symbol': 'NVARCHAR(30) NULL',
            'StartDate': 'DATETIME2 NULL',
            'EndDate': 'DATETIME2 NULL',
            'BiasInterval': 'NVARCHAR(10) NULL',
            'SignalInterval': 'NVARCHAR(10) NULL',
            'TotalSetups': 'INT NOT NULL CONSTRAINT DF_StrategyBacktestRuns_TotalSetups DEFAULT 0',
            'SkippedSetups': 'INT NOT NULL CONSTRAINT DF_StrategyBacktestRuns_SkippedSetups DEFAULT 0',
            'TotalTrades': 'INT NOT NULL CONSTRAINT DF_StrategyBacktestRuns_TotalTrades DEFAULT 0',
            'WinTrades': 'INT NOT NULL CONSTRAINT DF_StrategyBacktestRuns_WinTrades DEFAULT 0',
            'LossTrades': 'INT NOT NULL CONSTRAINT DF_StrategyBacktestRuns_LossTrades DEFAULT 0',
            'WinRate': 'FLOAT NOT NULL CONSTRAINT DF_StrategyBacktestRuns_WinRate DEFAULT 0',
            'GrossProfit': 'FLOAT NOT NULL CONSTRAINT DF_StrategyBacktestRuns_GrossProfit DEFAULT 0',
            'GrossLoss': 'FLOAT NOT NULL CONSTRAINT DF_StrategyBacktestRuns_GrossLoss DEFAULT 0',
            'NetProfit': 'FLOAT NOT NULL CONSTRAINT DF_StrategyBacktestRuns_NetProfit DEFAULT 0',
            'ProfitFactor': 'FLOAT NOT NULL CONSTRAINT DF_StrategyBacktestRuns_ProfitFactor DEFAULT 0',
            'MaxDrawdown': 'FLOAT NOT NULL CONSTRAINT DF_StrategyBacktestRuns_MaxDrawdown DEFAULT 0',
            'ModeSwitches': 'INT NOT NULL CONSTRAINT DF_StrategyBacktestRuns_ModeSwitches DEFAULT 0',
            'MetaJson': 'NVARCHAR(MAX) NULL',
            'ParamsJson': 'NVARCHAR(MAX) NULL',
            'CreatedAt': 'DATETIME2 NOT NULL CONSTRAINT DF_StrategyBacktestRuns_CreatedAt DEFAULT SYSUTCDATETIME()'
        }
        trade_columns = {
            'RunId': 'INT NOT NULL',
            'StrategyName': 'NVARCHAR(100) NOT NULL',
            'Mode': 'NVARCHAR(10) NOT NULL',
            'Side': 'NVARCHAR(10) NOT NULL',
            'SplitNo': 'INT NOT NULL',
            'SignalTime': 'DATETIME2 NULL',
            'SignalIndex': 'INT NULL',
            'EntryPrice': 'FLOAT NOT NULL',
            'StopPrice': 'FLOAT NOT NULL',
            'TakeProfitPrice': 'FLOAT NOT NULL',
            'ExitTime': 'DATETIME2 NULL',
            'ExitIndex': 'INT NULL',
            'ExitPrice': 'FLOAT NOT NULL',
            'ExitReason': 'NVARCHAR(60) NULL',
            'OrderNotionalUsd': 'FLOAT NULL',
            'Quantity': 'FLOAT NULL',
            'PnlPrice': 'FLOAT NULL',
            'Pnl': 'FLOAT NOT NULL',
            'RMultiple': 'FLOAT NOT NULL',
            'MetaJson': 'NVARCHAR(MAX) NULL',
            'CreatedAt': 'DATETIME2 NOT NULL CONSTRAINT DF_StrategyBacktestTrades_CreatedAt DEFAULT SYSUTCDATETIME()'
        }

        existing_run_cols = get_table_columns(cursor, 'StrategyBacktestRuns')
        for name, sql_def in run_columns.items():
            if name not in existing_run_cols:
                cursor.execute(f'ALTER TABLE [StrategyBacktestRuns] ADD [{name}] {sql_def}')

        existing_trade_cols = get_table_columns(cursor, 'StrategyBacktestTrades')
        for name, sql_def in trade_columns.items():
            if name not in existing_trade_cols:
                cursor.execute(f'ALTER TABLE [StrategyBacktestTrades] ADD [{name}] {sql_def}')

        conn.commit()
        return True
    except Exception as e:
        print(f"Error creating backtest tables: {e}")
        return False
    finally:
        cursor.close()
        conn.close()


def save_backtest_run(strategy_name, version_name, provider, symbol, start_date, end_date, bias_interval, signal_interval, summary, meta, params, trades):
    conn = connect_to_sql_server()
    if conn is None:
        return None
    try:
        cursor = conn.cursor()
        cursor.execute('''
            INSERT INTO [StrategyBacktestRuns](
                [StrategyName], [VersionName], [Provider], [Symbol],
                [StartDate], [EndDate], [BiasInterval], [SignalInterval],
                [TotalSetups], [SkippedSetups], [TotalTrades],
                [WinTrades], [LossTrades], [WinRate],
                [GrossProfit], [GrossLoss], [NetProfit], [ProfitFactor], [MaxDrawdown],
                [ModeSwitches], [MetaJson], [ParamsJson]
            )
            OUTPUT INSERTED.Id
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''',
        strategy_name,
        version_name,
        provider,
        symbol,
        parse_timestamp(start_date),
        parse_timestamp(end_date),
        bias_interval,
        signal_interval,
        int(summary.get('total_setups', 0)),
        int(summary.get('skipped_setups', 0)),
        int(summary.get('total_trades', 0)),
        int(summary.get('win_trades', 0)),
        int(summary.get('loss_trades', 0)),
        float(summary.get('win_rate', 0.0)),
        float(summary.get('gross_profit', 0.0)),
        float(summary.get('gross_loss', 0.0)),
        float(summary.get('net_profit', 0.0)),
        float(summary.get('profit_factor', 0.0)),
        float(summary.get('max_drawdown', 0.0)),
        int(summary.get('mode_switches', 0)),
        json.dumps(meta or {}, ensure_ascii=False),
        json.dumps(params or {}, ensure_ascii=False)
        )
        row = cursor.fetchone()
        run_id = row[0] if row else None

        if run_id and trades:
            payloads = []
            for t in trades:
                payloads.append((
                    run_id,
                    strategy_name,
                    t.get('mode'),
                    t.get('side'),
                    int(t.get('split_no', 0)),
                    parse_timestamp(t.get('signal_time')),
                    int(t.get('signal_index', 0)),
                    float(t.get('entry_price', 0.0)),
                    float(t.get('stop_price', 0.0)),
                    float(t.get('take_profit_price', 0.0)),
                    parse_timestamp(t.get('exit_time')),
                    int(t.get('exit_index', 0)) if t.get('exit_index') is not None else None,
                    float(t.get('exit_price', 0.0)) if t.get('exit_price') is not None else 0.0,
                    t.get('exit_reason'),
                    float(t.get('order_notional_usd', 0.0)),
                    float(t.get('quantity', 0.0)),
                    float(t.get('pnl_price', 0.0)) if t.get('pnl_price') is not None else 0.0,
                    float(t.get('pnl', 0.0)) if t.get('pnl') is not None else 0.0,
                    float(t.get('r_multiple', 0.0)) if t.get('r_multiple') is not None else 0.0,
                    json.dumps({
                        **(t.get('meta') or {}),
                        'status': t.get('status'),
                        'pnl_is_null': t.get('pnl') is None,
                        'exit_is_null': t.get('exit_time') is None
                    }, ensure_ascii=False)
                ))
            cursor.executemany('''
                INSERT INTO [StrategyBacktestTrades](
                    [RunId], [StrategyName], [Mode], [Side], [SplitNo],
                    [SignalTime], [SignalIndex], [EntryPrice], [StopPrice], [TakeProfitPrice],
                    [ExitTime], [ExitIndex], [ExitPrice], [ExitReason],
                    [OrderNotionalUsd], [Quantity], [PnlPrice],
                    [Pnl], [RMultiple], [MetaJson]
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''', payloads)

        conn.commit()
        return run_id, None
    except Exception as e:
        print(f"Error saving backtest run: {e}")
        return None, str(e)
    finally:
        cursor.close()
        conn.close()


def list_backtest_runs(limit=20, strategy_name=None):
    conn = connect_to_sql_server()
    if conn is None:
        return []
    try:
        cursor = conn.cursor()
        try:
            limit_value = max(1, min(200, int(limit)))
        except Exception:
            limit_value = 20

        if strategy_name:
            cursor.execute(f'''
                SELECT TOP {limit_value}
                    [Id], [StrategyName], [VersionName], [Provider], [Symbol],
                    [StartDate], [EndDate], [BiasInterval], [SignalInterval],
                    [TotalSetups], [SkippedSetups], [TotalTrades], [WinTrades], [LossTrades],
                    [WinRate], [GrossProfit], [GrossLoss], [NetProfit], [ProfitFactor], [MaxDrawdown],
                    [ModeSwitches], [CreatedAt]
                FROM [StrategyBacktestRuns]
                WHERE [StrategyName] = ?
                ORDER BY [Id] DESC
            ''', strategy_name)
        else:
            cursor.execute(f'''
                SELECT TOP {limit_value}
                    [Id], [StrategyName], [VersionName], [Provider], [Symbol],
                    [StartDate], [EndDate], [BiasInterval], [SignalInterval],
                    [TotalSetups], [SkippedSetups], [TotalTrades], [WinTrades], [LossTrades],
                    [WinRate], [GrossProfit], [GrossLoss], [NetProfit], [ProfitFactor], [MaxDrawdown],
                    [ModeSwitches], [CreatedAt]
                FROM [StrategyBacktestRuns]
                ORDER BY [Id] DESC
            ''')

        rows = cursor.fetchall()
        items = []
        for row in rows:
            items.append({
                'id': int(row[0]),
                'strategy': row[1],
                'version': row[2],
                'provider': row[3],
                'symbol': row[4],
                'start_date': _format_timestamp(row[5]),
                'end_date': _format_timestamp(row[6]),
                'bias_interval': row[7],
                'signal_interval': row[8],
                'total_setups': int(row[9] or 0),
                'skipped_setups': int(row[10] or 0),
                'total_trades': int(row[11] or 0),
                'win_trades': int(row[12] or 0),
                'loss_trades': int(row[13] or 0),
                'win_rate': float(row[14] or 0.0),
                'gross_profit': float(row[15] or 0.0),
                'gross_loss': float(row[16] or 0.0),
                'net_profit': float(row[17] or 0.0),
                'profit_factor': float(row[18] or 0.0),
                'max_drawdown': float(row[19] or 0.0),
                'mode_switches': int(row[20] or 0),
                'created_at': _format_timestamp(row[21])
            })
        return items
    except Exception as e:
        print(f"Error listing backtest runs: {e}")
        return []
    finally:
        cursor.close()
        conn.close()
