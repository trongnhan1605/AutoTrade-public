from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List, Optional

from utils.time_utils import hcm_now_naive


def _position_amount(position: Dict) -> float:
    try:
        return float((position or {}).get('position_amt') or 0)
    except (TypeError, ValueError):
        return 0.0


def _heartbeat_age_minutes(value) -> Optional[int]:
    if not value:
        return None
    if isinstance(value, datetime):
        heartbeat = value
    else:
        text = str(value).strip()
        if not text:
            return None
        normalized = text.replace('Z', '+00:00')
        try:
            heartbeat = datetime.fromisoformat(normalized)
        except ValueError:
            try:
                heartbeat = datetime.fromisoformat(normalized.replace(' ', 'T'))
            except ValueError:
                return None

    now = datetime.now(heartbeat.tzinfo or timezone.utc)
    if heartbeat.tzinfo is None:
        now = hcm_now_naive()
    return int((now - heartbeat).total_seconds() // 60)


def build_bot_operation_alerts(
    *,
    bot,
    runtime: Dict,
    active_order: Dict,
    position: Dict,
    protection_orders: Dict,
    ledger_orders: List[Dict],
) -> List[Dict]:
    alerts: List[Dict] = []
    position_amt = _position_amount(position)
    has_position = abs(position_amt) > 0
    has_position_id = bool((position or {}).get('position_id') or (active_order or {}).get('position_id'))
    has_stop = bool(((protection_orders or {}).get('stop_loss') or {}).get('order_id') or (active_order or {}).get('sl_order_id'))
    has_take_profit = bool(((protection_orders or {}).get('take_profit') or {}).get('order_id') or (active_order or {}).get('tp_order_id'))
    status = str(getattr(bot, 'status', '') or '').upper()
    order_status = str((active_order or {}).get('status') or '').upper()
    market_status = str((runtime or {}).get('market_sync_status') or '').upper()
    last_error = (runtime or {}).get('last_error')
    last_action = str((runtime or {}).get('last_action') or '').upper()
    heartbeat_age = _heartbeat_age_minutes(getattr(bot, 'last_heartbeat', None))

    def add(level: str, code: str, label: str, detail: str, action: str) -> None:
        alerts.append({
            'level': level,
            'code': code,
            'label': label,
            'detail': detail,
            'action': action,
        })

    if status == 'ERROR' or last_error:
        add('danger', 'RUNTIME_ERROR', 'Runtime error', last_error or 'Bot đang ở trạng thái ERROR', 'Mở runtime detail và kiểm tra event gần nhất.')
    if 'RISK_BLOCKED' in last_action or 'DATA_SYNC' in str(last_error or ''):
        add('warn', 'DATA_SYNC_BLOCKED', 'Data sync blocked', last_error or (runtime or {}).get('last_action') or '-', 'Kiểm tra Data tab trước khi cho bot đặt entry mới.')
    if market_status and market_status not in {'SYNCED', 'UNCHANGED'}:
        add('warn', 'MARKET_SYNC', 'Market sync', market_status, 'Xác nhận market sync state và gap candle.')
    if has_position and not has_position_id:
        add('danger', 'MISSING_POSITION_ID', 'Missing position id', 'Không được refresh protection/close nếu thiếu position_id', 'Reconcile position operatorship trước khi thao tác stop/cancel.')
    if has_position_id and (not has_stop or not has_take_profit):
        add('danger', 'MISSING_PROTECTION', 'Missing protection', f"SL {'OK' if has_stop else 'missing'} | TP {'OK' if has_take_profit else 'missing'}", 'Worker cần restore SL/TP hoặc operator phải kiểm tra sàn.')
    if (active_order or {}).get('order_id') and order_status == 'FILLED' and not has_position_id:
        add('warn', 'FILLED_ENTRY_UNBOUND', 'Filled entry unbound', 'Entry đã filled nhưng chưa bind position_id', 'Chờ reconcile hoặc kiểm tra exchange position id.')
    if status == 'STOPPED' and ((active_order or {}).get('order_id') or has_position or ledger_orders):
        add('danger', 'STOPPED_WITH_EXPOSURE', 'Stopped with exposure', 'Bot đã STOPPED nhưng vẫn còn order/position được ghi nhận', 'Không coi bot đã sạch cho đến khi ledger và sàn khớp.')
    if status in {'READY', 'RUNNING', 'STOPPING'} and heartbeat_age is not None and heartbeat_age > 10:
        add('danger' if heartbeat_age > 30 else 'warn', 'STALE_HEARTBEAT', 'Stale heartbeat', f'{heartbeat_age} phút chưa thấy heartbeat', 'Kiểm tra worker process và lock singleton.')
    if not (active_order or {}).get('order_id') and ledger_orders:
        add('warn', 'LEDGER_RUNTIME_MISMATCH', 'Ledger/runtime mismatch', f'{len(ledger_orders)} active exchange order trong ledger nhưng runtime không có active_order', 'Mở runtime detail để đối chiếu order operatorship.')

    rank = {'danger': 3, 'warn': 2}
    alerts.sort(key=lambda item: rank.get(item.get('level'), 1), reverse=True)
    return alerts
