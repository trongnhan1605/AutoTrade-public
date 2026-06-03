from __future__ import annotations

from datetime import datetime, timedelta
import threading
import time
from typing import Any, Dict, Tuple

import logging
import pandas as pd

from DB import (
    canonical_market_symbol,
    get_earliest_candle_time,
    get_latest_candle_time,
)
from Model.Binance import fetch_btc_data_binance, fetch_funding_history
from Model.BingX import _resolve_exchange_symbol
from repositories.market_candle_repository import MarketCandleRepository
from repositories.market_data_sync_state_repository import MarketDataSyncStateRepository
from services.live_runtime_utils import (
    _interval_delta,
    _required_binance_history_window,
    _required_bingx_history_window,
)
from services.extrema_runtime import ExtremaRuntimeSupport
from utils.time_utils import hcm_naive_to_utc_timestamp_ms


logger = logging.getLogger(__name__)

PROVIDER_SYNC_ORDER = {'bingx': 0, 'binance': 1}
INTERVAL_SYNC_ORDER = {'5m': 0, '15m': 1, '1h': 2, '4h': 3, '1d': 4, '1w': 5, '1M': 6}
FULL_MARKET_SYNC_INTERVALS = ('5m', '15m', '1h', '4h', '1d', '1w', '1M')
DEFERRED_SYNC_DELAY = timedelta(minutes=4)
ENABLE_BINANCE_WORKER_SYNC = False
MAX_KLINE_BATCH_SIZE = 900


def _now_hcm_naive():
    from utils.time_utils import hcm_now_naive

    return hcm_now_naive()


def _current_interval_slot(interval: str, now: datetime | None = None) -> str:
    from utils.time_utils import HCM_OFFSET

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
    return base.replace(minute=(base.minute // 15) * 15, second=0, microsecond=0).isoformat()


def _sync_spec_sort_key(spec: Tuple[str, str, str]) -> Tuple[int, int, str]:
    _, provider, interval = spec
    return (
        PROVIDER_SYNC_ORDER.get(str(provider).lower(), 99),
        INTERVAL_SYNC_ORDER.get(interval, 99),
        interval,
    )


class LiveMarketSyncService:
    def __init__(self, manager):
        self.manager = manager
        self._sync_state_repo = None
        self._extrema_runtime = None

    def _sync_state_repository(self):
        if self._sync_state_repo is None:
            self._sync_state_repo = MarketDataSyncStateRepository()
        return self._sync_state_repo

    def _extrema_runtime_support(self):
        if self._extrema_runtime is None:
            self._extrema_runtime = ExtremaRuntimeSupport(log_print=logger.info)
        return self._extrema_runtime

    def _update_extrema_after_sync(self, *, symbol: str, provider: str, interval: str) -> None:
        class _LogCapture:
            def add(self, message):
                logger.info('[EXTREMA-SYNC] %s', message)

            def update_progress(self, _pct):
                return None

        self._extrema_runtime_support().update_extrema_for_provider(
            provider,
            [interval],
            _LogCapture(),
            symbol=symbol,
        )

    def _record_sync_state(
        self,
        *,
        symbol: str,
        provider: str,
        interval: str,
        slot: str,
        status: str,
        rows: int = 0,
        error: str | None = None,
        started_at: datetime | None = None,
    ) -> None:
        try:
            self._sync_state_repository().upsert_state(
                provider=provider,
                symbol=symbol,
                interval=interval,
                slot=slot,
                status=status,
                rows=rows,
                error=error,
                started_at=started_at,
                finished_at=_now_hcm_naive(),
            )
        except Exception as exc:
            logger.warning(
                'Market sync state update failed: symbol=%s provider=%s interval=%s error=%s',
                symbol,
                provider,
                interval,
                exc,
            )

    @staticmethod
    def _df_to_market_rows(df, *, provider: str, symbol: str, source_symbol: str):
        canonical_symbol = canonical_market_symbol(symbol)
        rows = []
        for _, row in df.iterrows():
            high_price = row.get('High_price')
            low_price = row.get('Low_price')
            rows.append({
                'provider': provider,
                'symbol': canonical_symbol,
                'source_symbol': source_symbol,
                'interval': row.get('Interval'),
                'open_time': row.get('Open_time'),
                'close_time': row.get('Close_time'),
                'open_price': row.get('Open_price'),
                'high_price': high_price,
                'low_price': low_price,
                'close_price': row.get('Close_price'),
                'volume': row.get('Volume'),
                'quote_volume': row.get('Quote_asset_vol'),
                'number_of_trades': row.get('Number_of_trades'),
                'taker_buy_base_volume': row.get('Taker_buy_base_asset_vol'),
                'taker_buy_quote_volume': row.get('Taker_buy_quote_asset_vol'),
                'open_interest': row.get('OpenInterest', row.get('Open_Interest')),
                'funding_rate': row.get('FundingRate', row.get('Funding_Rate')),
                'avg_price': row.get('Avg_price') or ((float(high_price) + float(low_price)) / 2),
            })
        return rows

    def _save_market_rows(self, *, provider: str, symbol: str, source_symbol: str, df: pd.DataFrame) -> int:
        if df.empty:
            return 0
        repo = MarketCandleRepository()
        repo.upsert_source(
            provider=provider,
            symbol=canonical_market_symbol(symbol),
            source_symbol=source_symbol,
            asset_class='commodity' if canonical_market_symbol(symbol) == 'XAUUSDT' else 'crypto',
            description=f'{provider} {source_symbol} normalized as {canonical_market_symbol(symbol)}',
        )
        return repo.upsert_candles(self._df_to_market_rows(
            df,
            provider=provider,
            symbol=symbol,
            source_symbol=source_symbol,
        ))

    def _split_specs(self, ordered_specs, critical_spec_keys):
        critical_specs = []
        deferred_specs = []
        for spec in ordered_specs:
            if spec in critical_spec_keys:
                critical_specs.append(spec)
            else:
                deferred_specs.append(spec)
        return critical_specs, deferred_specs

    def _execute_sync_specs(self, client, specs, sync_state):
        for symbol, provider, interval in specs:
            key = (symbol, provider, interval)
            slot = _current_interval_slot(interval)
            previous_slot = self.manager._last_market_sync_slots.get(key)
            if previous_slot == slot:
                sync_state[key] = {'slot': slot, 'synced': False, 'rows': 0, 'status': 'SKIPPED'}
                self._record_sync_state(
                    symbol=symbol,
                    provider=provider,
                    interval=interval,
                    slot=slot,
                    status='SKIPPED',
                    rows=0,
                )
                logger.info(
                    'Market sync skipped: symbol=%s provider=%s interval=%s slot=%s',
                    symbol,
                    provider,
                    interval,
                    slot,
                )
                continue

            try:
                started_at = _now_hcm_naive()
                count = self.sync_market_interval(client, symbol, provider, interval)
                self._update_extrema_after_sync(symbol=symbol, provider=provider, interval=interval)
                self.manager._last_market_sync_slots[key] = slot
                sync_state[key] = {'slot': slot, 'synced': True, 'rows': count, 'status': 'SYNCED'}
                self._record_sync_state(
                    symbol=symbol,
                    provider=provider,
                    interval=interval,
                    slot=slot,
                    status='SYNCED',
                    rows=count,
                    started_at=started_at,
                )
                self.manager._log_event('SYSTEM', 'MARKET_SYNC', f'{symbol}-{interval}:{count}', {'slot': slot})
                logger.info(
                    'Market sync completed: symbol=%s provider=%s interval=%s slot=%s rows=%s',
                    symbol,
                    provider,
                    interval,
                    slot,
                    count,
                )
            except Exception as exc:
                sync_state[key] = {'slot': slot, 'synced': False, 'rows': 0, 'status': 'ERROR', 'error': str(exc)}
                self._record_sync_state(
                    symbol=symbol,
                    provider=provider,
                    interval=interval,
                    slot=slot,
                    status='ERROR',
                    rows=0,
                    error=str(exc),
                )
                self.manager._log_event('SYSTEM', 'MARKET_SYNC', f'{symbol}-{interval}:ERR:{exc}', {'slot': slot})
                logger.error(
                    'Market sync failed: symbol=%s provider=%s interval=%s slot=%s error=%s',
                    symbol,
                    provider,
                    interval,
                    slot,
                    exc,
                )

    def _deferred_sync_due_at(self, cycle_slot: str) -> datetime:
        return datetime.fromisoformat(cycle_slot) + DEFERRED_SYNC_DELAY

    def _schedule_deferred_sync(self, cycle_slot: str, client, deferred_specs):
        if not deferred_specs:
            return
        existing_cycle = getattr(self.manager, '_deferred_market_sync_cycle_slot', None)
        existing_thread = getattr(self.manager, '_deferred_market_sync_thread', None)
        if existing_cycle == cycle_slot and existing_thread and existing_thread.is_alive():
            return

        due_at = self._deferred_sync_due_at(cycle_slot)

        def runner():
            delay = max(0.0, (due_at - _now_hcm_naive()).total_seconds())
            if delay > 0:
                time.sleep(delay)
            with self.manager._market_sync_lock:
                if self.manager._last_market_sync_cycle_slot != cycle_slot:
                    return
                cached_state = dict(self.manager._last_market_sync_cycle_state or {})
                self._execute_sync_specs(client, deferred_specs, cached_state)
                self.manager._last_market_sync_cycle_state = cached_state

        thread = threading.Thread(
            target=runner,
            daemon=True,
            name=f'deferred-market-sync-{cycle_slot[:16].replace(":", "")}',
        )
        self.manager._deferred_market_sync_cycle_slot = cycle_slot
        self.manager._deferred_market_sync_thread = thread
        thread.start()

    def sync_market_data_if_due(self) -> Dict[Tuple[str, str, str], Dict[str, Any]]:
        with self.manager._market_sync_lock:
            cycle_slot = _current_interval_slot('5m')
            if self.manager._last_market_sync_cycle_slot == cycle_slot and self.manager._last_market_sync_cycle_state:
                return dict(self.manager._last_market_sync_cycle_state)

            active_bots = [
                bot for bot in self.manager.bot_repo.get_all_bots()
                if bot.status in {'READY', 'RUNNING', 'ERROR'}
            ]
            if not active_bots:
                return {}

            required_specs = set()
            critical_spec_keys = set()
            for bot in active_bots:
                preset = self.manager.strategy_registry.get_by_key(bot.strategy_key)
                if not preset:
                    continue
                spec = self.manager._get_strategy_market_spec(preset, bot)
                providers = {str(spec['provider']).lower()}
                if ENABLE_BINANCE_WORKER_SYNC:
                    providers.add('binance')
                for provider in providers:
                    critical_spec_keys.add((spec['symbol'], provider, spec['signal_interval']))
                    for interval in FULL_MARKET_SYNC_INTERVALS:
                        required_specs.add((spec['symbol'], provider, interval))

            sample_account = self.manager._get_account_by_id(active_bots[0].account_id)
            if not sample_account:
                return {}

            client = self.manager._build_exchange_client(sample_account)
            ordered_specs = sorted(required_specs, key=_sync_spec_sort_key)

            provider_intervals: Dict[str, list[str]] = {}
            for _, provider, interval in ordered_specs:
                provider_intervals.setdefault(provider.lower(), [])
                if interval not in provider_intervals[provider.lower()]:
                    provider_intervals[provider.lower()].append(interval)

            for provider in ('bingx', 'binance'):
                intervals = provider_intervals.get(provider) or []
                if intervals:
                    logger.info('%s interval sync plan: %s', provider.upper(), ', '.join(intervals))

            critical_specs, deferred_specs = self._split_specs(ordered_specs, critical_spec_keys)
            sync_state: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
            self._execute_sync_specs(client, critical_specs, sync_state)

            for symbol, provider, interval in deferred_specs:
                key = (symbol, provider, interval)
                slot = _current_interval_slot(interval)
                sync_state[key] = {'slot': slot, 'synced': False, 'rows': 0, 'status': 'DEFERRED', 'deferred': True}
            self.manager._last_market_sync_cycle_slot = cycle_slot
            self.manager._last_market_sync_cycle_state = dict(sync_state)
            self._schedule_deferred_sync(cycle_slot, client, deferred_specs)
            return sync_state

    def fetch_bingx_klines_range(
        self,
        client,
        symbol: str,
        interval: str,
        start_date: datetime,
        end_date: datetime,
    ) -> int:
        if start_date >= end_date:
            return 0

        logger.info('[FETCHING BINGX %s] from %s to %s...', interval, start_date, end_date)

        delta = _interval_delta(interval)
        chunk_span = delta * MAX_KLINE_BATCH_SIZE
        total_rows = 0
        cursor_time = start_date

        while cursor_time < end_date:
            chunk_end = min(cursor_time + chunk_span, end_date)
            rows = client.fetch_klines(
                symbol=symbol,
                interval=interval,
                start_ms=hcm_naive_to_utc_timestamp_ms(cursor_time),
                end_ms=hcm_naive_to_utc_timestamp_ms(chunk_end),
                limit=MAX_KLINE_BATCH_SIZE,
            )
            if rows:
                df = pd.DataFrame(rows)
                if not df.empty:
                    saved = self._save_market_rows(
                        provider='bingx',
                        symbol=symbol,
                        source_symbol=symbol,
                        df=df,
                    )
                    total_rows += saved
                last_open_time = rows[-1].get('Open_time')
                if isinstance(last_open_time, datetime) and last_open_time >= cursor_time:
                    cursor_time = last_open_time + delta
                else:
                    cursor_time = chunk_end + delta
                continue

            cursor_time = chunk_end + delta

        return total_rows

    def fetch_binance_klines_range(
        self,
        symbol: str,
        interval: str,
        start_date: datetime,
        end_date: datetime,
    ) -> int:
        if start_date >= end_date:
            return 0

        logger.info('[FETCHING BINANCE %s] from %s to %s...', interval, start_date, end_date)

        rows = fetch_btc_data_binance(
            'https://fapi.binance.com/fapi/v1/klines',
            start_date,
            end_date,
            interval,
            symbol=symbol,
        )
        if not rows:
            return 0

        df = pd.DataFrame(rows).sort_values('timestamp')
        funding = fetch_funding_history(symbol, start_date, end_date)
        df['timestamp'] = pd.to_datetime(df['timestamp']).astype('datetime64[ns]')
        if not funding.empty:
            funding = funding.copy()
            funding['timestamp'] = pd.to_datetime(funding['timestamp']).astype('datetime64[ns]')
            df = pd.merge_asof(
                df,
                funding.sort_values('timestamp'),
                on='timestamp',
                direction='backward',
            )
        else:
            df['FundingRate'] = 0.0

        df['OpenInterest'] = 0.0
        df['FundingRate'] = df['FundingRate'].fillna(0.0)
        df['OpenInterest'] = df['OpenInterest'].fillna(0.0)
        return self._save_market_rows(
            provider='binance',
            symbol=symbol,
            source_symbol=canonical_market_symbol(symbol),
            df=df,
        )

    def sync_market_interval(self, client, symbol: str, provider: str, interval: str) -> int:
        provider_lower = str(provider).lower()
        if provider_lower not in {'bingx', 'binance'}:
            return 0

        now = _now_hcm_naive()
        delta = _interval_delta(interval)
        required_start = now - (
            _required_bingx_history_window(interval)
            if provider_lower == 'bingx'
            else _required_binance_history_window(interval)
        )
        total_rows = 0

        canonical_symbol = canonical_market_symbol(symbol)
        bingx_source_symbol = _resolve_exchange_symbol(canonical_symbol)

        earliest_time = get_earliest_candle_time(provider, interval, symbol=canonical_symbol)
        if earliest_time is None:
            if provider_lower == 'bingx':
                total_rows += self.fetch_bingx_klines_range(client, bingx_source_symbol, interval, required_start, now)
            else:
                total_rows += self.fetch_binance_klines_range(canonical_symbol, interval, required_start, now)
            return total_rows

        if earliest_time > required_start:
            history_end = min(earliest_time - delta, now)
            if provider_lower == 'bingx':
                total_rows += self.fetch_bingx_klines_range(client, bingx_source_symbol, interval, required_start, history_end)
            else:
                total_rows += self.fetch_binance_klines_range(canonical_symbol, interval, required_start, history_end)

        latest_time = get_latest_candle_time(provider, interval, symbol=canonical_symbol)
        interval_backfill = _interval_delta(interval) * 3
        if latest_time is None:
            start_date = required_start
        else:
            start_date = latest_time - interval_backfill
        end_date = now
        if provider_lower == 'bingx':
            total_rows += self.fetch_bingx_klines_range(client, bingx_source_symbol, interval, start_date, end_date)
        else:
            total_rows += self.fetch_binance_klines_range(canonical_symbol, interval, start_date, end_date)
        return total_rows
