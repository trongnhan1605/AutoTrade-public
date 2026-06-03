"""Compatibility repository backed by normalized MARKET_CANDLES."""
from datetime import datetime
from typing import Dict, List, Optional, Tuple

from DB import canonical_market_symbol
from models.entities import Candle
from repositories.base_repository import BaseRepository
from repositories.market_candle_repository import DEFAULT_MARKET_TYPE


class CandleRepository(BaseRepository):
    """Candle repository using MARKET_CANDLES as the only active store."""

    def __init__(self, provider: str = 'binance', symbol: str = 'BTCUSDT', market_type: str = DEFAULT_MARKET_TYPE):
        self.provider = str(provider or 'binance').lower()
        self.symbol = canonical_market_symbol(symbol)
        self.market_type = str(market_type or DEFAULT_MARKET_TYPE).lower()
        self.table_name = 'MARKET_CANDLES'
        super().__init__(self.table_name)

    @staticmethod
    def _row_to_candle_dict(row: Dict) -> Dict:
        return {
            'Open_time': row.get('Open_time', row.get('open_time')),
            'Open_price': row.get('Open_price', row.get('open_price')),
            'High_price': row.get('High_price', row.get('high_price')),
            'Low_price': row.get('Low_price', row.get('low_price')),
            'Close_price': row.get('Close_price', row.get('close_price')),
            'Volume': row.get('Volume', row.get('volume')),
            'Close_time': row.get('Close_time', row.get('close_time')),
            'Quote_asset_vol': row.get('Quote_asset_vol', row.get('quote_volume')),
            'Number_of_trades': row.get('Number_of_trades', row.get('number_of_trades')),
            'Taker_buy_base_asset_vol': row.get('Taker_buy_base_asset_vol', row.get('taker_buy_base_volume')),
            'Taker_buy_quote_asset_vol': row.get('Taker_buy_quote_asset_vol', row.get('taker_buy_quote_volume')),
            'Avg_price': row.get('Avg_price', row.get('avg_price')),
            'Symbol': row.get('Symbol', row.get('symbol', 'BTCUSDT')),
            'Interval': row.get('Interval', row.get('interval', '1h')),
            'IsPeak': row.get('IsPeak', row.get('is_peak')),
            'IsBottom': row.get('IsBottom', row.get('is_bottom')),
            'IsSH': row.get('IsSH', row.get('is_sh')),
            'IsSL': row.get('IsSL', row.get('is_sl')),
        }

    def get_chart_data(
        self,
        symbol: str,
        interval: str,
        start_date: Optional[datetime] = None,
        end_date: Optional[datetime] = None,
        limit: Optional[int] = None,
        include_flags: bool = True,
    ) -> List[Candle]:
        query = """
        SELECT
            [open_time] AS [Open_time],
            [open_price] AS [Open_price],
            [high_price] AS [High_price],
            [low_price] AS [Low_price],
            [close_price] AS [Close_price],
            [volume] AS [Volume],
            [close_time] AS [Close_time],
            [quote_volume] AS [Quote_asset_vol],
            [number_of_trades] AS [Number_of_trades],
            [taker_buy_base_volume] AS [Taker_buy_base_asset_vol],
            [taker_buy_quote_volume] AS [Taker_buy_quote_asset_vol],
            [avg_price] AS [Avg_price],
            [symbol] AS [Symbol],
            [interval] AS [Interval],
            [is_peak] AS [IsPeak],
            [is_bottom] AS [IsBottom],
            [is_sh] AS [IsSH],
            [is_sl] AS [IsSL]
        FROM [MARKET_CANDLES]
        WHERE [provider] = ? AND [symbol] = ? AND [market_type] = ? AND [interval] = ?
        """
        params: List[object] = [self.provider, canonical_market_symbol(symbol), self.market_type, interval]
        if start_date:
            query += " AND [open_time] >= ?"
            params.append(start_date)
        if end_date:
            query += " AND [open_time] <= ?"
            params.append(end_date)
        query += " ORDER BY [open_time] ASC"
        if limit:
            query = query.replace('SELECT', f'SELECT TOP {int(limit)}', 1)
        rows = self.db.execute_query(query, tuple(params))
        return [Candle.from_dict(self._row_to_candle_dict(row)) for row in rows]

    def get_latest_timestamp(self, interval: str, symbol: Optional[str] = None) -> Optional[datetime]:
        query = """
        SELECT MAX([open_time]) AS latest_time
        FROM [MARKET_CANDLES]
        WHERE [provider] = ? AND [symbol] = ? AND [market_type] = ? AND [interval] = ?
        """
        result = self.db.execute_query(query, (self.provider, canonical_market_symbol(symbol or self.symbol), self.market_type, interval))
        return result[0]['latest_time'] if result and result[0].get('latest_time') else None

    def get_earliest_timestamp(self, interval: Optional[str] = None, symbol: Optional[str] = None) -> Optional[datetime]:
        query = """
        SELECT MIN([open_time]) AS earliest_time
        FROM [MARKET_CANDLES]
        WHERE [provider] = ? AND [symbol] = ? AND [market_type] = ?
        """
        params: Tuple[object, ...] = (self.provider, canonical_market_symbol(symbol or self.symbol), self.market_type)
        if interval:
            query += " AND [interval] = ?"
            params = (*params, interval)
        result = self.db.execute_query(query, params)
        return result[0]['earliest_time'] if result and result[0].get('earliest_time') else None

    def get_last_extrema_times(self, interval: str, symbol: Optional[str] = None) -> Dict[str, Optional[datetime]]:
        flag_map = {
            'peak': 'is_peak',
            'bottom': 'is_bottom',
            'sh': 'is_sh',
            'sl': 'is_sl',
        }
        result = {}
        for key, flag_col in flag_map.items():
            query = f"""
            SELECT TOP 1 [open_time]
            FROM [MARKET_CANDLES]
            WHERE [{flag_col}] = 1
              AND [provider] = ?
              AND [symbol] = ?
              AND [market_type] = ?
              AND [interval] = ?
            ORDER BY [open_time] DESC
            """
            rows = self.db.execute_query(query, (self.provider, canonical_market_symbol(symbol or self.symbol), self.market_type, interval))
            result[f'last_{key}'] = rows[0]['open_time'] if rows else None
        times = [value for value in result.values() if value]
        result['last_flag'] = max(times) if times else None
        return result

    def save_candles(self, candles: Optional[List[Candle]] = None, table_name: Optional[str] = None) -> bool:
        del table_name
        if not candles:
            return True
        rows = []
        for candle in candles:
            high_price = candle.high_price
            low_price = candle.low_price
            rows.append((
                self.provider,
                canonical_market_symbol(candle.symbol),
                canonical_market_symbol(candle.symbol),
                self.market_type,
                candle.interval,
                candle.open_time,
                candle.close_time,
                candle.open_price,
                high_price,
                low_price,
                candle.close_price,
                candle.volume,
                candle.quote_asset_vol,
                candle.number_of_trades,
                candle.taker_buy_base_asset_vol,
                candle.taker_buy_quote_asset_vol,
                candle.avg_price or ((high_price + low_price) / 2),
            ))
        query = """
        MERGE [MARKET_CANDLES] AS target
        USING (
            SELECT ? AS [provider], ? AS [symbol], ? AS [source_symbol], ? AS [market_type], ? AS [interval],
                   ? AS [open_time], ? AS [close_time], ? AS [open_price], ? AS [high_price],
                   ? AS [low_price], ? AS [close_price], ? AS [volume], ? AS [quote_volume],
                   ? AS [number_of_trades], ? AS [taker_buy_base_volume],
                   ? AS [taker_buy_quote_volume], ? AS [avg_price]
        ) AS src
            ON target.[provider] = src.[provider]
           AND target.[symbol] = src.[symbol]
           AND target.[market_type] = src.[market_type]
           AND target.[interval] = src.[interval]
           AND target.[open_time] = src.[open_time]
        WHEN MATCHED THEN
            UPDATE SET
                [source_symbol] = src.[source_symbol],
                [market_type] = src.[market_type],
                [close_time] = src.[close_time],
                [open_price] = src.[open_price],
                [high_price] = src.[high_price],
                [low_price] = src.[low_price],
                [close_price] = src.[close_price],
                [volume] = src.[volume],
                [quote_volume] = src.[quote_volume],
                [number_of_trades] = src.[number_of_trades],
                [taker_buy_base_volume] = src.[taker_buy_base_volume],
                [taker_buy_quote_volume] = src.[taker_buy_quote_volume],
                [avg_price] = src.[avg_price],
                [updated_at] = SYSUTCDATETIME()
        WHEN NOT MATCHED THEN
            INSERT (
                [provider], [symbol], [source_symbol], [market_type], [interval], [open_time], [close_time],
                [open_price], [high_price], [low_price], [close_price], [volume],
                [quote_volume], [number_of_trades], [taker_buy_base_volume],
                [taker_buy_quote_volume], [avg_price]
            )
            VALUES (
                src.[provider], src.[symbol], src.[source_symbol], src.[market_type], src.[interval], src.[open_time], src.[close_time],
                src.[open_price], src.[high_price], src.[low_price], src.[close_price], src.[volume],
                src.[quote_volume], src.[number_of_trades], src.[taker_buy_base_volume],
                src.[taker_buy_quote_volume], src.[avg_price]
            );
        """
        return self.db.execute_write_batch(query, rows)

    def update_extrema_flags(
        self,
        peaks_indices: List[int],
        bottoms_indices: List[int],
        sh_indices: List[int],
        sl_indices: List[int],
        candles: List[Candle],
        interval: str,
    ) -> bool:
        updates = [
            ('is_peak', peaks_indices),
            ('is_bottom', bottoms_indices),
            ('is_sh', sh_indices),
            ('is_sl', sl_indices),
        ]
        ok = True
        for flag_col, indices in updates:
            timestamps = [candles[idx].open_time for idx in indices if 0 <= idx < len(candles)]
            ok = self._update_flag_batch(flag_col, timestamps, interval) and ok
        return ok

    def _update_flag_batch(self, flag_col: str, timestamps: List[datetime], interval: str) -> bool:
        if not timestamps:
            return True
        query = f"""
        UPDATE [MARKET_CANDLES]
        SET [{flag_col}] = 1
        WHERE [provider] = ? AND [symbol] = ? AND [market_type] = ? AND [open_time] = ? AND [interval] = ?
        """
        params_list = [(self.provider, self.symbol, self.market_type, ts, interval) for ts in timestamps]
        return self.db.execute_write_batch(query, params_list)

    def count_by_interval(self, interval: str, symbol: Optional[str] = None) -> int:
        query = """
        SELECT COUNT(*) AS cnt
        FROM [MARKET_CANDLES]
        WHERE [provider] = ? AND [symbol] = ? AND [market_type] = ? AND [interval] = ?
        """
        rows = self.db.execute_query(query, (self.provider, canonical_market_symbol(symbol or self.symbol), self.market_type, interval))
        return rows[0]['cnt'] if rows else 0
