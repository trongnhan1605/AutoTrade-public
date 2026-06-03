from __future__ import annotations

from typing import Dict, List, Optional

from services.binance_futures_client import OPEN_ORDER_STATUSES
from utils.time_utils import hcm_now_iso

from application.live_trade.context import LiveTradeContext
from application.live_trade.performance import build_live_performance_snapshot


class LiveTradeQueryService:
    """Read-only application service for dashboard/autotrade views."""

    def __init__(self, context: LiveTradeContext):
        self.context = context

    def list_accounts(self, auth_user: Optional[Dict], include_inactive: bool = False) -> List[Dict]:
        if self.context.is_admin(auth_user):
            accounts = self.context.get_all_accounts(include_inactive=include_inactive)
        else:
            accounts = self.context.get_accounts_for_user((auth_user or {}).get('user_id', ''), include_inactive=include_inactive)
        for account in accounts:
            self.context.attach_account_runtime(account)
        return [self.context.serialize_account(account) for account in accounts]

    def list_strategies(self) -> List[Dict]:
        return [self.context.serialize_strategy(preset) for preset in self.context.strategy_registry.list_strategies()]

    def list_all_strategies(self) -> List[Dict]:
        return [self.context.serialize_strategy(preset) for preset in self.context.strategy_registry.list_strategies(include_inactive=True)]

    def list_bots(self, auth_user: Optional[Dict], status: Optional[str] = None, include_archived: bool = False) -> List[Dict]:
        if self.context.is_admin(auth_user):
            bots = self.context.bot_repo.get_by_status(status, include_archived=include_archived) if status else self.context.bot_repo.get_all_bots(include_archived=include_archived)
        else:
            bots = self.context.bot_repo.get_bots_for_user((auth_user or {}).get('user_id', ''), status=status, include_archived=include_archived)
        return [self.context.serialize_bot(bot) for bot in bots]

    def _serialize_exchange_order(self, account, order: Dict, matched_bot: Optional[Dict]) -> Dict:
        return {
            'account_id': account.account_id,
            'account_name': account.account_name,
            'network': 'DEMO' if account.is_testnet else 'LIVE',
            'bot_id': matched_bot.get('bot_id') if matched_bot else None,
            'strategy_key': matched_bot.get('strategy_key') if matched_bot else None,
            'order_id': order.get('orderId') or order.get('orderID') or order.get('id'),
            'client_order_id': order.get('clientOrderId') or order.get('clientOrderID'),
            'symbol': order.get('symbol'),
            'status': order.get('status'),
            'side': order.get('side'),
            'type': order.get('type'),
            'position_side': order.get('positionSide'),
            'position_id': order.get('positionId') or order.get('positionID'),
            'price': self.context.safe_float(order.get('price')),
            'avg_price': self.context.safe_float(order.get('avgPrice') or order.get('avgPriceLong') or order.get('avgPriceShort')),
            'orig_qty': self.context.safe_float(order.get('origQty') or order.get('quantity')),
            'executed_qty': self.context.safe_float(order.get('executedQty') or order.get('filledQty')),
            'cum_quote': self.context.safe_float(order.get('cumQuote')),
            'realized_profit': self.context.safe_float(
                order.get('profit')
                if order.get('profit') is not None
                else order.get('realizedProfit')
                if order.get('realizedProfit') is not None
                else order.get('realizedPnl')
                if order.get('realizedPnl') is not None
                else order.get('pnl')
            ),
            'commission': self.context.safe_float(
                order.get('commission')
                if order.get('commission') is not None
                else order.get('fee')
                if order.get('fee') is not None
                else order.get('tradeFee')
            ),
            'reduce_only': bool(order.get('reduceOnly')) if order.get('reduceOnly') is not None else None,
            'close_position': bool(order.get('closePosition')) if order.get('closePosition') is not None else None,
            'stop_price': self.context.safe_float(order.get('stopPrice')),
            'time': order.get('time') or order.get('createdTime'),
            'update_time': order.get('updateTime') or order.get('updatedTime'),
            'source': order.get('_dashboard_source'),
            'source_endpoint': order.get('_dashboard_source_endpoint'),
            'fetched_at': order.get('_dashboard_fetched_at'),
        }

    def get_unmanaged_orders(
        self,
        auth_user: Optional[Dict],
        account_id: Optional[str] = None,
        symbol: str = 'BTCUSDT',
        limit_per_account: int = 100,
    ) -> Dict:
        if self.context.is_admin(auth_user):
            accounts = self.context.get_all_accounts(include_inactive=True)
            bots = self.context.bot_repo.get_all_bots(include_archived=True)
        else:
            user_id = (auth_user or {}).get('user_id', '')
            accounts = self.context.get_accounts_for_user(user_id, include_inactive=True)
            bots = self.context.bot_repo.get_bots_for_user(user_id, include_archived=True)

        if account_id:
            accounts = [account for account in accounts if account.account_id == account_id]

        unmanaged_orders: List[Dict] = []
        errors: List[Dict] = []
        max_limit = max(1, min(int(limit_per_account or 100), 100))
        fetched_at = hcm_now_iso()
        for account in accounts:
            try:
                client = self.context.build_exchange_client(account)
                orders = client.get_open_orders(symbol=symbol, limit=max_limit)
            except Exception as exc:
                errors.append({
                    'account_id': account.account_id,
                    'account_name': account.account_name,
                    'error': str(exc),
                })
                continue

            if not isinstance(orders, list):
                continue

            account_bots = [bot for bot in bots if bot.account_id == account.account_id]
            for order in orders:
                status = str(order.get('status') or '').upper()
                if status and status not in OPEN_ORDER_STATUSES:
                    continue
                matched_bot = self.context.match_bot_from_client_order_id(
                    order.get('clientOrderId') or order.get('clientOrderID'),
                    account_bots,
                )
                if matched_bot:
                    continue
                exchange = str(getattr(account, 'exchange', '') or 'EXCHANGE').upper()
                order['_dashboard_source'] = f'{exchange}_OPEN_ORDERS_API'
                order['_dashboard_source_endpoint'] = 'exchange_open_orders'
                order['_dashboard_fetched_at'] = fetched_at
                unmanaged_orders.append(self._serialize_exchange_order(account, order, matched_bot=None))

        unmanaged_orders.sort(key=lambda item: item.get('update_time') or item.get('time') or 0, reverse=True)
        return {
            'orders': unmanaged_orders,
            'errors': errors,
            'source': 'EXCHANGE_OPEN_ORDERS_API',
            'source_endpoint': 'exchange_open_orders',
            'fetched_at': fetched_at,
        }

    def get_trade_history(
        self,
        auth_user: Optional[Dict],
        account_id: Optional[str] = None,
        bot_id: Optional[str] = None,
        symbol: str = 'BTCUSDT',
        limit_per_account: int = 50,
    ) -> List[Dict]:
        if self.context.is_admin(auth_user):
            accounts = self.context.get_all_accounts(include_inactive=True)
            bots = self.context.bot_repo.get_all_bots(include_archived=True)
        else:
            user_id = (auth_user or {}).get('user_id', '')
            accounts = self.context.get_accounts_for_user(user_id, include_inactive=True)
            bots = self.context.bot_repo.get_bots_for_user(user_id, include_archived=True)

        if account_id:
            accounts = [account for account in accounts if account.account_id == account_id]
        if bot_id:
            bots = [bot for bot in bots if bot.bot_id == bot_id]

        account_ids = {account.account_id for account in accounts}
        if bot_id and bots:
            account_ids = {bot.account_id for bot in bots}
            accounts = [account for account in accounts if account.account_id in account_ids]

        history_items: List[Dict] = []
        for account in accounts:
            try:
                client = self.context.build_exchange_client(account)
                orders = client.get_all_orders(symbol=symbol, limit=limit_per_account)
            except Exception:
                continue

            if isinstance(orders, dict):
                orders = orders.get('orders') or orders.get('list') or orders.get('items') or []
            if not isinstance(orders, list):
                continue

            for order in orders:
                matched_bot = self.context.match_bot_from_client_order_id(order.get('clientOrderId') or order.get('clientOrderID'), bots)
                if bot_id and (not matched_bot or matched_bot.get('bot_id') != bot_id):
                    continue

                history_items.append(self._serialize_exchange_order(account, order, matched_bot))

        history_items.sort(key=lambda item: item.get('update_time') or 0, reverse=True)
        return history_items[: max(1, min(int(limit_per_account or 50) * max(len(accounts), 1), 300))]

    def get_live_performance(
        self,
        auth_user: Optional[Dict],
        symbol: str = 'BTCUSDT',
        limit_per_account: int = 120,
    ) -> Dict:
        bots = self.list_bots(auth_user)
        orders = self.get_trade_history(
            auth_user=auth_user,
            symbol=symbol,
            limit_per_account=limit_per_account,
        )
        return build_live_performance_snapshot(bots=bots, orders=orders)

    def get_dashboard_overview(self, auth_user: Optional[Dict]) -> Dict:
        is_admin = self.context.is_admin(auth_user)
        if is_admin:
            accounts = self.context.get_all_accounts(include_inactive=True)
            bots = self.context.bot_repo.get_all_bots()
            strategies = self.context.strategy_registry.list_strategies(include_inactive=True)
        else:
            user_id = (auth_user or {}).get('user_id', '')
            accounts = self.context.get_accounts_for_user(user_id, include_inactive=True)
            bots = self.context.bot_repo.get_bots_for_user(user_id)
            strategies = self.context.strategy_registry.list_strategies()

        running_like = [bot for bot in bots if bot.status in ('READY', 'RUNNING', 'STOPPING')]
        if is_admin:
            users = self.context.auth_service.list_users()
            users_total = len(users)
            users_active = sum(1 for user in users if user.get('is_active'))
        else:
            users_total = 1 if auth_user else 0
            users_active = users_total
        return {
            'counts': {
                'users_total': users_total,
                'users_active': users_active,
                'accounts_total': len(accounts),
                'accounts_active': sum(1 for account in accounts if account.is_active),
                'strategies_live_ready': sum(1 for strategy in strategies if strategy.is_live_ready and strategy.is_active),
                'strategies_total': len(strategies),
                'strategies_active': sum(1 for strategy in strategies if strategy.is_active),
                'bots_total': len(bots),
                'bots_ready': sum(1 for bot in bots if bot.status == 'READY'),
                'bots_running': sum(1 for bot in bots if bot.status == 'RUNNING'),
                'bots_error': sum(1 for bot in bots if bot.status == 'ERROR'),
                'bots_stopping': sum(1 for bot in bots if bot.status == 'STOPPING'),
                'bots_stopped': sum(1 for bot in bots if bot.status == 'STOPPED'),
                'accounts_with_balance_error': sum(1 for account in accounts if getattr(account, 'live_balance_summary', {}).get('error')),
            },
            'accounts': [self.context.serialize_account(account) for account in accounts],
            'strategies': [self.context.serialize_strategy(strategy) for strategy in strategies],
            'bots': [self.context.serialize_bot(bot) for bot in running_like[:20]],
            'system_events': [] if not is_admin else [
                {
                    'event_type': event.event_type,
                    'message': event.message,
                    'created_at': self.context.serialize_db_timestamp(event.created_at),
                }
                for event in self.context.event_repo.get_recent_events('SYSTEM', limit=10)
            ],
        }
