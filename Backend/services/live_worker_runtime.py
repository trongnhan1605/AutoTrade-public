"""Shared runtime metadata for the managed live-bot worker process."""
from __future__ import annotations

from datetime import datetime
import json
import os
from pathlib import Path
from typing import Any, Dict, Optional

if os.name == 'nt':
    import msvcrt
else:
    import fcntl

from config import get_backend_dir
from utils.time_utils import HCM_TZ, hcm_now_iso


RUNTIME_DIR = Path(get_backend_dir()) / 'runtime'
HEARTBEAT_PATH = RUNTIME_DIR / 'live_worker_heartbeat.json'
LOCK_PATH = RUNTIME_DIR / 'live_worker.lock'
LOG_DIR = Path(get_backend_dir()) / 'logs'
LOG_PATH = LOG_DIR / 'live_worker.log'

DEFAULT_ONLINE_TIMEOUT_SECONDS = 30


def utc_now_iso() -> str:
    return hcm_now_iso()


def ensure_runtime_dirs() -> None:
    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    LOG_DIR.mkdir(parents=True, exist_ok=True)


class WorkerProcessLock:
    """Non-blocking process lock for the managed live worker.

    The lock is held by keeping the file handle open for the lifetime of the
    worker process. The OS releases it automatically if the process exits.
    """

    def __init__(self, handle):
        self._handle = handle

    def release(self) -> None:
        handle = self._handle
        if not handle:
            return
        try:
            if os.name == 'nt':
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        finally:
            try:
                handle.close()
            finally:
                self._handle = None

    def __enter__(self):
        return self

    def __exit__(self, _exc_type, _exc, _tb):
        self.release()


def acquire_worker_process_lock() -> Optional[WorkerProcessLock]:
    ensure_runtime_dirs()
    handle = LOCK_PATH.open('a+', encoding='utf-8')
    try:
        handle.seek(0)
        if os.name == 'nt':
            handle.write('0')
            handle.flush()
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)

        handle.seek(0)
        handle.truncate()
        handle.write(json.dumps({
            'pid': os.getpid(),
            'locked_at': utc_now_iso(),
        }, ensure_ascii=True))
        handle.flush()
        return WorkerProcessLock(handle)
    except OSError:
        handle.close()
        return None


def read_worker_heartbeat() -> Dict[str, Any]:
    if not HEARTBEAT_PATH.exists():
        return {}
    try:
        return json.loads(HEARTBEAT_PATH.read_text(encoding='utf-8'))
    except Exception:
        return {}


def write_worker_heartbeat(payload: Dict[str, Any]) -> Dict[str, Any]:
    ensure_runtime_dirs()
    normalized = dict(payload or {})
    now_iso = utc_now_iso()
    normalized['updated_at'] = now_iso
    if normalized.get('status') == 'online':
        normalized['last_seen_at'] = now_iso
    else:
        normalized.setdefault('last_seen_at', now_iso)
    normalized.setdefault('started_at', now_iso)
    HEARTBEAT_PATH.write_text(json.dumps(normalized, ensure_ascii=True, indent=2), encoding='utf-8')
    return normalized


def build_worker_status_payload(raw_state: Dict[str, Any]) -> Dict[str, Any]:
    state = dict(raw_state or {})
    updated_at = state.get('updated_at') or state.get('last_seen_at')
    scan_interval_seconds = state.get('scan_interval_seconds')
    try:
        scan_interval_seconds = max(1, int(scan_interval_seconds))
    except (TypeError, ValueError):
        scan_interval_seconds = None
    online_timeout_seconds = max(
        DEFAULT_ONLINE_TIMEOUT_SECONDS,
        (scan_interval_seconds * 2) if scan_interval_seconds else DEFAULT_ONLINE_TIMEOUT_SECONDS,
    )
    age_seconds = None
    if updated_at:
        try:
            age_seconds = max(
                0.0,
                (datetime.now(HCM_TZ) - datetime.fromisoformat(updated_at)).total_seconds(),
            )
        except Exception:
            age_seconds = None
    is_online = bool(
        state.get('status') == 'online'
        and age_seconds is not None
        and age_seconds <= online_timeout_seconds
    )
    return {
        'is_online': is_online,
        'status': 'online' if is_online else (state.get('status') or 'offline'),
        'pid': state.get('pid'),
        'started_at': state.get('started_at'),
        'last_seen_at': state.get('last_seen_at'),
        'updated_at': updated_at,
        'scan_interval_seconds': state.get('scan_interval_seconds'),
        'online_timeout_seconds': online_timeout_seconds,
        'log_path': str(LOG_PATH),
        'heartbeat_path': str(HEARTBEAT_PATH),
        'age_seconds': age_seconds,
        'note': state.get('note'),
    }


def build_worker_operation_alerts(status: Dict[str, Any], process_pids: list[int]) -> list[Dict[str, str]]:
    alerts: list[Dict[str, str]] = []
    process_count = len(process_pids or [])
    is_online = bool((status or {}).get('is_online'))
    age_seconds = (status or {}).get('age_seconds')
    online_timeout_seconds = (status or {}).get('online_timeout_seconds')
    try:
        stale_threshold_seconds = max(
            DEFAULT_ONLINE_TIMEOUT_SECONDS,
            int(online_timeout_seconds),
        )
    except (TypeError, ValueError):
        stale_threshold_seconds = DEFAULT_ONLINE_TIMEOUT_SECONDS
    pid = (status or {}).get('pid')

    def add(level: str, code: str, label: str, detail: str, action: str) -> None:
        alerts.append({
            'level': level,
            'code': code,
            'label': label,
            'detail': detail,
            'action': action,
        })

    if process_count > 1:
        add(
            'danger',
            'DUPLICATE_WORKER_PROCESS',
            'Duplicate worker process',
            f'{process_count} worker_main.py processes: {", ".join(str(item) for item in process_pids)}',
            'Stop worker từ dashboard để dọn stale process trước khi start lại.',
        )
    if is_online and pid and int(pid) not in {int(item) for item in process_pids if str(item).isdigit()}:
        add(
            'warn',
            'HEARTBEAT_PID_NOT_RUNNING',
            'Heartbeat PID mismatch',
            f'Heartbeat pid={pid} nhưng không thấy trong process list',
            'Refresh status; nếu còn lệch thì stop/start worker.',
        )
    if not is_online and process_count > 0:
        add(
            'warn',
            'WORKER_PROCESS_WITH_STALE_HEARTBEAT',
            'Process with stale heartbeat',
            f'Có {process_count} worker process nhưng heartbeat không online',
            'Worker có thể bị kẹt hoặc heartbeat stale; stop/start worker để đồng bộ.',
        )
    if is_online and isinstance(age_seconds, (int, float)) and age_seconds > stale_threshold_seconds:
        add(
            'warn',
            'STALE_WORKER_HEARTBEAT',
            'Stale worker heartbeat',
            f'Heartbeat cũ {int(age_seconds)} giây',
            'Theo dõi thêm một chu kỳ; nếu không cập nhật thì restart worker.',
        )

    rank = {'danger': 3, 'warn': 2}
    alerts.sort(key=lambda item: rank.get(item.get('level'), 1), reverse=True)
    return alerts
