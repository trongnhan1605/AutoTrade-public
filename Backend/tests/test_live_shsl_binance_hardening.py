import json

from models.entities import BotInstance
from services.bingx_standard_futures_client import FINAL_ORDER_STATUSES, OPEN_ORDER_STATUSES
from services.live_bot_runtime import LiveBotRuntimeManager
from services.live_strategy_runtime import LiveStrategyRuntimeService
from services.live_runtime_utils import _to_float
from strategies.live import shsl_1h_barrier_breakout_trailing_v1_base_2p6_buy_only_gap_filter_meta_lgbm as shsl_live


class FakeOrderLedgerRepo:
    def __init__(self):
        self.upserts = []
        self.replaced_bot_calls = []
        self.closed_groups = []

    def upsert_order(self, payload):
        self.upserts.append(payload)
        return True

    def list_active_for_group(self, bot_id, order_group_id):
        rows = []
        for item in self.upserts:
            if item["bot_id"] != bot_id or item["order_group_id"] != order_group_id:
                continue
            rows.append(self._row(item))
        return rows

    def list_active_for_bot(self, bot_id):
        return [self._row(item) for item in self.upserts if item["bot_id"] == bot_id]

    @staticmethod
    def _row(item):
        defaults = {
            "created_at": None,
            "updated_at": None,
            "exchange_order_id": None,
            "exchange_status": None,
            "metadata_json": "{}",
            "price": None,
            "quantity": None,
            "trigger_price": None,
        }
        return type("LedgerRow", (), {**defaults, **item})()

    def mark_group_inactive(self, bot_id, order_group_id, lifecycle_status):
        self.closed_groups.append({
            "bot_id": bot_id,
            "order_group_id": order_group_id,
            "lifecycle_status": lifecycle_status,
        })
        return True

    def mark_stale_protection_orders_for_bot_inactive(
        self,
        bot_id,
        keep_client_order_ids,
        lifecycle_status="REPLACED",
    ):
        self.replaced_bot_calls.append({
            "bot_id": bot_id,
            "keep_client_order_ids": keep_client_order_ids,
            "lifecycle_status": lifecycle_status,
        })
        return True


class FakeBotRepo:
    def __init__(self, bots):
        self.bots = bots
        self.updates = []

    def get_all_bots(self):
        return self.bots

    def update_bot(self, bot_id, payload):
        self.updates.append({"bot_id": bot_id, "payload": payload})
        return True


class FakeStrategyRegistry:
    def __init__(self, preset):
        self.preset = preset

    def get_by_key(self, _strategy_key):
        return self.preset


class FakeAccountRepo:
    def __init__(self, account):
        self.account = account

    def get_by_account_id(self, _account_id):
        return self.account


class FakeBinanceClient:
    def __init__(self):
        self.orders = {}
        self.positions = []
        self.open_orders = []
        self.placed_entries = []
        self.placed_protection_orders = []
        self.cancelled_order_ids = []
        self.closed_position_ids = []
        self._next_order_id = 1000

    def get_account_balance(self, asset="USDT"):
        return {
            "asset": asset,
            "balance": "1000",
            "availableBalance": "900",
            "crossUnPnl": "0",
        }

    def place_limit_order(
        self,
        *,
        symbol,
        side,
        price,
        quantity,
        client_order_id=None,
        position_side=None,
        stop_loss_price=None,
        take_profit_price=None,
    ):
        order = {
            "orderId": self._next_order_id,
            "clientOrderId": client_order_id,
            "symbol": symbol,
            "side": side,
            "type": "LIMIT",
            "price": str(price),
            "origQty": str(quantity),
            "status": "NEW",
            "positionSide": position_side,
        }
        self._next_order_id += 1
        self.orders[int(order["orderId"])] = order
        self.open_orders.append(order)
        self.placed_entries.append({
            **order,
            "requested_stop_loss_price": stop_loss_price,
            "requested_take_profit_price": take_profit_price,
        })
        return order

    def place_market_order(self, **kwargs):
        return self.place_limit_order(price=kwargs.pop("price", 0), **kwargs)

    def get_order(self, _symbol, order_id):
        return self.orders.get(int(order_id), {})

    def get_positions(self, _symbol):
        return self.positions

    def get_position(self, _symbol, position_id=None):
        for item in self.positions:
            if str(item.get("positionID") or item.get("positionId") or item.get("id")) == str(position_id):
                return item
        return {}

    def get_open_orders(self, symbol, limit=100):
        return [item for item in self.open_orders if item.get("symbol") == symbol][:limit]

    def place_protective_market_order(
        self,
        *,
        symbol,
        side,
        trigger_price,
        quantity,
        order_type,
        client_order_id=None,
        position_side=None,
        position_id=None,
    ):
        order = {
            "orderId": self._next_order_id,
            "clientOrderId": client_order_id,
            "symbol": symbol,
            "side": side,
            "type": order_type,
            "stopPrice": str(trigger_price),
            "origQty": str(quantity),
            "status": "NEW",
            "positionSide": position_side,
            "positionID": position_id,
        }
        self._next_order_id += 1
        self.orders[int(order["orderId"])] = order
        self.open_orders.append(order)
        self.placed_protection_orders.append(order)
        return order

    def cancel_order(self, symbol, order_id):
        self.cancelled_order_ids.append(int(order_id))
        for item in self.open_orders:
            if int(item.get("orderId")) == int(order_id):
                item["status"] = "CANCELED"
        return {
            "orderId": int(order_id),
            "symbol": symbol,
            "status": "CANCELED",
        }

    def close_position(self, symbol, position_id):
        self.closed_position_ids.append(str(position_id))
        return {
            "symbol": symbol,
            "positionID": str(position_id),
            "status": "CLOSED",
        }


def make_manager(bot, preset):
    manager = LiveBotRuntimeManager.__new__(LiveBotRuntimeManager)
    manager.order_ledger_repo = FakeOrderLedgerRepo()
    manager.bot_repo = FakeBotRepo([bot])
    manager.strategy_registry = FakeStrategyRegistry(preset)
    manager.OPEN_ORDER_STATUSES = OPEN_ORDER_STATUSES
    manager.FINAL_ORDER_STATUSES = FINAL_ORDER_STATUSES
    manager._to_float = _to_float
    manager._log_runtime_snapshot = lambda *args, **kwargs: None
    manager._log_runtime_snapshot_once_per_slot = lambda *args, **kwargs: None
    manager._audit_exchange_order = lambda *args, **kwargs: None
    manager._set_runtime_action = lambda *args, **kwargs: None
    manager._log_event = lambda *args, **kwargs: None
    manager._close_position_if_triggered = lambda *args, **kwargs: False
    return manager


def make_bot():
    return BotInstance(
        bot_id="bot-shsl-binance",
        account_id="bingx-account-1",
        strategy_key=shsl_live.STRATEGY_KEY,
        symbol="BTCUSDT",
        status="RUNNING",
        allocated_capital_usd=120.0,
        config_json=json.dumps({}),
    )


def make_preset():
    return type("Preset", (), {
        "strategy_key": shsl_live.STRATEGY_KEY,
        "symbol": "BTCUSDT",
        "module_path": "strategies.live.shsl_1h_barrier_breakout_trailing_v1_base_2p6_buy_only_gap_filter_meta_lgbm",
        "config_json": json.dumps({
            "intervals": {
                "signal": shsl_live.SIGNAL_INTERVAL,
                "intrabar": shsl_live.INTRABAR_INTERVAL,
            }
        }),
    })()


def make_bingx_account():
    return type("Account", (), {
        "account_id": "bingx-account-1",
        "exchange": "BINGX",
        "is_testnet": True,
    })()


def attach_bingx_account(manager, client):
    manager.account_repo = FakeAccountRepo(make_bingx_account())
    manager._build_bingx_client = lambda _account: client


def make_filled_runtime_config(*, stop_action=None):
    runtime = {
        "active_order": {
            "order_id": 1000,
            "client_order_id": "BTbotshsl12345",
            "status": "FILLED",
            "side": "BUY",
            "price": 100000.0,
            "entry_price": 100000.0,
            "orig_qty": 0.0012,
            "stop_price": 97600.0,
            "take_profit_price": 107200.0,
            "base_ratio": shsl_live.BASE_RATIO,
            "tp_r_multiple": shsl_live.TP_R_MULTIPLE,
            "round_trip_fee_bps": shsl_live.ROUND_TRIP_FEE_BPS,
            "position_side": "LONG",
            "position_id": "pos-bingx-1",
            "order_group_id": "botshs-12345-B",
            "sl_order_id": 1001,
            "sl_client_order_id": "SLbotshsl12345",
            "sl_trigger_price": 97600.0,
            "tp_order_id": 1002,
            "tp_client_order_id": "TPbotshsl12345",
            "tp_trigger_price": 107200.0,
            "intrabar_interval": shsl_live.INTRABAR_INTERVAL,
            "provider": "bingx",
            "max_favorable_price": 100000.0,
            "trail_step_count": 0,
            "trailing_adjustments": 0,
        },
        "position": {
            "position_id": "pos-bingx-1",
            "position_amt": 0.0012,
            "entry_price": 100000.0,
            "mark_price": 100500.0,
        },
        "protection_orders": {
            "stop_loss": {
                "order_id": 1001,
                "client_order_id": "SLbotshsl12345",
                "trigger_price": 97600.0,
                "position_id": "pos-bingx-1",
                "type": "STOP_MARKET",
            },
            "take_profit": {
                "order_id": 1002,
                "client_order_id": "TPbotshsl12345",
                "trigger_price": 107200.0,
                "position_id": "pos-bingx-1",
                "type": "TAKE_PROFIT_MARKET",
            },
        },
    }
    if stop_action:
        runtime["stop_action"] = stop_action
    return {
        "exchange": "BINGX",
        "provider": "bingx",
        "base_ratio": shsl_live.BASE_RATIO,
        "tp_r_multiple": shsl_live.TP_R_MULTIPLE,
        "runtime": runtime,
    }


def seed_filled_binance_orders(client):
    client.orders = {
        1000: {
            "orderId": 1000,
            "clientOrderId": "BTbotshsl12345",
            "symbol": "BTCUSDT",
            "side": "BUY",
            "type": "LIMIT",
            "price": "100000",
            "origQty": "0.0012",
            "status": "FILLED",
            "positionSide": "LONG",
            "updateTime": 1777000000000,
        },
        1001: {
            "orderId": 1001,
            "clientOrderId": "SLbotshsl12345",
            "symbol": "BTCUSDT",
            "side": "SELL",
            "type": "STOP_MARKET",
            "stopPrice": "97600",
            "origQty": "0.0012",
            "status": "NEW",
            "positionSide": "LONG",
            "positionID": "pos-bingx-1",
            "reduceOnly": True,
        },
        1002: {
            "orderId": 1002,
            "clientOrderId": "TPbotshsl12345",
            "symbol": "BTCUSDT",
            "side": "SELL",
            "type": "TAKE_PROFIT_MARKET",
            "stopPrice": "107200",
            "origQty": "0.0012",
            "status": "NEW",
            "positionSide": "LONG",
            "positionID": "pos-bingx-1",
            "reduceOnly": True,
        },
    }
    client.open_orders = [client.orders[1001], client.orders[1002]]
    client.positions = [{
        "positionID": "pos-bingx-1",
        "positionSide": "LONG",
        "positionAmt": "0.0012",
        "entryPrice": "100000",
        "markPrice": "100500",
    }]


def seed_entry_ledger(manager, bot):
    manager.order_ledger_repo.upsert_order({
        "bot_id": bot.bot_id,
        "account_id": bot.account_id,
        "symbol": bot.symbol,
        "order_role": "ENTRY",
        "order_group_id": "botshs-12345-B",
        "client_order_id": "BTbotshsl12345",
        "exchange_order_id": 1000,
        "position_side": "LONG",
        "side": "BUY",
        "order_type": "LIMIT",
        "lifecycle_status": "OPEN",
        "exchange_status": "NEW",
        "trigger_price": None,
        "price": 100000.0,
        "quantity": 0.0012,
        "source_state": "TEST_SEED",
        "metadata_json": json.dumps({
            "stop_price": 97600.0,
            "take_profit_price": 107200.0,
            "decision_idx": 12345,
            "created_time": "2026-05-08T10:00:00+07:00",
        }),
    })


def test_shsl_binance_runtime_places_entry_with_expected_sl_tp_and_provider():
    bot = make_bot()
    preset = make_preset()
    manager = make_manager(bot, preset)
    client = FakeBinanceClient()
    config = {
        "provider": "bingx",
        "base_ratio": shsl_live.BASE_RATIO,
        "tp_r_multiple": shsl_live.TP_R_MULTIPLE,
        "runtime": {},
    }
    pending_order = {
        "side": "BUY",
        "entry_price": 100000.0,
        "stop_price": 97600.0,
        "take_profit_price": 107200.0,
        "execution_type": "LIMIT",
        "decision_idx": 12345,
        "created_time": "2026-05-08T10:00:00+07:00",
    }

    manager._place_strategy_order(client, bot, pending_order, config, preset)

    active_order = config["runtime"]["active_order"]
    assert active_order["provider"] == "bingx"
    assert active_order["side"] == "BUY"
    assert active_order["position_side"] == "LONG"
    assert active_order["stop_price"] == pending_order["stop_price"]
    assert active_order["take_profit_price"] == pending_order["take_profit_price"]
    assert active_order["base_ratio"] == shsl_live.BASE_RATIO
    assert active_order["tp_r_multiple"] == shsl_live.TP_R_MULTIPLE
    assert active_order["protection_embedded"] is False
    assert client.placed_entries[0]["requested_stop_loss_price"] == pending_order["stop_price"]
    assert client.placed_entries[0]["requested_take_profit_price"] == pending_order["take_profit_price"]


def test_shsl_signal_cycle_places_entry_with_sl_tp_when_pending_order_exists():
    bot = make_bot()
    preset = make_preset()
    manager = make_manager(bot, preset)
    client = FakeBinanceClient()
    config = {
        "provider": "bingx",
        "base_ratio": shsl_live.BASE_RATIO,
        "tp_r_multiple": shsl_live.TP_R_MULTIPLE,
        "runtime": {},
    }
    pending_order = {
        "side": "BUY",
        "entry_price": 100000.0,
        "stop_price": 97600.0,
        "take_profit_price": 107200.0,
        "execution_type": "LIMIT",
        "decision_idx": 12345,
        "created_time": "2026-05-08T10:00:00+07:00",
    }
    service = LiveStrategyRuntimeService(manager)
    service.evaluate_strategy = lambda *_args, **_kwargs: {
        "live_state": {"state": "SIGNAL_READY"},
        "pending_order": pending_order,
    }

    service.handle_signal_cycle(
        client,
        bot,
        preset,
        config,
        latest_order=None,
        signal_slot="2026-05-08T10:00:00+07:00",
        account_state={"available_balance": 900.0},
        signal_sync={"status": "SYNCED", "synced": True},
    )

    active_order = config["runtime"]["active_order"]
    assert len(client.placed_entries) == 1
    assert client.placed_entries[0]["requested_stop_loss_price"] == pending_order["stop_price"]
    assert client.placed_entries[0]["requested_take_profit_price"] == pending_order["take_profit_price"]
    assert active_order["side"] == "BUY"
    assert active_order["position_side"] == "LONG"
    assert active_order["stop_price"] == pending_order["stop_price"]
    assert active_order["take_profit_price"] == pending_order["take_profit_price"]
    assert any(row["source_state"] == "ENTRY_PLACED" for row in manager.order_ledger_repo.upserts)


def test_shsl_binance_runtime_sets_and_trails_protection_orders():
    bot = make_bot()
    preset = make_preset()
    manager = make_manager(bot, preset)
    client = FakeBinanceClient()
    entry_price = 100000.0
    mark_price = entry_price * (1.0 + shsl_live.BASE_RATIO * 1.01)
    config = {
        "provider": "bingx",
        "base_ratio": shsl_live.BASE_RATIO,
        "tp_r_multiple": shsl_live.TP_R_MULTIPLE,
        "runtime": {
            "active_order": {
                "order_id": 1000,
                "client_order_id": "BTbotshsl12345",
                "status": "FILLED",
                "side": "BUY",
                "price": entry_price,
                "entry_price": entry_price,
                "orig_qty": 0.0012,
                "stop_price": 97600.0,
                "take_profit_price": 107200.0,
                "base_ratio": shsl_live.BASE_RATIO,
                "tp_r_multiple": shsl_live.TP_R_MULTIPLE,
                "round_trip_fee_bps": shsl_live.ROUND_TRIP_FEE_BPS,
                "position_side": "LONG",
                "position_id": "pos-bingx-1",
                "order_group_id": "botshs-12345-B",
                "intrabar_interval": shsl_live.INTRABAR_INTERVAL,
                "provider": "bingx",
                "max_favorable_price": entry_price,
                "trail_step_count": 0,
                "trailing_adjustments": 0,
            },
            "position": {
                "position_id": "pos-bingx-1",
                "position_amt": 0.0012,
                "entry_price": entry_price,
                "mark_price": mark_price,
            },
        },
    }
    client.positions = [{
        "positionID": "pos-bingx-1",
        "positionSide": "LONG",
        "positionAmt": "0.0012",
        "entryPrice": str(entry_price),
        "markPrice": str(mark_price),
    }]

    manager._execution_runtime().handle_open_position(
        client,
        bot,
        config,
        signal_slot="2026-05-08T10:00:00+07:00",
        position=client.positions[0],
    )

    active_order = config["runtime"]["active_order"]
    expected_stop = entry_price * (1.0 + shsl_live.ROUND_TRIP_FEE_BPS / 10000.0)
    expected_tp = entry_price * (1.0 + ((shsl_live.TP_R_MULTIPLE + 1) * shsl_live.BASE_RATIO))
    assert active_order["trail_step_count"] == 1
    assert active_order["trailing_adjustments"] == 1
    assert active_order["stop_price"] == expected_stop
    assert active_order["take_profit_price"] == expected_tp

    protection_orders = config["runtime"]["protection_orders"]
    assert protection_orders["stop_loss"]["trigger_price"] == expected_stop
    assert protection_orders["take_profit"]["trigger_price"] == expected_tp
    assert protection_orders["stop_loss"]["position_id"] == "pos-bingx-1"
    assert protection_orders["take_profit"]["position_id"] == "pos-bingx-1"
    assert [item["type"] for item in client.placed_protection_orders] == [
        "STOP_MARKET",
        "TAKE_PROFIT_MARKET",
    ]
    assert [item["side"] for item in client.placed_protection_orders] == ["SELL", "SELL"]


def test_shsl_trailing_refreshes_only_current_position_protection_orders():
    bot = make_bot()
    preset = make_preset()
    manager = make_manager(bot, preset)
    client = FakeBinanceClient()
    entry_price = 100000.0
    mark_price = entry_price * (1.0 + shsl_live.BASE_RATIO * 1.01)
    config = {
        "provider": "bingx",
        "base_ratio": shsl_live.BASE_RATIO,
        "tp_r_multiple": shsl_live.TP_R_MULTIPLE,
        "runtime": {
            "active_order": {
                "order_id": 1000,
                "client_order_id": "BTbotshsl12345",
                "status": "FILLED",
                "side": "BUY",
                "price": entry_price,
                "entry_price": entry_price,
                "orig_qty": 0.0012,
                "stop_price": 97600.0,
                "take_profit_price": 107200.0,
                "base_ratio": shsl_live.BASE_RATIO,
                "tp_r_multiple": shsl_live.TP_R_MULTIPLE,
                "round_trip_fee_bps": shsl_live.ROUND_TRIP_FEE_BPS,
                "position_side": "LONG",
                "position_id": "pos-bingx-1",
                "order_group_id": "botshs-12345-B",
                "sl_order_id": 1001,
                "sl_client_order_id": "SLbotshsl12345",
                "sl_trigger_price": 97600.0,
                "tp_order_id": 1002,
                "tp_client_order_id": "TPbotshsl12345",
                "tp_trigger_price": 107200.0,
                "intrabar_interval": shsl_live.INTRABAR_INTERVAL,
                "provider": "bingx",
                "max_favorable_price": entry_price,
                "trail_step_count": 0,
                "trailing_adjustments": 0,
            },
            "position": {
                "position_id": "pos-bingx-1",
                "position_amt": 0.0012,
                "entry_price": entry_price,
                "mark_price": mark_price,
            },
            "protection_orders": {
                "stop_loss": {
                    "order_id": 1001,
                    "client_order_id": "SLbotshsl12345",
                    "trigger_price": 97600.0,
                    "position_id": "pos-bingx-1",
                    "type": "STOP_MARKET",
                },
                "take_profit": {
                    "order_id": 1002,
                    "client_order_id": "TPbotshsl12345",
                    "trigger_price": 107200.0,
                    "position_id": "pos-bingx-1",
                    "type": "TAKE_PROFIT_MARKET",
                },
            },
        },
    }
    client.open_orders = [
        {
            "orderId": 1001,
            "clientOrderId": "SLbotshsl12345",
            "symbol": "BTCUSDT",
            "side": "SELL",
            "type": "STOP_MARKET",
            "stopPrice": "97600",
            "origQty": "0.0012",
            "status": "NEW",
            "positionSide": "LONG",
            "positionID": "pos-bingx-1",
        },
        {
            "orderId": 1002,
            "clientOrderId": "TPbotshsl12345",
            "symbol": "BTCUSDT",
            "side": "SELL",
            "type": "TAKE_PROFIT_MARKET",
            "stopPrice": "107200",
            "origQty": "0.0012",
            "status": "NEW",
            "positionSide": "LONG",
            "positionID": "pos-bingx-1",
        },
        {
            "orderId": 2001,
            "clientOrderId": "SLother",
            "symbol": "BTCUSDT",
            "side": "SELL",
            "type": "STOP_MARKET",
            "stopPrice": "97000",
            "origQty": "0.0012",
            "status": "NEW",
            "positionSide": "LONG",
            "positionID": "pos-other",
        },
    ]
    client.orders = {item["orderId"]: item for item in client.open_orders}
    client.positions = [{
        "positionID": "pos-bingx-1",
        "positionSide": "LONG",
        "positionAmt": "0.0012",
        "entryPrice": str(entry_price),
        "markPrice": str(mark_price),
    }]

    manager._execution_runtime().handle_open_position(
        client,
        bot,
        config,
        signal_slot="2026-05-08T10:00:00+07:00",
        position=client.positions[0],
    )

    active_order = config["runtime"]["active_order"]
    assert active_order["trail_step_count"] == 1
    assert client.cancelled_order_ids == [1001, 1002]
    assert len(client.placed_protection_orders) == 2
    assert all(order["positionID"] == "pos-bingx-1" for order in client.placed_protection_orders)
    assert {order["orderId"] for order in client.open_orders if order["positionID"] == "pos-other"} == {2001}


def test_shsl_binance_restart_recovers_filled_entry_binds_position_and_restores_protection():
    bot = make_bot()
    preset = make_preset()
    manager = make_manager(bot, preset)
    client = FakeBinanceClient()
    seed_filled_binance_orders(client)
    seed_entry_ledger(manager, bot)
    config = {"exchange": "BINGX", "provider": "bingx", "runtime": {"active_order": None}}

    recovered = manager._recover_active_order_from_ledger(client, bot, config)
    state = manager._execution_runtime().sync_runtime_state(
        client,
        bot,
        config,
        signal_slot="2026-05-08T10:00:00+07:00",
        signal_sync={"synced": True},
    )
    managed = manager._execution_runtime().handle_open_position(
        client,
        bot,
        config,
        signal_slot="2026-05-08T10:00:00+07:00",
        position=state["position"],
    )

    active_order = config["runtime"]["active_order"]
    assert recovered["order_id"] == 1000
    assert state["has_position"] is True
    assert managed is True
    assert active_order["position_id"] == "pos-bingx-1"
    assert active_order["provider"] == "bingx"
    assert config["runtime"]["protection_orders"]["stop_loss"]["position_id"] == "pos-bingx-1"
    assert config["runtime"]["protection_orders"]["take_profit"]["position_id"] == "pos-bingx-1"
    assert any(row["source_state"] == "POSITION_BOUND" for row in manager.order_ledger_repo.upserts)


def test_shsl_binance_stop_only_detaches_without_exchange_cleanup():
    client = FakeBinanceClient()
    seed_filled_binance_orders(client)
    config = make_filled_runtime_config(stop_action="stop_only")
    bot = make_bot()
    bot.config_json = json.dumps(config)
    preset = make_preset()
    manager = make_manager(bot, preset)
    attach_bingx_account(manager, client)

    manager._finalize_stop_request(bot)

    assert client.cancelled_order_ids == []
    assert client.closed_position_ids == []
    stopped_config = json.loads(manager.bot_repo.updates[-1]["payload"]["config_json"])
    assert stopped_config["runtime"]["last_action"] == "STOP_ONLY_DETACHED"
    assert stopped_config["runtime"]["active_order"]["position_id"] == "pos-bingx-1"
    assert stopped_config["runtime"]["position"]["position_id"] == "pos-bingx-1"


def test_shsl_binance_stop_and_cancel_keeps_position_open_and_cancels_only_protection():
    client = FakeBinanceClient()
    seed_filled_binance_orders(client)
    config = make_filled_runtime_config(stop_action="stop_and_cancel")
    bot = make_bot()
    bot.config_json = json.dumps(config)
    preset = make_preset()
    manager = make_manager(bot, preset)
    attach_bingx_account(manager, client)

    manager._finalize_stop_request(bot)

    assert client.cancelled_order_ids == [1001, 1002]
    assert client.closed_position_ids == []
    stopped_config = json.loads(manager.bot_repo.updates[-1]["payload"]["config_json"])
    assert stopped_config["runtime"]["active_order"]["position_id"] == "pos-bingx-1"
    assert stopped_config["runtime"]["position"]["position_id"] == "pos-bingx-1"
    assert stopped_config["runtime"]["protection_orders"] is None


def test_shsl_binance_emergency_flatten_closes_only_bot_position_and_clears_runtime():
    client = FakeBinanceClient()
    seed_filled_binance_orders(client)
    client.positions.append({
        "positionID": "foreign-position",
        "positionSide": "LONG",
        "positionAmt": "0.02",
        "entryPrice": "99900",
        "markPrice": "100200",
    })
    config = make_filled_runtime_config(stop_action="emergency_flatten")
    bot = make_bot()
    bot.config_json = json.dumps(config)
    preset = make_preset()
    manager = make_manager(bot, preset)
    attach_bingx_account(manager, client)

    manager._finalize_stop_request(bot)

    assert client.cancelled_order_ids == [1001, 1002]
    assert client.closed_position_ids == ["pos-bingx-1"]
    assert "foreign-position" not in client.closed_position_ids
    stopped_config = json.loads(manager.bot_repo.updates[-1]["payload"]["config_json"])
    assert stopped_config["runtime"]["active_order"] is None
    assert stopped_config["runtime"]["position"] is None
    assert stopped_config["runtime"]["protection_orders"] is None
