from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from pathlib import Path
import sys
from typing import Any, Dict, Iterable, List

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from backtesting.engine import _max_drawdown, _to_float
from strategies import shsl_1h_barrier_breakout_trailing_v1_base_2p4_sell_only_gap_filter as sell_filter
from strategies import shsl_1h_barrier_breakout_trailing_v1_base_2p6_buy_only_gap_filter as buy_filter


STRATEGY_NAME = 'SHSL_1H_Gap_Filter_Combo_V1'
REPORT_PREFIX = 'shsl_1h_gap_filter_combo_v1'
PROVIDER = 'binance'
SYMBOL = 'BTCUSDT'
SIGNAL_INTERVAL = '1h'
EXECUTION_INTERVAL = '5m'
START_DATE = '2019-01-01'
END_DATE = '2026-04-28'
BASE_RATIO = 0.024
TP_R_MULTIPLE = 3.0
ROUND_TRIP_FEE_BPS = sell_filter.ROUND_TRIP_FEE_BPS


def _trade_time(trade: Dict[str, Any]) -> str:
    return str(trade.get('entry_time') or trade.get('created_time') or trade.get('signal_time') or '')


def _summarize_trades(trades: List[Dict[str, Any]]) -> Dict[str, Any]:
    pnls = [_to_float(trade.get('net_pnl')) for trade in trades]
    wins = [value for value in pnls if value > 0]
    losses = [value for value in pnls if value < 0]
    equity = [0.0]
    for value in pnls:
        equity.append(equity[-1] + value)
    gross_profit = sum(wins)
    gross_loss = sum(losses)
    return {
        'strategy': STRATEGY_NAME,
        'total_trades': len(trades),
        'win_rate': round((len(wins) / len(trades)) * 100, 2) if trades else 0.0,
        'net_profit': round(sum(pnls), 4),
        'gross_profit': round(gross_profit, 4),
        'gross_loss': round(gross_loss, 4),
        'profit_factor': round(gross_profit / abs(gross_loss), 4) if gross_loss < 0 else 0.0,
        'max_drawdown': round(_max_drawdown(equity), 4),
        'avg_net_pnl': round(sum(pnls) / len(pnls), 4) if pnls else 0.0,
        'buy_trades': sum(1 for trade in trades if str(trade.get('side') or '').upper() == 'BUY'),
        'sell_trades': sum(1 for trade in trades if str(trade.get('side') or '').upper() == 'SELL'),
    }


def _yearly_breakdown(trades: Iterable[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    grouped: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for trade in trades:
        raw = _trade_time(trade)
        try:
            year = str(datetime.fromisoformat(raw.replace('Z', '')).year)
        except ValueError:
            year = 'unknown'
        grouped[year].append(trade)
    return {year: _summarize_trades(items) for year, items in sorted(grouped.items())}


def run_strategy(
    *,
    start_date: str = START_DATE,
    end_date: str = END_DATE,
    provider: str = PROVIDER,
    base_ratio: float = BASE_RATIO,
    tp_r_multiple: float = TP_R_MULTIPLE,
    keep_events: bool = False,
) -> Dict[str, Any]:
    buy_result = buy_filter.run_strategy(
        start_date=start_date,
        end_date=end_date,
        provider=provider,
        base_ratio=base_ratio,
        tp_r_multiple=tp_r_multiple,
        keep_events=keep_events,
    )
    sell_result = sell_filter.run_strategy(
        start_date=start_date,
        end_date=end_date,
        provider=provider,
        base_ratio=base_ratio,
        tp_r_multiple=tp_r_multiple,
        keep_events=keep_events,
    )
    trades = []
    for source, result in [('BUY_FILTER', buy_result), ('SELL_FILTER', sell_result)]:
        for trade in result.get('trades') or []:
            next_trade = dict(trade)
            next_trade['combo_leg'] = source
            next_trade['strategy'] = STRATEGY_NAME
            trades.append(next_trade)
    trades.sort(key=_trade_time)
    summary = _summarize_trades(trades)
    return {
        'strategy': STRATEGY_NAME,
        'strategy_name': STRATEGY_NAME,
        'provider': provider,
        'symbol': SYMBOL,
        'summary': summary,
        'metrics': summary,
        'trades': trades,
        'yearly_breakdown': _yearly_breakdown(trades),
        'meta': {
            'provider': provider,
            'symbol': SYMBOL,
            'requested_start_date': start_date,
            'requested_end_date': end_date,
            'signal_interval': SIGNAL_INTERVAL,
            'execution_interval': EXECUTION_INTERVAL,
            'base_ratio': base_ratio,
            'tp_r_multiple': tp_r_multiple,
            'strategy_adapter': 'Combo of BUY-only and SELL-only SHSL 1H gap filter profiles',
            'fill_assumption': 'Each leg uses its original 1h close confirmation and 5m execution assumptions; combined PnL is a research portfolio view.',
            'profile': 'buy_sell_gap_filter_combo_v1',
        },
    }
