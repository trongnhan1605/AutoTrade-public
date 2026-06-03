import json

import pytest

from models.entities import BotInstance
from services.bingx_standard_futures_client import FINAL_ORDER_STATUSES, OPEN_ORDER_STATUSES
from services.live_bot_runtime import LiveBotRuntimeManager
from services.live_strategy_runtime import LiveStrategyRuntimeService
from services.live_runtime_utils import _to_float
from strategies.live import (
    triangle_peak_bottom_1h_long_breakout_trailing_v1_base_3p6_meta_lgbm as triangle_long,
)
from strategies.live import (
    triangle_peak_bottom_1h_sell_breakout_trailing_v1_base_2p4_meta_lgbm as triangle_sell,
)


class FakeOrderLedgerRepo:
    def __init__(self):
        self.upserts = []
        self.replaced_bot_calls = []
        self.closed_groups = []

    def upsert_order(self, payload):
        self.upserts.append(payload)
        return True

    def list_active_for_group(self, bot_id, order_group_id):
        return [
            self._row(item)
            for item in self.upserts
            if item["bot_id"] == bot_id and item["order_group_id"] == order_group_id
        ]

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


class FakeBingXClient:
    def __init__(self):
        self.orders = {}
        self.positions = []
        self.open_orders = []
        self.placed_entries = []
        self.placed_protection_orders = []
        self.cancelled_order_ids = []
        self._next_order_id = 7000

    def get_account_balance(self, asset="USDT"):
        return {"asset": asset, "balance": "1000", "availableBalance": "900", "crossUnPnl": "0"}

    def place_market_order(
        self,
        *,
        symbol,
        side,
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
            "type": "MARKET",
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
        return {"orderId": int(order_id), "symbol": symbol, "status": "CANCELED"}


def make_bot(module):
    return BotInstance(
        bot_id=f"bot-{module.STRATEGY_KEY[-8:].lower()}",
        account_id="bingx-account-1",
        strategy_key=module.STRATEGY_KEY,
        symbol="BTCUSDT",
        status="RUNNING",
        allocated_capital_usd=120.0,
        config_json=json.dumps({}),
    )


def make_preset(module):
    return type("Preset", (), {
        "strategy_key": module.STRATEGY_KEY,
        "symbol": "BTCUSDT",
        "module_path": f"strategies.live.{module.__name__.split('.')[-1]}",
        "config_json": json.dumps({
            "provider": "bingx",
            "base_ratio": module.BASE_RATIO,
            "tp_r_multiple": module.TP_R_MULTIPLE,
            "intervals": {
                "signal": module.SIGNAL_INTERVAL,
                "intrabar": module.INTRABAR_INTERVAL,
            },
        }),
    })()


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


def pending_order_for(module, side):
    entry = 100000.0
    if side == "BUY":
        stop = entry * (1.0 - module.BASE_RATIO)
        tp = entry * (1.0 + module.BASE_RATIO * module.TP_R_MULTIPLE)
    else:
        stop = entry * (1.0 + module.BASE_RATIO)
        tp = entry * (1.0 - module.BASE_RATIO * module.TP_R_MULTIPLE)
    return {
        "side": side,
        "entry_price": entry,
        "setup_entry_price": entry,
        "stop_price": stop,
        "take_profit_price": tp,
        "execution_type": "MARKET",
        "signal_time": "2026-05-08T10:00:00+07:00",
        "created_time": "2026-05-08T10:00:00+07:00",
        "active_from": "2026-05-08T10:00:00+07:00",
        "expires_at": "2026-05-08T11:00:00+07:00",
        "decision_idx": 12345,
        "base_ratio": module.BASE_RATIO,
        "tp_r_multiple": module.TP_R_MULTIPLE,
        "signal_line": {
            "x1": 1,
            "x2": 2,
            "y1": entry,
            "y2": entry,
            "price1": entry,
            "price2": entry,
            "anchor_a_idx": 1,
            "anchor_b_idx": 2,
            "display_end_idx": 12345,
            "display_end_price": entry,
        },
    }


@pytest.mark.parametrize(
    "module,side,position_side",
    [
        (triangle_long, "BUY", "LONG"),
        (triangle_sell, "SELL", "SHORT"),
    ],
)
def test_triangle_runtime_places_entry_with_expected_sl_tp_and_provider(module, side, position_side):
    bot = make_bot(module)
    preset = make_preset(module)
    manager = make_manager(bot, preset)
    client = FakeBingXClient()
    config = {
        "provider": "bingx",
        "base_ratio": module.BASE_RATIO,
        "tp_r_multiple": module.TP_R_MULTIPLE,
        "runtime": {},
    }
    pending_order = pending_order_for(module, side)

    manager._place_strategy_order(client, bot, pending_order, config, preset)

    active_order = config["runtime"]["active_order"]
    assert active_order["provider"] == "bingx"
    assert active_order["intrabar_interval"] == module.INTRABAR_INTERVAL
    assert active_order["side"] == side
    assert active_order["position_side"] == position_side
    assert active_order["stop_price"] == pending_order["stop_price"]
    assert active_order["take_profit_price"] == pending_order["take_profit_price"]
    assert client.placed_entries[0]["requested_stop_loss_price"] == pending_order["stop_price"]
    assert client.placed_entries[0]["requested_take_profit_price"] == pending_order["take_profit_price"]


@pytest.mark.parametrize("module,side", [(triangle_long, "BUY"), (triangle_sell, "SELL")])
def test_triangle_signal_cycle_does_not_place_duplicate_for_same_slot(module, side):
    bot = make_bot(module)
    preset = make_preset(module)
    manager = make_manager(bot, preset)
    client = FakeBingXClient()
    config = {
        "provider": "bingx",
        "base_ratio": module.BASE_RATIO,
        "tp_r_multiple": module.TP_R_MULTIPLE,
        "runtime": {},
    }
    pending_order = pending_order_for(module, side)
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
    latest_order = {
        **config["runtime"]["active_order"],
        "status": "NEW",
        "price": pending_order["entry_price"],
    }
    service.handle_signal_cycle(
        client,
        bot,
        preset,
        config,
        latest_order=latest_order,
        signal_slot="2026-05-08T10:00:00+07:00",
        account_state={"available_balance": 900.0},
        signal_sync={"status": "SYNCED", "synced": True},
    )

    assert len(client.placed_entries) == 1


@pytest.mark.parametrize(
    "module,side,position_side,mark_multiplier,expected_stop,expected_tp,protection_side",
    [
        (
            triangle_long,
            "BUY",
            "LONG",
            1.0 + triangle_long.BASE_RATIO * 1.01,
            100000.0 * (1.0 + triangle_long.ROUND_TRIP_FEE_BPS / 10000.0),
            100000.0 * (1.0 + ((triangle_long.TP_R_MULTIPLE + 1) * triangle_long.BASE_RATIO)),
            "SELL",
        ),
        (
            triangle_sell,
            "SELL",
            "SHORT",
            1.0 - triangle_sell.BASE_RATIO * 1.01,
            100000.0 * (1.0 - triangle_sell.ROUND_TRIP_FEE_BPS / 10000.0),
            100000.0 * (1.0 - ((triangle_sell.TP_R_MULTIPLE + 1) * triangle_sell.BASE_RATIO)),
            "BUY",
        ),
    ],
)
def test_triangle_runtime_sets_sl_tp_and_trailing_with_fake_bingx(
    module,
    side,
    position_side,
    mark_multiplier,
    expected_stop,
    expected_tp,
    protection_side,
):
    bot = make_bot(module)
    preset = make_preset(module)
    manager = make_manager(bot, preset)
    client = FakeBingXClient()
    entry = 100000.0
    mark = entry * mark_multiplier
    pending_order = pending_order_for(module, side)
    config = {
        "provider": "bingx",
        "base_ratio": module.BASE_RATIO,
        "tp_r_multiple": module.TP_R_MULTIPLE,
        "runtime": {
            "active_order": {
                "order_id": 7000,
                "client_order_id": "BTtriangle12345",
                "status": "FILLED",
                "side": side,
                "price": entry,
                "entry_price": entry,
                "orig_qty": 0.0012,
                "stop_price": pending_order["stop_price"],
                "take_profit_price": pending_order["take_profit_price"],
                "base_ratio": module.BASE_RATIO,
                "tp_r_multiple": module.TP_R_MULTIPLE,
                "round_trip_fee_bps": module.ROUND_TRIP_FEE_BPS,
                "position_side": position_side,
                "position_id": "pos-triangle-1",
                "order_group_id": "triangle-group-1",
                "intrabar_interval": module.INTRABAR_INTERVAL,
                "provider": "bingx",
                "max_favorable_price": entry if side == "BUY" else None,
                "min_favorable_price": entry if side == "SELL" else None,
                "trail_step_count": 0,
                "trailing_adjustments": 0,
            },
            "position": {"position_id": "pos-triangle-1", "position_amt": 0.0012, "entry_price": entry, "mark_price": mark},
        },
    }
    client.positions = [{
        "positionID": "pos-triangle-1",
        "positionSide": position_side,
        "positionAmt": "0.0012",
        "entryPrice": str(entry),
        "markPrice": str(mark),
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
    assert active_order["trailing_adjustments"] == 1
    assert active_order["stop_price"] == expected_stop
    assert active_order["take_profit_price"] == expected_tp
    assert [item["type"] for item in client.placed_protection_orders] == ["STOP_MARKET", "TAKE_PROFIT_MARKET"]
    assert [item["side"] for item in client.placed_protection_orders] == [protection_side, protection_side]
    assert all(item["positionID"] == "pos-triangle-1" for item in client.placed_protection_orders)


@pytest.mark.parametrize("module,side,position_side", [(triangle_long, "BUY", "LONG"), (triangle_sell, "SELL", "SHORT")])
def test_triangle_restart_recovers_filled_entry_binds_position_and_restores_protection(module, side, position_side):
    bot = make_bot(module)
    preset = make_preset(module)
    manager = make_manager(bot, preset)
    client = FakeBingXClient()
    pending_order = pending_order_for(module, side)
    manager.order_ledger_repo.upsert_order({
        "bot_id": bot.bot_id,
        "account_id": bot.account_id,
        "symbol": bot.symbol,
        "order_role": "ENTRY",
        "order_group_id": "triangle-group-1",
        "client_order_id": "BTtriangle12345",
        "exchange_order_id": 7000,
        "position_side": position_side,
        "side": side,
        "order_type": "MARKET",
        "lifecycle_status": "OPEN",
        "exchange_status": "NEW",
        "trigger_price": None,
        "price": 100000.0,
        "quantity": 0.0012,
        "source_state": "TEST_SEED",
        "metadata_json": json.dumps({
            "stop_price": pending_order["stop_price"],
            "take_profit_price": pending_order["take_profit_price"],
            "decision_idx": 12345,
            "created_time": "2026-05-08T10:00:00+07:00",
        }),
    })
    client.orders[7000] = {
        "orderId": 7000,
        "clientOrderId": "BTtriangle12345",
        "symbol": bot.symbol,
        "side": side,
        "type": "MARKET",
        "price": "100000",
        "origQty": "0.0012",
        "status": "FILLED",
        "positionSide": position_side,
        "positionID": "pos-triangle-1",
    }
    client.positions = [{
        "positionID": "pos-triangle-1",
        "positionSide": position_side,
        "positionAmt": "0.0012",
        "entryPrice": "100000",
        "markPrice": "100100",
    }]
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
    assert recovered["order_id"] == 7000
    assert state["has_position"] is True
    assert managed is True
    assert active_order["position_id"] == "pos-triangle-1"
    assert active_order["provider"] == "bingx"
    assert config["runtime"]["protection_orders"]["stop_loss"]["position_id"] == "pos-triangle-1"
    assert config["runtime"]["protection_orders"]["take_profit"]["position_id"] == "pos-triangle-1"
