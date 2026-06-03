from services.live_order_operatorship import (
    extract_position_id,
    protection_order_matches,
    summarize_unmanaged_order,
)


def test_protection_order_must_match_position_id_in_separate_isolated():
    active_order = {
        "side": "BUY",
        "position_side": "LONG",
        "position_id": "pos-1h",
        "stop_price": 76000,
        "take_profit_price": 81000,
    }

    matching_stop = {
        "type": "STOP_MARKET",
        "side": "SELL",
        "positionSide": "LONG",
        "positionID": "pos-1h",
        "stopPrice": "76000",
        "status": "NEW",
    }
    foreign_stop = {
        **matching_stop,
        "positionID": "pos-4h",
    }

    assert protection_order_matches(active_order, matching_stop, relaxed_match=True)
    assert not protection_order_matches(active_order, foreign_stop, relaxed_match=True)


def test_protection_order_rejects_wrong_close_side():
    active_order = {
        "side": "BUY",
        "position_side": "LONG",
        "position_id": "pos-1h",
    }
    wrong_side_order = {
        "type": "STOP_MARKET",
        "side": "BUY",
        "positionSide": "LONG",
        "positionID": "pos-1h",
        "status": "NEW",
    }

    assert not protection_order_matches(active_order, wrong_side_order, relaxed_match=True)


def test_extract_position_id_supports_bingx_variants():
    assert extract_position_id({"positionId": "a"}) == "a"
    assert extract_position_id({"positionID": "b"}) == "b"
    assert extract_position_id({"position_id": "c"}) == "c"


def test_summarize_unmanaged_order_keeps_position_id():
    summary = summarize_unmanaged_order({
        "orderId": 123,
        "clientOrderId": "abc",
        "positionID": "pos-1h",
        "type": "TAKE_PROFIT_MARKET",
        "side": "SELL",
        "positionSide": "LONG",
        "stopPrice": "81000",
        "status": "NEW",
    })

    assert summary["order_id"] == 123
    assert summary["client_order_id"] == "abc"
    assert summary["position_id"] == "pos-1h"
