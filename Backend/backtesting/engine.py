from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional, Protocol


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
            return datetime.fromisoformat(text).replace(tzinfo=None)
        except ValueError:
            return None
    return None


def _iso(value: Optional[datetime]) -> Optional[str]:
    return value.isoformat() if isinstance(value, datetime) else None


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


def ordered_price_points(candle: Dict[str, Any]) -> List[float]:
    open_price = _to_float(candle.get('Open_price'))
    high_price = _to_float(candle.get('High_price'))
    low_price = _to_float(candle.get('Low_price'))
    close_price = _to_float(candle.get('Close_price'))
    if close_price >= open_price:
        return [open_price, low_price, high_price, close_price]
    return [open_price, high_price, low_price, close_price]


def _between(value: float, start: float, end: float) -> bool:
    return min(start, end) <= value <= max(start, end)


class StrategyAdapter(Protocol):
    strategy_name: str

    def on_time(self, current_time: datetime, has_open_position: bool) -> List[Dict[str, Any]]:
        """Return order intents confirmed at or before current_time."""

    def summary(self) -> Dict[str, Any]:
        """Return strategy-specific counters."""


class TimelineBacktestEngine:
    """Execution-first backtest engine over a lower timeframe candle stream.

    The engine owns fills, exits, trailing, PnL, and event ordering. Strategy
    adapters only emit order intents after their signal candles are closed.
    """

    def __init__(
        self,
        strategy: StrategyAdapter,
        execution_candles: List[Dict[str, Any]],
        *,
        execution_interval: str = '5m',
        order_notional_usd: float = 1000.0,
        round_trip_fee_bps: float = 10.0,
        base_ratio: float = 0.02,
        tp_r_multiple: float = 3.0,
        trace_execution: str = 'active',
    ) -> None:
        self.strategy = strategy
        self.execution_interval = execution_interval
        self.candles = sorted(execution_candles, key=lambda item: _to_dt(item.get('timestamp')) or datetime.min)
        self.order_notional_usd = order_notional_usd
        self.round_trip_fee_bps = round_trip_fee_bps
        self.fee_rate_per_side = round_trip_fee_bps / 20000.0
        self.round_trip_fee_rate = round_trip_fee_bps / 10000.0
        self.base_ratio = base_ratio
        self.tp_r_multiple = tp_r_multiple
        self.trace_execution = trace_execution

        self.pending_orders: List[Dict[str, Any]] = []
        self.position: Optional[Dict[str, Any]] = None
        self.pending_history: List[Dict[str, Any]] = []
        self.trades: List[Dict[str, Any]] = []
        self.events: List[Dict[str, Any]] = []
        self.equity_curve = [0.0]
        self.cumulative_pnl = 0.0
        self.filled_orders = 0
        self.cancelled_orders = 0
        self.trailing_adjustments = 0

    def run(self) -> Dict[str, Any]:
        for candle_idx, candle in enumerate(self.candles):
            candle_time = _to_dt(candle.get('timestamp'))
            if candle_time is None:
                continue

            self._expire_pending(candle_time, 'CANCELLED_EXPIRED_BEFORE_EXECUTION')
            self._process_signals(candle_time)
            self._simulate_candle(candle_idx, candle, candle_time)

        self._finalize()
        return self._build_result()

    def _process_signals(self, current_time: datetime) -> None:
        intents = self.strategy.on_time(current_time, self.position is not None)
        self._append_strategy_events()
        for intent in intents:
            intent = dict(intent)
            intent.setdefault('status', 'PENDING')
            intent.setdefault('order_type', 'STRATEGY_LIMIT')
            intent.setdefault('execution_type', 'LIMIT')
            intent.setdefault('created_time', _iso(current_time))
            self._expire_pending(
                current_time,
                'CANCELLED_REPLACED_BY_SAME_SIDE_SIGNAL',
                force=True,
                side=intent.get('side'),
            )
            self.pending_orders.append(intent)
            self.pending_history.append(dict(intent))
            self.events.append({
                'time': intent.get('created_time'),
                'type': 'ORDER_PLACED',
                'side': intent.get('side'),
                'entry_price': round(_to_float(intent.get('entry_price')), 4),
                'signal_time': intent.get('signal_time'),
                'expires_at': intent.get('expires_at'),
            })

    def _append_strategy_events(self) -> None:
        drain = getattr(self.strategy, 'drain_events', None)
        if not callable(drain):
            return
        for event in drain():
            event = dict(event)
            event.setdefault('source', 'strategy')
            self.events.append(event)

    def _expire_pending(
        self,
        current_time: datetime,
        reason: str,
        *,
        force: bool = False,
        side: Optional[str] = None,
    ) -> None:
        if not self.pending_orders:
            return
        kept: List[Dict[str, Any]] = []
        for order in self.pending_orders:
            if side is not None and order.get('side') != side:
                kept.append(order)
                continue
            expires_at = _to_dt(order.get('expires_at'))
            if not force:
                if expires_at is None:
                    kept.append(order)
                    continue
                if current_time < expires_at:
                    kept.append(order)
                    continue
            cancelled = dict(order)
            cancelled['status'] = reason
            cancelled['cancelled_at_time'] = _iso(current_time)
            self.pending_history.append(cancelled)
            self.events.append({
                'time': _iso(current_time),
                'type': reason,
                'side': cancelled.get('side'),
                'entry_price': round(_to_float(cancelled.get('entry_price')), 4),
            })
            self.cancelled_orders += 1
        self.pending_orders = kept

    def _simulate_candle(self, candle_idx: int, candle: Dict[str, Any], candle_time: datetime) -> None:
        points = ordered_price_points(candle)
        active_before = bool(self.pending_orders) or self.position is not None
        event_count_before = len(self.events)
        pending_before = self._pending_state()
        position_before = self._position_state()
        if self.position is None:
            market_order = next(
                (order for order in self.pending_orders if order.get('execution_type') == 'MARKET'),
                None,
            )
            if market_order is not None:
                market_order['entry_price'] = points[0]
                self._refresh_market_order_levels(market_order)
                self._fill_pending(market_order, candle_idx, candle_time)
        for segment_idx in range(len(points) - 1):
            start = points[segment_idx]
            end = points[segment_idx + 1]

            if self.position is None:
                touched_order = self._first_touched_pending(start, end)
                if touched_order is not None:
                    entry_price = _to_float(touched_order.get('entry_price'))
                    if self._entry_filter_allows(touched_order, candle_idx, candle_time):
                        self._fill_pending(touched_order, candle_idx, candle_time)
                    else:
                        self._cancel_pending_order(
                            touched_order,
                            candle_time,
                            'CANCELLED_ENTRY_FILTER',
                        )
                    start = entry_price

            if self.position is not None:
                exit_hit = self._process_position_segment(start, end, candle_time)
                if exit_hit is not None:
                    self._close_position(candle_idx, candle_time, exit_hit['exit_price'], exit_hit['exit_reason'])
                    break
        self._trace_execution_candle(
            candle_idx,
            candle,
            candle_time,
            points,
            active_before,
            event_count_before,
            pending_before,
            position_before,
        )

    def _first_touched_pending(self, start: float, end: float) -> Optional[Dict[str, Any]]:
        touched = [
            order for order in self.pending_orders
            if order.get('execution_type') == 'LIMIT'
            and _between(_to_float(order.get('entry_price')), start, end)
        ]
        if not touched:
            return None
        if end >= start:
            return min(touched, key=lambda order: _to_float(order.get('entry_price')))
        return max(touched, key=lambda order: _to_float(order.get('entry_price')))

    def _entry_filter_allows(self, order: Dict[str, Any], candle_idx: int, fill_time: datetime) -> bool:
        hook = getattr(self.strategy, 'on_before_order_fill', None)
        if not callable(hook):
            return True
        decision = hook(dict(order), candle_idx, fill_time)
        if isinstance(decision, dict):
            allowed = bool(decision.get('allowed', True))
            if not allowed:
                self.events.append({
                    'time': _iso(fill_time),
                    'type': 'ENTRY_FILTER_REJECTED',
                    'side': order.get('side'),
                    'entry_price': round(_to_float(order.get('entry_price')), 4),
                    'reason': decision.get('reason'),
                    'filter': decision.get('filter'),
                })
            return allowed
        return bool(decision)

    def _cancel_pending_order(self, order: Dict[str, Any], current_time: datetime, reason: str) -> None:
        if order not in self.pending_orders:
            return
        cancelled = dict(order)
        cancelled['status'] = reason
        cancelled['cancelled_at_time'] = _iso(current_time)
        self.pending_history.append(cancelled)
        self.events.append({
            'time': _iso(current_time),
            'type': reason,
            'side': cancelled.get('side'),
            'entry_price': round(_to_float(cancelled.get('entry_price')), 4),
        })
        self.pending_orders = [pending for pending in self.pending_orders if pending is not order]
        self.cancelled_orders += 1

    def _refresh_market_order_levels(self, order: Dict[str, Any]) -> None:
        if order.get('execution_type') != 'MARKET':
            return
        entry_price = _to_float(order.get('entry_price'))
        base_ratio = _to_float(order.get('base_ratio')) or self.base_ratio
        tp_r_multiple = _to_float(order.get('tp_r_multiple')) or self.tp_r_multiple
        if order.get('side') == 'BUY':
            order['stop_price'] = entry_price * (1.0 - base_ratio)
            order['take_profit_price'] = entry_price * (1.0 + base_ratio * tp_r_multiple)
        else:
            order['stop_price'] = entry_price * (1.0 + base_ratio)
            order['take_profit_price'] = entry_price * (1.0 - base_ratio * tp_r_multiple)

    def _trace_execution_candle(
        self,
        candle_idx: int,
        candle: Dict[str, Any],
        candle_time: datetime,
        points: List[float],
        active_before: bool,
        event_count_before: int,
        pending_before: List[Dict[str, Any]],
        position_before: Optional[Dict[str, Any]],
    ) -> None:
        if self.trace_execution == 'none':
            return
        had_event = len(self.events) != event_count_before
        active_after = bool(self.pending_orders) or self.position is not None
        if self.trace_execution == 'active' and not (active_before or active_after or had_event):
            return
        self.events.append({
            'time': _iso(candle_time),
            'type': 'EXECUTION_CANDLE',
            'interval': self.execution_interval,
            'candle_idx': candle_idx,
            'open': round(_to_float(candle.get('Open_price')), 4),
            'high': round(_to_float(candle.get('High_price')), 4),
            'low': round(_to_float(candle.get('Low_price')), 4),
            'close': round(_to_float(candle.get('Close_price')), 4),
            'path': [round(value, 4) for value in points],
            'pending_before': pending_before,
            'position_before': position_before,
            'pending_after': self._pending_state(),
            'position_after': self._position_state(),
        })

    def _pending_state(self) -> List[Dict[str, Any]]:
        return [
            {
                'side': order.get('side'),
                'entry_price': round(_to_float(order.get('entry_price')), 4),
                'stop_price': round(_to_float(order.get('stop_price')), 4),
                'take_profit_price': round(_to_float(order.get('take_profit_price')), 4),
                'created_time': order.get('created_time'),
                'expires_at': order.get('expires_at'),
                'status': order.get('status', 'PENDING'),
            }
            for order in self.pending_orders
        ]

    def _position_state(self) -> Optional[Dict[str, Any]]:
        if self.position is None:
            return None
        return {
            'side': self.position.get('side'),
            'entry_time': self.position.get('entry_time'),
            'entry_price': round(_to_float(self.position.get('entry_price')), 4),
            'stop_price': round(_to_float(self.position.get('stop_price')), 4),
            'take_profit_price': round(_to_float(self.position.get('take_profit_price')), 4),
            'trail_step_count': int(self.position.get('trail_step_count', 0)),
            'trailing_adjustments': int(self.position.get('trailing_adjustments', 0)),
        }


    def _fill_pending(self, order: Dict[str, Any], candle_idx: int, fill_time: datetime) -> None:
        entry_price = _to_float(order.get('entry_price'))
        quantity = self.order_notional_usd / max(entry_price, 1e-9)
        if order.get('side') == 'BUY':
            risk_per_unit = entry_price - _to_float(order.get('stop_price'))
        else:
            risk_per_unit = _to_float(order.get('stop_price')) - entry_price

        self.position = {
            'side': order.get('side'),
            'order_type': order.get('order_type'),
            'triangle_id': order.get('triangle_id'),
            'triangle_type': order.get('triangle_type'),
            'triangle_lines': order.get('triangle_lines'),
            'breakout_direction': order.get('breakout_direction'),
            'retest_mode': order.get('retest_mode'),
            'entry_idx': candle_idx,
            'entry_time': _iso(fill_time),
            'entry_price': entry_price,
            'stop_price': _to_float(order.get('stop_price')),
            'take_profit_price': _to_float(order.get('take_profit_price')),
            'quantity': quantity,
            'risk_usd': max(risk_per_unit, 0.0) * quantity,
            'base_ratio': _to_float(order.get('base_ratio')) or self.base_ratio,
            'tp_r_multiple': _to_float(order.get('tp_r_multiple')) or self.tp_r_multiple,
            'trail_step_count': 0,
            'trailing_adjustments': 0,
            'signal_time': order.get('signal_time'),
            'order_created_time': order.get('created_time'),
            'setup_entry_price': order.get('setup_entry_price') or entry_price,
            'signal_line': order.get('signal_line'),
            'target_line': order.get('target_line'),
        }
        filled = dict(order)
        filled['status'] = 'FILLED'
        filled['filled_at_time'] = _iso(fill_time)
        filled['filled_at_idx'] = candle_idx
        self.pending_history.append(filled)
        self.events.append({
            'time': _iso(fill_time),
            'type': 'ORDER_FILLED',
            'side': order.get('side'),
            'entry_price': round(entry_price, 4),
            'signal_time': order.get('signal_time'),
        })
        on_order_filled = getattr(self.strategy, 'on_order_filled', None)
        if callable(on_order_filled):
            on_order_filled(dict(filled))
        self.pending_orders = [pending for pending in self.pending_orders if pending is not order]
        self.filled_orders += 1

    def _apply_trailing_steps(self, high_price: float, low_price: float, event_time: datetime) -> int:
        if self.position is None:
            return 0
        position = self.position
        entry_price = position['entry_price']
        base_ratio = float(position.get('base_ratio', self.base_ratio))
        tp_r_multiple = float(position.get('tp_r_multiple', self.tp_r_multiple))
        current_steps = int(position.get('trail_step_count', 0))

        if position['side'] == 'BUY':
            favorable_ratio = (high_price / max(entry_price, 1e-9)) - 1.0
        else:
            favorable_ratio = 1.0 - (low_price / max(entry_price, 1e-9))

        reached_steps = int(favorable_ratio // base_ratio) if favorable_ratio >= base_ratio else 0
        if reached_steps <= current_steps:
            return 0

        if position['side'] == 'BUY':
            if reached_steps == 1:
                position['stop_price'] = entry_price * (1.0 + max(self.round_trip_fee_rate, 0.0))
            else:
                position['stop_price'] = entry_price * (1.0 + ((reached_steps - 1) * base_ratio))
            position['take_profit_price'] = entry_price * (1.0 + ((tp_r_multiple + reached_steps) * base_ratio))
        else:
            if reached_steps == 1:
                position['stop_price'] = entry_price * (1.0 - max(self.round_trip_fee_rate, 0.0))
            else:
                position['stop_price'] = entry_price * (1.0 + ((1 - reached_steps) * base_ratio))
            position['take_profit_price'] = entry_price * (1.0 - ((tp_r_multiple + reached_steps) * base_ratio))

        applied = reached_steps - current_steps
        position['trail_step_count'] = reached_steps
        position['trailing_adjustments'] = int(position.get('trailing_adjustments', 0)) + applied
        self.events.append({
            'time': _iso(event_time),
            'type': 'TRAIL_UPDATED',
            'side': position.get('side'),
            'trail_step_count': reached_steps,
            'stop_price': round(position['stop_price'], 4),
            'take_profit_price': round(position['take_profit_price'], 4),
        })
        return applied

    def _process_position_segment(self, start: float, end: float, event_time: datetime) -> Optional[Dict[str, Any]]:
        if self.position is None:
            return None
        position = self.position
        if end == start:
            return None

        moving_up = end > start
        if position['side'] == 'BUY':
            if moving_up:
                self.trailing_adjustments += self._apply_trailing_steps(end, start, event_time)
                if end >= position['take_profit_price']:
                    return {'exit_price': position['take_profit_price'], 'exit_reason': 'TAKE_PROFIT'}
                return None
            if _between(position['stop_price'], start, end):
                return {'exit_price': position['stop_price'], 'exit_reason': self._stop_exit_reason(position)}
            return None

        if not moving_up:
            self.trailing_adjustments += self._apply_trailing_steps(start, end, event_time)
            if end <= position['take_profit_price']:
                return {'exit_price': position['take_profit_price'], 'exit_reason': 'TAKE_PROFIT'}
            return None
        if _between(position['stop_price'], start, end):
            return {'exit_price': position['stop_price'], 'exit_reason': self._stop_exit_reason(position)}
        return None

    def _check_exit(self, high_price: float, low_price: float) -> Optional[Dict[str, Any]]:
        if self.position is None:
            return None
        position = self.position
        if position['side'] == 'BUY':
            hit_stop = low_price <= position['stop_price']
            hit_tp = high_price >= position['take_profit_price']
        else:
            hit_stop = high_price >= position['stop_price']
            hit_tp = low_price <= position['take_profit_price']
        if hit_stop and hit_tp:
            return {'exit_price': position['stop_price'], 'exit_reason': self._stop_exit_reason(position)}
        if hit_stop:
            return {'exit_price': position['stop_price'], 'exit_reason': self._stop_exit_reason(position)}
        if hit_tp:
            return {'exit_price': position['take_profit_price'], 'exit_reason': 'TAKE_PROFIT'}
        return None

    def _stop_exit_reason(self, position: Dict[str, Any]) -> str:
        if int(position.get('trail_step_count', 0)) <= 0:
            return 'STOP_LOSS'
        return 'TRAILING_STOP'

    def _close_position(self, candle_idx: int, exit_time: datetime, exit_price: float, exit_reason: str) -> None:
        assert self.position is not None
        position = self.position
        quantity = position['quantity']
        if position['side'] == 'BUY':
            gross_pnl = (exit_price - position['entry_price']) * quantity
        else:
            gross_pnl = (position['entry_price'] - exit_price) * quantity
        fees = (position['entry_price'] + exit_price) * quantity * self.fee_rate_per_side
        net_pnl = gross_pnl - fees
        self.cumulative_pnl += net_pnl
        self.equity_curve.append(round(self.cumulative_pnl, 4))
        trade = {
            'strategy': self.strategy.strategy_name,
            'side': position['side'],
            'order_type': position['order_type'],
            'entry_time': position['entry_time'],
            'entry_index': position['entry_idx'],
            'entry_price': round(position['entry_price'], 4),
            'stop_price': round(position['stop_price'], 4),
            'take_profit_price': round(position['take_profit_price'], 4),
            'exit_time': _iso(exit_time),
            'exit_index': candle_idx,
            'exit_price': round(exit_price, 4),
            'exit_reason': exit_reason,
            'gross_pnl': round(gross_pnl, 4),
            'net_pnl': round(net_pnl, 4),
            'pnl_usd': round(net_pnl, 4),
            'pnl': round(net_pnl, 4),
            'r_multiple': round(net_pnl / position['risk_usd'], 4) if position['risk_usd'] else 0.0,
            'signal_time': position.get('signal_time'),
            'order_created_time': position.get('order_created_time'),
            'meta': {
                'trail_step_count': position.get('trail_step_count', 0),
                'trailing_adjustments': position.get('trailing_adjustments', 0),
                'base_ratio': position.get('base_ratio'),
                'tp_r_multiple': position.get('tp_r_multiple'),
                'setup_entry_price': position.get('setup_entry_price'),
                'signal_line': position.get('signal_line'),
                'target_line': position.get('target_line'),
                'triangle_id': position.get('triangle_id'),
                'triangle_type': position.get('triangle_type'),
                'triangle_lines': position.get('triangle_lines'),
                'breakout_direction': position.get('breakout_direction'),
                'retest_mode': position.get('retest_mode'),
            },
        }
        self.trades.append(trade)
        self.events.append({
            'time': _iso(exit_time),
            'type': 'POSITION_CLOSED',
            'side': position['side'],
            'exit_reason': exit_reason,
            'exit_price': round(exit_price, 4),
            'net_pnl': round(net_pnl, 4),
        })
        self.position = None

    def _finalize(self) -> None:
        if self.pending_orders:
            last_time = _to_dt(self.candles[-1].get('timestamp')) if self.candles else None
            for order in self.pending_orders:
                cancelled = dict(order)
                cancelled['status'] = 'CANCELLED_BACKTEST_END'
                cancelled['cancelled_at_time'] = _iso(last_time)
                self.pending_history.append(cancelled)
                self.events.append({
                    'time': _iso(last_time),
                    'type': 'CANCELLED_BACKTEST_END',
                    'side': cancelled.get('side'),
                    'entry_price': round(_to_float(cancelled.get('entry_price')), 4),
                })
                self.cancelled_orders += 1
            self.pending_orders = []
        if self.position is not None and self.candles:
            last_idx = len(self.candles) - 1
            last_candle = self.candles[-1]
            last_time = _to_dt(last_candle.get('timestamp')) or datetime.min
            last_close = _to_float(last_candle.get('Close_price'))
            self._close_position(last_idx, last_time, last_close, 'FINAL_CLOSE')

    def _build_result(self) -> Dict[str, Any]:
        wins = [trade for trade in self.trades if _to_float(trade.get('net_pnl')) > 0]
        losses = [trade for trade in self.trades if _to_float(trade.get('net_pnl')) < 0]
        gross_profit = sum(_to_float(trade.get('net_pnl')) for trade in wins)
        gross_loss = abs(sum(_to_float(trade.get('net_pnl')) for trade in losses))
        net_profit = gross_profit - gross_loss
        total_trades = len(self.trades)
        summary = {
            'strategy': self.strategy.strategy_name,
            'total_trades': total_trades,
            'win_trades': len(wins),
            'loss_trades': len(losses),
            'win_rate': round((len(wins) / total_trades * 100.0) if total_trades else 0.0, 4),
            'gross_profit': round(gross_profit, 4),
            'gross_loss': round(gross_loss, 4),
            'net_profit': round(net_profit, 4),
            'profit_factor': round((gross_profit / gross_loss) if gross_loss > 0 else (gross_profit if gross_profit > 0 else 0.0), 4),
            'avg_net_pnl': round((net_profit / total_trades) if total_trades else 0.0, 4),
            'max_drawdown': round(_max_drawdown(self.equity_curve), 4),
            'execution_interval': self.execution_interval,
            'order_notional_usd': self.order_notional_usd,
            'round_trip_fee_bps': self.round_trip_fee_bps,
            'fee_bps_per_side': self.round_trip_fee_bps / 2.0,
            'filled_orders': self.filled_orders,
            'cancelled_pending_orders': self.cancelled_orders,
            'trailing_adjustments': self.trailing_adjustments,
            **self.strategy.summary(),
        }
        return {
            'strategy_name': self.strategy.strategy_name,
            'summary': summary,
            'trades': self.trades,
            'pending_orders': self.pending_history,
            'events': self.events,
            'meta': {
                'engine': 'TimelineBacktestEngine',
                'execution_interval': self.execution_interval,
                'price_path_rule': 'green open->low->high->close; red open->high->low->close',
                'event_order': 'expire pending, confirm signals, place or replace same-side orders, then process execution candle segments with fill -> trailing -> exit',
                'invariants': [
                    'order_created_time >= signal_time',
                    'filled_at_time >= order_created_time',
                    'filled_at_time < expires_at when expires_at exists',
                    'entry_time <= exit_time',
                ],
            },
        }
