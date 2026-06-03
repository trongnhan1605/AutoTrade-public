from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from DB import DEFAULT_MARKET_TYPE, canonical_market_symbol, get_chart_data
from repositories.market_indicator_repository import MarketIndicatorRepository


def _to_float(value) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number else None


def _parse_timestamp(value):
    if isinstance(value, datetime):
        return value
    if not value:
        return None
    text = str(value)
    try:
        return datetime.fromisoformat(text.replace('Z', '+00:00')).replace(tzinfo=None)
    except ValueError:
        return None


class MarketIndicatorService:
    def __init__(self, repository: Optional[MarketIndicatorRepository] = None):
        self.repository = repository or MarketIndicatorRepository()

    @staticmethod
    def compute_ema(values: List[float], length: int) -> List[Optional[float]]:
        alpha = 2 / (length + 1)
        ema = None
        result = []
        for value in values:
            if value is None:
                result.append(None)
                continue
            ema = value if ema is None else ema + alpha * (value - ema)
            result.append(ema)
        return result

    @staticmethod
    def compute_rsi(values: List[float], length: int = 24) -> List[Optional[float]]:
        result: List[Optional[float]] = [None] * len(values)
        if len(values) <= length:
            return result
        gain_sum = 0.0
        loss_sum = 0.0
        for index in range(1, length + 1):
            delta = values[index] - values[index - 1]
            gain_sum += max(delta, 0)
            loss_sum += max(-delta, 0)
        avg_gain = gain_sum / length
        avg_loss = loss_sum / length
        result[length] = 100 if avg_loss == 0 else 100 - (100 / (1 + (avg_gain / avg_loss)))
        for index in range(length + 1, len(values)):
            delta = values[index] - values[index - 1]
            gain = max(delta, 0)
            loss = max(-delta, 0)
            avg_gain = ((avg_gain * (length - 1)) + gain) / length
            avg_loss = ((avg_loss * (length - 1)) + loss) / length
            result[index] = 100 if avg_loss == 0 else 100 - (100 / (1 + (avg_gain / avg_loss)))
        return result

    def compute_rows(self, candles: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        closes = [_to_float(candle.get('Close_price')) for candle in candles]
        ema51 = self.compute_ema(closes, 51)
        ema89 = self.compute_ema(closes, 89)
        ema200 = self.compute_ema(closes, 200)
        rsi24 = self.compute_rsi(closes, 24)
        dif = [
            None if fast is None or slow is None else fast - slow
            for fast, slow in zip(ema89, ema200)
        ]
        dea = self.compute_ema(dif, 51)
        macd = [
            None if d is None or e is None else (d - e) * 2
            for d, e in zip(dif, dea)
        ]
        rows = []
        for index, candle in enumerate(candles):
            open_time = _parse_timestamp(candle.get('timestamp'))
            if open_time is None:
                continue
            rows.append({
                'open_time': open_time,
                'ema_51': ema51[index],
                'ema_89': ema89[index],
                'ema_200': ema200[index],
                'rsi_24': rsi24[index],
                'macd_dif': dif[index],
                'macd_dea': dea[index],
                'macd': macd[index],
            })
        return rows

    def compute_and_store(
        self,
        *,
        provider: str,
        symbol: str,
        interval: str,
        market_type: str = DEFAULT_MARKET_TYPE,
    ) -> int:
        candles = get_chart_data(
            symbol=symbol,
            interval=interval,
            provider=provider,
            market_type=market_type,
            include_flags=False,
        )
        rows = self.compute_rows(candles)
        return self.repository.upsert_many(
            provider=provider,
            symbol=canonical_market_symbol(symbol),
            interval=interval,
            market_type=market_type,
            rows=rows,
        )

    def get_or_compute_for_range(
        self,
        *,
        provider: str,
        symbol: str,
        interval: str,
        start_date=None,
        end_date=None,
        limit=None,
        market_type: str = DEFAULT_MARKET_TYPE,
        expected_count: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        saved = self.repository.list_for_range(
            provider=provider,
            symbol=symbol,
            interval=interval,
            start_date=start_date,
            end_date=end_date,
            limit=limit,
            market_type=market_type,
        )
        if saved and (expected_count is None or len(saved) >= expected_count):
            return saved
        self.compute_and_store(provider=provider, symbol=symbol, interval=interval, market_type=market_type)
        return self.repository.list_for_range(
            provider=provider,
            symbol=symbol,
            interval=interval,
            start_date=start_date,
            end_date=end_date,
            limit=limit,
            market_type=market_type,
        )
