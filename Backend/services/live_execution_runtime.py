from __future__ import annotations

from datetime import datetime
import json
import logging
from typing import Any, Dict, List, Optional

from DB import get_chart_data
from services.bingx_standard_futures_client import OPEN_ORDER_STATUSES
from services.live_order_operatorship import (
    extract_position_amt,
    extract_position_id,
    extract_position_side,
    protection_order_matches,
)
from services.live_runtime_utils import (
    _current_interval_slot,
    _extract_client_order_id,
    _extract_exchange_order_id,
    _filter_completed_candles,
    _now_hcm_naive,
    _resolve_trailing_anchor_time,
    _to_float,
)
from utils.time_utils import hcm_now_naive


logger = logging.getLogger(__name__)


class LiveExecutionRuntimeService:
    def __init__(self, manager):
        self.manager = manager

    def sync_runtime_state(
        self,
        client,
        bot,
        config: Dict[str, Any],
        *,
        signal_slot: str,
        signal_sync: Dict[str, Any],
    ) -> Dict[str, Any]:
        runtime = config.setdefault('runtime', {})
        runtime['market_sync_slot'] = signal_slot
        runtime['market_sync_status'] = 'SYNCED' if signal_sync.get('synced') else 'UNCHANGED'

        account_state = self._sync_account_state(client, config)
        latest_order = self.manager._sync_active_order(client, bot, config)
        if latest_order and str(latest_order.get('status') or '').upper() == 'FILLED':
            self._bind_position_to_order(client, bot, config)

        self._log_foreign_positions(client, bot, config)
        position = self._sync_position(client, bot, config)
        position_amt = self.manager._to_float((runtime.get('position') or {}).get('position_amt'))
        has_position = position_amt > 0
        self.manager._warn_unmanaged_exchange_orders(client, bot, config)

        if latest_order and str(latest_order.get('status') or '').upper() in self.manager.FINAL_ORDER_STATUSES and not has_position:
            if str(latest_order.get('status') or '').upper() != 'FILLED':
                self.manager._log_event(
                    bot.bot_id,
                    'ENTRY_FINAL',
                    f"Entry order {latest_order.get('orderId')} -> {latest_order.get('status')}",
                    latest_order,
                )
                self.manager._mark_order_group_closed(
                    bot,
                    config,
                    self.manager._lifecycle_status_from_exchange(latest_order.get('status')),
                )
                runtime['active_order'] = None
                runtime['protection_orders'] = None
                latest_order = None

        return {
            'account_state': account_state,
            'latest_order': latest_order,
            'position': position,
            'has_position': has_position,
        }

    def handle_open_position(
        self,
        client,
        bot,
        config: Dict[str, Any],
        *,
        signal_slot: str,
        position: Dict[str, Any],
    ) -> bool:
        runtime = config.setdefault('runtime', {})
        runtime['last_error'] = None
        active_order = runtime.get('active_order') or {}
        intrabar_interval = str(active_order.get('intrabar_interval') or '5m')
        management_slot = _current_interval_slot(intrabar_interval)
        last_managed_slot = runtime.get('last_managed_management_slot')
        should_recalculate_protection = last_managed_slot != management_slot
        trailing_changed = False
        if should_recalculate_protection:
            trailing_changed = self._apply_live_trailing(bot, config, position)
        protections_changed = self._ensure_protection_orders(
            client,
            bot,
            config,
            force_refresh=trailing_changed,
        )
        runtime['last_managed_signal_slot'] = signal_slot
        runtime['last_managed_management_slot'] = management_slot
        closed = self.manager._close_position_if_triggered(client, bot, config, position)
        self.manager._log_runtime_snapshot(bot, 'OPEN_POSITION_MANAGEMENT', {
            'signal_slot': signal_slot,
            'management_slot': management_slot,
            'closed': closed,
            'protections_changed': protections_changed,
            'mark_price': (position or {}).get('markPrice') or (position or {}).get('lastPrice'),
            'position_id': (runtime.get('position') or {}).get('position_id'),
            'stop_price': ((runtime.get('active_order') or {}) or {}).get('stop_price'),
            'take_profit_price': ((runtime.get('active_order') or {}) or {}).get('take_profit_price'),
        })
        self.manager._set_runtime_action(
            bot,
            config,
            runtime.get('last_action') or ('CLOSE_REQUESTED' if closed else 'OPEN_POSITION_MANAGED'),
        )
        self.manager._update_bot_runtime(bot, config, status='RUNNING')
        return True

    def _recover_live_trailing_extreme(
        self,
        bot,
        config: Dict[str, Any],
        active_order: Dict[str, Any],
        side: str,
    ) -> Optional[float]:
        anchor_time = _resolve_trailing_anchor_time(active_order)
        if not anchor_time:
            return None

        intrabar_interval = str(active_order.get('intrabar_interval') or '').strip()
        provider = str(active_order.get('provider') or '').strip().lower()
        if not intrabar_interval or not provider:
            try:
                preset = self.manager.strategy_registry.get_by_key(bot.strategy_key)
                spec = self.manager._get_strategy_market_spec(preset, bot) if preset else {}
            except Exception:
                spec = {}
            intrabar_interval = intrabar_interval or str(spec.get('intrabar_interval') or '15m')
            provider = provider or str(spec.get('provider') or 'bingx').lower()

        candles = get_chart_data(
            symbol=bot.symbol,
            interval=intrabar_interval,
            start_date=anchor_time,
            end_date=_now_hcm_naive(),
            provider=provider or 'bingx',
            include_flags=False,
        )
        candles = _filter_completed_candles(candles, intrabar_interval)
        if not candles:
            return None

        if side == 'BUY':
            highs = [_to_float(item.get('High_price')) for item in candles]
            extreme = max((value for value in highs if value > 0), default=0.0)
            return extreme if extreme > 0 else None

        lows = [_to_float(item.get('Low_price')) for item in candles]
        positive_lows = [value for value in lows if value > 0]
        if not positive_lows:
            return None
        return min(positive_lows)

    def _bot_has_owned_order_context(self, runtime: Dict[str, Any]) -> bool:
        active_order = runtime.get('active_order') or {}
        return bool(
            active_order.get('order_id')
            or str(active_order.get('client_order_id') or '').strip()
        )

    def _log_foreign_positions(self, client, bot, config: Dict[str, Any]) -> None:
        runtime = config.setdefault('runtime', {})
        if self._bot_has_owned_order_context(runtime):
            runtime['last_foreign_positions_signature'] = ''
            return

        try:
            positions = client.get_positions(bot.symbol)
        except Exception:
            return

        foreign_positions = []
        for item in positions or []:
            position_amt = extract_position_amt(item)
            if position_amt <= 0:
                continue
            foreign_positions.append({
                'position_id': extract_position_id(item),
                'position_side': item.get('positionSide') or item.get('side'),
                'position_amt': position_amt,
                'entry_price': item.get('entryPrice') or item.get('avgPrice'),
                'mark_price': item.get('markPrice') or item.get('lastPrice'),
            })

        signature = json.dumps(foreign_positions, sort_keys=True, ensure_ascii=False, default=str) if foreign_positions else ''
        if signature and runtime.get('last_foreign_positions_signature') != signature:
            runtime['last_foreign_positions_signature'] = signature
            self.manager._log_runtime_snapshot(bot, 'FOREIGN_POSITION_IGNORED', {
                'symbol': bot.symbol,
                'count': len(foreign_positions),
                'positions': foreign_positions,
            })
        elif not signature:
            runtime['last_foreign_positions_signature'] = ''

    def _bind_position_to_order(self, client, bot, config: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        runtime = config.setdefault('runtime', {})
        active_order = runtime.get('active_order') or {}
        if not active_order or active_order.get('position_id'):
            return None
        if str(active_order.get('status') or '').upper() != 'FILLED':
            return None

        positions = client.get_positions(bot.symbol)
        if not positions:
            return None

        side = str(active_order.get('side') or '').upper()
        target_position_side = 'LONG' if side == 'BUY' else 'SHORT'
        desired_qty = _to_float(active_order.get('orig_qty'))
        desired_price = _to_float(active_order.get('price'))

        claimed_position_ids = set()
        for other in self.manager.bot_repo.get_all_bots():
            if other.bot_id == bot.bot_id or other.account_id != bot.account_id or other.symbol != bot.symbol or not other.config_json:
                continue
            try:
                other_config = json.loads(other.config_json)
            except Exception:
                continue
            position_id = (((other_config.get('runtime') or {}).get('active_order') or {}).get('position_id'))
            if position_id:
                claimed_position_ids.add(str(position_id))

        best_match = None
        best_score = None
        for item in positions:
            position_id = extract_position_id(item)
            if not position_id or position_id in claimed_position_ids:
                continue
            position_side = extract_position_side(item)
            if position_side and position_side != target_position_side:
                continue
            qty = extract_position_amt(item)
            if qty <= 0:
                continue
            entry_price = _to_float(item.get('entryPrice') or item.get('avgPrice'))
            score = abs(qty - desired_qty) + abs(entry_price - desired_price)
            if best_score is None or score < best_score:
                best_score = score
                best_match = item

        if not best_match:
            return None

        active_order['position_id'] = extract_position_id(best_match)
        runtime['active_order'] = active_order
        self.manager._upsert_order_ledger(
            bot,
            order_role='ENTRY',
            order_group_id=self.manager._resolve_order_group_id(bot, active_order),
            client_order_id=active_order.get('client_order_id'),
            exchange_order_id=active_order.get('order_id'),
            position_side=active_order.get('position_side'),
            side=active_order.get('side'),
            order_type=active_order.get('execution_type'),
            lifecycle_status='FILLED',
            exchange_status='FILLED',
            price=active_order.get('price'),
            quantity=active_order.get('orig_qty'),
            source_state='POSITION_BOUND',
            metadata={'position_id': active_order.get('position_id')},
        )
        return best_match

    def _sync_position(self, client, bot, config: Dict[str, Any]) -> Dict[str, Any]:
        runtime = config.setdefault('runtime', {})
        active_order = runtime.get('active_order') or {}
        position_id = active_order.get('position_id')
        active_order_status = str(active_order.get('status') or '').upper()
        if not self._bot_has_owned_order_context(runtime):
            if active_order.get('position_id'):
                active_order['position_id'] = None
                runtime['active_order'] = active_order
            runtime['position'] = {
                'position_id': None,
                'position_amt': 0.0,
                'entry_price': None,
                'mark_price': None,
                'unrealized_profit': None,
                'update_time': hcm_now_naive().isoformat(),
            }
            return {}

        if active_order and active_order_status not in {'FILLED'} and not position_id:
            runtime['position'] = {
                'position_id': None,
                'position_amt': 0.0,
                'entry_price': None,
                'mark_price': None,
                'unrealized_profit': None,
                'update_time': hcm_now_naive().isoformat(),
            }
            return {}

        if not position_id:
            self._bind_position_to_order(client, bot, config)
            active_order = runtime.get('active_order') or {}
            position_id = active_order.get('position_id')

        position = client.get_position(bot.symbol, position_id=position_id) if position_id else {}

        position_amt = extract_position_amt(position)
        runtime['position'] = {
            'position_id': extract_position_id(position),
            'position_amt': position_amt,
            'entry_price': position.get('entryPrice') or position.get('avgPrice'),
            'mark_price': position.get('markPrice') or position.get('lastPrice'),
            'unrealized_profit': position.get('unRealizedProfit') or position.get('unrealizedProfit'),
            'update_time': hcm_now_naive().isoformat(),
        }
        if active_order and position_amt > 0:
            runtime_position = runtime['position']
            if runtime_position.get('position_id') and not active_order.get('position_id'):
                active_order['position_id'] = runtime_position.get('position_id')
            actual_entry_price = _to_float(runtime_position.get('entry_price'))
            if actual_entry_price > 0:
                active_order['entry_price'] = actual_entry_price
                if not active_order.get('filled_at'):
                    active_order['filled_at'] = runtime_position.get('update_time')
                side = str(active_order.get('side') or '').upper()
                if side == 'BUY' and _to_float(active_order.get('max_favorable_price')) <= 0:
                    active_order['max_favorable_price'] = actual_entry_price
                elif side == 'SELL' and _to_float(active_order.get('min_favorable_price')) <= 0:
                    active_order['min_favorable_price'] = actual_entry_price
            runtime['active_order'] = active_order
        return position

    def _sync_account_state(self, client, config: Dict[str, Any]) -> Dict[str, Any]:
        runtime = config.setdefault('runtime', {})
        balance = client.get_account_balance('USDT')
        runtime['account'] = {
            'asset': balance.get('asset') or 'USDT',
            'balance': _to_float(balance.get('balance')),
            'available_balance': _to_float(balance.get('availableBalance') or balance.get('availableMargin')),
            'unrealized_pnl': _to_float(balance.get('crossUnPnl') or balance.get('unrealizedProfit')),
            'margin_available': balance.get('marginAvailable'),
            'update_time': balance.get('updateTime') or hcm_now_naive().isoformat(),
        }
        return runtime['account']

    def _apply_live_trailing(self, bot, config: Dict[str, Any], position: Dict[str, Any]) -> bool:
        runtime = config.setdefault('runtime', {})
        active_order = runtime.get('active_order') or {}
        if not active_order:
            return False

        try:
            entry_price = float(active_order.get('entry_price') or active_order.get('price') or 0.0)
            mark_price = float(position.get('markPrice') or position.get('lastPrice') or 0.0)
            base_ratio = float(active_order.get('base_ratio') or config.get('base_ratio') or 0.0)
            tp_r_multiple = float(active_order.get('tp_r_multiple') or config.get('tp_r_multiple') or 0.0)
            round_trip_fee_bps = float(active_order.get('round_trip_fee_bps') or config.get('round_trip_fee_bps') or 0.0)
            current_steps = int(active_order.get('trail_step_count') or 0)
        except (TypeError, ValueError):
            return False

        if round_trip_fee_bps <= 0:
            try:
                preset = self.manager.strategy_registry.get_by_key(bot.strategy_key)
                module = self.manager._load_strategy_module(preset) if preset else None
                round_trip_fee_bps = float(getattr(module, 'ROUND_TRIP_FEE_BPS', 0.0) or 0.0)
            except Exception:
                round_trip_fee_bps = 0.0

        if entry_price <= 0 or mark_price <= 0 or base_ratio <= 0 or tp_r_multiple <= 0:
            return False

        side = str(active_order.get('side') or '').upper()
        if side not in {'BUY', 'SELL'}:
            return False

        if side == 'BUY':
            favorable_extreme = _to_float(active_order.get('max_favorable_price'))
            if favorable_extreme <= 0:
                recovered_extreme = self._recover_live_trailing_extreme(bot, config, active_order, side)
                if recovered_extreme and recovered_extreme > 0:
                    favorable_extreme = recovered_extreme
                    active_order['trailing_recovered_at'] = hcm_now_naive().isoformat()
            favorable_extreme = max(favorable_extreme, mark_price)
            active_order['max_favorable_price'] = favorable_extreme
            favorable_ratio = (favorable_extreme / entry_price) - 1.0
        else:
            favorable_extreme = _to_float(active_order.get('min_favorable_price'))
            if favorable_extreme <= 0:
                recovered_extreme = self._recover_live_trailing_extreme(bot, config, active_order, side)
                if recovered_extreme and recovered_extreme > 0:
                    favorable_extreme = recovered_extreme
                    active_order['trailing_recovered_at'] = hcm_now_naive().isoformat()
            favorable_extreme = min(favorable_extreme, mark_price) if favorable_extreme > 0 else mark_price
            active_order['min_favorable_price'] = favorable_extreme
            favorable_ratio = 1.0 - (favorable_extreme / entry_price)

        reached_steps = int(favorable_ratio // base_ratio) if favorable_ratio >= base_ratio else 0
        runtime['active_order'] = active_order

        fee_rate = max(round_trip_fee_bps, 0.0) / 10000.0
        target_steps = max(reached_steps, current_steps)
        current_stop = _to_float(active_order.get('stop_price'))
        current_tp = _to_float(active_order.get('take_profit_price'))

        if side == 'BUY':
            if target_steps == 1:
                next_stop = entry_price * (1.0 + fee_rate)
            else:
                next_stop = entry_price * (1.0 + ((target_steps - 1) * base_ratio))
            next_tp = entry_price * (1.0 + ((tp_r_multiple + target_steps) * base_ratio))
        else:
            if target_steps == 1:
                next_stop = entry_price * (1.0 - fee_rate)
            else:
                next_stop = entry_price * (1.0 + ((1 - target_steps) * base_ratio))
            next_tp = entry_price * (1.0 - ((tp_r_multiple + target_steps) * base_ratio))

        prices_need_refresh = (
            abs(current_stop - next_stop) > 1e-9
            or abs(current_tp - next_tp) > 1e-9
            or abs(_to_float(active_order.get('round_trip_fee_bps')) - round_trip_fee_bps) > 1e-9
        )
        if reached_steps <= current_steps and not prices_need_refresh:
            return False

        active_order['stop_price'] = next_stop
        active_order['take_profit_price'] = next_tp
        active_order['round_trip_fee_bps'] = round_trip_fee_bps
        active_order['trail_step_count'] = target_steps
        step_gain = max(reached_steps - current_steps, 0)
        refresh_gain = 1 if step_gain == 0 and prices_need_refresh else 0
        active_order['trailing_adjustments'] = int(active_order.get('trailing_adjustments') or 0) + step_gain + refresh_gain
        runtime['active_order'] = active_order
        self.manager._set_runtime_action(bot, config, f'TRAIL_STEP_{target_steps}', event_type='TRAILING', details={
            'entry_price': entry_price,
            'mark_price': mark_price,
            'favorable_extreme': favorable_extreme,
            'stop_price': next_stop,
            'take_profit_price': next_tp,
            'prices_need_refresh': prices_need_refresh,
        })
        return True

    def _sync_runtime_protection_orders_from_exchange_ids(
        self,
        client,
        bot,
        config: Dict[str, Any],
    ) -> Dict[str, Dict[str, Any]]:
        runtime = config.setdefault('runtime', {})
        active_order = runtime.get('active_order') or {}
        ledger_tracked = self.manager._sync_runtime_protection_orders_from_ledger(bot, config) or {}
        tracked = self.manager._tracked_protection_orders_from_runtime(active_order, runtime)
        for key in ('stop_loss', 'take_profit'):
            tracked[key] = {**(ledger_tracked.get(key) or {}), **(tracked.get(key) or {})}
        order_group_id = self.manager._resolve_order_group_id(bot, active_order)
        close_side = 'SELL' if str(active_order.get('side') or '').upper() == 'BUY' else 'BUY'
        position_side = str(active_order.get('position_side') or '').upper()
        synced: Dict[str, Dict[str, Any]] = {}

        for key, role, fallback_type in (
            ('stop_loss', 'STOP_LOSS', 'STOP_MARKET'),
            ('take_profit', 'TAKE_PROFIT', 'TAKE_PROFIT_MARKET'),
        ):
            tracked_item = tracked.get(key) or {}
            order = self.manager._fetch_exchange_order_by_id(client, bot.symbol, tracked_item.get('order_id'))
            if not order:
                continue
            order_id = _extract_exchange_order_id(order)
            client_order_id = _extract_client_order_id(order)
            if order_id is None or not client_order_id:
                continue
            exchange_status = str(order.get('status') or '').upper()
            synced[key] = {
                'order_id': order_id,
                'client_order_id': client_order_id,
                'trigger_price': _to_float(order.get('stopPrice')),
                'position_id': extract_position_id(order),
                'type': str(order.get('type') or fallback_type).upper(),
                'status': exchange_status,
            }
            self.manager._upsert_order_ledger(
                bot,
                order_role=role,
                order_group_id=order_group_id,
                client_order_id=client_order_id,
                exchange_order_id=order_id,
                position_side=position_side,
                side=close_side,
                order_type=synced[key]['type'],
                lifecycle_status=self.manager._lifecycle_status_from_exchange(exchange_status, default='OPEN'),
                exchange_status=exchange_status,
                trigger_price=synced[key]['trigger_price'],
                quantity=(runtime.get('position') or {}).get('position_amt') or active_order.get('orig_qty'),
                source_state='EXCHANGE_SYNC',
                metadata=order,
            )
            if exchange_status not in OPEN_ORDER_STATUSES:
                synced.pop(key, None)

        self.manager._persist_runtime_protection_state(active_order, runtime, synced)
        return synced

    def _cancel_protection_orders(self, client, bot, config: Dict[str, Any]) -> bool:
        runtime = config.setdefault('runtime', {})
        active_order = runtime.get('active_order') or {}
        order_group_id = self.manager._resolve_order_group_id(bot, active_order)
        protection_orders = self._sync_runtime_protection_orders_from_exchange_ids(client, bot, config) or {}
        cancelled_any = False
        for key, role in (('stop_loss', 'STOP_LOSS'), ('take_profit', 'TAKE_PROFIT')):
            protection = protection_orders.get(key) or {}
            client_order_id = protection.get('client_order_id')
            order_id = protection.get('order_id')
            if order_id:
                try:
                    cancelled = client.cancel_order(bot.symbol, int(order_id))
                    cancelled['source'] = f'BOT:{bot.bot_id}:BINGX_PROTECTION_CANCEL'
                    self.manager._audit_exchange_order(
                        bot,
                        cancelled,
                        source=f'BOT:{bot.bot_id}:BINGX_PROTECTION_CANCEL',
                        order_role=role,
                        position_id=active_order.get('position_id'),
                    )
                    cancelled_any = True
                except Exception:
                    pass
            self.manager._upsert_order_ledger(
                bot,
                order_role=role,
                order_group_id=order_group_id,
                client_order_id=client_order_id,
                exchange_order_id=order_id,
                position_side=active_order.get('position_side'),
                side='SELL' if str(active_order.get('side') or '').upper() == 'BUY' else 'BUY',
                order_type=protection.get('type'),
                lifecycle_status='CANCELED',
                exchange_status='CANCELED',
                trigger_price=protection.get('trigger_price'),
                quantity=(runtime.get('position') or {}).get('position_amt') or active_order.get('orig_qty'),
                source_state='PROTECTION_CANCELLED',
                metadata={'cancelled_by': 'runtime'},
            )
        self.manager._persist_runtime_protection_state(active_order, runtime, {})
        return cancelled_any

    def _get_exchange_protection_orders(
        self,
        client,
        bot,
        active_order: Dict[str, Any],
        *,
        relaxed_match: bool = False,
    ) -> Dict[str, List[Dict[str, Any]]]:
        bot_prefix = bot.bot_id[:6]
        grouped = {'stop_loss': [], 'take_profit': []}

        try:
            orders = client.get_open_orders(symbol=bot.symbol, limit=100)
        except Exception:
            return grouped
        if not isinstance(orders, list):
            return grouped

        for order in orders:
            if not protection_order_matches(active_order, order, relaxed_match=relaxed_match, bot_prefix=bot_prefix):
                continue
            order_type = str(order.get('type') or '').upper()
            client_order_id = _extract_client_order_id(order).upper()
            if order_type == 'STOP_MARKET' or client_order_id.startswith('SL'):
                grouped['stop_loss'].append(order)
            elif order_type == 'TAKE_PROFIT_MARKET' or client_order_id.startswith('TP'):
                grouped['take_profit'].append(order)
        return grouped

    def _sync_runtime_protection_orders_from_exchange(
        self,
        client,
        bot,
        config: Dict[str, Any],
        *,
        relaxed_match: bool = False,
    ) -> bool:
        runtime = config.setdefault('runtime', {})
        active_order = runtime.get('active_order') or {}
        exchange_orders = self._get_exchange_protection_orders(client, bot, active_order, relaxed_match=relaxed_match)
        stop_orders = exchange_orders.get('stop_loss') or []
        tp_orders = exchange_orders.get('take_profit') or []
        if len(stop_orders) != 1 or len(tp_orders) != 1:
            return False

        stop_order = stop_orders[0]
        tp_order = tp_orders[0]
        runtime['protection_orders'] = {
            'stop_loss': {
                'order_id': stop_order.get('orderId') or stop_order.get('orderID') or stop_order.get('id'),
                'client_order_id': stop_order.get('clientOrderId') or stop_order.get('clientOrderID'),
                'trigger_price': _to_float(stop_order.get('stopPrice')),
                'position_id': extract_position_id(stop_order),
                'type': 'STOP_MARKET',
            },
            'take_profit': {
                'order_id': tp_order.get('orderId') or tp_order.get('orderID') or tp_order.get('id'),
                'client_order_id': tp_order.get('clientOrderId') or tp_order.get('clientOrderID'),
                'trigger_price': _to_float(tp_order.get('stopPrice')),
                'position_id': extract_position_id(tp_order),
                'type': 'TAKE_PROFIT_MARKET',
            },
        }
        return True

    def _cancel_exchange_protection_orders(self, client, bot, config: Dict[str, Any]) -> bool:
        runtime = config.setdefault('runtime', {})
        active_order = runtime.get('active_order') or {}
        exchange_orders = self._get_exchange_protection_orders(client, bot, active_order, relaxed_match=True)
        cancelled_any = False
        for protection_key in ('stop_loss', 'take_profit'):
            for order in exchange_orders.get(protection_key) or []:
                order_id = order.get('orderId') or order.get('orderID') or order.get('id')
                if not order_id:
                    continue
                try:
                    cancelled = client.cancel_order(bot.symbol, int(order_id))
                    cancelled['source'] = f'BOT:{bot.bot_id}:BINGX_PROTECTION_CANCEL'
                    self.manager._audit_exchange_order(
                        bot,
                        cancelled,
                        source=f'BOT:{bot.bot_id}:BINGX_PROTECTION_CANCEL',
                        order_role='STOP_LOSS' if protection_key == 'stop_loss' else 'TAKE_PROFIT',
                        position_id=active_order.get('position_id'),
                    )
                    cancelled_any = True
                except Exception:
                    pass
        runtime['protection_orders'] = {}
        return cancelled_any

    def _ensure_protection_orders(
        self,
        client,
        bot,
        config: Dict[str, Any],
        *,
        force_refresh: bool = False,
    ) -> bool:
        runtime = config.setdefault('runtime', {})
        active_order = runtime.get('active_order') or {}
        order_group_id = self.manager._resolve_order_group_id(bot, active_order)
        active_order['order_group_id'] = order_group_id
        runtime['active_order'] = active_order
        stop_price = _to_float(active_order.get('stop_price'))
        take_profit_price = _to_float(active_order.get('take_profit_price'))
        side = str(active_order.get('side') or '').upper()
        position_side = str(active_order.get('position_side') or ('LONG' if side == 'BUY' else 'SHORT')).upper()
        position_id = str(active_order.get('position_id') or '').strip()
        quantity = abs(_to_float((runtime.get('position') or {}).get('position_amt') or active_order.get('orig_qty')))
        if stop_price <= 0 or take_profit_price <= 0 or quantity <= 0 or side not in {'BUY', 'SELL'}:
            return False
        if not position_id:
            self.manager._log_runtime_snapshot(bot, 'PROTECTION_SKIPPED_MISSING_POSITION_ID', {
                'order_id': active_order.get('order_id'),
                'order_status': active_order.get('status'),
                'position_id': active_order.get('position_id'),
            })
            return False

        protection_orders = self._sync_runtime_protection_orders_from_exchange_ids(client, bot, config) or {}
        if not protection_orders:
            self._sync_runtime_protection_orders_from_exchange(client, bot, config, relaxed_match=True)
            protection_orders = runtime.get('protection_orders') or {}
        current_stop = protection_orders.get('stop_loss') or {}
        current_tp = protection_orders.get('take_profit') or {}
        has_both_roles = bool(current_stop.get('order_id') and current_tp.get('order_id'))
        has_any_roles = bool(current_stop.get('order_id') or current_tp.get('order_id'))
        prices_match = has_both_roles and (
            _to_float(current_stop.get('trigger_price')) == stop_price
            and _to_float(current_tp.get('trigger_price')) == take_profit_price
        )
        if prices_match and not force_refresh:
            return False

        latest_price = self._latest_exchange_price(client, bot.symbol)
        invalid_trigger_reason = ''
        if latest_price > 0:
            if side == 'BUY':
                if stop_price >= latest_price:
                    invalid_trigger_reason = f'STOP_LOSS_ABOVE_MARKET stop={stop_price} latest={latest_price}'
                elif take_profit_price <= latest_price:
                    invalid_trigger_reason = f'TAKE_PROFIT_BELOW_MARKET tp={take_profit_price} latest={latest_price}'
            else:
                if stop_price <= latest_price:
                    invalid_trigger_reason = f'STOP_LOSS_BELOW_MARKET stop={stop_price} latest={latest_price}'
                elif take_profit_price >= latest_price:
                    invalid_trigger_reason = f'TAKE_PROFIT_ABOVE_MARKET tp={take_profit_price} latest={latest_price}'
        if invalid_trigger_reason:
            runtime['last_error'] = f'PROTECTION_REFRESH_SKIPPED_INVALID_TRIGGER: {invalid_trigger_reason}'
            self.manager._log_runtime_snapshot(bot, 'PROTECTION_REFRESH_SKIPPED_INVALID_TRIGGER', {
                'order_id': active_order.get('order_id'),
                'position_id': position_id,
                'side': side,
                'latest_price': latest_price,
                'stop_price': stop_price,
                'take_profit_price': take_profit_price,
                'reason': invalid_trigger_reason,
            })
            return False

        if has_any_roles:
            self._cancel_protection_orders(client, bot, config)

        close_side = 'SELL' if side == 'BUY' else 'BUY'
        stop_client_id = self.manager._build_client_order_id('STOP_LOSS', order_group_id)
        tp_client_id = self.manager._build_client_order_id('TAKE_PROFIT', order_group_id)

        self.manager._upsert_order_ledger(
            bot,
            order_role='STOP_LOSS',
            order_group_id=order_group_id,
            client_order_id=stop_client_id,
            position_side=position_side,
            side=close_side,
            order_type='STOP_MARKET',
            lifecycle_status='PENDING_SUBMIT',
            trigger_price=stop_price,
            quantity=quantity,
            source_state='PROTECTION_INTENT',
            metadata={'force_refresh': force_refresh},
        )
        self.manager._upsert_order_ledger(
            bot,
            order_role='TAKE_PROFIT',
            order_group_id=order_group_id,
            client_order_id=tp_client_id,
            position_side=position_side,
            side=close_side,
            order_type='TAKE_PROFIT_MARKET',
            lifecycle_status='PENDING_SUBMIT',
            trigger_price=take_profit_price,
            quantity=quantity,
            source_state='PROTECTION_INTENT',
            metadata={'force_refresh': force_refresh},
        )

        stop_order = client.place_protective_market_order(
            symbol=bot.symbol,
            side=close_side,
            trigger_price=stop_price,
            quantity=quantity,
            order_type='STOP_MARKET',
            client_order_id=stop_client_id,
            position_side=position_side,
            position_id=position_id,
        )
        stop_order['source'] = self.manager._exchange_source(bot, 'STOP_LOSS')
        self.manager._audit_exchange_order(
            bot,
            stop_order,
            source=stop_order['source'],
            order_role='STOP_LOSS',
            position_id=position_id,
        )
        self.manager._upsert_order_ledger(
            bot,
            order_role='STOP_LOSS',
            order_group_id=order_group_id,
            client_order_id=stop_client_id,
            exchange_order_id=stop_order.get('orderId') or stop_order.get('orderID') or stop_order.get('id'),
            position_side=position_side,
            side=close_side,
            order_type='STOP_MARKET',
            lifecycle_status='OPEN',
            exchange_status=stop_order.get('status'),
            trigger_price=stop_price,
            quantity=quantity,
            source_state='PROTECTION_PLACED',
            metadata=stop_order,
        )

        take_profit_order = client.place_protective_market_order(
            symbol=bot.symbol,
            side=close_side,
            trigger_price=take_profit_price,
            quantity=quantity,
            order_type='TAKE_PROFIT_MARKET',
            client_order_id=tp_client_id,
            position_side=position_side,
            position_id=position_id,
        )
        take_profit_order['source'] = self.manager._exchange_source(bot, 'TAKE_PROFIT')
        self.manager._audit_exchange_order(
            bot,
            take_profit_order,
            source=take_profit_order['source'],
            order_role='TAKE_PROFIT',
            position_id=position_id,
        )
        self.manager._upsert_order_ledger(
            bot,
            order_role='TAKE_PROFIT',
            order_group_id=order_group_id,
            client_order_id=tp_client_id,
            exchange_order_id=take_profit_order.get('orderId') or take_profit_order.get('orderID') or take_profit_order.get('id'),
            position_side=position_side,
            side=close_side,
            order_type='TAKE_PROFIT_MARKET',
            lifecycle_status='OPEN',
            exchange_status=take_profit_order.get('status'),
            trigger_price=take_profit_price,
            quantity=quantity,
            source_state='PROTECTION_PLACED',
            metadata=take_profit_order,
        )

        runtime['protection_orders'] = {
            'stop_loss': {
                'order_id': stop_order.get('orderId') or stop_order.get('orderID') or stop_order.get('id'),
                'client_order_id': stop_order.get('clientOrderId') or stop_order.get('clientOrderID'),
                'trigger_price': stop_price,
                'position_id': extract_position_id(stop_order) or active_order.get('position_id'),
                'type': 'STOP_MARKET',
            },
            'take_profit': {
                'order_id': take_profit_order.get('orderId') or take_profit_order.get('orderID') or take_profit_order.get('id'),
                'client_order_id': take_profit_order.get('clientOrderId') or take_profit_order.get('clientOrderID'),
                'trigger_price': take_profit_price,
                'position_id': extract_position_id(take_profit_order) or active_order.get('position_id'),
                'type': 'TAKE_PROFIT_MARKET',
            },
        }
        self.manager._persist_runtime_protection_state(runtime['active_order'], runtime, runtime['protection_orders'])
        self.manager._mark_stale_protection_rows_replaced(bot, order_group_id, runtime['protection_orders'])
        self.manager._set_runtime_action(
            bot,
            config,
            f'PROTECTION_ORDERS_SET SL={stop_price} TP={take_profit_price}',
            event_type='WORKER',
            details=runtime['protection_orders'],
        )
        return True

    @staticmethod
    def _latest_exchange_price(client, symbol: str) -> float:
        try:
            now_ms = int(__import__('time').time() * 1000)
            rows = client.fetch_klines(symbol, '5m', now_ms - (60 * 60 * 1000), now_ms, limit=20)
            for item in reversed(rows or []):
                price = _to_float(item.get('Close_price'))
                if price > 0:
                    return price
        except Exception:
            return 0.0
        return 0.0
