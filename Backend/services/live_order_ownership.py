from __future__ import annotations

from typing import Any, Dict


def as_float(value: Any) -> float:
    try:
        if value is None or value == "":
            return 0.0
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def extract_exchange_order_id(order: Dict[str, Any]) -> int | None:
    raw_value = (order or {}).get("orderId") or (order or {}).get("orderID") or (order or {}).get("id")
    try:
        return int(raw_value)
    except (TypeError, ValueError):
        return None


def extract_client_order_id(order: Dict[str, Any]) -> str:
    return str((order or {}).get("clientOrderId") or (order or {}).get("clientOrderID") or "").strip()


def extract_position_id(payload: Dict[str, Any]) -> str:
    return str(
        (payload or {}).get("positionId")
        or (payload or {}).get("positionID")
        or (payload or {}).get("position_id")
        or (payload or {}).get("id")
        or ""
    ).strip()


def extract_position_side(payload: Dict[str, Any]) -> str:
    return str((payload or {}).get("positionSide") or (payload or {}).get("position_side") or (payload or {}).get("side") or "").upper().strip()


def extract_position_amt(payload: Dict[str, Any]) -> float:
    return abs(
        as_float(
            (payload or {}).get("positionAmt")
            or (payload or {}).get("positionSize")
            or (payload or {}).get("availableAmt")
            or (payload or {}).get("position_amt")
        )
    )


def protection_order_matches(
    active_order: Dict[str, Any],
    order: Dict[str, Any],
    *,
    relaxed_match: bool = False,
    bot_prefix: str = "",
) -> bool:
    expected_position_side = str((active_order or {}).get("position_side") or "").upper()
    active_position_id = extract_position_id(active_order)
    close_side = "SELL" if str((active_order or {}).get("side") or "").upper() == "BUY" else "BUY"

    status = str((order or {}).get("status") or "").upper()
    if status not in {"NEW", "PARTIALLY_FILLED", "PENDING", "TRIGGERED"}:
        return False

    order_type = str((order or {}).get("type") or "").upper()
    if order_type not in {"STOP_MARKET", "TAKE_PROFIT_MARKET"}:
        return False

    if str((order or {}).get("side") or "").upper() != close_side:
        return False

    position_side = extract_position_side(order)
    if expected_position_side and position_side and position_side != expected_position_side:
        return False

    if active_position_id:
        order_position_id = extract_position_id(order)
        if order_position_id != active_position_id:
            return False

    client_order_id = extract_client_order_id(order)
    if not relaxed_match and bot_prefix:
        if not client_order_id.startswith(("SL", "TP")) or bot_prefix not in client_order_id:
            return False

    stop_price = as_float((order or {}).get("stopPrice"))
    current_sl = as_float((active_order or {}).get("stop_price"))
    current_tp = as_float((active_order or {}).get("take_profit_price"))
    if relaxed_match:
        if active_position_id:
            return True
        if order_type == "STOP_MARKET" and current_sl > 0 and stop_price != current_sl:
            return False
        if order_type == "TAKE_PROFIT_MARKET" and current_tp > 0 and stop_price != current_tp:
            return False

    return True


def summarize_unmanaged_order(order: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "order_id": extract_exchange_order_id(order),
        "client_order_id": extract_client_order_id(order),
        "position_id": extract_position_id(order),
        "type": (order or {}).get("type"),
        "side": (order or {}).get("side"),
        "position_side": (order or {}).get("positionSide"),
        "price": (order or {}).get("price"),
        "stop_price": (order or {}).get("stopPrice"),
        "status": str((order or {}).get("status") or "").upper(),
    }
