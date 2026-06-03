from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Dict, Iterable, List, Optional

from utils.time_utils import to_hcm_naive


INTERVAL_DELTAS = {
    '1m': timedelta(minutes=1),
    '3m': timedelta(minutes=3),
    '5m': timedelta(minutes=5),
    '15m': timedelta(minutes=15),
    '30m': timedelta(minutes=30),
    '1h': timedelta(hours=1),
    '2h': timedelta(hours=2),
    '4h': timedelta(hours=4),
    '6h': timedelta(hours=6),
    '8h': timedelta(hours=8),
    '12h': timedelta(hours=12),
    '1d': timedelta(days=1),
    '1w': timedelta(weeks=1),
}


def parse_candle_timestamp(value: Any) -> Optional[datetime]:
    if value is None or value == '':
        return None
    if isinstance(value, datetime):
        return to_hcm_naive(value)
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return None
        try:
            return to_hcm_naive(datetime.fromisoformat(raw.replace('Z', '+00:00')))
        except ValueError:
            try:
                return datetime.strptime(raw, '%Y-%m-%d %H:%M:%S')
            except ValueError:
                return None
    return None


def interval_to_timedelta(interval: str) -> Optional[timedelta]:
    normalized = str(interval or '').strip()
    if normalized == '1M':
        return None
    return INTERVAL_DELTAS.get(normalized)


class MarketDataHealthService:
    def audit_rows(
        self,
        rows: Iterable[Dict[str, Any]],
        *,
        provider: str,
        symbol: str,
        interval: str,
        max_gap_samples: int = 20,
    ) -> Dict[str, Any]:
        timestamps = []
        for row in rows or []:
            timestamp = parse_candle_timestamp(
                row.get('timestamp')
                or row.get('Open_time')
                or row.get('open_time')
            )
            if timestamp is not None:
                timestamps.append(timestamp)

        unique_times = sorted(set(timestamps))
        duplicate_count = max(len(timestamps) - len(unique_times), 0)
        step = interval_to_timedelta(interval)
        result = {
            'provider': str(provider or '').lower(),
            'symbol': str(symbol or '').upper(),
            'interval': interval,
            'count': len(unique_times),
            'duplicate_count': duplicate_count,
            'min_time': unique_times[0].isoformat() if unique_times else None,
            'max_time': unique_times[-1].isoformat() if unique_times else None,
            'expected_count': len(unique_times),
            'missing_count': 0,
            'gap_count': 0,
            'gaps': [],
            'status': 'NO_DATA' if not unique_times else 'OK',
        }
        if not unique_times or step is None:
            if unique_times and step is None:
                result['status'] = 'UNSUPPORTED_INTERVAL'
            return result

        expected_count = int(((unique_times[-1] - unique_times[0]) / step)) + 1
        gaps: List[Dict[str, Any]] = []
        missing_count = 0
        for previous, current in zip(unique_times, unique_times[1:]):
            delta_steps = int((current - previous) / step)
            if delta_steps <= 1:
                continue
            missing = delta_steps - 1
            missing_count += missing
            if len(gaps) < max_gap_samples:
                gaps.append({
                    'after': previous.isoformat(),
                    'before': current.isoformat(),
                    'missing_count': missing,
                })

        result['expected_count'] = expected_count
        result['missing_count'] = missing_count
        result['gap_count'] = len(gaps)
        result['gaps'] = gaps
        result['status'] = 'GAP' if missing_count else 'OK'
        return result
