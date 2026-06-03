from __future__ import annotations

from datetime import datetime, time, timedelta, timezone
from typing import Dict, Iterable, List, Optional


VIETNAM_TZ = timezone(timedelta(hours=7))
FINAL_ORDER_STATUSES = {'FILLED', 'CANCELED', 'CANCELLED', 'EXPIRED', 'REJECTED', 'FAILED'}


def _safe_float(value) -> Optional[float]:
    if value is None or value == '':
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def parse_exchange_timestamp(value) -> Optional[datetime]:
    if value is None or value == '':
        return None
    if isinstance(value, datetime):
        dt = value
    else:
        raw = str(value).strip()
        if raw.isdigit():
            number = int(raw)
            if number > 10_000_000_000:
                number = number / 1000
            dt = datetime.fromtimestamp(number, tz=timezone.utc)
        else:
            normalized = raw.replace('Z', '+00:00')
            if 'T' not in normalized and ' ' in normalized:
                normalized = normalized.replace(' ', 'T', 1)
            try:
                dt = datetime.fromisoformat(normalized)
            except ValueError:
                return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(VIETNAM_TZ)


def _period_starts(now: datetime) -> Dict[str, datetime]:
    local_now = now.astimezone(VIETNAM_TZ)
    today = datetime.combine(local_now.date(), time.min, tzinfo=VIETNAM_TZ)
    week = today - timedelta(days=today.weekday())
    month = today.replace(day=1)
    seven_day = local_now - timedelta(days=7)
    thirty_day = local_now - timedelta(days=30)
    return {'today': today, 'week': week, 'month': month, 'seven_day': seven_day, 'thirty_day': thirty_day}


def _order_net_pnl(order: Dict) -> float:
    profit = _safe_float(
        order.get('realized_profit')
        if order.get('realized_profit') is not None
        else order.get('profit')
    ) or 0.0
    commission = _safe_float(order.get('commission') or order.get('fee')) or 0.0
    return profit - abs(commission)


def _bot_health(bot: Dict) -> Dict:
    status = str(bot.get('status') or '').upper()
    alerts = bot.get('operation_alerts') if isinstance(bot.get('operation_alerts'), list) else []
    has_danger = any(str(alert.get('level') or '').lower() == 'danger' for alert in alerts if isinstance(alert, dict))
    has_warning = bool(alerts)
    if status == 'ERROR' or bot.get('last_error') or has_danger:
        state = 'ERROR'
        label = 'Can xu ly'
    elif has_warning:
        state = 'WARNING'
        label = 'Can xem lai'
    elif status == 'STOPPED':
        state = 'STOPPED'
        label = 'Da dung'
    elif status in {'READY', 'RUNNING', 'STOPPING'}:
        state = 'OK'
        label = 'Dang on'
    else:
        state = status or 'UNKNOWN'
        label = status or 'Khong ro'
    return {'state': state, 'label': label, 'alerts': alerts}


def build_live_performance_snapshot(
    bots: Iterable[Dict],
    orders: Iterable[Dict],
    now: Optional[datetime] = None,
) -> Dict:
    now = now or datetime.now(VIETNAM_TZ)
    starts = _period_starts(now)
    bot_items: Dict[str, Dict] = {}

    for bot in bots:
        bot_id = bot.get('bot_id')
        if not bot_id:
            continue
        position_state = bot.get('position_state') if isinstance(bot.get('position_state'), dict) else {}
        health = _bot_health(bot)
        bot_items[bot_id] = {
            'bot_id': bot_id,
            'bot_name': bot.get('bot_name'),
            'account_id': bot.get('account_id'),
            'strategy_key': bot.get('strategy_key'),
            'status': bot.get('status'),
            'health_state': health['state'],
            'health_label': health['label'],
            'health_alerts': health['alerts'],
            'today_realized_pnl': 0.0,
            'seven_day_realized_pnl': 0.0,
            'thirty_day_realized_pnl': 0.0,
            'week_realized_pnl': 0.0,
            'month_realized_pnl': 0.0,
            'total_realized_pnl': 0.0,
            'open_unrealized_pnl': _safe_float(position_state.get('unrealized_profit')) or 0.0,
            'closed_orders': 0,
            'pnl_orders': 0,
            'last_trade_at': None,
        }

    for order in orders:
        bot_id = order.get('bot_id')
        if not bot_id or bot_id not in bot_items:
            continue
        status = str(order.get('status') or '').upper()
        net_pnl = _order_net_pnl(order)
        if status not in FINAL_ORDER_STATUSES and abs(net_pnl) < 1e-12:
            continue
        ts = parse_exchange_timestamp(order.get('update_time') or order.get('time'))
        item = bot_items[bot_id]
        item['total_realized_pnl'] += net_pnl
        if ts:
            if ts >= starts['today']:
                item['today_realized_pnl'] += net_pnl
            if ts >= starts['seven_day']:
                item['seven_day_realized_pnl'] += net_pnl
            if ts >= starts['thirty_day']:
                item['thirty_day_realized_pnl'] += net_pnl
            if ts >= starts['week']:
                item['week_realized_pnl'] += net_pnl
            if ts >= starts['month']:
                item['month_realized_pnl'] += net_pnl
            current_last = parse_exchange_timestamp(item.get('last_trade_at'))
            if current_last is None or ts > current_last:
                item['last_trade_at'] = ts.isoformat()
        if status in FINAL_ORDER_STATUSES:
            item['closed_orders'] += 1
        if abs(net_pnl) >= 1e-12:
            item['pnl_orders'] += 1

    bots_list: List[Dict] = list(bot_items.values())
    health_counts = {
        'ok': sum(1 for bot in bots_list if bot.get('health_state') == 'OK'),
        'warning': sum(1 for bot in bots_list if bot.get('health_state') == 'WARNING'),
        'error': sum(1 for bot in bots_list if bot.get('health_state') == 'ERROR'),
        'stopped': sum(1 for bot in bots_list if bot.get('health_state') == 'STOPPED'),
    }
    summary = {
        'today_realized_pnl': sum(bot['today_realized_pnl'] for bot in bots_list),
        'seven_day_realized_pnl': sum(bot['seven_day_realized_pnl'] for bot in bots_list),
        'thirty_day_realized_pnl': sum(bot['thirty_day_realized_pnl'] for bot in bots_list),
        'week_realized_pnl': sum(bot['week_realized_pnl'] for bot in bots_list),
        'month_realized_pnl': sum(bot['month_realized_pnl'] for bot in bots_list),
        'total_realized_pnl': sum(bot['total_realized_pnl'] for bot in bots_list),
        'open_unrealized_pnl': sum(bot['open_unrealized_pnl'] for bot in bots_list),
        'health_counts': health_counts,
        'alerts_count': sum(len(bot.get('health_alerts') or []) for bot in bots_list),
    }
    return {
        'summary': summary,
        'bots': bots_list,
        'source': 'BINGX_ALL_ORDERS_API + RUNTIME_POSITION_STATE',
        'fetched_at': now.astimezone(VIETNAM_TZ).isoformat(),
    }
