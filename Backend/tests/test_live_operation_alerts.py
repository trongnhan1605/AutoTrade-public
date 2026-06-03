from datetime import datetime, timedelta

from application.live_trade.operation_alerts import build_bot_operation_alerts
from models.entities import BotInstance


def make_bot(status="RUNNING", last_heartbeat=None):
    bot = BotInstance(
        bot_id="bot-alert",
        account_id="account-1",
        strategy_key="TEST_STRATEGY",
        status=status,
    )
    bot.last_heartbeat = last_heartbeat
    return bot


def alert_codes(alerts):
    return {alert["code"] for alert in alerts}


def test_operation_alerts_detect_missing_position_id_and_protection():
    bot = make_bot()

    alerts = build_bot_operation_alerts(
        bot=bot,
        runtime={},
        active_order={"order_id": 111, "status": "FILLED"},
        position={"position_amt": 0.01},
        protection_orders={},
        ledger_orders=[],
    )

    assert "MISSING_POSITION_ID" in alert_codes(alerts)
    assert "FILLED_ENTRY_UNBOUND" in alert_codes(alerts)
    assert alerts[0]["level"] == "danger"


def test_operation_alerts_detect_missing_protection_with_position_id():
    bot = make_bot()

    alerts = build_bot_operation_alerts(
        bot=bot,
        runtime={},
        active_order={"order_id": 111, "status": "FILLED", "position_id": "pos-1"},
        position={"position_id": "pos-1", "position_amt": 0.01},
        protection_orders={"stop_loss": {"order_id": 1}},
        ledger_orders=[],
    )

    assert "MISSING_PROTECTION" in alert_codes(alerts)
    assert alerts[0]["level"] == "danger"


def test_operation_alerts_detect_stopped_exposure_and_ledger_runtime_mismatch():
    bot = make_bot(status="STOPPED")

    alerts = build_bot_operation_alerts(
        bot=bot,
        runtime={},
        active_order={},
        position={},
        protection_orders={},
        ledger_orders=[{"exchange_order_id": 123}],
    )

    codes = alert_codes(alerts)
    assert "STOPPED_WITH_EXPOSURE" in codes
    assert "LEDGER_RUNTIME_MISMATCH" in codes


def test_operation_alerts_detect_stale_heartbeat():
    bot = make_bot(last_heartbeat=datetime.utcnow() - timedelta(minutes=45))

    alerts = build_bot_operation_alerts(
        bot=bot,
        runtime={},
        active_order={},
        position={},
        protection_orders={},
        ledger_orders=[],
    )

    assert alerts[0]["code"] == "STALE_HEARTBEAT"
    assert alerts[0]["level"] == "danger"
