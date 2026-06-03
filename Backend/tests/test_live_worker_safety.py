from pathlib import Path
from datetime import datetime
from types import SimpleNamespace


def test_worker_process_lock_is_exclusive(tmp_path, monkeypatch):
    from services import live_worker_runtime

    monkeypatch.setattr(live_worker_runtime, "RUNTIME_DIR", Path(tmp_path))
    monkeypatch.setattr(live_worker_runtime, "LOCK_PATH", Path(tmp_path) / "live_worker.lock")
    monkeypatch.setattr(live_worker_runtime, "LOG_DIR", Path(tmp_path) / "logs")

    first_lock = live_worker_runtime.acquire_worker_process_lock()
    assert first_lock is not None

    second_lock = live_worker_runtime.acquire_worker_process_lock()
    assert second_lock is None

    first_lock.release()

    third_lock = live_worker_runtime.acquire_worker_process_lock()
    assert third_lock is not None
    third_lock.release()


def test_scheduler_uses_signal_interval_without_order_and_intrabar_with_order(monkeypatch):
    from services import live_runtime_scheduler
    from services.live_runtime_scheduler import LiveRuntimeSchedulerService

    class FakeRegistry:
        def get_by_key(self, _strategy_key):
            return object()

    class FakeManager:
        strategy_registry = FakeRegistry()

        def _get_strategy_market_spec(self, _preset, _bot):
            return {
                "signal_interval": "1h",
                "intrabar_interval": "5m",
            }

    monkeypatch.setattr(live_runtime_scheduler, "_now_hcm_naive", lambda: datetime(2026, 5, 24, 22, 2, 0))

    bot = SimpleNamespace(strategy_key="TEST")
    scheduler = LiveRuntimeSchedulerService(FakeManager(), scan_interval_seconds=60)

    assert scheduler.has_active_management_context({"runtime": {"active_order": None}}) is False
    assert scheduler.seconds_until_next_bot_signal_run(bot) == 3490.0

    assert scheduler.has_active_management_context({"runtime": {"active_order": {"order_id": 123}}}) is True
    assert scheduler.seconds_until_next_bot_management_run(bot) == 190.0
