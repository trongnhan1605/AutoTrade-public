from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from DB import get_chart_data
from backtesting.engine import _max_drawdown, _to_dt, _to_float, ordered_price_points
from strategies.technical_indicators import _ema_series
from strategies.strategy_shared_utils import ORDER_NOTIONAL_USD, PROVIDER


STRATEGY_NAME = 'MACD_DIF_4H_Contrarian_Trailing_V1'
REPORT_PREFIX = 'macd_dif_4h_contrarian_trailing_v1'
SYMBOL = 'BTCUSDT'
SIGNAL_INTERVAL = '4h'
EXECUTION_INTERVAL = '5m'
MACD_SIGNAL = 51
DIF_EMA_FAST = 89
DIF_EMA_SLOW = 200
STOP_RATIO = 0.05
TP_R_MULTIPLE = 3.0
ROUND_TRIP_FEE_BPS = 10.0


def _between(value: float, start: float, end: float) -> bool:
    return min(start, end) <= value <= max(start, end)


def _iso(value: Optional[datetime]) -> Optional[str]:
    return value.isoformat() if isinstance(value, datetime) else None


def _side_signal(dif: List[float], idx: int) -> Optional[str]:
    if idx < 4:
        return None

    d4, d3, d2, d1, d0 = dif[idx - 4], dif[idx - 3], dif[idx - 2], dif[idx - 1], dif[idx]
    if d0 > 0 and d4 < d3 < d2 and d2 > d1 > d0:
        return 'SELL'
    if d0 < 0 and d4 > d3 > d2 and d2 < d1 < d0:
        return 'BUY'
    return None


def _make_position(
    side: str,
    entry_idx: int,
    entry_time: datetime,
    entry_price: float,
    order_notional_usd: float,
) -> Dict[str, Any]:
    quantity = order_notional_usd / max(entry_price, 1e-9)
    if side == 'BUY':
        stop_price = entry_price * (1.0 - STOP_RATIO)
        take_profit_price = entry_price * (1.0 + STOP_RATIO * TP_R_MULTIPLE)
    else:
        stop_price = entry_price * (1.0 + STOP_RATIO)
        take_profit_price = entry_price * (1.0 - STOP_RATIO * TP_R_MULTIPLE)
    return {
        'side': side,
        'order_type': 'MACD_DIF_4H_CLOSE_MARKET',
        'entry_idx': entry_idx,
        'entry_time': _iso(entry_time),
        'entry_price': entry_price,
        'stop_price': stop_price,
        'take_profit_price': take_profit_price,
        'quantity': quantity,
        'risk_per_unit': abs(entry_price - stop_price),
        'risk_usd': abs(entry_price - stop_price) * quantity,
        'trail_step_count': 0,
        'trailing_adjustments': 0,
    }


def _stop_exit_reason(position: Dict[str, Any]) -> str:
    return 'TRAILING_STOP' if int(position.get('trail_step_count', 0)) > 0 else 'STOP_LOSS'


def _apply_trailing(
    position: Dict[str, Any],
    favorable_price: float,
    round_trip_fee_rate: float,
) -> int:
    entry_price = position['entry_price']
    risk_per_unit = position['risk_per_unit']
    current_steps = int(position.get('trail_step_count', 0))

    if position['side'] == 'BUY':
        favorable_r = (favorable_price - entry_price) / max(risk_per_unit, 1e-9)
    else:
        favorable_r = (entry_price - favorable_price) / max(risk_per_unit, 1e-9)

    reached_steps = int(favorable_r) if favorable_r >= 1.0 else 0
    if reached_steps <= current_steps:
        return 0

    if position['side'] == 'BUY':
        if reached_steps == 1:
            position['stop_price'] = entry_price * (1.0 + round_trip_fee_rate)
        else:
            position['stop_price'] = entry_price + ((reached_steps - 1) * risk_per_unit)
    else:
        if reached_steps == 1:
            position['stop_price'] = entry_price * (1.0 - round_trip_fee_rate)
        else:
            position['stop_price'] = entry_price - ((reached_steps - 1) * risk_per_unit)

    applied = reached_steps - current_steps
    position['trail_step_count'] = reached_steps
    position['trailing_adjustments'] = int(position.get('trailing_adjustments', 0)) + applied
    return applied


def _process_segment(
    position: Dict[str, Any],
    start: float,
    end: float,
    round_trip_fee_rate: float,
) -> Optional[Dict[str, Any]]:
    if start == end:
        return None

    moving_up = end > start
    if position['side'] == 'BUY':
        if moving_up:
            _apply_trailing(position, end, round_trip_fee_rate)
            if end >= position['take_profit_price']:
                return {'exit_price': position['take_profit_price'], 'exit_reason': 'TAKE_PROFIT'}
            return None
        if _between(position['stop_price'], start, end):
            return {'exit_price': position['stop_price'], 'exit_reason': _stop_exit_reason(position)}
        return None

    if not moving_up:
        _apply_trailing(position, end, round_trip_fee_rate)
        if end <= position['take_profit_price']:
            return {'exit_price': position['take_profit_price'], 'exit_reason': 'TAKE_PROFIT'}
        return None
    if _between(position['stop_price'], start, end):
        return {'exit_price': position['stop_price'], 'exit_reason': _stop_exit_reason(position)}
    return None


def _close_trade(
    position: Dict[str, Any],
    exit_idx: int,
    exit_time: datetime,
    exit_price: float,
    exit_reason: str,
    fee_rate_per_side: float,
) -> Dict[str, Any]:
    quantity = position['quantity']
    if position['side'] == 'BUY':
        gross_pnl = (exit_price - position['entry_price']) * quantity
    else:
        gross_pnl = (position['entry_price'] - exit_price) * quantity
    fees = (position['entry_price'] + exit_price) * quantity * fee_rate_per_side
    net_pnl = gross_pnl - fees
    return {
        'strategy': STRATEGY_NAME,
        'side': position['side'],
        'order_type': position['order_type'],
        'entry_time': position['entry_time'],
        'entry_index': position['entry_idx'],
        'entry_price': round(position['entry_price'], 4),
        'stop_price': round(position['stop_price'], 4),
        'take_profit_price': round(position['take_profit_price'], 4),
        'exit_time': _iso(exit_time),
        'exit_index': exit_idx,
        'exit_price': round(exit_price, 4),
        'exit_reason': exit_reason,
        'gross_pnl': round(gross_pnl, 4),
        'net_pnl': round(net_pnl, 4),
        'pnl_usd': round(net_pnl, 4),
        'pnl': round(net_pnl, 4),
        'r_multiple': round(net_pnl / position['risk_usd'], 4) if position['risk_usd'] else 0.0,
        'meta': {
            'trail_step_count': position.get('trail_step_count', 0),
            'trailing_adjustments': position.get('trailing_adjustments', 0),
            'stop_ratio': STOP_RATIO,
            'tp_r_multiple': TP_R_MULTIPLE,
        },
    }


def run_backtest(
    candles_4h: List[Dict[str, Any]],
    candles_5m: List[Dict[str, Any]],
    *,
    order_notional_usd: float = ORDER_NOTIONAL_USD,
    round_trip_fee_bps: float = ROUND_TRIP_FEE_BPS,
    macd_signal_period: int = MACD_SIGNAL,
    dif_ema_fast: int = DIF_EMA_FAST,
    dif_ema_slow: int = DIF_EMA_SLOW,
) -> Dict[str, Any]:
    signal_candles = sorted(candles_4h, key=lambda item: _to_dt(item.get('timestamp')) or datetime.min)
    execution_candles = sorted(candles_5m, key=lambda item: _to_dt(item.get('timestamp')) or datetime.min)
    closes = [_to_float(item.get('Close_price')) for item in signal_candles]
    ema_fast = _ema_series(closes, dif_ema_fast)
    ema_slow = _ema_series(closes, dif_ema_slow)
    dif = [fast - slow for fast, slow in zip(ema_fast, ema_slow)]
    dea = _ema_series(dif, macd_signal_period)
    times = [_to_dt(item.get('timestamp')) for item in signal_candles]

    signals: List[Dict[str, Any]] = []
    warmup = dif_ema_slow + macd_signal_period
    for idx in range(warmup, len(signal_candles) - 1):
        side = _side_signal(dif, idx)
        signal_time = times[idx + 1]
        if side is None or signal_time is None:
            continue
        signals.append({
            'signal_idx': idx,
            'time': signal_time,
            'side': side,
            'entry_price': _to_float(signal_candles[idx + 1].get('Open_price')),
            'dif': dif[idx],
            'dea': dea[idx],
            'dif_window': [round(dif[pos], 6) for pos in range(idx - 4, idx + 1)],
        })

    fee_rate_per_side = round_trip_fee_bps / 20000.0
    round_trip_fee_rate = round_trip_fee_bps / 10000.0
    signal_ptr = 0
    open_position: Optional[Dict[str, Any]] = None
    closed_trades: List[Dict[str, Any]] = []
    signal_markers: List[Dict[str, Any]] = []
    equity_curve = [0.0]
    cumulative_pnl = 0.0
    skipped_signals_open_position = 0

    for candle_idx, candle in enumerate(execution_candles):
        candle_time = _to_dt(candle.get('timestamp'))
        if candle_time is None:
            continue

        while signal_ptr < len(signals) and signals[signal_ptr]['time'] <= candle_time:
            signal = signals[signal_ptr]
            signal_ptr += 1
            if open_position is not None:
                skipped_signals_open_position += 1
                continue
            open_position = _make_position(
                signal['side'],
                signal['signal_idx'],
                signal['time'],
                signal['entry_price'],
                order_notional_usd,
            )
            signal_markers.append({
                'time': _iso(signal['time']),
                'marker_type': 'SIG',
                'side': signal['side'],
                'price': signal['entry_price'],
                'decision_idx': signal['signal_idx'],
                'label': 'MARKET_CLOSE',
                'dif': round(signal['dif'], 6),
                'dea': round(signal['dea'], 6),
                'dif_window': signal['dif_window'],
            })

        if open_position is None:
            continue

        points = ordered_price_points(candle)
        for segment_idx in range(len(points) - 1):
            exit_hit = _process_segment(open_position, points[segment_idx], points[segment_idx + 1], round_trip_fee_rate)
            if exit_hit is None:
                continue
            trade = _close_trade(
                open_position,
                candle_idx,
                candle_time,
                exit_hit['exit_price'],
                exit_hit['exit_reason'],
                fee_rate_per_side,
            )
            closed_trades.append(trade)
            cumulative_pnl += _to_float(trade.get('net_pnl'))
            equity_curve.append(cumulative_pnl)
            open_position = None
            break

    if open_position is not None and execution_candles:
        last_idx = len(execution_candles) - 1
        last_time = _to_dt(execution_candles[-1].get('timestamp')) or datetime.min
        last_close = _to_float(execution_candles[-1].get('Close_price'))
        trade = _close_trade(open_position, last_idx, last_time, last_close, 'FINAL_CLOSE', fee_rate_per_side)
        closed_trades.append(trade)
        cumulative_pnl += _to_float(trade.get('net_pnl'))
        equity_curve.append(cumulative_pnl)

    wins = [trade for trade in closed_trades if _to_float(trade.get('net_pnl')) > 0]
    losses = [trade for trade in closed_trades if _to_float(trade.get('net_pnl')) < 0]
    gross_profit = sum(_to_float(trade.get('net_pnl')) for trade in wins)
    gross_loss = abs(sum(_to_float(trade.get('net_pnl')) for trade in losses))
    total_trades = len(closed_trades)
    summary = {
        'strategy': STRATEGY_NAME,
        'total_trades': total_trades,
        'win_trades': len(wins),
        'loss_trades': len(losses),
        'win_rate': round((len(wins) / total_trades * 100.0) if total_trades else 0.0, 4),
        'gross_profit': round(gross_profit, 4),
        'gross_loss': round(gross_loss, 4),
        'net_profit': round(gross_profit - gross_loss, 4),
        'profit_factor': round((gross_profit / gross_loss) if gross_loss > 0 else (gross_profit if gross_profit > 0 else 0.0), 4),
        'avg_net_pnl': round(((gross_profit - gross_loss) / total_trades) if total_trades else 0.0, 4),
        'max_drawdown': round(_max_drawdown(equity_curve), 4),
        'signal_interval': SIGNAL_INTERVAL,
        'execution_interval': EXECUTION_INTERVAL,
        'ema_fast_for_dif': dif_ema_fast,
        'ema_slow_for_dif': dif_ema_slow,
        'macd_signal_period': macd_signal_period,
        'macd_warmup_bars': warmup,
        'stop_ratio': STOP_RATIO,
        'tp_r_multiple': TP_R_MULTIPLE,
        'round_trip_fee_bps': round_trip_fee_bps,
        'fee_bps_per_side': round_trip_fee_bps / 2.0,
        'order_notional_usd': order_notional_usd,
        'raw_signals': len(signals),
        'skipped_signals_open_position': skipped_signals_open_position,
    }
    return {
        'strategy_name': STRATEGY_NAME,
        'summary': summary,
        'trades': closed_trades,
        'signal_markers': signal_markers,
        'meta': {
            'provider': PROVIDER,
            'symbol': SYMBOL,
            'entry_rule': 'After 4h candle i closes, enter market at the open price of the next 4h candle when DIF curvature condition matches.',
            'dif_definition': f'DIF = EMA{dif_ema_fast}(close) - EMA{dif_ema_slow}(close); DEA = EMA{macd_signal_period}(DIF) is calculated for strict MACD warmup but not used for entry.',
            'warmup_rule': f'Signals start only after EMA{dif_ema_slow} + DEA{macd_signal_period} = {warmup} completed 4h bars to avoid early seeded MACD values.',
            'sell_rule': 'DIF(i)>0 and DIF(i-4)<DIF(i-3)<DIF(i-2)>DIF(i-1)>DIF(i).',
            'buy_rule': 'DIF(i)<0 and DIF(i-4)>DIF(i-3)>DIF(i-2)<DIF(i-1)<DIF(i).',
            'execution_rule': 'Entry is recorded at the next 4h open after signal close; exits/trailing are simulated on 5m candles from that time using green open-low-high-close and red open-high-low-close.',
        },
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description='Run MACD DIF 4H contrarian trailing backtest.')
    parser.add_argument('--start-date', default='2019-01-01')
    parser.add_argument('--end-date', default='2026-12-31')
    parser.add_argument('--provider', default=PROVIDER)
    parser.add_argument('--macd-signal', type=int, default=MACD_SIGNAL)
    parser.add_argument('--dif-fast', type=int, default=DIF_EMA_FAST)
    parser.add_argument('--dif-slow', type=int, default=DIF_EMA_SLOW)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    candles_4h = get_chart_data(SYMBOL, SIGNAL_INTERVAL, args.start_date, args.end_date, args.provider, include_flags=False)
    candles_5m = get_chart_data(SYMBOL, EXECUTION_INTERVAL, args.start_date, args.end_date, args.provider, include_flags=False)
    if not candles_4h or not candles_5m:
        raise SystemExit('Missing 4h or 5m candles.')

    result = run_backtest(
        candles_4h,
        candles_5m,
        macd_signal_period=args.macd_signal,
        dif_ema_fast=args.dif_fast,
        dif_ema_slow=args.dif_slow,
    )
    result['meta'].update({
        'requested_start_date': args.start_date,
        'requested_end_date': args.end_date,
        'actual_4h_start': candles_4h[0].get('timestamp'),
        'actual_4h_end': candles_4h[-1].get('timestamp'),
        'actual_5m_start': candles_5m[0].get('timestamp'),
        'actual_5m_end': candles_5m[-1].get('timestamp'),
    })

    report_dir = BACKEND_DIR / 'strategies' / 'reports'
    report_dir.mkdir(parents=True, exist_ok=True)
    pnl_token = int(round(_to_float(result['summary']['net_profit'])))
    win_rate_token = f"{_to_float(result['summary']['win_rate']):.2f}".replace('.', '_')
    macd_token = f'macd_{args.macd_signal}_{args.dif_fast}_{args.dif_slow}'
    output_path = report_dir / f'{REPORT_PREFIX}_{macd_token}_5m_timeline_pnl_{pnl_token}_wr_{win_rate_token}.json'
    output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print('output=', output_path)
    print('summary=', json.dumps(result['summary'], ensure_ascii=False))


if __name__ == '__main__':
    main()
