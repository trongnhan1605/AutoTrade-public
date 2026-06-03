from services.live_market_sync import LiveMarketSyncService


class FakeManager:
    def __init__(self):
        self._last_market_sync_slots = {}
        self.events = []

    def _log_event(self, bot_id, event_type, message, details=None):
        self.events.append({
            "bot_id": bot_id,
            "event_type": event_type,
            "message": message,
            "details": details or {},
        })


class FakeExtremaRuntime:
    def __init__(self):
        self.calls = []

    def update_extrema_for_provider(self, provider, intervals, job_capture, symbol="BTCUSDT", force=False):
        self.calls.append({
            "provider": provider,
            "intervals": list(intervals),
            "symbol": symbol,
            "force": force,
        })
        job_capture.add("extrema updated")


def test_worker_market_sync_updates_extrema_after_successful_fetch():
    manager = FakeManager()
    service = LiveMarketSyncService(manager)
    fake_extrema = FakeExtremaRuntime()
    service._extrema_runtime = fake_extrema
    service._record_sync_state = lambda **_kwargs: None
    service.sync_market_interval = lambda _client, _symbol, _provider, _interval: 3

    sync_state = {}
    service._execute_sync_specs(object(), [("BTCUSDT", "bingx", "1h")], sync_state)

    assert fake_extrema.calls == [{
        "provider": "bingx",
        "intervals": ["1h"],
        "symbol": "BTCUSDT",
        "force": False,
    }]
    assert sync_state[("BTCUSDT", "bingx", "1h")]["status"] == "SYNCED"


def test_worker_market_sync_skip_does_not_recompute_extrema():
    manager = FakeManager()
    manager._last_market_sync_slots[("BTCUSDT", "bingx", "1h")] = "2026-05-23T12:00:00"
    service = LiveMarketSyncService(manager)
    fake_extrema = FakeExtremaRuntime()
    service._extrema_runtime = fake_extrema
    service._record_sync_state = lambda **_kwargs: None

    import services.live_market_sync as live_market_sync

    original_current_interval_slot = live_market_sync._current_interval_slot
    live_market_sync._current_interval_slot = lambda _interval: "2026-05-23T12:00:00"
    try:
        sync_state = {}
        service._execute_sync_specs(object(), [("BTCUSDT", "bingx", "1h")], sync_state)
    finally:
        live_market_sync._current_interval_slot = original_current_interval_slot

    assert fake_extrema.calls == []
    assert sync_state[("BTCUSDT", "bingx", "1h")]["status"] == "SKIPPED"
