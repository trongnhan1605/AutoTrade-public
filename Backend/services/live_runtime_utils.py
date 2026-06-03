"""Shared helpers for live bot runtime services."""
from __future__ import annotations

from datetime import datetime, timedelta
import json
from typing import Any, Dict, List, Optional

from services.live_order_operatorship import (
    extract_client_order_id as operatorship_extract_client_order_id,
    extract_exchange_order_id as operatorship_extract_exchange_order_id,
)
from utils.time_utils import HCM_OFFSET, hcm_now_naive, to_hcm_naive


SIGNAL_SCHEDULER_GRACE_SECONDS = 10


def _parse_timestamp(value: Any) -> Optional[datetime]:
    return to_hcm_naive(value)


def _to_float(value: Any) -> float:
    try:
        if value is None or value == '':
            return 0.0
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _extract_exchange_order_id(order: Dict[str, Any]) -> Optional[int]:
    return operatorship_extract_exchange_order_id(order)


def _extract_client_order_id(order: Dict[str, Any]) -> str:
    return operatorship_extract_client_order_id(order)


def _interval_delta(interval: str) -> timedelta:
    raw_value = (interval or '').strip()
    normalized = raw_value.lower()
    if raw_value.endswith('M'):
        return timedelta(days=30 * int(raw_value[:-1] or 1))
    if normalized.endswith('m'):
        return timedelta(minutes=int(normalized[:-1] or 1))
    if normalized.endswith('h'):
        return timedelta(hours=int(normalized[:-1] or 1))
    if normalized.endswith('d'):
        return timedelta(days=int(normalized[:-1] or 1))
    if normalized.endswith('w'):
        return timedelta(weeks=int(normalized[:-1] or 1))
    return timedelta(hours=1)


def _now_hcm_naive() -> datetime:
    return hcm_now_naive()


def _short_bot_id(bot_id: Any) -> str:
    return str(bot_id or '-').strip()[:8] or '-'


def _fmt_value(value: Any) -> str:
    if value is None or value == '':
        return '-'
    if isinstance(value, bool):
        return 'yes' if value else 'no'
    if isinstance(value, float):
        return f'{value:.4f}'
    if isinstance(value, int):
        return str(value)
    return str(value)


def _compact_json(value: Any) -> str:
    try:
        return json.dumps(value, ensure_ascii=False, default=str, separators=(', ', ': '))
    except Exception:
        return str(value)


def _extract_embedded_trigger(order: Dict[str, Any], key: str) -> float:
    payload = (order or {}).get(key) or {}
    if isinstance(payload, dict):
        return _to_float(payload.get('stopPrice') or payload.get('price'))
    return 0.0


def _current_15m_slot(now: Optional[datetime] = None) -> str:
    base = now or _now_hcm_naive()
    floored_minute = (base.minute // 15) * 15
    slot = base.replace(minute=floored_minute, second=0, microsecond=0)
    return slot.isoformat()


def _current_interval_slot(interval: str, now: Optional[datetime] = None) -> str:
    base = now or _now_hcm_naive()
    raw_value = (interval or '').strip()
    normalized = raw_value.lower()
    if raw_value.endswith('M'):
        base_utc = (base - HCM_OFFSET).replace(tzinfo=None)
        slot = base_utc.replace(day=1, hour=0, minute=0, second=0, microsecond=0) + HCM_OFFSET
        return slot.isoformat()
    if normalized.endswith('m'):
        minutes = max(1, int(normalized[:-1] or 1))
        floored_minute = (base.minute // minutes) * minutes
        slot = base.replace(minute=floored_minute, second=0, microsecond=0)
        return slot.isoformat()
    if normalized.endswith('h'):
        hours = max(1, int(normalized[:-1] or 1))
        base_utc = (base - HCM_OFFSET).replace(tzinfo=None)
        floored_hour = (base_utc.hour // hours) * hours
        slot_utc = base_utc.replace(hour=floored_hour, minute=0, second=0, microsecond=0)
        slot = slot_utc + HCM_OFFSET
        return slot.isoformat()
    if normalized.endswith('d'):
        base_utc = (base - HCM_OFFSET).replace(tzinfo=None)
        slot = base_utc.replace(hour=0, minute=0, second=0, microsecond=0) + HCM_OFFSET
        return slot.isoformat()
    if normalized.endswith('w'):
        base_utc = (base - HCM_OFFSET).replace(tzinfo=None)
        monday = base_utc - timedelta(days=base_utc.weekday())
        slot = monday.replace(hour=0, minute=0, second=0, microsecond=0) + HCM_OFFSET
        return slot.isoformat()
    return _current_15m_slot(base)


def _next_interval_run_at(interval: str, now: Optional[datetime] = None) -> datetime:
    base = now or _now_hcm_naive()
    current_slot = datetime.fromisoformat(_current_interval_slot(interval, base))
    return current_slot + _interval_delta(interval) + timedelta(seconds=SIGNAL_SCHEDULER_GRACE_SECONDS)


def _filter_completed_candles(candles, interval: str):
    cutoff = _now_hcm_naive()
    delta = _interval_delta(interval)
    filtered = []
    for candle in candles or []:
        ts = _parse_timestamp(candle.get('timestamp') or candle.get('Open_time'))
        if not ts:
            continue
        close_time = _parse_timestamp(candle.get('Close_time')) or (ts + delta)
        if close_time <= cutoff:
            filtered.append(candle)
    return filtered


def _required_bingx_history_window(interval: str) -> timedelta:
    raw_value = (interval or '').strip()
    normalized = raw_value.lower()
    if raw_value.endswith('M'):
        return timedelta(days=365 * 5)
    if normalized.endswith('m'):
        return timedelta(days=60)
    if normalized.endswith('h'):
        hours = int(normalized[:-1] or 1)
        if hours >= 4:
            return timedelta(days=60)
        return timedelta(days=30)
    if normalized.endswith('d'):
        return timedelta(days=365)
    if normalized.endswith('w'):
        return timedelta(days=365 * 2)
    return timedelta(days=60)


def _required_binance_history_window(interval: str) -> timedelta:
    return _required_bingx_history_window(interval)


def _resolve_trailing_anchor_time(active_order: Dict[str, Any]) -> Optional[datetime]:
    status = str((active_order or {}).get('status') or '').upper()
    candidate_keys: List[str] = []
    if status == 'FILLED':
        candidate_keys.extend(['filled_at', 'update_time'])
    candidate_keys.extend(['placed_at', 'created_time'])
    for key in candidate_keys:
        resolved = _parse_timestamp((active_order or {}).get(key))
        if resolved:
            return resolved
    return None
