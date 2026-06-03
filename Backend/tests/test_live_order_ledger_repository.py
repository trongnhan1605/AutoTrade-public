from repositories.live_bot_exchange_order_repository import LiveBotExchangeOrderRepository


def test_mark_stale_protection_orders_inactive_builds_safe_update(monkeypatch):
    captured = {}

    def fake_ensure_table_exists(self):
        return None

    def fake_execute_write(query, params):
        captured["query"] = query
        captured["params"] = params
        return True

    monkeypatch.setattr(LiveBotExchangeOrderRepository, "_ensure_table_exists", fake_ensure_table_exists)
    repo = LiveBotExchangeOrderRepository()
    repo.db.execute_write = fake_execute_write

    ok = repo.mark_stale_protection_orders_inactive(
        "bot-1h",
        "group-1h",
        ["SL-current", "TP-current"],
    )

    assert ok is True
    query = captured["query"]
    params = captured["params"]
    assert "order_role] IN ('STOP_LOSS', 'TAKE_PROFIT')" in query
    assert "client_order_id] NOT IN (?,?)" in query
    assert params[0] == "REPLACED"
    assert params[1] == "PROTECTION_REPLACED"
    assert params[2] is not None
    assert params[3] == "bot-1h"
    assert params[4] == "group-1h"
    assert params[-2:] == ("SL-current", "TP-current")


def test_mark_stale_protection_orders_inactive_requires_keep_ids(monkeypatch):
    called = {"value": False}

    def fake_ensure_table_exists(self):
        return None

    def fake_execute_write(_query, _params):
        called["value"] = True
        return True

    monkeypatch.setattr(LiveBotExchangeOrderRepository, "_ensure_table_exists", fake_ensure_table_exists)
    repo = LiveBotExchangeOrderRepository()
    repo.db.execute_write = fake_execute_write

    ok = repo.mark_stale_protection_orders_inactive("bot-1h", "group-1h", [])

    assert ok is False
    assert called["value"] is False


def test_mark_stale_protection_orders_for_bot_inactive_builds_safe_update(monkeypatch):
    captured = {}

    def fake_ensure_table_exists(self):
        return None

    def fake_execute_write(query, params):
        captured["query"] = query
        captured["params"] = params
        return True

    monkeypatch.setattr(LiveBotExchangeOrderRepository, "_ensure_table_exists", fake_ensure_table_exists)
    repo = LiveBotExchangeOrderRepository()
    repo.db.execute_write = fake_execute_write

    ok = repo.mark_stale_protection_orders_for_bot_inactive(
        "bot-1h",
        ["SL-current", "TP-current"],
    )

    assert ok is True
    query = captured["query"]
    params = captured["params"]
    assert "order_role] IN ('STOP_LOSS', 'TAKE_PROFIT')" in query
    assert "client_order_id] NOT IN (?,?)" in query
    assert "[bot_id] = ?" in query
    assert "[order_group_id]" not in query
    assert params[0] == "REPLACED"
    assert params[1] == "PROTECTION_REPLACED"
    assert params[2] is not None
    assert params[3] == "bot-1h"
    assert params[-2:] == ("SL-current", "TP-current")
