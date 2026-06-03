from services.live_strategy_runtime import LiveStrategyRuntimeService


class FakeManager:
    OPEN_ORDER_STATUSES = {"NEW", "PENDING", "PARTIALLY_FILLED", "TRIGGERED"}

    def __init__(self):
        self.actions = []
        self.snapshots = []
        self.updates = []
        self.placed_orders = []

    @staticmethod
    def _to_float(value):
        try:
            return float(value)
        except (TypeError, ValueError):
            return 0.0

    def _log_runtime_snapshot(self, bot, event_type, details):
        self.snapshots.append({"bot_id": bot.bot_id, "event_type": event_type, "details": details})

    def _set_runtime_action(self, bot, config, action, event_type="WORKER", details=None):
        config.setdefault("runtime", {})["last_action"] = action
        self.actions.append({"action": action, "event_type": event_type, "details": details or {}})

    def _update_bot_runtime(self, bot, config, status="RUNNING"):
        self.updates.append({"bot_id": bot.bot_id, "status": status, "config": config})

    def _place_strategy_order(self, client, bot, pending_order, config, preset=None):
        self.placed_orders.append(pending_order)
        return {"orderId": 1}


class FakeBot:
    bot_id = "bot-1"
    allocated_capital_usd = 100
    symbol = "BTCUSDT"


class FakeStrategyRuntimeService(LiveStrategyRuntimeService):
    def evaluate_strategy(self, bot, preset, config):
        return {
            "live_state": {"trend_side": "BUY"},
            "pending_order": {
                "side": "BUY",
                "entry_price": 100,
                "stop_price": 98,
                "take_profit_price": 106,
                "execution_type": "LIMIT",
            },
        }


def test_signal_cycle_blocks_new_entry_when_signal_sync_missing():
    manager = FakeManager()
    service = FakeStrategyRuntimeService(manager)
    config = {"runtime": {}}

    service.handle_signal_cycle(
        client=object(),
        bot=FakeBot(),
        preset=object(),
        config=config,
        latest_order=None,
        signal_slot="2026-04-24T12:00:00",
        account_state={"available_balance": 1000},
        signal_sync={"slot": "2026-04-24T12:00:00", "status": "MISSING", "synced": False},
    )

    assert manager.placed_orders == []
    assert config["runtime"]["last_error"] == "DATA_SYNC_NOT_READY: MISSING"
    assert manager.actions[-1]["event_type"] == "RISK_BLOCKED"
    assert manager.snapshots[-1]["event_type"] == "DATA_SYNC_BLOCKED"
    assert manager.updates[-1]["status"] == "RUNNING"


def test_signal_cycle_allows_new_entry_when_signal_sync_skipped_same_slot():
    manager = FakeManager()
    service = FakeStrategyRuntimeService(manager)
    config = {"runtime": {}}

    service.handle_signal_cycle(
        client=object(),
        bot=FakeBot(),
        preset=object(),
        config=config,
        latest_order=None,
        signal_slot="2026-04-24T12:00:00",
        account_state={"available_balance": 1000},
        signal_sync={"slot": "2026-04-24T12:00:00", "status": "SKIPPED", "synced": False},
    )

    assert len(manager.placed_orders) == 1
    assert config["runtime"]["last_error"] is None
