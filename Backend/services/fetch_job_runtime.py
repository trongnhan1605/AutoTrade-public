from collections import deque
from datetime import datetime
import threading
from uuid import uuid4

from utils.time_utils import hcm_now, hcm_now_iso


def _safe_log_text(message):
    return str(message).encode('ascii', errors='replace').decode('ascii')


class FetchJobCapture:
    def __init__(self, *, clear_logs, add_log, update_progress, job_id):
        self._clear_logs = clear_logs
        self._add_log = add_log
        self._update_progress = update_progress
        self.job_id = job_id

    def clear(self):
        self._clear_logs(self.job_id)

    def add(self, msg):
        self._add_log(self.job_id, msg)

    def update_progress(self, pct):
        self._update_progress(self.job_id, pct)


class FetchJobRuntime:
    def __init__(
        self,
        *,
        fetch_status,
        fetch_all_price_binance_future_data,
        fetch_all_price_bingx_future_data,
        fetch_all_price_bitget_future_data,
        update_extrema_for_provider,
        sync_binance_orders_from_exchange,
        update_indicators_for_provider=None,
        log_print=print,
    ):
        self.fetch_status = fetch_status
        self.fetch_all_price_binance_future_data = fetch_all_price_binance_future_data
        self.fetch_all_price_bingx_future_data = fetch_all_price_bingx_future_data
        self.fetch_all_price_bitget_future_data = fetch_all_price_bitget_future_data
        self.update_extrema_for_provider = update_extrema_for_provider
        self.update_indicators_for_provider = update_indicators_for_provider
        self.sync_binance_orders_from_exchange = sync_binance_orders_from_exchange
        self.log_print = log_print

        self.jobs = {}
        self.job_queue = deque()
        self.queue_lock = threading.Lock()
        self.queue_cv = threading.Condition(self.queue_lock)
        self.active_job_id = None

    @staticmethod
    def _job_key(provider, symbol, intervals):
        return (
            str(provider or '').lower(),
            str(symbol or 'BTCUSDT').upper(),
            tuple(str(interval) for interval in (intervals or [])),
        )

    def _queued_or_running_position_locked(self, job_id):
        if self.active_job_id == job_id:
            return 0
        try:
            return list(self.job_queue).index(job_id) + 1
        except ValueError:
            return 0

    def serialize_job(self, job):
        return {
            'job_id': job['job_id'],
            'provider': job['provider'],
            'symbol': job.get('symbol', 'BTCUSDT'),
            'intervals': job.get('intervals', []),
            'status': job['status'],
            'progress': job['progress'],
            'logs': job['logs'],
            'error': job.get('error'),
            'start_date': job.get('start_date'),
            'created_at': job.get('created_at'),
            'started_at': job.get('started_at'),
            'completed_at': job.get('completed_at'),
        }

    def get_default_status_payload(self):
        return {
            'is_running': False,
            'progress': 0,
            'logs': [],
            'current_provider': None,
            'job_id': None,
            'job_status': 'idle',
            'queue_size': 0,
        }

    def select_status_job_locked(self):
        if self.active_job_id and self.active_job_id in self.jobs:
            return self.jobs[self.active_job_id]
        if self.job_queue:
            queued_id = self.job_queue[0]
            return self.jobs.get(queued_id)
        if not self.jobs:
            return None
        return max(self.jobs.values(), key=lambda item: item['created_ts'])

    def _sync_legacy_status_locked(self):
        target = self.select_status_job_locked()
        with self.fetch_status['lock']:
            if not target:
                self.fetch_status['is_running'] = False
                self.fetch_status['progress'] = 0
                self.fetch_status['logs'] = []
                self.fetch_status['current_provider'] = None
                return
            self.fetch_status['is_running'] = target['status'] in ('queued', 'running')
            self.fetch_status['progress'] = target.get('progress', 0)
            self.fetch_status['logs'] = list(target.get('logs', []))
            self.fetch_status['current_provider'] = target.get('provider')

    def append_job_log(self, job_id, message):
        message = _safe_log_text(message)
        with self.queue_cv:
            job = self.jobs.get(job_id)
            if not job:
                return
            if message == job.get('last_message'):
                return
            job['last_message'] = message
            job['logs'].append(message)
            self._sync_legacy_status_locked()
        self.log_print(f"  [LOG] {message}")

    def set_job_progress(self, job_id, pct):
        with self.queue_cv:
            job = self.jobs.get(job_id)
            if not job:
                return
            job['progress'] = max(0, min(100, int(pct)))
            self._sync_legacy_status_locked()
        self.log_print(f"  [PROGRESS] {pct}%")

    def clear_job_logs(self, job_id):
        with self.queue_cv:
            job = self.jobs.get(job_id)
            if not job:
                return
            job['logs'] = []
            job['last_message'] = None
            self._sync_legacy_status_locked()

    def enqueue_fetch_job(self, provider, start_date, intervals, symbol='BTCUSDT'):
        created = hcm_now_iso()
        intervals_value = list(intervals or [])
        job_key = self._job_key(provider, symbol, intervals_value)
        with self.queue_cv:
            for existing in self.jobs.values():
                if (
                    existing.get('job_key') == job_key
                    and existing.get('status') in {'queued', 'running'}
                ):
                    return existing, self._queued_or_running_position_locked(existing['job_id'])

            job_id = str(uuid4())
            self.jobs[job_id] = {
                'job_id': job_id,
                'provider': provider,
                'symbol': symbol or 'BTCUSDT',
                'intervals': intervals_value,
                'job_key': job_key,
                'status': 'queued',
                'progress': 0,
                'logs': [],
                'error': None,
                'start_date': start_date.isoformat() if start_date else None,
                'created_at': created,
                'started_at': None,
                'completed_at': None,
                'created_ts': hcm_now().timestamp(),
                'last_message': None,
            }
            self.job_queue.append(job_id)
            self._sync_legacy_status_locked()
            self.queue_cv.notify()
            queue_position = len(self.job_queue)
        return self.jobs[job_id], queue_position

    def _run_job(self, job_id):
        with self.queue_cv:
            job = self.jobs.get(job_id)
            if not job:
                return
            provider = job['provider']
            symbol = job.get('symbol') or 'BTCUSDT'
            intervals = list(job.get('intervals') or [])
            start_date = datetime.fromisoformat(job['start_date']) if job.get('start_date') else None
            job['status'] = 'running'
            job['started_at'] = hcm_now_iso()
            self._sync_legacy_status_locked()

        capture = FetchJobCapture(
            clear_logs=self.clear_job_logs,
            add_log=self.append_job_log,
            update_progress=self.set_job_progress,
            job_id=job_id,
        )
        capture.clear()
        capture.add(f"[START] Job started for {provider} {symbol}")
        capture.add(f"[INFO] Intervals: {', '.join(intervals)}")

        try:
            if provider == 'binance':
                self.fetch_all_price_binance_future_data(
                    start_date=start_date,
                    log_callback=capture.add,
                    progress_callback=capture.update_progress,
                    intervals=intervals,
                    symbol=symbol,
                )
                self.update_extrema_for_provider('binance', intervals, capture, symbol=symbol)
                self._update_indicators('binance', intervals, capture, symbol)
                if symbol == 'BTCUSDT':
                    sync_result = self.sync_binance_orders_from_exchange(symbol='BTCUSDT', source='FETCH_SYNC', limit=200)
                    if sync_result.get('ok'):
                        capture.add(f"[OK] Binance orders synced: {sync_result.get('saved', 0)}")
                    else:
                        capture.add(f"[WARN] Binance order sync failed: {sync_result.get('error')}")
            elif provider == 'bingx':
                self.fetch_all_price_bingx_future_data(
                    start_date=start_date,
                    log_callback=capture.add,
                    progress_callback=capture.update_progress,
                    intervals=intervals,
                    symbol=symbol,
                )
                self.update_extrema_for_provider('bingx', intervals, capture, symbol=symbol)
                self._update_indicators('bingx', intervals, capture, symbol)
            elif provider == 'bitget':
                self.fetch_all_price_bitget_future_data(
                    start_date=start_date,
                    log_callback=capture.add,
                    progress_callback=capture.update_progress,
                    intervals=intervals,
                    symbol=symbol,
                )
                self.update_extrema_for_provider('bitget', intervals, capture, symbol=symbol)
                self._update_indicators('bitget', intervals, capture, symbol)
            else:
                raise RuntimeError(f'Unsupported fetch provider: {provider}')

            capture.update_progress(100)
            with self.queue_cv:
                job = self.jobs.get(job_id)
                if job:
                    job['status'] = 'completed'
                    job['completed_at'] = hcm_now_iso()
                    self._sync_legacy_status_locked()
        except Exception as exc:
            capture.add(f"Error: {str(exc)}")
            with self.queue_cv:
                job = self.jobs.get(job_id)
                if job:
                    job['status'] = 'failed'
                    job['error'] = str(exc)
                    job['completed_at'] = hcm_now_iso()
                    self._sync_legacy_status_locked()

    def _update_indicators(self, provider, intervals, capture, symbol):
        if not self.update_indicators_for_provider:
            return
        try:
            self.update_indicators_for_provider(provider, intervals, capture, symbol=symbol)
        except Exception as exc:
            capture.add(f"[WARN] Indicator update failed: {exc}")

    def _job_worker(self):
        while True:
            with self.queue_cv:
                while not self.job_queue:
                    self.queue_cv.wait()
                job_id = self.job_queue.popleft()
                self.active_job_id = job_id
                self._sync_legacy_status_locked()
            try:
                self._run_job(job_id)
            finally:
                with self.queue_cv:
                    self.active_job_id = None
                    self._sync_legacy_status_locked()

    def start_worker(self):
        threading.Thread(target=self._job_worker, daemon=True).start()
