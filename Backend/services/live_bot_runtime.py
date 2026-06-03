"""Background runtime that executes managed live bots against configured futures exchanges."""
from __future__ import annotations

from datetime import datetime
import importlib
import json
import threading
from typing import Any, Dict, List, Optional, Tuple

from DB import (
    get_chart_data,
)
from repositories.exchange_account_repository import ExchangeAccountRepository
from repositories.bot_event_repository import BotEventRepository
from repositories.live_bot_exchange_order_repository import LiveBotExchangeOrderRepository
from repositories.bot_instance_repository import BotInstanceRepository
from services.bingx_standard_futures_client import (
    BingXStandardFuturesClient,
    FINAL_ORDER_STATUSES,
    OPEN_ORDER_STATUSES,
)
from services.live_order_operatorship import (
    extract_position_amt,
    extract_position_id,
    extract_position_side,
    protection_order_matches,
    summarize_unmanaged_order,
)
from services.live_market_sync import LiveMarketSyncService
from services.live_strategy_runtime import LiveStrategyRuntimeService
from services.live_execution_runtime import LiveExecutionRuntimeService
from services.live_strategy_registry import LiveStrategyRegistryService
from services.live_order_ledger_runtime import (
    LiveOrderLedgerRuntimeService,
    build_client_order_id,
    lifecycle_status_from_exchange,
    normalize_price_value,
    normalize_quantity_value,
)
from services.live_runtime_scheduler import LiveRuntimeSchedulerService
from services.live_runtime_utils import (
    _compact_json,
    _current_interval_slot,
    _extract_client_order_id,
    _extract_embedded_trigger,
    _extract_exchange_order_id,
    _filter_completed_candles,
    _fmt_value,
    _now_hcm_naive,
    _resolve_trailing_anchor_time,
    _short_bot_id,
    _to_float,
)
from utils.time_utils import hcm_now_naive

import logging

logger = logging.getLogger(__name__)

WORKER_SCAN_INTERVAL_SECONDS = 60


class LiveBotRuntimeManager:
    def __init__(self):
        self.account_repo = ExchangeAccountRepository()
        self.event_repo = BotEventRepository()
        self.bot_repo = BotInstanceRepository()
        self.order_ledger_repo = LiveBotExchangeOrderRepository()
        self.strategy_registry = LiveStrategyRegistryService()
        self._threads: Dict[str, threading.Thread] = {}
        self._stop_events: Dict[str, threading.Event] = {}
        self._lock = threading.Lock()
        self._market_sync_lock = threading.Lock()
        self._last_market_sync_slots: Dict[Tuple[str, str, str], str] = {}
        self._last_market_sync_cycle_slot: Optional[str] = None
        self._last_market_sync_cycle_state: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
        self._deferred_market_sync_cycle_slot: Optional[str] = None
        self._deferred_market_sync_thread: Optional[threading.Thread] = None
        self._filter_completed_candles = _filter_completed_candles
        self._to_float = _to_float
        self.OPEN_ORDER_STATUSES = OPEN_ORDER_STATUSES
        self.FINAL_ORDER_STATUSES = FINAL_ORDER_STATUSES
        self.market_sync_service = LiveMarketSyncService(self)
        self.strategy_runtime_service = LiveStrategyRuntimeService(self)
        self.execution_runtime_service = LiveExecutionRuntimeService(self)
        self.order_ledger_runtime_service = LiveOrderLedgerRuntimeService(self)
        self.scheduler_service = LiveRuntimeSchedulerService(self, WORKER_SCAN_INTERVAL_SECONDS)

    def _order_ledger_runtime(self) -> LiveOrderLedgerRuntimeService:
        service = getattr(self, 'order_ledger_runtime_service', None)
        if service is None:
            service = LiveOrderLedgerRuntimeService(self)
            self.order_ledger_runtime_service = service
        return service

    def _execution_runtime(self) -> LiveExecutionRuntimeService:
        service = getattr(self, 'execution_runtime_service', None)
        if service is None:
            service = LiveExecutionRuntimeService(self)
            self.execution_runtime_service = service
        return service

    def restore_active_bots(self) -> None:
        for bot in self.bot_repo.get_all_bots():
            if bot.status in {'READY', 'RUNNING', 'ERROR', 'STOPPING'}:
                self.start_bot(bot.bot_id)

    def start_bot(self, bot_id: str) -> None:
        with self._lock:
            thread = self._threads.get(bot_id)
            if thread and thread.is_alive():
                return

            stop_event = threading.Event()
            worker = threading.Thread(
                target=self._run_loop,
                args=(bot_id, stop_event),
                daemon=True,
                name=f'live-bot-{bot_id[:8]}',
            )
            self._stop_events[bot_id] = stop_event
            self._threads[bot_id] = worker
            worker.start()

    def stop_bot(self, bot_id: str) -> None:
        with self._lock:
            stop_event = self._stop_events.get(bot_id)
            if stop_event:
                stop_event.set()

    def _update_bot_runtime(self, bot, config: Dict[str, Any], status: Optional[str] = None) -> None:
        runtime = config.setdefault('runtime', {})
        runtime['last_heartbeat'] = hcm_now_naive().isoformat()
        config['executor_attached'] = True
        exchange = str(config.get('exchange') or config.get('provider') or 'live').lower()
        config['phase'] = f'{exchange}-live'
        payload = {
            'config_json': json.dumps(config),
            'last_heartbeat': hcm_now_naive(),
        }
        if status:
            payload['status'] = status
        self.bot_repo.update_bot(bot.bot_id, payload)

    def _set_runtime_action(
        self,
        bot,
        config: Dict[str, Any],
        action: str,
        *,
        event_type: Optional[str] = None,
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        runtime = config.setdefault('runtime', {})
        previous = runtime.get('last_action')
        runtime['last_action'] = action
        runtime['status_label'] = action
        if event_type and previous != action:
            self._log_event(bot.bot_id, event_type, action, details)

    def _log_event(self, bot_id: str, event_type: str, message: str, details: Optional[Dict[str, Any]] = None) -> None:
        try:
            self.event_repo.add_event(bot_id, event_type, message, details)
        except Exception as exc:
            logger.warning('Failed to persist bot event for %s: %s', bot_id, exc)

    def _log_runtime_snapshot(self, bot, label: str, details: Dict[str, Any]) -> None:
        strategy_key = getattr(bot, 'strategy_key', None) or '-'
        header = f"[BOT {_short_bot_id(getattr(bot, 'bot_id', None))}] [{strategy_key}] [{label}]"

        preferred_keys = [
            'signal_slot',
            'last_eval_slot',
            'market_sync_status',
            'market_sync_rows',
            'order_id',
            'order_status',
            'closed',
            'protections_changed',
            'mark_price',
            'position_id',
            'stop_price',
            'take_profit_price',
            'available_balance',
            'balance',
        ]
        segments = []
        consumed = set()
        for key in preferred_keys:
            if key in details:
                segments.append(f"{key}={_fmt_value(details.get(key))}")
                consumed.add(key)

        for key, value in details.items():
            if key in consumed:
                continue
            if isinstance(value, dict):
                segments.append(f"{key}={_compact_json(value)}")
            elif isinstance(value, list):
                segments.append(f"{key}[{len(value)}]={_compact_json(value)}")
            else:
                segments.append(f"{key}={_fmt_value(value)}")

        logger.info('%s %s', header, ' | '.join(segments) if segments else 'no-details')

    def _log_runtime_snapshot_once_per_slot(
        self,
        bot,
        config: Dict[str, Any],
        label: str,
        slot: Optional[str],
        details: Dict[str, Any],
    ) -> None:
        runtime = config.setdefault('runtime', {})
        snapshot_slots = runtime.setdefault('logged_snapshot_slots', {})
        if snapshot_slots.get(label) == slot:
            return
        self._log_runtime_snapshot(bot, label, details)
        snapshot_slots[label] = slot

    def _mark_bot_error(self, bot, config: Dict[str, Any], error_message: str) -> None:
        runtime = config.setdefault('runtime', {})
        runtime['last_error'] = error_message
        runtime['status_label'] = 'ERROR'
        logger.error('Live bot %s error: %s', bot.bot_id, error_message)
        self._log_event(bot.bot_id, 'ERROR', error_message, {'bot_id': bot.bot_id})
        self._update_bot_runtime(bot, config, status='ERROR')

    def _load_strategy_module(self, preset):
        return importlib.import_module(preset.module_path)

    def _build_bingx_client(self, account) -> BingXStandardFuturesClient:
        from utils.credential_crypto import decrypt_credential

        return BingXStandardFuturesClient(
            api_key=decrypt_credential(account.api_key),
            api_secret=decrypt_credential(account.api_secret),
            demo=bool(account.is_testnet),
        )

    def _get_account_by_id(self, account_id: str):
        account_repo = getattr(self, 'account_repo', None)
        if account_repo:
            return account_repo.get_by_account_id(account_id)
        return None

    @staticmethod
    def _account_exchange(account) -> str:
        return str(getattr(account, 'exchange', '') or 'BINGX').strip().upper()

    def _build_exchange_client(self, account):
        exchange = self._account_exchange(account)
        if exchange == 'BINGX':
            return self._build_bingx_client(account)
        raise RuntimeError(f'Live trading is BingX-only; unsupported account exchange: {exchange}')

    def _exchange_source(self, bot, suffix: str | None = None) -> str:
        config = {}
        try:
            bot_config = json.loads(bot.config_json) if getattr(bot, 'config_json', None) else {}
            config.update(bot_config or {})
        except Exception:
            pass
        exchange = str(config.get('exchange') or config.get('provider') or '').upper()
        if not exchange:
            try:
                account = self._get_account_by_id(bot.account_id)
                exchange = self._account_exchange(account)
            except Exception:
                exchange = 'EXCHANGE'
        label = f'BOT:{bot.bot_id}:{exchange}'
        return f'{label}_{suffix}' if suffix else label

    def _get_strategy_market_spec(self, preset, bot) -> Dict[str, Any]:
        config = {}
        try:
            config = json.loads(preset.config_json) if preset.config_json else {}
        except json.JSONDecodeError:
            config = {}
        intervals = config.get('intervals') or {}
        module = self._load_strategy_module(preset)
        provider = str(getattr(module, 'PROVIDER', 'bingx')).strip().lower()
        return {
            'symbol': bot.symbol or getattr(module, 'SYMBOL', preset.symbol),
            'provider': provider,
            'signal_interval': intervals.get('signal') or getattr(module, 'SIGNAL_INTERVAL', '4h'),
            'intrabar_interval': intervals.get('intrabar') or getattr(module, 'INTRABAR_INTERVAL', '15m'),
        }

    def _fetch_bingx_klines_range(
        self,
        client: BingXStandardFuturesClient,
        symbol: str,
        interval: str,
        start_date: datetime,
        end_date: datetime,
    ) -> int:
        return self.market_sync_service.fetch_bingx_klines_range(client, symbol, interval, start_date, end_date)

    def _fetch_binance_klines_range(
        self,
        symbol: str,
        interval: str,
        start_date: datetime,
        end_date: datetime,
    ) -> int:
        return self.market_sync_service.fetch_binance_klines_range(symbol, interval, start_date, end_date)

    def _sync_market_interval(self, client: BingXStandardFuturesClient, symbol: str, provider: str, interval: str) -> int:
        return self.market_sync_service.sync_market_interval(client, symbol, provider, interval)

    def _sync_market_data_if_due(self) -> Dict[Tuple[str, str, str], Dict[str, Any]]:
        return self.market_sync_service.sync_market_data_if_due()

    def _evaluate_strategy(self, bot, preset, config: Dict[str, Any]) -> Dict[str, Any]:
        return self.strategy_runtime_service.evaluate_strategy(bot, preset, config)

    def _sync_active_order(self, client: BingXStandardFuturesClient, bot, config: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        runtime = config.setdefault('runtime', {})
        active_order = runtime.get('active_order')
        if not active_order or not active_order.get('order_id'):
            return None

        latest = client.get_order(bot.symbol, int(active_order['order_id']))
        latest_order_id = latest.get('orderId') or latest.get('orderID') or latest.get('id') or active_order.get('order_id')
        latest_client_id = latest.get('clientOrderId') or latest.get('clientOrderID') or active_order.get('client_order_id')
        latest_price = latest.get('price') or latest.get('avgPrice') or active_order.get('price')
        latest_qty = latest.get('origQty') or latest.get('quantity') or active_order.get('orig_qty')
        latest_status = latest.get('status') or active_order.get('status')
        latest_update_time = latest.get('updateTime') or latest.get('updatedTime')
        latest['source'] = self._exchange_source(bot)
        self._audit_exchange_order(bot, latest, source=latest['source'], order_role='ENTRY')
        updated_active_order = {
            **active_order,
            'order_id': latest_order_id,
            'client_order_id': latest_client_id,
            'status': latest_status,
            'side': latest.get('side') or active_order.get('side'),
            'price': latest_price,
            'orig_qty': latest_qty,
            'update_time': latest_update_time,
        }
        latest_position_id = extract_position_id(latest)
        if latest_position_id:
            updated_active_order['position_id'] = latest_position_id
        if str(latest_status or '').upper() == 'FILLED' and latest_update_time and not updated_active_order.get('filled_at'):
            updated_active_order['filled_at'] = latest_update_time
        runtime['active_order'] = updated_active_order
        self._upsert_order_ledger(
            bot,
            order_role='ENTRY',
            order_group_id=runtime['active_order'].get('order_group_id') or self._resolve_order_group_id(bot, runtime['active_order']),
            client_order_id=runtime['active_order'].get('client_order_id'),
            exchange_order_id=latest_order_id,
            position_side=runtime['active_order'].get('position_side'),
            side=runtime['active_order'].get('side'),
            order_type=runtime['active_order'].get('execution_type') or latest.get('type'),
            lifecycle_status=self._lifecycle_status_from_exchange(latest_status, default='PLACED'),
            exchange_status=latest_status,
            price=runtime['active_order'].get('price'),
            quantity=runtime['active_order'].get('orig_qty'),
            source_state='RUNTIME_SYNC',
            metadata={
                'decision_idx': runtime['active_order'].get('decision_idx'),
                'created_time': runtime['active_order'].get('created_time'),
                'position_id': runtime['active_order'].get('position_id'),
            },
        )
        return latest

    def _recover_active_order_from_ledger(
        self,
        client: BingXStandardFuturesClient,
        bot,
        config: Dict[str, Any],
    ) -> Optional[Dict[str, Any]]:
        runtime = config.setdefault('runtime', {})
        active_order = runtime.get('active_order') or {}
        if active_order.get('order_id') or active_order.get('client_order_id'):
            return active_order

        rows = [
            row for row in self.order_ledger_repo.list_active_for_bot(bot.bot_id)
            if str(row.order_role or '').upper() == 'ENTRY'
        ]
        if not rows:
            return None

        for row in rows:
            if not row.exchange_order_id:
                continue
            order = self._fetch_exchange_order_by_id(client, bot.symbol, row.exchange_order_id)
            if not order:
                continue
            exchange_status = str(order.get('status') or row.exchange_status or '').upper()
            if exchange_status not in OPEN_ORDER_STATUSES and exchange_status != 'FILLED':
                self._upsert_order_ledger(
                    bot,
                    order_role='ENTRY',
                    order_group_id=row.order_group_id,
                    client_order_id=row.client_order_id,
                    exchange_order_id=row.exchange_order_id,
                    position_side=row.position_side,
                    side=row.side,
                    order_type=row.order_type,
                    lifecycle_status=self._lifecycle_status_from_exchange(exchange_status, default=row.lifecycle_status or 'PLACED'),
                    exchange_status=exchange_status,
                    price=row.price,
                    quantity=row.quantity,
                    source_state='STARTUP_RECONCILE_FINAL',
                    metadata=order,
                )
                continue

            recovered = {
                'order_id': row.exchange_order_id,
                'client_order_id': row.client_order_id or _extract_client_order_id(order),
                'status': exchange_status or row.exchange_status or row.lifecycle_status,
                'side': row.side or order.get('side'),
                'price': row.price or order.get('price') or order.get('avgPrice'),
                'orig_qty': row.quantity or order.get('origQty') or order.get('quantity'),
                'execution_type': row.order_type or order.get('type') or 'LIMIT',
                'position_side': row.position_side or order.get('positionSide'),
                'position_id': extract_position_id(order),
                'order_group_id': row.order_group_id,
                'placed_at': str(row.created_at or hcm_now_naive().isoformat()),
                'filled_at': (order.get('updateTime') or order.get('updatedTime')) if exchange_status == 'FILLED' else None,
                'provider': str(config.get('provider') or config.get('exchange') or self._exchange_source(bot).split(':')[-1]).lower(),
            }
            metadata = {}
            try:
                metadata = json.loads(row.metadata_json or '{}')
            except Exception:
                metadata = {}
            if isinstance(metadata, dict):
                recovered['stop_price'] = metadata.get('stop_price') or metadata.get('stopPrice')
                recovered['take_profit_price'] = metadata.get('take_profit_price') or metadata.get('takeProfitPrice')
                recovered['decision_idx'] = metadata.get('decision_idx')
                recovered['created_time'] = metadata.get('created_time')

            runtime['active_order'] = recovered
            self._upsert_order_ledger(
                bot,
                order_role='ENTRY',
                order_group_id=row.order_group_id,
                client_order_id=recovered.get('client_order_id'),
                exchange_order_id=row.exchange_order_id,
                position_side=recovered.get('position_side'),
                side=recovered.get('side'),
                order_type=recovered.get('execution_type'),
                lifecycle_status=self._lifecycle_status_from_exchange(exchange_status, default='OPEN'),
                exchange_status=exchange_status,
                price=recovered.get('price'),
                quantity=recovered.get('orig_qty'),
                source_state='STARTUP_RECONCILE_RECOVERED',
                metadata=order,
            )
            self._log_runtime_snapshot(bot, 'STARTUP_RECONCILED_ACTIVE_ORDER', {
                'order_id': recovered.get('order_id'),
                'client_order_id': recovered.get('client_order_id'),
                'order_status': recovered.get('status'),
                'position_id': recovered.get('position_id'),
                'order_group_id': recovered.get('order_group_id'),
            })
            return recovered

        return None

    def _recover_live_trailing_extreme(
        self,
        bot,
        config: Dict[str, Any],
        active_order: Dict[str, Any],
        side: str,
    ) -> Optional[float]:
        return self._execution_runtime()._recover_live_trailing_extreme(bot, config, active_order, side)

    @staticmethod
    def _lifecycle_status_from_exchange(status: Any, *, default: str = 'PLACED') -> str:
        return lifecycle_status_from_exchange(status, default=default)

    @staticmethod
    def _normalize_price_value(value: Any) -> Optional[float]:
        return normalize_price_value(value)

    @staticmethod
    def _normalize_quantity_value(value: Any) -> Optional[float]:
        return normalize_quantity_value(value)

    def _resolve_order_group_id(self, bot, order_state: Dict[str, Any]) -> str:
        return self._order_ledger_runtime().resolve_order_group_id(bot, order_state)

    @staticmethod
    def _build_client_order_id(role: str, group_id: str) -> str:
        return build_client_order_id(role, group_id)

    def _upsert_order_ledger(
        self,
        bot,
        *,
        order_role: str,
        order_group_id: str,
        client_order_id: Optional[str],
        exchange_order_id: Any = None,
        position_side: Optional[str] = None,
        side: Optional[str] = None,
        order_type: Optional[str] = None,
        lifecycle_status: str = 'PENDING_SUBMIT',
        exchange_status: Optional[str] = None,
        trigger_price: Any = None,
        price: Any = None,
        quantity: Any = None,
        source_state: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        self._order_ledger_runtime().upsert_order_ledger(
            bot,
            order_role=order_role,
            order_group_id=order_group_id,
            client_order_id=client_order_id,
            exchange_order_id=exchange_order_id,
            position_side=position_side,
            side=side,
            order_type=order_type,
            lifecycle_status=lifecycle_status,
            exchange_status=exchange_status,
            trigger_price=trigger_price,
            price=price,
            quantity=quantity,
            source_state=source_state,
            metadata=metadata,
        )

    def _audit_exchange_order(
        self,
        bot,
        order_payload: Optional[Dict[str, Any]],
        *,
        source: str,
        order_role: Optional[str] = None,
        position_id: Optional[Any] = None,
    ) -> None:
        self._order_ledger_runtime().audit_exchange_order(
            bot,
            order_payload,
            source=source,
            position_id=position_id,
            order_role=order_role,
        )

    def _sync_runtime_protection_orders_from_ledger(self, bot, config: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
        runtime = config.setdefault('runtime', {})
        active_order = runtime.get('active_order') or {}
        order_group_id = self._resolve_order_group_id(bot, active_order)
        rows = self.order_ledger_repo.list_active_for_group(bot.bot_id, order_group_id)
        grouped: Dict[str, Dict[str, Any]] = {}
        for row in rows:
            if row.order_role == 'STOP_LOSS':
                metadata = {}
                try:
                    metadata = json.loads(row.metadata_json or '{}')
                except Exception:
                    metadata = {}
                order_meta = metadata.get('order') or {}
                grouped['stop_loss'] = {
                    'order_id': row.exchange_order_id or _extract_exchange_order_id(order_meta),
                    'client_order_id': row.client_order_id or _extract_client_order_id(order_meta),
                    'trigger_price': row.trigger_price or _to_float(order_meta.get('stopPrice')),
                    'type': row.order_type or 'STOP_MARKET',
                    'lifecycle_status': row.lifecycle_status,
                }
            elif row.order_role == 'TAKE_PROFIT':
                metadata = {}
                try:
                    metadata = json.loads(row.metadata_json or '{}')
                except Exception:
                    metadata = {}
                order_meta = metadata.get('order') or {}
                grouped['take_profit'] = {
                    'order_id': row.exchange_order_id or _extract_exchange_order_id(order_meta),
                    'client_order_id': row.client_order_id or _extract_client_order_id(order_meta),
                    'trigger_price': row.trigger_price or _to_float(order_meta.get('stopPrice')),
                    'type': row.order_type or 'TAKE_PROFIT_MARKET',
                    'lifecycle_status': row.lifecycle_status,
                }
        runtime['protection_orders'] = grouped
        return grouped

    def _tracked_protection_orders_from_runtime(self, active_order: Dict[str, Any], runtime: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
        protection_orders = runtime.get('protection_orders') or {}
        stop_loss = protection_orders.get('stop_loss') or {}
        take_profit = protection_orders.get('take_profit') or {}

        if active_order.get('sl_order_id') and not stop_loss.get('order_id'):
            stop_loss = {
                **stop_loss,
                'order_id': active_order.get('sl_order_id'),
                'client_order_id': active_order.get('sl_client_order_id'),
                'trigger_price': active_order.get('sl_trigger_price'),
                'position_id': active_order.get('position_id'),
                'type': 'STOP_MARKET',
            }
        if active_order.get('tp_order_id') and not take_profit.get('order_id'):
            take_profit = {
                **take_profit,
                'order_id': active_order.get('tp_order_id'),
                'client_order_id': active_order.get('tp_client_order_id'),
                'trigger_price': active_order.get('tp_trigger_price'),
                'position_id': active_order.get('position_id'),
                'type': 'TAKE_PROFIT_MARKET',
            }
        return {
            'stop_loss': stop_loss,
            'take_profit': take_profit,
        }

    def _persist_runtime_protection_state(self, active_order: Dict[str, Any], runtime: Dict[str, Any], protection_orders: Dict[str, Dict[str, Any]]) -> None:
        stop_loss = protection_orders.get('stop_loss') or {}
        take_profit = protection_orders.get('take_profit') or {}
        runtime['protection_orders'] = {
            'stop_loss': stop_loss,
            'take_profit': take_profit,
        }
        active_order['sl_order_id'] = stop_loss.get('order_id')
        active_order['sl_client_order_id'] = stop_loss.get('client_order_id')
        active_order['sl_trigger_price'] = stop_loss.get('trigger_price')
        active_order['tp_order_id'] = take_profit.get('order_id')
        active_order['tp_client_order_id'] = take_profit.get('client_order_id')
        active_order['tp_trigger_price'] = take_profit.get('trigger_price')
        runtime['active_order'] = active_order

    def _mark_stale_protection_rows_replaced(
        self,
        bot,
        order_group_id: str,
        protection_orders: Dict[str, Dict[str, Any]],
    ) -> None:
        keep_client_ids = [
            (protection_orders.get('stop_loss') or {}).get('client_order_id'),
            (protection_orders.get('take_profit') or {}).get('client_order_id'),
        ]
        try:
            if hasattr(self.order_ledger_repo, 'mark_stale_protection_orders_for_bot_inactive'):
                self.order_ledger_repo.mark_stale_protection_orders_for_bot_inactive(
                    bot.bot_id,
                    keep_client_ids,
                    lifecycle_status='REPLACED',
                )
                return
            self.order_ledger_repo.mark_stale_protection_orders_inactive(
                bot.bot_id,
                order_group_id,
                keep_client_ids,
                lifecycle_status='REPLACED',
            )
        except Exception as exc:
            logger.warning('Failed to mark stale protection rows for %s: %s', bot.bot_id, exc)

    def _fetch_exchange_order_by_id(self, client: BingXStandardFuturesClient, symbol: str, order_id: Any) -> Optional[Dict[str, Any]]:
        try:
            resolved_order_id = int(order_id)
        except (TypeError, ValueError):
            return None
        try:
            order = client.get_order(symbol, resolved_order_id)
        except Exception:
            return None
        return order if isinstance(order, dict) else None

    def _entry_order_matches_pending(
        self,
        order: Dict[str, Any],
        pending_order: Dict[str, Any],
        *,
        order_id: Any = None,
        client_order_id: Optional[str] = None,
        position_side: Optional[str] = None,
    ) -> bool:
        status = str((order or {}).get('status') or '').upper()
        if status not in OPEN_ORDER_STATUSES:
            return False

        order_type = str((order or {}).get('type') or '').upper()
        if order_type in {'STOP_MARKET', 'TAKE_PROFIT_MARKET'}:
            return False

        expected_order_id = None
        try:
            expected_order_id = int(order_id) if order_id is not None else None
        except (TypeError, ValueError):
            expected_order_id = None
        actual_order_id = _extract_exchange_order_id(order)
        expected_client_id = str(client_order_id or '').strip()
        actual_client_id = _extract_client_order_id(order)

        id_matches = bool(expected_order_id and actual_order_id == expected_order_id)
        client_id_matches = bool(expected_client_id and actual_client_id == expected_client_id)
        if not id_matches and not client_id_matches:
            return False

        actual_position_side = extract_position_side(order)
        expected_position_side = str(position_side or '').upper().strip()
        if expected_position_side and actual_position_side and actual_position_side != expected_position_side:
            return False

        return self._same_signal(order, pending_order)

    def _confirm_open_entry_on_exchange(
        self,
        client: BingXStandardFuturesClient,
        bot,
        pending_order: Dict[str, Any],
        *,
        order_id: Any = None,
        client_order_id: Optional[str] = None,
        position_side: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        if order_id:
            order = self._fetch_exchange_order_by_id(client, bot.symbol, order_id)
            if order and self._entry_order_matches_pending(
                order,
                pending_order,
                order_id=order_id,
                client_order_id=client_order_id,
                position_side=position_side,
            ):
                return order

        try:
            orders = client.get_open_orders(symbol=bot.symbol, limit=100)
        except Exception:
            return None
        if not isinstance(orders, list):
            return None

        for order in orders:
            if self._entry_order_matches_pending(
                order,
                pending_order,
                order_id=order_id,
                client_order_id=client_order_id,
                position_side=position_side,
            ):
                return order
        return None

    def _mark_entry_missing_on_exchange(
        self,
        bot,
        *,
        order_group_id: Optional[str],
        client_order_id: Optional[str],
        exchange_order_id: Any = None,
        position_side: Optional[str] = None,
        side: Optional[str] = None,
        order_type: Optional[str] = None,
        price: Any = None,
        quantity: Any = None,
        source_state: str = 'ENTRY_MISSING_ON_EXCHANGE',
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        if not order_group_id or not client_order_id:
            return
        self._upsert_order_ledger(
            bot,
            order_role='ENTRY',
            order_group_id=order_group_id,
            client_order_id=client_order_id,
            exchange_order_id=exchange_order_id,
            position_side=position_side,
            side=side,
            order_type=order_type,
            lifecycle_status='MISSING_ON_EXCHANGE',
            exchange_status='MISSING_ON_EXCHANGE',
            price=price,
            quantity=quantity,
            source_state=source_state,
            metadata=metadata,
        )

    def _sync_runtime_protection_orders_from_exchange_ids(
        self,
        client: BingXStandardFuturesClient,
        bot,
        config: Dict[str, Any],
    ) -> Dict[str, Dict[str, Any]]:
        return self._execution_runtime()._sync_runtime_protection_orders_from_exchange_ids(client, bot, config)

    def _mark_order_group_closed(self, bot, config: Dict[str, Any], lifecycle_status: str) -> None:
        self._order_ledger_runtime().mark_order_group_closed(bot, config, lifecycle_status)

    def _bot_has_owned_order_context(self, runtime: Dict[str, Any]) -> bool:
        return self._execution_runtime()._bot_has_owned_order_context(runtime)
    def _log_foreign_positions(
        self,
        client: BingXStandardFuturesClient,
        bot,
        config: Dict[str, Any],
    ) -> None:
        self._execution_runtime()._log_foreign_positions(client, bot, config)
    def _bind_position_to_order(self, client: BingXStandardFuturesClient, bot, config: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        return self._execution_runtime()._bind_position_to_order(client, bot, config)
    def _sync_position(self, client: BingXStandardFuturesClient, bot, config: Dict[str, Any]) -> Dict[str, Any]:
        return self._execution_runtime()._sync_position(client, bot, config)
    def _sync_account_state(self, client: BingXStandardFuturesClient, config: Dict[str, Any]) -> Dict[str, Any]:
        return self._execution_runtime()._sync_account_state(client, config)
    def _apply_live_trailing(self, bot, config: Dict[str, Any], position: Dict[str, Any]) -> bool:
        return self._execution_runtime()._apply_live_trailing(bot, config, position)
    def _cancel_protection_orders(self, client: BingXStandardFuturesClient, bot, config: Dict[str, Any]) -> bool:
        return self._execution_runtime()._cancel_protection_orders(client, bot, config)
    def _get_exchange_protection_orders(
        self,
        client: BingXStandardFuturesClient,
        bot,
        active_order: Dict[str, Any],
        *,
        relaxed_match: bool = False,
    ) -> Dict[str, List[Dict[str, Any]]]:
        return self._execution_runtime()._get_exchange_protection_orders(
            client,
            bot,
            active_order,
            relaxed_match=relaxed_match,
        )
    def _sync_runtime_protection_orders_from_exchange(
        self,
        client: BingXStandardFuturesClient,
        bot,
        config: Dict[str, Any],
        *,
        relaxed_match: bool = False,
    ) -> bool:
        return self._execution_runtime()._sync_runtime_protection_orders_from_exchange(
            client,
            bot,
            config,
            relaxed_match=relaxed_match,
        )

    def _cancel_exchange_protection_orders(
        self,
        client: BingXStandardFuturesClient,
        bot,
        config: Dict[str, Any],
    ) -> bool:
        return self._execution_runtime()._cancel_exchange_protection_orders(client, bot, config)
    def _ensure_protection_orders(
        self,
        client: BingXStandardFuturesClient,
        bot,
        config: Dict[str, Any],
        *,
        force_refresh: bool = False,
    ) -> bool:
        return self._execution_runtime()._ensure_protection_orders(
            client,
            bot,
            config,
            force_refresh=force_refresh,
        )
    def _warn_unmanaged_exchange_orders(
        self,
        client: BingXStandardFuturesClient,
        bot,
        config: Dict[str, Any],
    ) -> None:
        runtime = config.setdefault('runtime', {})
        try:
            orders = client.get_open_orders(symbol=bot.symbol, limit=100)
        except Exception:
            return
        if not isinstance(orders, list):
            return

        managed_order_ids = set()
        managed_client_ids = set()
        managed_position_ids = set()
        for other in self.bot_repo.get_all_bots():
            if other.account_id != bot.account_id or other.symbol != bot.symbol or not other.config_json:
                continue
            try:
                other_config = json.loads(other.config_json)
            except Exception:
                continue
            active_order = ((other_config.get('runtime') or {}).get('active_order') or {})
            active_position_id = extract_position_id(active_order)
            if active_position_id:
                managed_position_ids.add(active_position_id)
            for key in ('order_id', 'sl_order_id', 'tp_order_id'):
                try:
                    if active_order.get(key) is not None:
                        managed_order_ids.add(int(active_order.get(key)))
                except (TypeError, ValueError):
                    pass
            for key in ('client_order_id', 'sl_client_order_id', 'tp_client_order_id'):
                client_order_id = str(active_order.get(key) or '').strip()
                if client_order_id:
                    managed_client_ids.add(client_order_id)

        unmanaged = []
        for order in orders:
            status = str(order.get('status') or '').upper()
            if status not in OPEN_ORDER_STATUSES:
                continue
            order_id = _extract_exchange_order_id(order)
            client_order_id = _extract_client_order_id(order)
            position_id = extract_position_id(order)
            if order_id in managed_order_ids or client_order_id in managed_client_ids or position_id in managed_position_ids:
                continue
            unmanaged.append(summarize_unmanaged_order(order))

        signature = json.dumps(unmanaged, sort_keys=True, ensure_ascii=False, default=str) if unmanaged else ''
        if signature and runtime.get('last_unmanaged_orders_signature') != signature:
            runtime['last_unmanaged_orders_signature'] = signature
            self._log_runtime_snapshot(bot, 'UNMANAGED_EXCHANGE_ORDERS', {
                'symbol': bot.symbol,
                'count': len(unmanaged),
                'orders': unmanaged,
            })
        elif not signature:
            runtime['last_unmanaged_orders_signature'] = ''

    def _close_position_if_triggered(self, client: BingXStandardFuturesClient, bot, config: Dict[str, Any], position: Dict[str, Any]) -> bool:
        runtime = config.setdefault('runtime', {})
        active_order = runtime.get('active_order') or {}
        position_id = active_order.get('position_id')
        if not position_id:
            return False

        mark_price = _to_float(position.get('markPrice') or position.get('lastPrice'))
        stop_price = _to_float(active_order.get('stop_price'))
        take_profit_price = _to_float(active_order.get('take_profit_price'))
        side = str(active_order.get('side') or '').upper()
        if mark_price <= 0 or side not in {'BUY', 'SELL'}:
            return False

        hit_reason = None
        if side == 'BUY':
            if stop_price and mark_price <= stop_price:
                hit_reason = 'STOP_LOSS'
            elif take_profit_price and mark_price >= take_profit_price:
                hit_reason = 'TAKE_PROFIT'
        else:
            if stop_price and mark_price >= stop_price:
                hit_reason = 'STOP_LOSS'
            elif take_profit_price and mark_price <= take_profit_price:
                hit_reason = 'TAKE_PROFIT'

        if not hit_reason:
            return False

        closed = client.close_position(bot.symbol, str(position_id))
        closed['source'] = self._exchange_source(bot, 'CLOSE')
        self._audit_exchange_order(
            bot,
            closed,
            source=closed['source'],
            order_role='CLOSE',
            position_id=position_id,
        )
        self._set_runtime_action(bot, config, f'{hit_reason}_CLOSE positionId={position_id}', event_type=hit_reason, details={
            'position_id': position_id,
            'mark_price': mark_price,
        })
        return True

    @staticmethod
    def _same_signal(order_state: Dict[str, Any], pending_order: Dict[str, Any]) -> bool:
        try:
            current_price = float(order_state.get('price') or 0.0)
            target_price = float(pending_order.get('entry_price') or 0.0)
        except (TypeError, ValueError):
            return False
        if str(order_state.get('side', '')).upper() != str(pending_order.get('side', '')).upper():
            return False
        return abs(current_price - target_price) <= max(target_price * 0.0005, 1.0)

    def _reuse_existing_open_entry_if_any(
        self,
        client: BingXStandardFuturesClient,
        bot,
        pending_order: Dict[str, Any],
        config: Dict[str, Any],
        *,
        order_group_id: str,
        position_side: str,
        execution_type: str,
    ) -> Optional[Dict[str, Any]]:
        runtime = config.setdefault('runtime', {})
        active_order = runtime.get('active_order') or {}
        active_status = str(active_order.get('status') or '').upper()
        if active_order and active_status in self.OPEN_ORDER_STATUSES and self._same_signal(active_order, pending_order):
            exchange_order = self._confirm_open_entry_on_exchange(
                client,
                bot,
                pending_order,
                order_id=active_order.get('order_id'),
                client_order_id=active_order.get('client_order_id'),
                position_side=active_order.get('position_side') or position_side,
            )
            if not exchange_order:
                self._mark_entry_missing_on_exchange(
                    bot,
                    order_group_id=active_order.get('order_group_id') or order_group_id,
                    client_order_id=active_order.get('client_order_id'),
                    exchange_order_id=active_order.get('order_id'),
                    position_side=active_order.get('position_side') or position_side,
                    side=active_order.get('side') or pending_order.get('side'),
                    order_type=active_order.get('execution_type') or execution_type,
                    price=active_order.get('price'),
                    quantity=active_order.get('orig_qty'),
                    metadata={
                        'reason': 'Runtime active entry was not found in BingX open orders before duplicate skip',
                        'pending_order': pending_order,
                    },
                )
                runtime['active_order'] = None
                self._log_runtime_snapshot(bot, 'PLACE_ORDER_DUPLICATE_STALE_RUNTIME_CLEARED', {
                    'signal_slot': _current_interval_slot(str(active_order.get('intrabar_interval') or '15m')),
                    'order_id': active_order.get('order_id'),
                    'client_order_id': active_order.get('client_order_id'),
                    'order_status': active_order.get('status'),
                    'pending_order': pending_order,
                })
            else:
                exchange_order_id = exchange_order.get('orderId') or exchange_order.get('orderID') or exchange_order.get('id')
                exchange_client_id = exchange_order.get('clientOrderId') or exchange_order.get('clientOrderID') or active_order.get('client_order_id')
                exchange_status = exchange_order.get('status') or active_order.get('status')
                runtime['active_order'] = {
                    **active_order,
                    'order_id': exchange_order_id or active_order.get('order_id'),
                    'client_order_id': exchange_client_id,
                    'status': exchange_status,
                    'price': exchange_order.get('price') or exchange_order.get('avgPrice') or active_order.get('price'),
                    'orig_qty': exchange_order.get('origQty') or exchange_order.get('quantity') or active_order.get('orig_qty'),
                    'position_side': exchange_order.get('positionSide') or active_order.get('position_side') or position_side,
                }
                confirmed_active_order = runtime.get('active_order') or {}
                self._log_runtime_snapshot(bot, 'PLACE_ORDER_SKIPPED_DUPLICATE', {
                    'signal_slot': _current_interval_slot(str(confirmed_active_order.get('intrabar_interval') or '15m')),
                    'order_id': confirmed_active_order.get('order_id'),
                    'order_status': confirmed_active_order.get('status'),
                    'pending_order': pending_order,
                })
                return {
                    'orderId': confirmed_active_order.get('order_id'),
                    'clientOrderId': confirmed_active_order.get('client_order_id'),
                    'status': confirmed_active_order.get('status'),
                    'price': confirmed_active_order.get('price'),
                    'origQty': confirmed_active_order.get('orig_qty'),
                    'positionID': confirmed_active_order.get('position_id'),
                }

        ledger_rows = self.order_ledger_repo.list_active_for_group(bot.bot_id, order_group_id)
        entry_rows = [
            row for row in ledger_rows
            if str(row.order_role or '').upper() == 'ENTRY'
            and str(row.side or '').upper() == str(pending_order.get('side') or '').upper()
        ]
        if not entry_rows:
            return None

        def _price_matches(row) -> bool:
            try:
                row_price = float(row.price or 0.0)
                target_price = float(pending_order.get('entry_price') or 0.0)
            except (TypeError, ValueError):
                return False
            return abs(row_price - target_price) <= max(target_price * 0.0005, 1.0)

        matching_rows = [row for row in entry_rows if _price_matches(row)]
        if not matching_rows:
            return None

        existing = None
        exchange_order = None
        for row in matching_rows:
            confirmed = self._confirm_open_entry_on_exchange(
                client,
                bot,
                pending_order,
                order_id=row.exchange_order_id,
                client_order_id=row.client_order_id,
                position_side=row.position_side or position_side,
            )
            if confirmed:
                existing = row
                exchange_order = confirmed
                break
            self._mark_entry_missing_on_exchange(
                bot,
                order_group_id=row.order_group_id,
                client_order_id=row.client_order_id,
                exchange_order_id=row.exchange_order_id,
                position_side=row.position_side or position_side,
                side=row.side or pending_order.get('side'),
                order_type=row.order_type or execution_type,
                price=row.price,
                quantity=row.quantity,
                metadata={
                    'reason': 'Ledger entry was not found in BingX open orders before duplicate skip',
                    'pending_order': pending_order,
                },
            )
            self._log_runtime_snapshot(bot, 'PLACE_ORDER_LEDGER_DUPLICATE_MISSING_ON_EXCHANGE', {
                'signal_slot': _current_interval_slot(str(active_order.get('intrabar_interval') or '15m')),
                'order_id': row.exchange_order_id,
                'client_order_id': row.client_order_id,
                'order_status': row.exchange_status or row.lifecycle_status,
                'pending_order': pending_order,
            })
        if not existing or not exchange_order:
            return None

        runtime['active_order'] = {
            'order_id': exchange_order.get('orderId') or exchange_order.get('orderID') or exchange_order.get('id') or existing.exchange_order_id,
            'client_order_id': exchange_order.get('clientOrderId') or exchange_order.get('clientOrderID') or existing.client_order_id,
            'status': exchange_order.get('status') or existing.exchange_status or 'PENDING',
            'side': pending_order.get('side'),
            'price': exchange_order.get('price') or exchange_order.get('avgPrice') or existing.price or pending_order.get('entry_price'),
            'orig_qty': exchange_order.get('origQty') or exchange_order.get('quantity') or existing.quantity,
            'stop_price': pending_order.get('stop_price'),
            'take_profit_price': pending_order.get('take_profit_price'),
            'base_ratio': config.get('base_ratio'),
            'tp_r_multiple': config.get('tp_r_multiple'),
            'execution_type': execution_type,
            'setup_entry_price': pending_order.get('setup_entry_price') or pending_order.get('entry_price'),
            'protection_embedded': False,
            'trail_step_count': int(active_order.get('trail_step_count') or 0),
            'trailing_adjustments': int(active_order.get('trailing_adjustments') or 0),
            'decision_idx': pending_order.get('decision_idx'),
            'created_time': pending_order.get('created_time'),
            'placed_at': hcm_now_naive().isoformat(),
            'filled_at': None,
            'position_side': position_side,
            'position_id': None,
            'order_group_id': order_group_id,
            'intrabar_interval': active_order.get('intrabar_interval') or '15m',
            'provider': active_order.get('provider') or str(config.get('provider') or '').lower() or 'bingx',
            'max_favorable_price': float(pending_order.get('entry_price') or 0.0),
            'min_favorable_price': None,
        }
        self._log_runtime_snapshot(bot, 'PLACE_ORDER_SKIPPED_LEDGER_DUPLICATE', {
            'signal_slot': _current_interval_slot(str((runtime['active_order'] or {}).get('intrabar_interval') or '15m')),
            'order_id': (runtime['active_order'] or {}).get('order_id'),
            'order_status': (runtime['active_order'] or {}).get('status'),
            'pending_order': pending_order,
        })
        return {
            'orderId': (runtime['active_order'] or {}).get('order_id'),
            'clientOrderId': (runtime['active_order'] or {}).get('client_order_id'),
            'status': (runtime['active_order'] or {}).get('status'),
            'price': (runtime['active_order'] or {}).get('price'),
            'origQty': (runtime['active_order'] or {}).get('orig_qty'),
            'positionID': None,
        }

    def _place_strategy_order(self, client: BingXStandardFuturesClient, bot, pending_order: Dict[str, Any], config: Dict[str, Any], preset=None) -> Dict[str, Any]:
        side = str(pending_order.get('side', '')).upper()
        entry_price = float(pending_order.get('entry_price') or 0.0)
        quantity = float(bot.allocated_capital_usd or 0.0) / max(entry_price, 1e-9)
        order_group_id = self._resolve_order_group_id(bot, pending_order)
        position_side = 'LONG' if side == 'BUY' else 'SHORT'
        execution_type = str(pending_order.get('execution_type') or 'LIMIT').upper()
        existing = self._reuse_existing_open_entry_if_any(
            client,
            bot,
            pending_order,
            config,
            order_group_id=order_group_id,
            position_side=position_side,
            execution_type=execution_type,
        )
        if existing:
            return existing

        client_order_id = self._build_client_order_id('ENTRY', order_group_id)
        strategy_module = None
        round_trip_fee_bps = 0.0
        try:
            strategy_module = self._load_strategy_module(preset) if preset else None
            round_trip_fee_bps = float(config.get('round_trip_fee_bps') or getattr(strategy_module, 'ROUND_TRIP_FEE_BPS', 0.0) or 0.0)
        except Exception:
            round_trip_fee_bps = 0.0
        self._upsert_order_ledger(
            bot,
            order_role='ENTRY',
            order_group_id=order_group_id,
            client_order_id=client_order_id,
            position_side=position_side,
            side=side,
            order_type=execution_type,
            lifecycle_status='PENDING_SUBMIT',
            price=entry_price,
            quantity=quantity,
            source_state='ENTRY_INTENT',
            metadata=pending_order,
        )
        if execution_type == 'MARKET':
            placed = client.place_market_order(
                symbol=bot.symbol,
                side=side,
                quantity=quantity,
                client_order_id=client_order_id,
                position_side=position_side,
                stop_loss_price=pending_order.get('stop_price'),
                take_profit_price=pending_order.get('take_profit_price'),
            )
        else:
            placed = client.place_limit_order(
                symbol=bot.symbol,
                side=side,
                price=entry_price,
                quantity=quantity,
                client_order_id=client_order_id,
                position_side=position_side,
                stop_loss_price=pending_order.get('stop_price'),
                take_profit_price=pending_order.get('take_profit_price'),
            )
        placed['source'] = self._exchange_source(bot)
        self._audit_exchange_order(bot, placed, source=placed['source'], order_role='ENTRY')
        embedded_stop_price = _extract_embedded_trigger(placed, 'stopLoss')
        embedded_take_profit_price = _extract_embedded_trigger(placed, 'takeProfit')
        embedded_protection_active = bool(embedded_stop_price > 0 and embedded_take_profit_price > 0)
        placed_client_order_id = placed.get('clientOrderId') or placed.get('clientOrderID') or client_order_id
        self._upsert_order_ledger(
            bot,
            order_role='ENTRY',
            order_group_id=order_group_id,
            client_order_id=placed_client_order_id,
            exchange_order_id=placed.get('orderId') or placed.get('orderID') or placed.get('id'),
            position_side=position_side,
            side=side,
            order_type=execution_type,
            lifecycle_status=self._lifecycle_status_from_exchange(placed.get('status')),
            exchange_status=placed.get('status'),
            price=placed.get('price') or placed.get('avgPrice') or entry_price,
            quantity=placed.get('origQty') or placed.get('quantity') or quantity,
            source_state='ENTRY_PLACED',
            metadata=placed,
        )

        runtime = config.setdefault('runtime', {})
        intrabar_interval = '15m'
        provider = str(config.get('provider') or '').lower() or 'bingx'
        if preset is not None:
            try:
                spec = self._get_strategy_market_spec(preset, bot)
                intrabar_interval = str(spec.get('intrabar_interval') or intrabar_interval)
                provider = str(spec.get('provider') or provider)
            except Exception:
                pass
        runtime['active_order'] = {
            'order_id': placed.get('orderId') or placed.get('orderID') or placed.get('id'),
            'client_order_id': placed_client_order_id,
            'status': placed.get('status'),
            'side': side,
            'price': placed.get('price') or placed.get('avgPrice') or entry_price,
            'orig_qty': placed.get('origQty') or placed.get('quantity'),
            'stop_price': pending_order.get('stop_price'),
            'take_profit_price': pending_order.get('take_profit_price'),
            'base_ratio': config.get('base_ratio'),
            'tp_r_multiple': config.get('tp_r_multiple'),
            'round_trip_fee_bps': round_trip_fee_bps,
            'execution_type': execution_type,
            'setup_entry_price': pending_order.get('setup_entry_price') or entry_price,
            'protection_embedded': embedded_protection_active,
            'trail_step_count': 0,
            'trailing_adjustments': 0,
            'decision_idx': pending_order.get('decision_idx'),
            'created_time': pending_order.get('created_time'),
            'placed_at': hcm_now_naive().isoformat(),
            'filled_at': (placed.get('updateTime') or placed.get('updatedTime')) if str(placed.get('status') or '').upper() == 'FILLED' else None,
            'position_side': position_side,
            'position_id': extract_position_id(placed) or None,
            'order_group_id': order_group_id,
            'intrabar_interval': intrabar_interval,
            'provider': provider,
            'max_favorable_price': entry_price if side == 'BUY' else None,
            'min_favorable_price': entry_price if side == 'SELL' else None,
        }
        self._log_runtime_snapshot(bot, 'ENTRY_EMBEDDED_PROTECTION', {
            'signal_slot': _current_interval_slot(str((runtime['active_order'] or {}).get('intrabar_interval') or '15m')),
            'embedded_active': embedded_protection_active,
            'requested_stop_price': pending_order.get('stop_price'),
            'requested_take_profit_price': pending_order.get('take_profit_price'),
            'exchange_stop_price': embedded_stop_price,
            'exchange_take_profit_price': embedded_take_profit_price,
            'order_id': runtime['active_order']['order_id'],
            'order_status': runtime['active_order']['status'],
        })
        self._set_runtime_action(
            bot,
            config,
            f"PLACED {side} {bot.symbol} orderId={runtime['active_order']['order_id']}",
            event_type='ENTRY_PLACED',
            details=runtime['active_order'],
        )
        return placed

    def _finalize_stop_request(self, bot) -> None:
        config = json.loads(bot.config_json) if bot.config_json else {}
        runtime = config.setdefault('runtime', {})
        stop_action = str(runtime.get('stop_action') or 'emergency_flatten').lower()
        if stop_action not in {'stop_only', 'stop_and_cancel', 'emergency_flatten'}:
            stop_action = 'emergency_flatten'
        account = self._get_account_by_id(bot.account_id)

        if stop_action == 'stop_only':
            runtime['last_action'] = 'STOP_ONLY_DETACHED'
        elif account:
            client = self._build_exchange_client(account)
            active_order = runtime.get('active_order') or {}
            position_id = active_order.get('position_id')

            if position_id and stop_action == 'emergency_flatten':
                try:
                    self._execution_runtime()._cancel_protection_orders(client, bot, config)
                    client.close_position(bot.symbol, str(position_id))
                    self._mark_order_group_closed(bot, config, 'CLOSED')
                    runtime['last_action'] = f'STOP_CLOSED_POSITION {position_id}'
                except Exception as exc:
                    runtime['last_error'] = f'Stop close position failed: {exc}'
            elif position_id and stop_action == 'stop_and_cancel':
                try:
                    self._execution_runtime()._cancel_protection_orders(client, bot, config)
                    runtime['protection_orders'] = None
                    runtime['last_action'] = f'STOP_CANCELLED_PROTECTION {position_id}'
                except Exception as exc:
                    runtime['last_error'] = f'Stop cancel protection failed: {exc}'

            entry_order_id = active_order.get('order_id')
            if entry_order_id:
                try:
                    latest = client.get_order(bot.symbol, int(entry_order_id))
                    latest_status = str(latest.get('status') or '').upper()
                    if latest_status in OPEN_ORDER_STATUSES:
                        cancelled = client.cancel_order(bot.symbol, int(entry_order_id))
                        cancelled['source'] = self._exchange_source(bot, 'CANCEL')
                        self._audit_exchange_order(
                            bot,
                            cancelled,
                            source=cancelled['source'],
                            order_role='ENTRY',
                            position_id=active_order.get('position_id'),
                        )
                        self._upsert_order_ledger(
                            bot,
                            order_role='ENTRY',
                            order_group_id=active_order.get('order_group_id') or self._resolve_order_group_id(bot, active_order),
                            client_order_id=active_order.get('client_order_id'),
                            exchange_order_id=entry_order_id,
                            position_side=active_order.get('position_side'),
                            side=active_order.get('side'),
                            order_type=active_order.get('execution_type'),
                            lifecycle_status='CANCELED',
                            exchange_status='CANCELED',
                            price=active_order.get('price'),
                            quantity=active_order.get('orig_qty'),
                            source_state='STOP_CANCELLED',
                            metadata=cancelled,
                        )
                        runtime['last_action'] = f'STOP_CANCELLED_ENTRY {entry_order_id}'
                except Exception:
                    pass
            if stop_action == 'emergency_flatten':
                self._mark_order_group_closed(bot, config, 'STOPPED')
                runtime['active_order'] = None
                runtime['position'] = None
                runtime['protection_orders'] = None
            elif not position_id:
                self._mark_order_group_closed(bot, config, 'STOPPED')
                runtime['active_order'] = None
                runtime['protection_orders'] = None
        else:
            runtime['last_error'] = 'Stop cleanup skipped: account not found'

        config['executor_attached'] = False
        config['phase'] = 'stopped'
        self.bot_repo.update_bot(bot.bot_id, {
            'status': 'STOPPED',
            'stopped_at': hcm_now_naive(),
            'config_json': json.dumps(config),
            'last_heartbeat': hcm_now_naive(),
        })
        self._log_event(bot.bot_id, 'BOT_STOPPED', runtime.get('last_action') or 'BOT_STOPPED', {'bot_id': bot.bot_id})

    def _tick(self, bot_id: str) -> None:
        bot = self.bot_repo.get_by_bot_id(bot_id)
        if not bot or bot.status in {'STOPPED', 'STOPPING'}:
            return

        config = json.loads(bot.config_json) if bot.config_json else {}
        try:
            account = self._get_account_by_id(bot.account_id)
            preset = self.strategy_registry.get_by_key(bot.strategy_key)
            if not account or not preset:
                raise RuntimeError('Bot account or strategy preset is missing')

            spec = self._get_strategy_market_spec(preset, bot)
            account_exchange = self._account_exchange(account).lower()
            if account_exchange != str(spec.get('provider') or '').lower():
                raise RuntimeError(
                    f"Bot account exchange {account_exchange} does not match strategy provider {spec.get('provider')}"
                )

            config['exchange'] = self._account_exchange(account)
            config['provider'] = spec.get('provider')
            client = self._build_exchange_client(account)
            market_sync_state = self._sync_market_data_if_due()
            runtime = config.setdefault('runtime', {})
            self._recover_active_order_from_ledger(client, bot, config)
            signal_sync_key = (spec['symbol'], spec['provider'], spec['signal_interval'])
            signal_sync = market_sync_state.get(signal_sync_key) or {
                'slot': _current_interval_slot(spec['signal_interval']),
                'synced': False,
                'rows': 0,
                'status': 'MISSING',
                'error': 'Signal interval sync state missing',
            }
            signal_slot = signal_sync.get('slot')
            execution_state = self._execution_runtime().sync_runtime_state(
                client,
                bot,
                config,
                signal_slot=signal_slot,
                signal_sync=signal_sync,
            )
            account_state = execution_state['account_state']
            latest_order = execution_state['latest_order']
            position = execution_state['position']
            has_position = execution_state['has_position']

            if has_position:
                self._execution_runtime().handle_open_position(
                    client,
                    bot,
                    config,
                    signal_slot=signal_slot,
                    position=position,
                )
                return
            self.strategy_runtime_service.handle_signal_cycle(
                client,
                bot,
                preset,
                config,
                latest_order=latest_order,
                signal_slot=signal_slot,
                account_state=account_state,
                signal_sync=signal_sync,
            )
        except Exception as exc:
            self._mark_bot_error(bot, config, str(exc))

    def _seconds_until_next_bot_signal_run(self, bot) -> float:
        return self.scheduler_service.seconds_until_next_bot_signal_run(bot)

    def _run_loop(self, bot_id: str, stop_event: threading.Event) -> None:
        self.scheduler_service.run_loop(bot_id, stop_event)


_manager: Optional[LiveBotRuntimeManager] = None


def get_live_bot_runtime_manager() -> LiveBotRuntimeManager:
    global _manager
    if _manager is None:
        _manager = LiveBotRuntimeManager()
    return _manager
