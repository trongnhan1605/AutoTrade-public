from __future__ import annotations

from typing import Any, Dict

from DB import get_chart_data


class LiveStrategyRuntimeService:
    def __init__(self, manager):
        self.manager = manager

    @staticmethod
    def _entry_allowed_by_market_sync(signal_sync: Dict[str, Any]) -> tuple[bool, str]:
        status = str((signal_sync or {}).get('status') or '').upper()
        if (signal_sync or {}).get('error'):
            return False, f"DATA_SYNC_ERROR: {(signal_sync or {}).get('error')}"
        if (signal_sync or {}).get('deferred') or status == 'DEFERRED':
            return False, 'DATA_SYNC_DEFERRED'
        if status in {'SYNCED', 'SKIPPED'}:
            return True, ''
        if (signal_sync or {}).get('synced') is True:
            return True, ''
        return False, f"DATA_SYNC_NOT_READY: {status or 'UNKNOWN'}"

    def evaluate_strategy(self, bot, preset, config: Dict[str, Any]) -> Dict[str, Any]:
        module = self.manager._load_strategy_module(preset)
        signal_interval = getattr(module, 'SIGNAL_INTERVAL', '4h')
        intrabar_interval = getattr(module, 'INTRABAR_INTERVAL', '15m')
        provider = getattr(module, 'PROVIDER', 'bingx')
        base_ratio = config.get('base_ratio') or getattr(module, 'BASE_RATIO', None)
        tp_r_multiple = config.get('tp_r_multiple') or getattr(module, 'TP_R_MULTIPLE', None)
        symbol = bot.symbol or getattr(module, 'SYMBOL', preset.symbol)

        candles_signal = self.manager._filter_completed_candles(
            get_chart_data(symbol=symbol, interval=signal_interval, provider=provider, include_flags=False),
            signal_interval,
        )
        eval_base_ratio = float(base_ratio) if base_ratio is not None else getattr(module, 'BASE_RATIO', 0.02)
        eval_tp_r_multiple = float(tp_r_multiple) if tp_r_multiple is not None else getattr(module, 'TP_R_MULTIPLE', 3.0)

        if hasattr(module, 'evaluate_live_signal_only'):
            return module.evaluate_live_signal_only(
                candles_signal,
                order_notional_usd=float(bot.allocated_capital_usd or 0.0),
                base_ratio=eval_base_ratio,
                tp_r_multiple=eval_tp_r_multiple,
            )

        candles_intrabar = self.manager._filter_completed_candles(
            get_chart_data(symbol=symbol, interval=intrabar_interval, provider=provider, include_flags=False),
            intrabar_interval,
        )

        return module.evaluate_live_state(
            candles_signal,
            candles_intrabar,
            order_notional_usd=float(bot.allocated_capital_usd or 0.0),
            base_ratio=eval_base_ratio,
            tp_r_multiple=eval_tp_r_multiple,
        )

    def handle_signal_cycle(
        self,
        client,
        bot,
        preset,
        config: Dict[str, Any],
        *,
        latest_order,
        signal_slot: str,
        account_state: Dict[str, Any],
        signal_sync: Dict[str, Any] | None = None,
    ) -> None:
        runtime = config.setdefault('runtime', {})
        last_eval_slot = runtime.get('last_eval_slot')

        if last_eval_slot == signal_slot and latest_order and str(latest_order.get('status') or '').upper() in self.manager.OPEN_ORDER_STATUSES:
            self.manager._log_runtime_snapshot(bot, 'KEEP_EXISTING_ORDER', {
                'signal_slot': signal_slot,
                'order_id': latest_order.get('orderId') or latest_order.get('orderID') or latest_order.get('id'),
                'order_status': latest_order.get('status'),
            })
            self.manager._set_runtime_action(bot, config, f"KEEP_ORDER {latest_order.get('orderId') or latest_order.get('orderID')}")
            self.manager._update_bot_runtime(bot, config, status='RUNNING')
            return

        remembered_pending_order = runtime.get('desired_pending_order')
        if last_eval_slot == signal_slot and not latest_order and remembered_pending_order:
            self.manager._log_runtime_snapshot(bot, 'RECREATE_MISSING_ORDER_SAME_SLOT', {
                'signal_slot': signal_slot,
                'pending_order': remembered_pending_order,
            })
            self.manager._set_runtime_action(
                bot,
                config,
                'RECREATE_MISSING_ORDER_SAME_SLOT',
                event_type='ENTRY_RECREATE',
                details={'signal_slot': signal_slot},
            )
            self.manager._place_strategy_order(client, bot, remembered_pending_order, config, preset)
            self.manager._update_bot_runtime(bot, config, status='RUNNING')
            return

        if last_eval_slot == signal_slot and not latest_order:
            self.manager._log_runtime_snapshot_once_per_slot(
                bot,
                config,
                'WAITING_NEXT_4H_CLOSE',
                signal_slot,
                {
                    'signal_slot': signal_slot,
                    'last_eval_slot': last_eval_slot,
                },
            )
            self.manager._set_runtime_action(bot, config, 'WAITING_NEXT_4H_CLOSE')
            self.manager._update_bot_runtime(bot, config, status='RUNNING')
            return

        available_balance = self.manager._to_float(account_state.get('available_balance'))
        if available_balance <= 0:
            runtime['last_error'] = 'INSUFFICIENT_BALANCE: available balance is zero'
            self.manager._set_runtime_action(bot, config, 'INSUFFICIENT_BALANCE', event_type='ACCOUNT', details=account_state)
            self.manager._update_bot_runtime(bot, config, status='ERROR')
            return

        data_ready, block_reason = self._entry_allowed_by_market_sync(signal_sync or {})
        if not data_ready:
            runtime['last_error'] = block_reason
            runtime['last_data_sync_blocked_slot'] = signal_slot
            self.manager._log_runtime_snapshot(bot, 'DATA_SYNC_BLOCKED', {
                'signal_slot': signal_slot,
                'signal_sync': signal_sync or {},
                'reason': block_reason,
            })
            self.manager._set_runtime_action(
                bot,
                config,
                f'RISK_BLOCKED {block_reason}',
                event_type='RISK_BLOCKED',
                details={'signal_slot': signal_slot, 'signal_sync': signal_sync or {}},
            )
            self.manager._update_bot_runtime(bot, config, status='RUNNING')
            return

        self.manager._set_runtime_action(bot, config, 'SCANNING_MARKET', event_type='WORKER', details={
            'market_sync_slot': signal_slot,
            'available_balance': available_balance,
        })
        strategy_state = self.evaluate_strategy(bot, preset, config)
        live_state = strategy_state.get('live_state') or {}
        pending_order = strategy_state.get('pending_order')
        runtime['strategy'] = live_state
        runtime['desired_pending_order'] = pending_order
        runtime['last_eval_slot'] = signal_slot
        runtime['last_error'] = None
        config['executor_attached'] = True
        config['phase'] = f"{str(config.get('exchange') or config.get('provider') or 'live').lower()}-live"
        self.manager._log_runtime_snapshot(bot, 'STRATEGY_EVALUATED', {
            'signal_slot': signal_slot,
            'live_state': live_state,
            'pending_order': pending_order,
        })

        if latest_order and str(latest_order.get('status') or '').upper() in self.manager.OPEN_ORDER_STATUSES:
            if pending_order and self.manager._same_signal(latest_order, pending_order):
                self.manager._log_runtime_snapshot(bot, 'ORDER_MATCHES_SIGNAL', {
                    'signal_slot': signal_slot,
                    'order_id': latest_order.get('orderId') or latest_order.get('orderID') or latest_order.get('id'),
                    'pending_order': pending_order,
                })
                self.manager._set_runtime_action(bot, config, f"KEEP_ORDER {latest_order.get('orderId') or latest_order.get('orderID')}")
                self.manager._update_bot_runtime(bot, config, status='RUNNING')
                return

            cancelled = client.cancel_order(bot.symbol, int(latest_order.get('orderId') or latest_order.get('orderID')))
            cancelled['source'] = self.manager._exchange_source(bot, 'CANCEL')
            self.manager._audit_exchange_order(
                bot,
                cancelled,
                source=cancelled['source'],
                order_role='ENTRY',
                position_id=(runtime.get('active_order') or {}).get('position_id'),
            )
            active_order = runtime.get('active_order') or {}
            self.manager._upsert_order_ledger(
                bot,
                order_role='ENTRY',
                order_group_id=active_order.get('order_group_id') or self.manager._resolve_order_group_id(bot, active_order),
                client_order_id=active_order.get('client_order_id'),
                exchange_order_id=latest_order.get('orderId') or latest_order.get('orderID'),
                position_side=active_order.get('position_side'),
                side=active_order.get('side'),
                order_type=active_order.get('execution_type'),
                lifecycle_status='CANCELED',
                exchange_status='CANCELED',
                price=active_order.get('price'),
                quantity=active_order.get('orig_qty'),
                source_state='ENTRY_CANCELLED',
                metadata=cancelled,
            )
            self.manager._mark_order_group_closed(bot, config, 'CANCELED')
            runtime['active_order'] = None
            self.manager._set_runtime_action(
                bot,
                config,
                f"CANCEL_ORDER {latest_order.get('orderId') or latest_order.get('orderID')}",
                event_type='ENTRY_CANCELLED',
                details=cancelled,
            )
            self.manager._log_runtime_snapshot(bot, 'ORDER_CANCELLED_FOR_NEW_SIGNAL', {
                'signal_slot': signal_slot,
                'cancelled_order': cancelled,
                'replacement_signal': pending_order,
            })

        if not pending_order:
            self.manager._log_runtime_snapshot(bot, 'NO_PENDING_SIGNAL', {
                'signal_slot': signal_slot,
                'live_state': live_state,
            })
            self.manager._set_runtime_action(bot, config, 'NO_PENDING_SIGNAL', event_type='WORKER', details={
                'market_sync_slot': signal_slot,
                'strategy_state': live_state,
            })
            self.manager._update_bot_runtime(bot, config, status='RUNNING')
            return

        self.manager._log_runtime_snapshot(bot, 'PLACE_ORDER_REQUEST', {
            'signal_slot': signal_slot,
            'pending_order': pending_order,
            'allocated_capital_usd': bot.allocated_capital_usd,
        })
        self.manager._place_strategy_order(client, bot, pending_order, config, preset)
        self.manager._update_bot_runtime(bot, config, status='RUNNING')
