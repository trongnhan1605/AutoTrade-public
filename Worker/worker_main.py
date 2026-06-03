#!/usr/bin/env python3
"""Dedicated bot worker process for managed live trading."""
from __future__ import annotations

import logging
import os
import signal
import sys
import threading
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1] / 'Backend'
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from services.live_bot_runtime import WORKER_SCAN_INTERVAL_SECONDS, get_live_bot_runtime_manager
from services.live_worker_runtime import LOG_PATH, acquire_worker_process_lock, ensure_runtime_dirs, write_worker_heartbeat
from utils.time_utils import HCM_TZ


try:
    sys.stdout.reconfigure(line_buffering=True)
    sys.stderr.reconfigure(line_buffering=True)
except Exception:
    pass


ensure_runtime_dirs()
logging.Formatter.converter = staticmethod(lambda timestamp: __import__('datetime').datetime.fromtimestamp(timestamp, tz=HCM_TZ).timetuple())
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s %(levelname)s %(message)s',
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler(LOG_PATH, encoding='utf-8'),
    ],
)
logger = logging.getLogger(__name__)


def main() -> int:
    worker_lock = acquire_worker_process_lock()
    if worker_lock is None:
        logger.error('Managed bot worker not started: another worker process already holds the lock')
        return 2

    stop_event = threading.Event()
    started_at = None

    def _handle_signal(signum, _frame):
        logger.info('Worker received signal %s, shutting down', signum)
        stop_event.set()

    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

    try:
        manager = get_live_bot_runtime_manager()
        logger.info('Managed bot worker started')
        startup_state = write_worker_heartbeat({
            'status': 'online',
            'pid': os.getpid(),
            'started_at': None,
            'last_seen_at': None,
            'scan_interval_seconds': WORKER_SCAN_INTERVAL_SECONDS,
            'note': 'Worker heartbeat initialized',
        })
        started_at = startup_state.get('started_at') or startup_state.get('updated_at')

        while not stop_event.is_set():
            try:
                manager.restore_active_bots()
                write_worker_heartbeat({
                    'status': 'online',
                    'pid': os.getpid(),
                    'started_at': started_at,
                    'last_seen_at': None,
                    'scan_interval_seconds': WORKER_SCAN_INTERVAL_SECONDS,
                    'note': 'Worker scan completed',
                })
            except Exception:
                logger.exception('Worker scan failed')
                write_worker_heartbeat({
                    'status': 'online',
                    'pid': os.getpid(),
                    'started_at': started_at,
                    'last_seen_at': None,
                    'scan_interval_seconds': WORKER_SCAN_INTERVAL_SECONDS,
                    'note': 'Worker scan failed',
                })
            stop_event.wait(WORKER_SCAN_INTERVAL_SECONDS)

        logger.info('Managed bot worker stopped')
        write_worker_heartbeat({
            'status': 'offline',
            'pid': os.getpid(),
            'started_at': started_at,
            'last_seen_at': None,
            'scan_interval_seconds': WORKER_SCAN_INTERVAL_SECONDS,
            'note': 'Worker exited',
        })
        return 0
    finally:
        worker_lock.release()


if __name__ == '__main__':
    raise SystemExit(main())
