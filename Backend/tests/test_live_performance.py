from datetime import datetime, timezone

from application.live_trade.performance import build_live_performance_snapshot, parse_exchange_timestamp


def test_parse_exchange_timestamp_accepts_epoch_ms():
    parsed = parse_exchange_timestamp(1776914169344)

    assert parsed is not None
    assert parsed.tzinfo is not None
    assert parsed.year == 2026


def test_build_live_performance_groups_pnl_by_bot_periods():
    now = datetime(2026, 4, 24, 10, 0, tzinfo=timezone.utc)
    bots = [
        {
            "bot_id": "bot-1",
            "bot_name": "Nhan_Bot",
            "account_id": "acc-1",
            "strategy_key": "preset",
            "status": "RUNNING",
            "position_state": {"unrealized_profit": "3.25"},
            "operation_alerts": [],
        },
        {
            "bot_id": "bot-2",
            "status": "ERROR",
            "position_state": {},
            "operation_alerts": [{"level": "danger", "label": "Runtime error"}],
        },
    ]
    orders = [
        {
            "bot_id": "bot-1",
            "status": "FILLED",
            "profit": "12.5",
            "commission": "0.5",
            "update_time": "2026-04-24T09:00:00+07:00",
        },
        {
            "bot_id": "bot-1",
            "status": "FILLED",
            "realized_profit": "-2",
            "commission": "0.1",
            "update_time": "2026-04-01T09:00:00+07:00",
        },
        {
            "bot_id": "other",
            "status": "FILLED",
            "profit": "100",
            "update_time": "2026-04-24T09:00:00+07:00",
        },
    ]

    snapshot = build_live_performance_snapshot(bots, orders, now=now)
    bot_1 = next(item for item in snapshot["bots"] if item["bot_id"] == "bot-1")
    bot_2 = next(item for item in snapshot["bots"] if item["bot_id"] == "bot-2")

    assert bot_1["today_realized_pnl"] == 12.0
    assert bot_1["week_realized_pnl"] == 12.0
    assert bot_1["month_realized_pnl"] == 9.9
    assert bot_1["open_unrealized_pnl"] == 3.25
    assert bot_1["closed_orders"] == 2
    assert bot_2["health_state"] == "ERROR"
    assert snapshot["summary"]["month_realized_pnl"] == 9.9
    assert snapshot["summary"]["health_counts"]["ok"] == 1
    assert snapshot["summary"]["health_counts"]["error"] == 1
