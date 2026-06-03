"""Order ledger and exchange-order audit helpers for live execution."""
from __future__ import annotations

from typing import Any, Dict, Optional
from uuid import uuid4

from DB import upsert_binance_futures_order
from services.bingx_standard_futures_client import FINAL_ORDER_STATUSES, OPEN_ORDER_STATUSES
from services.live_runtime_utils import _to_float


def lifecycle_status_from_exchange(status: Any, *, default: str = 'PLACED') -> str:
    normalized = str(status or '').upper()
    if not normalized:
        return default
    if normalized in OPEN_ORDER_STATUSES:
        return 'OPEN'
    if normalized == 'FILLED':
        return 'FILLED'
    if normalized in {'CANCELED', 'CANCELLED'}:
        return 'CANCELED'
    if normalized in {'REJECTED', 'EXPIRED', 'FAILED'}:
        return normalized
    if normalized in FINAL_ORDER_STATUSES:
        return normalized
    return default


def normalize_price_value(value: Any) -> Optional[float]:
    resolved = _to_float(value)
    return resolved if resolved > 0 else None


def normalize_quantity_value(value: Any) -> Optional[float]:
    resolved = abs(_to_float(value))
    return resolved if resolved > 0 else None


def build_client_order_id(role: str, group_id: str) -> str:
    prefix_map = {
        'ENTRY': 'BT',
        'STOP_LOSS': 'SL',
        'TAKE_PROFIT': 'TP',
    }
    compact_group = ''.join(ch for ch in str(group_id or '') if ch.isalnum())
    nonce = uuid4().hex[:6]
    return f"{prefix_map[role]}{compact_group[:28]}{nonce}"[:36]


class LiveOrderLedgerRuntimeService:
    def __init__(self, manager):
        self.manager = manager

    def resolve_order_group_id(self, bot, order_state: Dict[str, Any]) -> str:
        existing = str((order_state or {}).get('order_group_id') or '').strip()
        if existing:
            return existing
        order_state = order_state or {}
        decision_idx = str(order_state.get('decision_idx') or order_state.get('created_idx') or '0').strip()
        created_time = str(order_state.get('created_time') or '').replace('-', '').replace(':', '').replace('T', '')
        side = str(order_state.get('side') or '').upper()[:1] or 'X'
        token = decision_idx[-12:] if decision_idx and decision_idx != '0' else (created_time[-12:] if created_time else '0')
        return f'{bot.bot_id[:6]}-{token}-{side}'[:40]

    def upsert_order_ledger(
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
        if not client_order_id:
            return
        self.manager.order_ledger_repo.upsert_order({
            'bot_id': bot.bot_id,
            'account_id': bot.account_id,
            'symbol': bot.symbol,
            'order_role': order_role,
            'order_group_id': order_group_id,
            'client_order_id': client_order_id,
            'exchange_order_id': exchange_order_id,
            'position_side': position_side,
            'side': side,
            'order_type': order_type,
            'lifecycle_status': lifecycle_status,
            'exchange_status': exchange_status,
            'trigger_price': normalize_price_value(trigger_price),
            'price': normalize_price_value(price),
            'quantity': normalize_quantity_value(quantity),
            'source_state': source_state,
            'metadata_json': metadata or {},
        })

    def audit_exchange_order(
        self,
        bot,
        order_payload: Optional[Dict[str, Any]],
        *,
        source: str,
        order_role: Optional[str] = None,
        position_id: Optional[Any] = None,
    ) -> None:
        if not isinstance(order_payload, dict) or not order_payload:
            return
        upsert_binance_futures_order(
            order_payload,
            source=source,
            exchange='BINGX',
            account_id=bot.account_id,
            bot_id=bot.bot_id,
            position_id=position_id,
            order_role=order_role,
        )

    def mark_order_group_closed(self, bot, config: Dict[str, Any], lifecycle_status: str) -> None:
        runtime = config.setdefault('runtime', {})
        active_order = runtime.get('active_order') or {}
        order_group_id = active_order.get('order_group_id')
        if order_group_id:
            self.manager.order_ledger_repo.mark_group_inactive(bot.bot_id, order_group_id, lifecycle_status)
