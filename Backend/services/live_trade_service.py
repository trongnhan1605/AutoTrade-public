"""Facade service for live-trade dashboard/autotrade flows.

This module keeps the old public interface used by controllers while delegating
to smaller application-layer services.
"""
from __future__ import annotations

from typing import Dict, List, Optional, Tuple

from application.live_trade import LiveTradeCommandService, LiveTradeContext, LiveTradeQueryService


class LiveTradeService:
    """Compatibility facade over command/query application services."""

    def __init__(self):
        self.context = LiveTradeContext()
        self.commands = LiveTradeCommandService(self.context)
        self.queries = LiveTradeQueryService(self.context)

    def list_accounts(self, auth_user: Optional[Dict], include_inactive: bool = False) -> List[Dict]:
        return self.queries.list_accounts(auth_user, include_inactive=include_inactive)

    def create_account(
        self,
        auth_user: Dict,
        account_name: str,
        api_key: str,
        api_secret: str,
        is_testnet: bool = False,
        allocated_capital_usd: float = 0.0,
        max_risk_per_trade_pct: float = 1.0,
        max_daily_loss_pct: float = 5.0,
        notes: Optional[str] = None,
        exchange: str = 'BINGX',
    ) -> Tuple[bool, str, Optional[Dict]]:
        return self.commands.create_account(
            auth_user=auth_user,
            account_name=account_name,
            api_key=api_key,
            api_secret=api_secret,
            is_testnet=is_testnet,
            allocated_capital_usd=allocated_capital_usd,
            max_risk_per_trade_pct=max_risk_per_trade_pct,
            max_daily_loss_pct=max_daily_loss_pct,
            notes=notes,
            exchange=exchange,
        )

    def update_account(self, account_id: str, payload: Dict, auth_user: Optional[Dict]) -> Tuple[bool, str, Optional[Dict]]:
        return self.commands.update_account(account_id, payload, auth_user)

    def delete_account(self, account_id: str, auth_user: Optional[Dict]) -> Tuple[bool, str]:
        return self.commands.delete_account(account_id, auth_user)

    def list_strategies(self) -> List[Dict]:
        return self.queries.list_strategies()

    def list_all_strategies(self) -> List[Dict]:
        return self.queries.list_all_strategies()

    def create_strategy(self, payload: Dict) -> Tuple[bool, str, Optional[Dict]]:
        return self.commands.create_strategy(payload)

    def update_strategy(self, strategy_key: str, payload: Dict) -> Tuple[bool, str, Optional[Dict]]:
        return self.commands.update_strategy(strategy_key, payload)

    def get_trade_history(
        self,
        auth_user: Optional[Dict],
        account_id: Optional[str] = None,
        bot_id: Optional[str] = None,
        symbol: str = 'BTCUSDT',
        limit_per_account: int = 50,
    ) -> List[Dict]:
        return self.queries.get_trade_history(
            auth_user=auth_user,
            account_id=account_id,
            bot_id=bot_id,
            symbol=symbol,
            limit_per_account=limit_per_account,
        )

    def get_unmanaged_orders(
        self,
        auth_user: Optional[Dict],
        account_id: Optional[str] = None,
        symbol: str = 'BTCUSDT',
        limit_per_account: int = 100,
    ) -> Dict:
        return self.queries.get_unmanaged_orders(
            auth_user=auth_user,
            account_id=account_id,
            symbol=symbol,
            limit_per_account=limit_per_account,
        )

    def get_live_performance(
        self,
        auth_user: Optional[Dict],
        symbol: str = 'BTCUSDT',
        limit_per_account: int = 120,
    ) -> Dict:
        return self.queries.get_live_performance(
            auth_user=auth_user,
            symbol=symbol,
            limit_per_account=limit_per_account,
        )

    def list_bots(self, auth_user: Optional[Dict], status: Optional[str] = None, include_archived: bool = False) -> List[Dict]:
        return self.queries.list_bots(auth_user, status=status, include_archived=include_archived)

    def start_bot(
        self,
        auth_user: Dict,
        bot_name: Optional[str],
        account_id: str,
        strategy_key: str,
        symbol: str = 'BTCUSDT',
        allocated_capital_usd: Optional[float] = None,
        mode: str = 'LIVE',
        notes: Optional[str] = None,
    ) -> Tuple[bool, str, Optional[Dict]]:
        return self.commands.start_bot(
            auth_user=auth_user,
            bot_name=bot_name,
            account_id=account_id,
            strategy_key=strategy_key,
            symbol=symbol,
            allocated_capital_usd=allocated_capital_usd,
            mode=mode,
            notes=notes,
        )

    def resume_bot(self, bot_id: str, auth_user: Optional[Dict]) -> Tuple[bool, str, Optional[Dict]]:
        return self.commands.resume_bot(bot_id, auth_user)

    def update_bot(self, bot_id: str, payload: Dict, auth_user: Optional[Dict]) -> Tuple[bool, str, Optional[Dict]]:
        return self.commands.update_bot(bot_id, payload, auth_user)

    def stop_bot(self, bot_id: str, auth_user: Optional[Dict], stop_action: str = 'emergency_flatten') -> Tuple[bool, str, Optional[Dict]]:
        return self.commands.stop_bot(bot_id, auth_user, stop_action=stop_action)

    def archive_bot(self, bot_id: str, auth_user: Optional[Dict], archived: bool = True) -> Tuple[bool, str, Optional[Dict]]:
        return self.commands.archive_bot(bot_id, auth_user, archived=archived)

    def get_dashboard_overview(self, auth_user: Optional[Dict]) -> Dict:
        return self.queries.get_dashboard_overview(auth_user)
