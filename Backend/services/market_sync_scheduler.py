from __future__ import annotations

import logging
import os
import time
from datetime import datetime, timedelta
from typing import Iterable, Optional

from DB import canonical_market_symbol, get_latest_candle_time
from repositories.market_data_sync_state_repository import MarketDataSyncStateRepository
from utils.time_utils import HCM_OFFSET, hcm_now_naive


logger = logging.getLogger(__name__)

DEFAULT_PROVIDERS = ('binance', 'bingx', 'bitget')
DEFAULT_SYMBOLS = ('BTCUSDT', 'XAUUSDT')
DEFAULT_INTERVALS = ('5m', '15m', '1h', '4h', '1d', '1w', '1M')
INTERVAL_ORDER = {'5m': 0, '15m': 1, '1h': 2, '4h': 3, '1d': 4, '1w': 5, '1M': 6}


def _csv_env(name: str, default: Iterable[str]) -> tuple[str, ...]:
    raw = os.getenv(name)
    values = raw.split(',') if raw else default
    return tuple(str(item).strip() for item in values if str(item).strip())


def _bool_env(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {'1', 'true', 'yes', 'on'}


def interval_delta(interval: str) -> timedelta:
    normalized = str(interval or '').strip()
    lower = normalized.lower()
    if lower.endswith('m') and not normalized.endswith('M'):
        return timedelta(minutes=int(lower[:-1] or 1))
    if lower.endswith('h'):
        return timedelta(hours=int(lower[:-1] or 1))
    if lower.endswith('d'):
        return timedelta(days=int(lower[:-1] or 1))
    if lower.endswith('w'):
        return timedelta(weeks=int(lower[:-1] or 1))
    if normalized.endswith('M'):
        return timedelta(days=31)
    return timedelta(minutes=5)


def current_interval_slot(interval: str, now: Optional[datetime] = None) -> str:
    base = now or hcm_now_naive()
    normalized = str(interval or '').strip()
    lower = normalized.lower()
    if normalized.endswith('M'):
        base_utc = (base - HCM_OFFSET).replace(tzinfo=None)
        slot_utc = base_utc.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        return (slot_utc + HCM_OFFSET).isoformat()
    if lower.endswith('m'):
        minutes = max(1, int(lower[:-1] or 1))
        return base.replace(minute=(base.minute // minutes) * minutes, second=0, microsecond=0).isoformat()
    if lower.endswith('h'):
        hours = max(1, int(lower[:-1] or 1))
        base_utc = (base - HCM_OFFSET).replace(tzinfo=None)
        slot_utc = base_utc.replace(hour=(base_utc.hour // hours) * hours, minute=0, second=0, microsecond=0)
        return (slot_utc + HCM_OFFSET).isoformat()
    if lower.endswith('d'):
        base_utc = (base - HCM_OFFSET).replace(tzinfo=None)
        slot_utc = base_utc.replace(hour=0, minute=0, second=0, microsecond=0)
        return (slot_utc + HCM_OFFSET).isoformat()
    if lower.endswith('w'):
        base_utc = (base - HCM_OFFSET).replace(tzinfo=None)
        monday = base_utc - timedelta(days=base_utc.weekday())
        slot_utc = monday.replace(hour=0, minute=0, second=0, microsecond=0)
        return (slot_utc + HCM_OFFSET).isoformat()
    return base.replace(minute=(base.minute // 5) * 5, second=0, microsecond=0).isoformat()


def seconds_until_next_5m_tick(buffer_seconds: int = 10) -> float:
    now = hcm_now_naive()
    next_tick = now.replace(second=buffer_seconds, microsecond=0)
    next_tick = next_tick.replace(minute=(now.minute // 5) * 5) + timedelta(minutes=5)
    return max(1.0, (next_tick - now).total_seconds())


class MarketSyncScheduler:
    def __init__(
        self,
        *,
        fetch_runtime,
        providers: Iterable[str] = DEFAULT_PROVIDERS,
        symbols: Iterable[str] = DEFAULT_SYMBOLS,
        intervals: Iterable[str] = DEFAULT_INTERVALS,
        state_repo: Optional[MarketDataSyncStateRepository] = None,
        poll_seconds: int = 2,
        overlap_candles: int = 3,
    ):
        self.fetch_runtime = fetch_runtime
        self.providers = tuple(str(provider).strip().lower() for provider in providers if str(provider).strip())
        self.symbols = tuple(canonical_market_symbol(symbol) for symbol in symbols if str(symbol).strip())
        self.intervals = tuple(sorted((str(item).strip() for item in intervals if str(item).strip()), key=lambda item: INTERVAL_ORDER.get(item, 99)))
        self.state_repo = state_repo or MarketDataSyncStateRepository()
        self.poll_seconds = max(1, int(poll_seconds or 2))
        self.overlap_candles = max(0, int(overlap_candles or 0))
        self.include_higher_timeframes = _bool_env('MARKET_SYNC_HIGHER_INTERVALS', True)
        self._last_slots: dict[tuple[str, str, str], str] = {}

    def run_forever(self) -> None:
        logger.info(
            'Market sync scheduler started: providers=%s symbols=%s intervals=%s',
            ','.join(self.providers),
            ','.join(self.symbols),
            ','.join(self.intervals),
        )
        while True:
            try:
                time.sleep(seconds_until_next_5m_tick())
                self.run_due_cycle()
            except KeyboardInterrupt:
                logger.info('Market sync scheduler stopped by keyboard interrupt')
                return
            except Exception:
                logger.exception('Market sync scheduler cycle failed')
                time.sleep(10)

    def run_due_cycle(self) -> None:
        now = hcm_now_naive()
        for provider in self.providers:
            for symbol in self.symbols:
                for interval in self._due_intervals(now):
                    self.sync_spec_if_due(provider=provider, symbol=symbol, interval=interval, now=now)

    def _due_intervals(self, now: datetime) -> tuple[str, ...]:
        if not self.include_higher_timeframes:
            return tuple(interval for interval in self.intervals if interval == '5m')
        due = []
        for interval in self.intervals:
            if interval == '5m':
                due.append(interval)
                continue
            slot = datetime.fromisoformat(current_interval_slot(interval, now))
            if now < slot + timedelta(minutes=5):
                due.append(interval)
        return tuple(due)

    def sync_spec_if_due(self, *, provider: str, symbol: str, interval: str, now: Optional[datetime] = None) -> None:
        slot = current_interval_slot(interval, now)
        key = (provider, symbol, interval)
        if self._last_slots.get(key) == slot:
            self._record(provider, symbol, interval, slot, 'SKIPPED', rows=0)
            return

        start_date = self._start_date(provider=provider, symbol=symbol, interval=interval)
        started_at = hcm_now_naive()
        self._record(provider, symbol, interval, slot, 'QUEUED', rows=0, started_at=started_at)
        job, position = self.fetch_runtime.enqueue_fetch_job(provider, start_date, [interval], symbol=symbol)
        logger.info(
            'Queued market sync: provider=%s symbol=%s interval=%s slot=%s position=%s start=%s',
            provider,
            symbol,
            interval,
            slot,
            position,
            start_date,
        )
        self._wait_for_job(job['job_id'])
        status_job = self.fetch_runtime.jobs.get(job['job_id'], job)
        status = 'SYNCED' if status_job.get('status') == 'completed' else 'ERROR'
        error = status_job.get('error')
        self._record(
            provider,
            symbol,
            interval,
            slot,
            status,
            rows=0,
            error=error,
            started_at=started_at,
            finished_at=hcm_now_naive(),
        )
        if status == 'SYNCED':
            self._last_slots[key] = slot

    def _start_date(self, *, provider: str, symbol: str, interval: str) -> Optional[datetime]:
        latest = get_latest_candle_time(provider, interval, symbol=symbol)
        if latest is None:
            return None
        return latest - interval_delta(interval) * self.overlap_candles

    def _wait_for_job(self, job_id: str) -> None:
        while True:
            job = self.fetch_runtime.jobs.get(job_id)
            if not job or job.get('status') in {'completed', 'failed'}:
                return
            time.sleep(self.poll_seconds)

    def _record(
        self,
        provider: str,
        symbol: str,
        interval: str,
        slot: str,
        status: str,
        *,
        rows: int = 0,
        error: Optional[str] = None,
        started_at: Optional[datetime] = None,
        finished_at: Optional[datetime] = None,
    ) -> None:
        try:
            self.state_repo.upsert_state(
                provider=provider,
                symbol=symbol,
                interval=interval,
                slot=slot,
                status=status,
                rows=rows,
                error=error,
                started_at=started_at,
                finished_at=finished_at,
            )
        except Exception:
            logger.exception('Failed to record market sync state: %s %s %s', provider, symbol, interval)
