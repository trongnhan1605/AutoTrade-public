import json
from datetime import datetime

from models.entities import BotInstance, LiveBotExchangeOrder
from services.bingx_standard_futures_client import FINAL_ORDER_STATUSES, OPEN_ORDER_STATUSES
from services.live_bot_runtime import LiveBotRuntimeManager
from services.live_runtime_utils import _to_float


class FakeOrderLedgerRepo:
    def __init__(self, rows):
        self.rows = rows
        self.upserts = []
        self.replaced_calls = []
        self.replaced_bot_calls = []
        self.closed_groups = []

    def list_active_for_bot(self, bot_id):
        return [row for row in self.rows if row.bot_id == bot_id]

    def list_active_for_group(self, bot_id, order_group_id):
        return [
            row for row in self.rows
            if row.bot_id == bot_id and row.order_group_id == order_group_id
        ]

    def upsert_order(self, payload):
        self.upserts.append(payload)
        return True

    def mark_stale_protection_orders_inactive(
        self,
        bot_id,
        order_group_id,
        keep_client_order_ids,
        lifecycle_status="REPLACED",
    ):
        self.replaced_calls.append({
            "bot_id": bot_id,
            "order_group_id": order_group_id,
            "keep_client_order_ids": keep_client_order_ids,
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

    def mark_group_inactive(self, bot_id, order_group_id, lifecycle_status):
        self.closed_groups.append({
            "bot_id": bot_id,
            "order_group_id": order_group_id,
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


class FakeAccountRepo:
    def __init__(self, account):
        self.account = account

    def get_by_account_id(self, _account_id):
        return self.account


class FakeBingXClient:
    def __init__(self, *, orders=None, positions=None):
        self.orders = orders or {}
        self.positions = positions or []
        self.open_orders = []
        self.placed_protection_orders = []
        self.cancelled_order_ids = []
        self.closed_position_ids = []

    def get_order(self, _symbol, order_id):
        return self.orders.get(int(order_id), {})

    def get_positions(self, _symbol):
        return self.positions

    def get_position(self, _symbol, position_id=None):
        if not position_id:
            return {}
        for position in self.positions:
            if str(position.get("positionID") or position.get("positionId") or position.get("id")) == str(position_id):
                return position
        return {}

    def get_account_balance(self, asset="USDT"):
        return {
            "asset": asset,
            "balance": "1000",
            "availableBalance": "900",
            "crossUnPnl": "0",
        }

    def get_open_orders(self, symbol, limit=100):
        return self.open_orders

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
        order_id = 9000 + len(self.placed_protection_orders)
        order = {
            "orderId": order_id,
            "clientOrderId": client_order_id,
            "type": order_type,
            "side": side,
            "positionSide": position_side,
            "positionID": position_id,
            "stopPrice": str(trigger_price),
            "origQty": str(quantity),
            "status": "NEW",
        }
        self.placed_protection_orders.append(order)
        return order

    def cancel_order(self, symbol, order_id):
        self.cancelled_order_ids.append(int(order_id))
        return {
            "orderId": int(order_id),
            "status": "CANCELED",
        }

    def close_position(self, symbol, position_id):
        self.closed_position_ids.append(str(position_id))
        return {
            "positionID": str(position_id),
            "status": "CLOSED",
        }


def make_bot(bot_id, *, account_id="account-1", symbol="BTCUSDT", config=None):
    return BotInstance(
        bot_id=bot_id,
        account_id=account_id,
        strategy_key="TEST_STRATEGY",
        symbol=symbol,
        status="RUNNING",
        config_json=json.dumps(config or {}),
    )


def make_entry_row(bot_id, *, order_id, client_order_id, group_id="group-1"):
    row = LiveBotExchangeOrder(
        bot_id=bot_id,
        account_id="account-1",
        symbol="BTCUSDT",
        order_role="ENTRY",
        order_group_id=group_id,
        client_order_id=client_order_id,
    )
    row.exchange_order_id = order_id
    row.position_side = "LONG"
    row.side = "BUY"
    row.order_type = "LIMIT"
    row.lifecycle_status = "OPEN"
    row.exchange_status = "PENDING"
    row.price = 76733.6
    row.quantity = 0.0013
    row.metadata_json = json.dumps({
        "stop_price": 75429.12,
        "take_profit_price": 80647.01,
        "decision_idx": 19825,
        "created_time": "2026-04-24T07:00:00+07:00",
    })
    row.created_at = datetime(2026, 4, 24, 2, 25, 0)
    return row


def make_manager(*, ledger_rows=None, bots=None):
    manager = LiveBotRuntimeManager.__new__(LiveBotRuntimeManager)
    manager.order_ledger_repo = FakeOrderLedgerRepo(ledger_rows or [])
    manager.bot_repo = FakeBotRepo(bots or [])
    manager.OPEN_ORDER_STATUSES = OPEN_ORDER_STATUSES
    manager.FINAL_ORDER_STATUSES = FINAL_ORDER_STATUSES
    manager._to_float = _to_float
    manager._log_runtime_snapshot = lambda *args, **kwargs: None
    manager._audit_exchange_order = lambda *args, **kwargs: None
    manager._set_runtime_action = lambda *args, **kwargs: None
    manager._log_event = lambda *args, **kwargs: None
    return manager


def test_startup_recover_active_order_from_ledger_before_new_entry():
    bot = make_bot("bot-4h")
    row = make_entry_row(
        "bot-4h",
        order_id=2047466078921035776,
        client_order_id="btbot4h19825abc",
    )
    client = FakeBingXClient(orders={
        2047466078921035776: {
            "orderId": 2047466078921035776,
            "clientOrderId": "btbot4h19825abc",
            "status": "PENDING",
            "side": "BUY",
            "type": "LIMIT",
            "price": "76733.6",
            "origQty": "0.0013",
            "positionSide": "LONG",
        },
    })
    manager = make_manager(ledger_rows=[row], bots=[bot])
    config = {"runtime": {"active_order": None}}

    recovered = manager._recover_active_order_from_ledger(client, bot, config)

    assert recovered["order_id"] == 2047466078921035776
    assert recovered["client_order_id"] == "btbot4h19825abc"
    assert recovered["status"] == "PENDING"
    assert recovered["stop_price"] == 75429.12
    assert recovered["take_profit_price"] == 80647.01
    assert config["runtime"]["active_order"]["order_group_id"] == "group-1"
    assert manager.order_ledger_repo.upserts[-1]["source_state"] == "STARTUP_RECONCILE_RECOVERED"


def test_bind_position_skips_position_claimed_by_other_bot_same_symbol():
    bot_1h_config = {
        "runtime": {
            "active_order": {
                "order_id": 111,
                "client_order_id": "bt1h",
                "status": "FILLED",
                "side": "BUY",
                "price": 77790.2,
                "orig_qty": 0.0012,
                "position_side": "LONG",
                "order_group_id": "group-1h",
            }
        }
    }
    bot_4h_config = {
        "runtime": {
            "active_order": {
                "order_id": 222,
                "client_order_id": "bt4h",
                "status": "FILLED",
                "side": "BUY",
                "price": 76405.0,
                "orig_qty": 0.0013,
                "position_side": "LONG",
                "position_id": "pos-4h",
                "order_group_id": "group-4h",
            }
        }
    }
    bot_1h = make_bot("bot-1h", config=bot_1h_config)
    bot_4h = make_bot("bot-4h", config=bot_4h_config)
    client = FakeBingXClient(positions=[
        {
            "positionID": "pos-4h",
            "positionSide": "LONG",
            "positionAmt": "0.0013",
            "entryPrice": "76405.0",
        },
        {
            "positionID": "pos-1h",
            "positionSide": "LONG",
            "positionAmt": "0.0012",
            "entryPrice": "77696.6",
        },
    ])
    manager = make_manager(bots=[bot_1h, bot_4h])

    matched = manager._bind_position_to_order(client, bot_1h, bot_1h_config)

    assert matched["positionID"] == "pos-1h"
    assert bot_1h_config["runtime"]["active_order"]["position_id"] == "pos-1h"
    assert manager.order_ledger_repo.upserts[-1]["source_state"] == "POSITION_BOUND"


def test_sync_active_order_binds_position_id_from_filled_order_response():
    bot = make_bot("bot-1h")
    client = FakeBingXClient(orders={
        111: {
            "orderId": 111,
            "status": "FILLED",
            "price": "77790.2",
            "origQty": "0.0012",
            "positionID": "pos-1h",
            "updateTime": 1777000000000,
        },
    })
    manager = make_manager(bots=[bot])
    config = {
        "runtime": {
            "active_order": {
                "order_id": 111,
                "client_order_id": "bt1h",
                "status": "PENDING",
                "side": "BUY",
                "price": 77790.2,
                "orig_qty": 0.0012,
                "position_side": "LONG",
                "order_group_id": "group-1h",
            }
        }
    }

    latest = manager._sync_active_order(client, bot, config)

    active_order = config["runtime"]["active_order"]
    assert latest["status"] == "FILLED"
    assert active_order["position_id"] == "pos-1h"
    assert active_order["client_order_id"] == "bt1h"
    assert active_order["side"] == "BUY"
    assert manager.order_ledger_repo.upserts[-1]["exchange_status"] == "FILLED"
    assert manager.order_ledger_repo.upserts[-1]["metadata_json"]["position_id"] == "pos-1h"


def test_missing_protection_orders_are_restored_with_position_id():
    bot = make_bot("bot-1h")
    client = FakeBingXClient()
    manager = make_manager(bots=[bot])
    config = {
        "runtime": {
            "active_order": {
                "order_id": 111,
                "client_order_id": "bt1h",
                "status": "FILLED",
                "side": "BUY",
                "price": 77790.2,
                "orig_qty": 0.0012,
                "stop_price": 76608.84,
                "take_profit_price": 80959.85,
                "position_side": "LONG",
                "position_id": "pos-1h",
                "order_group_id": "group-1h",
                "sl_order_id": 1,
                "sl_client_order_id": "SL-old-1h",
                "sl_trigger_price": 76608.84,
                "tp_order_id": 2,
                "tp_client_order_id": "TP-old-1h",
                "tp_trigger_price": 80959.85,
            },
            "position": {
                "position_id": "pos-1h",
                "position_amt": 0.0012,
            },
            "protection_orders": {},
        }
    }

    changed = manager._ensure_protection_orders(client, bot, config)

    assert changed is True
    assert len(client.placed_protection_orders) == 2
    assert {order["type"] for order in client.placed_protection_orders} == {
        "STOP_MARKET",
        "TAKE_PROFIT_MARKET",
    }
    assert all(order["positionID"] == "pos-1h" for order in client.placed_protection_orders)
    assert config["runtime"]["protection_orders"]["stop_loss"]["position_id"] == "pos-1h"
    assert config["runtime"]["protection_orders"]["take_profit"]["position_id"] == "pos-1h"
    replaced_call = manager.order_ledger_repo.replaced_bot_calls[-1]
    assert replaced_call["bot_id"] == "bot-1h"
    assert set(replaced_call["keep_client_order_ids"]) == {
        config["runtime"]["protection_orders"]["stop_loss"]["client_order_id"],
        config["runtime"]["protection_orders"]["take_profit"]["client_order_id"],
    }


def test_protection_restore_is_blocked_without_position_id():
    bot = make_bot("bot-1h")
    client = FakeBingXClient()
    manager = make_manager(bots=[bot])
    config = {
        "runtime": {
            "active_order": {
                "order_id": 111,
                "client_order_id": "bt1h",
                "status": "FILLED",
                "side": "BUY",
                "price": 77790.2,
                "orig_qty": 0.0012,
                "stop_price": 76608.84,
                "take_profit_price": 80959.85,
                "position_side": "LONG",
                "position_id": None,
                "order_group_id": "group-1h",
            },
            "position": {
                "position_id": None,
                "position_amt": 0.0012,
            },
            "protection_orders": {},
        }
    }

    changed = manager._ensure_protection_orders(client, bot, config)

    assert changed is False
    assert client.placed_protection_orders == []


def test_cancel_exchange_protection_orders_only_cancels_owned_position_orders():
    bot = make_bot("bot-1h")
    client = FakeBingXClient()
    client.open_orders = [
        {
            "orderId": 1,
            "type": "STOP_MARKET",
            "side": "SELL",
            "positionSide": "LONG",
            "positionID": "pos-1h",
            "stopPrice": "76608.84",
            "status": "NEW",
        },
        {
            "orderId": 2,
            "type": "TAKE_PROFIT_MARKET",
            "side": "SELL",
            "positionSide": "LONG",
            "positionID": "pos-1h",
            "stopPrice": "80959.85",
            "status": "NEW",
        },
        {
            "orderId": 3,
            "type": "STOP_MARKET",
            "side": "SELL",
            "positionSide": "LONG",
            "positionID": "pos-4h",
            "stopPrice": "75106.18",
            "status": "NEW",
        },
        {
            "orderId": 4,
            "type": "TAKE_PROFIT_MARKET",
            "side": "SELL",
            "positionSide": "LONG",
            "positionID": "pos-4h",
            "stopPrice": "80301.72",
            "status": "NEW",
        },
    ]
    manager = make_manager(bots=[bot])
    config = {
        "runtime": {
            "active_order": {
                "order_id": 111,
                "client_order_id": "bt1h",
                "status": "FILLED",
                "side": "BUY",
                "position_side": "LONG",
                "position_id": "pos-1h",
                "stop_price": 76608.84,
                "take_profit_price": 80959.85,
                "order_group_id": "group-1h",
            }
        }
    }

    cancelled = manager._cancel_exchange_protection_orders(client, bot, config)

    assert cancelled is True
    assert client.cancelled_order_ids == [1, 2]


def test_restart_pending_entry_sync_keeps_active_order_without_new_protection():
    bot = make_bot("bot-4h")
    row = make_entry_row(
        "bot-4h",
        order_id=2047466078921035776,
        client_order_id="btbot4h19825abc",
    )
    client = FakeBingXClient(orders={
        2047466078921035776: {
            "orderId": 2047466078921035776,
            "clientOrderId": "btbot4h19825abc",
            "status": "PENDING",
            "side": "BUY",
            "type": "LIMIT",
            "price": "76733.6",
            "origQty": "0.0013",
            "positionSide": "LONG",
        },
    })
    manager = make_manager(ledger_rows=[row], bots=[bot])
    config = {"runtime": {"active_order": None}}

    recovered = manager._recover_active_order_from_ledger(client, bot, config)
    state = manager._execution_runtime().sync_runtime_state(
        client,
        bot,
        config,
        signal_slot="2026-04-24T08:00:00+07:00",
        signal_sync={"synced": False},
    )

    active_order = config["runtime"]["active_order"]
    assert recovered["order_id"] == 2047466078921035776
    assert active_order["status"] == "PENDING"
    assert active_order["client_order_id"] == "btbot4h19825abc"
    assert state["has_position"] is False
    assert client.placed_protection_orders == []
    assert any(row["source_state"] == "STARTUP_RECONCILE_RECOVERED" for row in manager.order_ledger_repo.upserts)
    assert any(row["source_state"] == "RUNTIME_SYNC" for row in manager.order_ledger_repo.upserts)


def test_restart_filled_entry_binds_position_and_restores_protection():
    bot = make_bot("bot-4h")
    row = make_entry_row(
        "bot-4h",
        order_id=2047466078921035776,
        client_order_id="btbot4h19825abc",
    )
    client = FakeBingXClient(
        orders={
            2047466078921035776: {
                "orderId": 2047466078921035776,
                "clientOrderId": "btbot4h19825abc",
                "status": "FILLED",
                "side": "BUY",
                "type": "LIMIT",
                "price": "76733.6",
                "origQty": "0.0013",
                "positionSide": "LONG",
                "updateTime": 1777000000000,
            },
        },
        positions=[
            {
                "positionID": "pos-4h",
                "positionSide": "LONG",
                "positionAmt": "0.0013",
                "entryPrice": "76733.6",
                "markPrice": "77100",
            },
        ],
    )
    manager = make_manager(ledger_rows=[row], bots=[bot])
    config = {"runtime": {"active_order": None}}

    manager._recover_active_order_from_ledger(client, bot, config)
    state = manager._execution_runtime().sync_runtime_state(
        client,
        bot,
        config,
        signal_slot="2026-04-24T08:00:00+07:00",
        signal_sync={"synced": False},
    )
    managed = manager._execution_runtime().handle_open_position(
        client,
        bot,
        config,
        signal_slot="2026-04-24T08:00:00+07:00",
        position=state["position"],
    )

    active_order = config["runtime"]["active_order"]
    assert state["has_position"] is True
    assert managed is True
    assert active_order["position_id"] == "pos-4h"
    assert len(client.placed_protection_orders) == 2
    assert all(order["positionID"] == "pos-4h" for order in client.placed_protection_orders)
    assert config["runtime"]["protection_orders"]["stop_loss"]["position_id"] == "pos-4h"
    assert config["runtime"]["protection_orders"]["take_profit"]["position_id"] == "pos-4h"
    assert any(row["source_state"] == "POSITION_BOUND" for row in manager.order_ledger_repo.upserts)


def test_short_bot_cancels_only_own_short_protection_when_long_exists_same_symbol():
    bot = make_bot("bot-short")
    client = FakeBingXClient()
    client.open_orders = [
        {
            "orderId": 11,
            "type": "STOP_MARKET",
            "side": "BUY",
            "positionSide": "SHORT",
            "positionID": "pos-short",
            "stopPrice": "79200",
            "status": "NEW",
        },
        {
            "orderId": 12,
            "type": "TAKE_PROFIT_MARKET",
            "side": "BUY",
            "positionSide": "SHORT",
            "positionID": "pos-short",
            "stopPrice": "74000",
            "status": "NEW",
        },
        {
            "orderId": 21,
            "type": "STOP_MARKET",
            "side": "SELL",
            "positionSide": "LONG",
            "positionID": "pos-long",
            "stopPrice": "75100",
            "status": "NEW",
        },
        {
            "orderId": 22,
            "type": "TAKE_PROFIT_MARKET",
            "side": "SELL",
            "positionSide": "LONG",
            "positionID": "pos-long",
            "stopPrice": "80300",
            "status": "NEW",
        },
    ]
    manager = make_manager(bots=[bot])
    config = {
        "runtime": {
            "active_order": {
                "order_id": 111,
                "client_order_id": "btshort",
                "status": "FILLED",
                "side": "SELL",
                "position_side": "SHORT",
                "position_id": "pos-short",
                "stop_price": 79200,
                "take_profit_price": 74000,
                "order_group_id": "group-short",
            }
        }
    }

    cancelled = manager._cancel_exchange_protection_orders(client, bot, config)

    assert cancelled is True
    assert client.cancelled_order_ids == [11, 12]


def test_refresh_protection_same_side_two_bots_cancels_only_matching_position():
    bot = make_bot("bot-1h")
    client = FakeBingXClient()
    client.open_orders = [
        {
            "orderId": 1,
            "clientOrderId": "SL-old-1h",
            "type": "STOP_MARKET",
            "side": "SELL",
            "positionSide": "LONG",
            "positionID": "pos-1h",
            "stopPrice": "76608.84",
            "status": "NEW",
        },
        {
            "orderId": 2,
            "clientOrderId": "TP-old-1h",
            "type": "TAKE_PROFIT_MARKET",
            "side": "SELL",
            "positionSide": "LONG",
            "positionID": "pos-1h",
            "stopPrice": "80959.85",
            "status": "NEW",
        },
        {
            "orderId": 3,
            "clientOrderId": "SL-old-4h",
            "type": "STOP_MARKET",
            "side": "SELL",
            "positionSide": "LONG",
            "positionID": "pos-4h",
            "stopPrice": "75106.18",
            "status": "NEW",
        },
        {
            "orderId": 4,
            "clientOrderId": "TP-old-4h",
            "type": "TAKE_PROFIT_MARKET",
            "side": "SELL",
            "positionSide": "LONG",
            "positionID": "pos-4h",
            "stopPrice": "80301.72",
            "status": "NEW",
        },
    ]
    client.orders = {order["orderId"]: order for order in client.open_orders}
    manager = make_manager(bots=[bot])
    config = {
        "runtime": {
            "active_order": {
                "order_id": 111,
                "client_order_id": "bt1h",
                "status": "FILLED",
                "side": "BUY",
                "price": 77790.2,
                "orig_qty": 0.0012,
                "stop_price": 76650.0,
                "take_profit_price": 81050.0,
                "position_side": "LONG",
                "position_id": "pos-1h",
                "order_group_id": "group-1h",
                "sl_order_id": 1,
                "sl_client_order_id": "SL-old-1h",
                "sl_trigger_price": 76608.84,
                "tp_order_id": 2,
                "tp_client_order_id": "TP-old-1h",
                "tp_trigger_price": 80959.85,
            },
            "position": {
                "position_id": "pos-1h",
                "position_amt": 0.0012,
            },
            "protection_orders": {
                "stop_loss": {
                    "order_id": 1,
                    "client_order_id": "SL-old-1h",
                    "trigger_price": 76608.84,
                    "position_id": "pos-1h",
                    "type": "STOP_MARKET",
                },
                "take_profit": {
                    "order_id": 2,
                    "client_order_id": "TP-old-1h",
                    "trigger_price": 80959.85,
                    "position_id": "pos-1h",
                    "type": "TAKE_PROFIT_MARKET",
                },
            },
        }
    }

    changed = manager._ensure_protection_orders(client, bot, config, force_refresh=True)

    assert changed is True
    assert client.cancelled_order_ids == [1, 2]
    assert len(client.placed_protection_orders) == 2
    assert all(order["positionID"] == "pos-1h" for order in client.placed_protection_orders)
    assert {order["positionID"] for order in client.open_orders if order["orderId"] in {3, 4}} == {"pos-4h"}


def test_stop_request_closes_only_bot_position_and_cancels_own_protection():
    config = {
        "runtime": {
            "active_order": {
                "order_id": 111,
                "client_order_id": "bt1h",
                "status": "FILLED",
                "side": "BUY",
                "price": 77790.2,
                "orig_qty": 0.0012,
                "position_side": "LONG",
                "position_id": "pos-1h",
                "order_group_id": "group-1h",
                "sl_order_id": 1,
                "sl_client_order_id": "SL-old-1h",
                "sl_trigger_price": 76608.84,
                "tp_order_id": 2,
                "tp_client_order_id": "TP-old-1h",
                "tp_trigger_price": 80959.85,
            },
            "position": {
                "position_id": "pos-1h",
                "position_amt": 0.0012,
            },
            "protection_orders": {
                "stop_loss": {
                    "order_id": 1,
                    "client_order_id": "SL-old-1h",
                    "trigger_price": 76608.84,
                    "position_id": "pos-1h",
                    "type": "STOP_MARKET",
                },
                "take_profit": {
                    "order_id": 2,
                    "client_order_id": "TP-old-1h",
                    "trigger_price": 80959.85,
                    "position_id": "pos-1h",
                    "type": "TAKE_PROFIT_MARKET",
                },
            },
        }
    }
    bot = make_bot("bot-1h", config=config)
    client = FakeBingXClient(orders={
        1: {
            "orderId": 1,
            "clientOrderId": "SL-old-1h",
            "type": "STOP_MARKET",
            "side": "SELL",
            "positionSide": "LONG",
            "positionID": "pos-1h",
            "stopPrice": "76608.84",
            "status": "NEW",
        },
        2: {
            "orderId": 2,
            "clientOrderId": "TP-old-1h",
            "type": "TAKE_PROFIT_MARKET",
            "side": "SELL",
            "positionSide": "LONG",
            "positionID": "pos-1h",
            "stopPrice": "80959.85",
            "status": "NEW",
        },
        111: {
            "orderId": 111,
            "status": "FILLED",
        },
    })
    manager = make_manager(bots=[bot])
    manager.account_repo = FakeAccountRepo(account=object())
    manager._build_bingx_client = lambda _account: client

    manager._finalize_stop_request(bot)

    assert client.cancelled_order_ids == [1, 2]
    assert client.closed_position_ids == ["pos-1h"]
    assert manager.bot_repo.updates[-1]["payload"]["status"] == "STOPPED"
    stopped_config = json.loads(manager.bot_repo.updates[-1]["payload"]["config_json"])
    assert stopped_config["runtime"]["active_order"] is None
    assert stopped_config["runtime"]["position"] is None
    assert stopped_config["runtime"]["protection_orders"] is None


def test_stop_only_detaches_without_exchange_cleanup():
    config = {
        "runtime": {
            "stop_action": "stop_only",
            "active_order": {
                "order_id": 111,
                "client_order_id": "BT-bot-1h-entry",
                "status": "FILLED",
                "side": "BUY",
                "position_side": "LONG",
                "position_id": "pos-1h",
                "order_group_id": "group-stop-only",
            },
            "position": {
                "position_id": "pos-1h",
                "position_amt": 0.0012,
            },
            "protection_orders": {
                "stop_loss": {"order_id": 1, "position_id": "pos-1h"},
                "take_profit": {"order_id": 2, "position_id": "pos-1h"},
            },
        }
    }
    bot = make_bot("bot-1h", config=config)
    client = FakeBingXClient(orders={111: {"orderId": 111, "status": "FILLED"}})
    manager = make_manager(bots=[bot])
    manager.account_repo = FakeAccountRepo(account=object())
    manager._build_bingx_client = lambda _account: client

    manager._finalize_stop_request(bot)

    assert client.cancelled_order_ids == []
    assert client.closed_position_ids == []
    stopped_config = json.loads(manager.bot_repo.updates[-1]["payload"]["config_json"])
    assert stopped_config["runtime"]["last_action"] == "STOP_ONLY_DETACHED"
    assert stopped_config["runtime"]["active_order"]["position_id"] == "pos-1h"
    assert stopped_config["runtime"]["position"]["position_id"] == "pos-1h"


def test_stop_and_cancel_keeps_owned_position_open():
    config = {
        "runtime": {
            "stop_action": "stop_and_cancel",
            "active_order": {
                "order_id": 111,
                "client_order_id": "BT-bot-1h-entry",
                "status": "FILLED",
                "side": "BUY",
                "position_side": "LONG",
                "position_id": "pos-1h",
                "order_group_id": "group-stop-cancel",
                "sl_order_id": 1,
                "sl_client_order_id": "SL-old-1h",
                "tp_order_id": 2,
                "tp_client_order_id": "TP-old-1h",
            },
            "position": {
                "position_id": "pos-1h",
                "position_amt": 0.0012,
            },
            "protection_orders": {
                "stop_loss": {"order_id": 1, "client_order_id": "SL-old-1h", "position_id": "pos-1h"},
                "take_profit": {"order_id": 2, "client_order_id": "TP-old-1h", "position_id": "pos-1h"},
            },
        }
    }
    bot = make_bot("bot-1h", config=config)
    client = FakeBingXClient(orders={
        1: {
            "orderId": 1,
            "clientOrderId": "SL-old-1h",
            "type": "STOP_MARKET",
            "side": "SELL",
            "positionSide": "LONG",
            "positionID": "pos-1h",
            "status": "NEW",
        },
        2: {
            "orderId": 2,
            "clientOrderId": "TP-old-1h",
            "type": "TAKE_PROFIT_MARKET",
            "side": "SELL",
            "positionSide": "LONG",
            "positionID": "pos-1h",
            "status": "NEW",
        },
        111: {"orderId": 111, "status": "FILLED"},
    })
    manager = make_manager(bots=[bot])
    manager.account_repo = FakeAccountRepo(account=object())
    manager._build_bingx_client = lambda _account: client

    manager._finalize_stop_request(bot)

    assert client.cancelled_order_ids == [1, 2]
    assert client.closed_position_ids == []
    stopped_config = json.loads(manager.bot_repo.updates[-1]["payload"]["config_json"])
    assert stopped_config["runtime"]["active_order"]["position_id"] == "pos-1h"
    assert stopped_config["runtime"]["position"]["position_id"] == "pos-1h"
    assert stopped_config["runtime"]["protection_orders"] is None
