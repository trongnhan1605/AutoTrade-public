from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Optional


HCM_OFFSET = timedelta(hours=7)
HCM_TZ = timezone(HCM_OFFSET)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def utc_now_naive() -> datetime:
    return utc_now().replace(tzinfo=None)


def hcm_now() -> datetime:
    return utc_now().astimezone(HCM_TZ)


def hcm_now_naive() -> datetime:
    return hcm_now().replace(tzinfo=None)


def hcm_now_iso() -> str:
    return hcm_now().isoformat()


def parse_datetime(value: Any) -> Optional[datetime]:
    if isinstance(value, datetime):
        return value
    if not value:
        return None
    text = str(value).strip().replace('Z', '+00:00')
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def to_hcm_naive(value: Any, *, assume_utc_naive: bool = False) -> Optional[datetime]:
    parsed = parse_datetime(value)
    if parsed is None:
        return None
    if parsed.tzinfo is not None:
        return parsed.astimezone(HCM_TZ).replace(tzinfo=None)
    if assume_utc_naive:
        return parsed + HCM_OFFSET
    return parsed.replace(tzinfo=None)


def parse_hcm_input_datetime(value: Any) -> Optional[datetime]:
    parsed = parse_datetime(value)
    if parsed is None:
        return None
    if parsed.tzinfo is not None:
        return parsed.astimezone(HCM_TZ).replace(tzinfo=None)
    return parsed.replace(tzinfo=None)


def utc_ms_to_hcm_naive(value: Any) -> Optional[datetime]:
    if value in (None, ''):
        return None
    try:
        timestamp_ms = int(value)
    except (TypeError, ValueError):
        return None
    return datetime.fromtimestamp(timestamp_ms / 1000, tz=timezone.utc).astimezone(HCM_TZ).replace(tzinfo=None)


def hcm_naive_to_utc_timestamp_ms(value: Any) -> Optional[int]:
    parsed = parse_hcm_input_datetime(value)
    if parsed is None:
        return None
    aware_hcm = parsed.replace(tzinfo=HCM_TZ)
    return int(aware_hcm.astimezone(timezone.utc).timestamp() * 1000)


def format_hcm_iso(value: Any, *, assume_utc_naive: bool = False) -> str:
    localized = to_hcm_naive(value, assume_utc_naive=assume_utc_naive)
    if localized is None:
        return ''
    return localized.isoformat() + '+07:00'
