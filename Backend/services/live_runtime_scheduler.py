"""Bot loop scheduling for the live runtime manager."""
from __future__ import annotations

import json
import logging
import threading
from typing import Any, Dict

from services.live_runtime_utils import _next_interval_run_at, _now_hcm_naive


logger = logging.getLogger(__name__)


class LiveRuntimeSchedulerService:
    def __init__(self, manager, scan_interval_seconds: int):
        self.manager = manager
        self.scan_interval_seconds = scan_interval_seconds

    @staticmethod
    def has_active_management_context(config: Dict[str, Any]) -> bool:
        runtime = (config or {}).get('runtime') or {}
        active_order = runtime.get('active_order') or {}
        if active_order.get('order_id') or str(active_order.get('client_order_id') or '').strip():
            return True

        position = runtime.get('position') or {}
        try:
            if abs(float(position.get('position_amt') or position.get('positionAmt') or 0.0)) > 0:
                return True
        except (TypeError, ValueError):
            pass

        protection_orders = runtime.get('protection_orders') or []
        return bool(protection_orders)

    def seconds_until_next_bot_signal_run(self, bot) -> float:
        try:
            preset = self.manager.strategy_registry.get_by_key(bot.strategy_key)
            if not preset:
                return float(self.scan_interval_seconds)
            spec = self.manager._get_strategy_market_spec(preset, bot)
            signal_interval = str(spec.get('signal_interval') or '1h')
            now = _now_hcm_naive()
            next_run_at = _next_interval_run_at(signal_interval, now)
            return max(1.0, (next_run_at - now).total_seconds())
        except Exception:
            return float(self.scan_interval_seconds)

    def seconds_until_next_bot_management_run(self, bot) -> float:
        try:
            preset = self.manager.strategy_registry.get_by_key(bot.strategy_key)
            if not preset:
                return float(self.scan_interval_seconds)
            spec = self.manager._get_strategy_market_spec(preset, bot)
            intrabar_interval = str(spec.get('intrabar_interval') or '5m')
            now = _now_hcm_naive()
            next_run_at = _next_interval_run_at(intrabar_interval, now)
            return max(1.0, (next_run_at - now).total_seconds())
        except Exception:
            return float(self.scan_interval_seconds)

    def run_loop(self, bot_id: str, stop_event: threading.Event) -> None:
        logger.info('Starting live bot runtime for %s', bot_id)
        while not stop_event.is_set():
            bot = self.manager.bot_repo.get_by_bot_id(bot_id)
            if not bot:
                break
            if bot.status == 'STOPPING':
                try:
                    self.manager._finalize_stop_request(bot)
                except Exception as exc:
                    config = json.loads(bot.config_json) if bot.config_json else {}
                    self.manager._mark_bot_error(bot, config, f'Stop cleanup failed: {exc}')
                break
            if bot.status == 'STOPPED':
                break

            config = json.loads(bot.config_json) if bot and bot.config_json else {}
            try:
                self.manager._tick(bot_id)
            except Exception as exc:
                if bot:
                    self.manager._mark_bot_error(bot, config, str(exc))
            wait_bot = self.manager.bot_repo.get_by_bot_id(bot_id) or bot
            wait_config = {}
            try:
                wait_config = json.loads(wait_bot.config_json) if wait_bot and wait_bot.config_json else {}
            except Exception:
                wait_config = {}
            wait_seconds = (
                self.seconds_until_next_bot_management_run(wait_bot)
                if self.has_active_management_context(wait_config)
                else self.seconds_until_next_bot_signal_run(wait_bot)
            )
            stop_event.wait(wait_seconds)

        with self.manager._lock:
            self.manager._threads.pop(bot_id, None)
            self.manager._stop_events.pop(bot_id, None)
        logger.info('Stopped live bot runtime for %s', bot_id)
