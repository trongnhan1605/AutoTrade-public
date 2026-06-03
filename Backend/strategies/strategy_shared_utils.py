from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional


ORDER_NOTIONAL_USD = 1000.0
START_DATE = '2025-01-01'
END_DATE = '2025-12-31'
SYMBOL = 'BTCUSDT'
PROVIDER = 'binance'


def _to_float(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _to_dt(value: Any) -> Optional[datetime]:
    if isinstance(value, datetime):
        return value.replace(tzinfo=None)
    if isinstance(value, str):
        text = value.strip().replace('Z', '+00:00')
        try:
            parsed = datetime.fromisoformat(text)
            return parsed.replace(tzinfo=None)
        except ValueError:
            return None
    return None


def _max_drawdown(equity_curve: List[float]) -> float:
    if not equity_curve:
        return 0.0
    peak = equity_curve[0]
    max_dd = 0.0
    for value in equity_curve:
        if value > peak:
            peak = value
        drawdown = peak - value
        if drawdown > max_dd:
            max_dd = drawdown
    return max_dd


def _build_performance_breakdown(trades: List[Dict[str, Any]]) -> Dict[str, Any]:
    total_trades = len(trades)
    wins = [trade for trade in trades if _to_float(trade.get('net_pnl')) > 0]
    losses = [trade for trade in trades if _to_float(trade.get('net_pnl')) < 0]
    gross_profit = sum(_to_float(trade.get('net_pnl')) for trade in wins)
    gross_loss = abs(sum(_to_float(trade.get('net_pnl')) for trade in losses))
    net_profit = gross_profit - gross_loss
    win_rate = (len(wins) / total_trades * 100.0) if total_trades else 0.0
    profit_factor = (gross_profit / gross_loss) if gross_loss > 0 else (gross_profit if gross_profit > 0 else 0.0)
    avg_net_pnl = (net_profit / total_trades) if total_trades else 0.0
    return {
        'total_trades': total_trades,
        'wins': len(wins),
        'losses': len(losses),
        'win_rate': round(win_rate, 4),
        'gross_profit': round(gross_profit, 4),
        'gross_loss': round(gross_loss, 4),
        'net_profit': round(net_profit, 4),
        'profit_factor': round(profit_factor, 4),
        'avg_net_pnl': round(avg_net_pnl, 4),
    }


def _collect_15m_window(
    intrabar_candles: List[Dict[str, Any]],
    intrabar_times: List[Optional[datetime]],
    intrabar_ptr: int,
    next_candle_time: Optional[datetime],
) -> Dict[str, Any]:
    window_subcandles: List[Dict[str, Any]] = []
    while intrabar_ptr < len(intrabar_candles):
        sub_time = intrabar_times[intrabar_ptr]
        if sub_time is None:
            intrabar_ptr += 1
            continue
        if next_candle_time is not None and sub_time < next_candle_time:
            window_subcandles.append(intrabar_candles[intrabar_ptr])
            intrabar_ptr += 1
            continue
        break
    return {
        'window_subcandles': window_subcandles,
        'intrabar_ptr': intrabar_ptr,
    }
