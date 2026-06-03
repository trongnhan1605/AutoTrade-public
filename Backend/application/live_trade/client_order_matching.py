from __future__ import annotations

from typing import List, Optional


def find_bot_by_client_order_id(client_order_id: Optional[str], bots: List):
    if not client_order_id:
        return None
    text = str(client_order_id).strip()
    if len(text) < 8:
        return None
    normalized = text.upper()
    if not (normalized.startswith('BT') or normalized.startswith('SL') or normalized.startswith('TP')):
        return None
    prefix = normalized[2:8]
    for bot in bots:
        if str(getattr(bot, 'bot_id', '') or '')[:6].upper() == prefix:
            return bot
    return None
