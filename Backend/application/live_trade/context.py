from __future__ import annotations

import re
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from application.live_trade.client_order_matching import find_bot_by_client_order_id
from application.live_trade.operation_alerts import build_bot_operation_alerts as classify_bot_operation_alerts
from repositories.exchange_account_repository import ExchangeAccountRepository
from repositories.bot_event_repository import BotEventRepository
from repositories.live_bot_exchange_order_repository import LiveBotExchangeOrderRepository
from repositories.bot_instance_repository import BotInstanceRepository
from services.auth_service import AuthService
from services.bingx_standard_futures_client import BingXStandardFuturesClient
from services.live_strategy_registry import LiveStrategyRegistryService
from services.live_worker_service import LiveWorkerService
from utils.credential_crypto import decrypt_credential
from utils.time_utils import format_hcm_iso


class LiveTradeContext:
    """Shared dependencies, auth guards, and serializers for live-trade use cases."""

    def __init__(self):
        self.account_repo = ExchangeAccountRepository()
        self.bingx_account_repo = self.account_repo
        self.event_repo = BotEventRepository()
        self.strategy_registry = LiveStrategyRegistryService()
        self.bot_repo = BotInstanceRepository()
        self.order_ledger_repo = LiveBotExchangeOrderRepository()
        self.auth_service = AuthService()
        self.worker_service = LiveWorkerService()
        self._backfill_default_admin_operatorship()

    def _backfill_default_admin_operatorship(self) -> None:
        default_admin = self.auth_service.get_default_admin_user()
        if not default_admin:
            return
        self.account_repo.assign_operator_to_unowned_accounts(default_admin.user_id)
        self.bot_repo.assign_operator_to_unowned_bots(default_admin.user_id)

    @staticmethod
    def _is_bingx_account(account) -> bool:
        return str(getattr(account, 'exchange', '') or '').upper() == 'BINGX'

    @staticmethod
    def _sort_accounts(accounts):
        return sorted(accounts, key=lambda item: getattr(item, 'created_at', None) or datetime.min, reverse=True)

    def _combine_accounts(self, primary_accounts, legacy_accounts):
        return self._sort_accounts(list(primary_accounts or []))

    def get_account_by_id(self, account_id: str):
        return self.account_repo.get_by_account_id(account_id)

    def get_accounts_for_user(self, user_id: str, include_inactive: bool = False):
        return self._sort_accounts(self.account_repo.get_accounts_for_user(user_id, include_inactive=include_inactive))

    def get_all_accounts(self, include_inactive: bool = True):
        if include_inactive:
            return self._sort_accounts(self.account_repo.get_all_accounts())
        return self._sort_accounts(self.account_repo.get_active_accounts())

    def update_account_record(self, account_id: str, data: Dict) -> bool:
        if self.account_repo.get_by_account_id(account_id):
            return self.account_repo.update_account(account_id, data)
        return False

    def delete_account_record(self, account_id: str) -> bool:
        if self.account_repo.get_by_account_id(account_id):
            return self.account_repo.delete_account(account_id)
        return False

    @staticmethod
    def is_admin(auth_user: Optional[Dict]) -> bool:
        return (auth_user or {}).get('role') == 'ADMIN'

    def require_owned_account(self, account_id: str, auth_user: Optional[Dict]):
        account = self.get_account_by_id(account_id)
        if not account:
            return None, 'Account not found'
        if self.is_admin(auth_user):
            return account, None
        if account.operator_user_id != (auth_user or {}).get('user_id'):
            return None, 'Bạn không có quyền truy cập account này'
        return account, None

    def require_owned_bot(self, bot_id: str, auth_user: Optional[Dict]):
        bot = self.bot_repo.get_by_bot_id(bot_id)
        if not bot:
            return None, 'Bot not found'
        if self.is_admin(auth_user):
            return bot, None
        if bot.operator_user_id != (auth_user or {}).get('user_id'):
            return None, 'Bạn không có quyền truy cập bot này'
        return bot, None

    @staticmethod
    def safe_float(value):
        try:
            if value is None or value == '':
                return None
            return float(value)
        except (TypeError, ValueError):
            return None

    def mask_api_key(self, api_key: str) -> str:
        plain_api_key = decrypt_credential(api_key)
        if not plain_api_key:
            return ''
        if len(plain_api_key) <= 8:
            return '*' * len(plain_api_key)
        return f"{plain_api_key[:4]}{'*' * (len(plain_api_key) - 8)}{plain_api_key[-4:]}"

    @staticmethod
    def serialize_db_timestamp(value):
        if not value:
            return value
        try:
            return format_hcm_iso(value, assume_utc_naive=False)
        except Exception:
            return value.isoformat() if getattr(value, 'isoformat', None) else value

    def serialize_account(self, account) -> Dict:
        live_balance = getattr(account, 'live_balance_summary', None) or {}
        return {
            'account_id': account.account_id,
            'operator_user_id': account.operator_user_id,
            'account_name': account.account_name,
            'exchange': account.exchange,
            'api_key_masked': self.mask_api_key(account.api_key),
            'is_testnet': bool(account.is_testnet),
            'is_active': bool(account.is_active),
            'notes': account.notes,
            'balance_asset': live_balance.get('asset') or 'USDT',
            'balance_total': self.safe_float(live_balance.get('balance')),
            'balance_available': self.safe_float(live_balance.get('availableBalance') or live_balance.get('availableMargin')),
            'balance_unrealized_pnl': self.safe_float(live_balance.get('crossUnPnl') or live_balance.get('unrealizedProfit')),
            'balance_updated_at': live_balance.get('updateTime'),
            'balance_error': live_balance.get('error'),
            'created_at': self.serialize_db_timestamp(account.created_at),
            'updated_at': self.serialize_db_timestamp(account.updated_at),
        }

    def serialize_strategy(self, preset) -> Dict:
        config = json.loads(preset.config_json) if preset.config_json else {}
        backtest_report = self.find_strategy_backtest_report(preset)
        return {
            'strategy_key': preset.strategy_key,
            'display_name': preset.display_name,
            'strategy_name': preset.strategy_name,
            'module_path': preset.module_path,
            'file_path': preset.file_path,
            'symbol': preset.symbol,
            'is_live_ready': bool(preset.is_live_ready),
            'is_active': bool(preset.is_active),
            'base_ratio': float(preset.base_ratio or 0.0) if preset.base_ratio is not None else None,
            'tp_r_multiple': float(preset.tp_r_multiple or 0.0) if preset.tp_r_multiple is not None else None,
            'config': config,
            'intervals': config.get('intervals') or {},
            'backtest_report': backtest_report,
            'created_at': self.serialize_db_timestamp(preset.created_at),
            'updated_at': self.serialize_db_timestamp(preset.updated_at),
        }

    @staticmethod
    def _strategy_match_token(value: Optional[str]) -> str:
        token = re.sub(r'[^a-z0-9]+', '', str(value or '').lower())
        return token.replace('live', '')

    @staticmethod
    def _count_report_trades(trades: List[Dict]) -> Dict:
        side_counts = {'BUY': 0, 'SELL': 0}
        exit_reason_counts: Dict[str, int] = {}
        for trade in trades:
            if not isinstance(trade, dict):
                continue
            side = str(trade.get('side') or '').upper()
            if side in side_counts:
                side_counts[side] += 1
            exit_reason = str(trade.get('exit_reason') or '').upper()
            if exit_reason:
                exit_reason_counts[exit_reason] = exit_reason_counts.get(exit_reason, 0) + 1
        return {
            'buy_trades': side_counts['BUY'],
            'sell_trades': side_counts['SELL'],
            'exit_reason_counts': exit_reason_counts,
        }

    def find_strategy_backtest_report(self, preset) -> Optional[Dict]:
        strategies_dir = Path(__file__).resolve().parents[2] / 'strategies'
        report_dirs = [
            strategies_dir / 'live' / 'reports',
            strategies_dir / 'reports',
            strategies_dir / 'archive' / 'reports',
        ]
        target_tokens = {
            self._strategy_match_token(preset.strategy_key),
            self._strategy_match_token(preset.strategy_name),
            self._strategy_match_token(preset.display_name),
        }
        target_tokens = {token for token in target_tokens if token}
        if not target_tokens:
            return None

        candidates: List[Dict] = []
        for report_dir in report_dirs:
            if not report_dir.exists():
                continue
            for report_path in report_dir.glob('*.json'):
                stem_token = self._strategy_match_token(report_path.stem)
                if not any(
                    target and stem_token and (target in stem_token or stem_token in target)
                    for target in target_tokens
                ):
                    continue
                try:
                    payload = json.loads(report_path.read_text(encoding='utf-8'))
                except Exception:
                    continue
                summary = payload.get('summary') or {}
                trades = payload.get('trades') or []
                trade_counts = self._count_report_trades(trades if isinstance(trades, list) else [])
                report_tokens = {
                    self._strategy_match_token(summary.get('strategy')),
                    self._strategy_match_token(payload.get('strategy_name')),
                    self._strategy_match_token(report_path.stem),
                }
                report_tokens = {token for token in report_tokens if token}
                if not any(
                    target and report and (target in report or report in target)
                    for target in target_tokens
                    for report in report_tokens
                ):
                    continue
                stat = report_path.stat()
                updated_at = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc)
                candidates.append({
                    'file_name': report_path.name,
                    'relative_path': str(report_path.relative_to(strategies_dir)).replace('\\', '/'),
                    'updated_at': self.serialize_db_timestamp(updated_at),
                    'summary': {
                        'strategy': summary.get('strategy'),
                        'total_trades': summary.get('total_trades'),
                        'win_trades': summary.get('win_trades'),
                        'loss_trades': summary.get('loss_trades'),
                        'win_rate': summary.get('win_rate'),
                        'net_profit': summary.get('net_profit'),
                        'profit_factor': summary.get('profit_factor'),
                        'max_drawdown': summary.get('max_drawdown'),
                        'avg_net_pnl': summary.get('avg_net_pnl'),
                        'buy_trades': summary.get('buy_trades', trade_counts.get('buy_trades')),
                        'sell_trades': summary.get('sell_trades', trade_counts.get('sell_trades')),
                        'exit_reason_counts': trade_counts.get('exit_reason_counts') or {},
                        'skipped_break_gap_filter': summary.get('skipped_break_gap_filter'),
                        'execution_interval': summary.get('execution_interval'),
                        'signal_interval': summary.get('signal_interval'),
                        'base_ratio': summary.get('base_ratio'),
                        'tp_r_multiple': summary.get('tp_r_multiple'),
                    },
                    'meta': {
                        'actual_1h_start': (payload.get('meta') or {}).get('actual_1h_start'),
                        'actual_1h_end': (payload.get('meta') or {}).get('actual_1h_end'),
                        'actual_5m_start': (payload.get('meta') or {}).get('actual_5m_start'),
                        'actual_5m_end': (payload.get('meta') or {}).get('actual_5m_end'),
                    },
                })

        if not candidates:
            return None
        candidates.sort(
            key=lambda item: (
                float((item.get('summary') or {}).get('net_profit') or 0.0),
                item.get('updated_at') or '',
            ),
            reverse=True,
        )
        return candidates[0]

    def build_bot_operation_alerts(
        self,
        *,
        bot,
        runtime: Dict,
        active_order: Dict,
        position: Dict,
        protection_orders: Dict,
        ledger_orders: List[Dict],
    ) -> List[Dict]:
        return classify_bot_operation_alerts(
            bot=bot,
            runtime=runtime,
            active_order=active_order,
            position=position,
            protection_orders=protection_orders,
            ledger_orders=ledger_orders,
        )

    def serialize_bot(self, bot) -> Dict:
        config = json.loads(bot.config_json) if bot.config_json else {}
        runtime = config.get('runtime') or {}
        active_order = runtime.get('active_order') or {}
        protection_orders = runtime.get('protection_orders') or {}
        ledger_orders = [item.to_dict() for item in self.order_ledger_repo.list_active_for_bot(bot.bot_id)]
        bot_name = config.get('bot_name') or bot.notes or None
        position_state = runtime.get('position')
        operation_alerts = self.build_bot_operation_alerts(
            bot=bot,
            runtime=runtime,
            active_order=active_order,
            position=position_state or {},
            protection_orders=protection_orders,
            ledger_orders=ledger_orders,
        )
        return {
            'bot_id': bot.bot_id,
            'bot_name': bot_name,
            'operator_user_id': bot.operator_user_id,
            'account_id': bot.account_id,
            'strategy_key': bot.strategy_key,
            'symbol': bot.symbol,
            'mode': bot.mode,
            'status': bot.status,
            'allocated_capital_usd': float(bot.allocated_capital_usd or 0.0),
            'notes': bot.notes,
            'config': config,
            'runtime_phase': config.get('phase'),
            'runtime_status': runtime.get('status_label') or runtime.get('last_action'),
            'worker_status': (config.get('worker') or {}).get('status'),
            'active_order_id': active_order.get('order_id'),
            'active_order_status': active_order.get('status'),
            'last_action': runtime.get('last_action'),
            'last_error': runtime.get('last_error'),
            'market_sync_slot': runtime.get('market_sync_slot'),
            'market_sync_status': runtime.get('market_sync_status'),
            'strategy_state': runtime.get('strategy'),
            'position_state': position_state,
            'account_state': runtime.get('account'),
            'protection_orders': protection_orders,
            'active_exchange_orders': ledger_orders,
            'operation_alerts': operation_alerts,
            'recent_events': [
                {
                    'event_type': event.event_type,
                    'message': event.message,
                    'created_at': self.serialize_db_timestamp(event.created_at),
                }
                for event in self.event_repo.get_recent_events(bot.bot_id, limit=5)
            ],
            'started_at': self.serialize_db_timestamp(bot.started_at),
            'stopped_at': self.serialize_db_timestamp(bot.stopped_at),
            'last_heartbeat': self.serialize_db_timestamp(bot.last_heartbeat),
            'archived_at': self.serialize_db_timestamp(bot.archived_at),
            'is_archived': bool(bot.archived_at),
            'created_at': self.serialize_db_timestamp(bot.created_at),
            'updated_at': self.serialize_db_timestamp(bot.updated_at),
        }

    def build_bingx_client(self, account) -> BingXStandardFuturesClient:
        return BingXStandardFuturesClient(
            api_key=decrypt_credential(account.api_key),
            api_secret=decrypt_credential(account.api_secret),
            demo=bool(account.is_testnet),
        )

    def build_exchange_client(self, account):
        exchange = str(getattr(account, 'exchange', '') or 'BINGX').upper()
        if exchange == 'BINGX':
            return self.build_bingx_client(account)
        raise RuntimeError(f'Live trading is BingX-only; unsupported account exchange: {exchange}')

    def match_bot_from_client_order_id(self, client_order_id: Optional[str], bots: List) -> Optional[Dict]:
        bot = find_bot_by_client_order_id(client_order_id, bots)
        return self.serialize_bot(bot) if bot else None

    def ensure_worker_available(self) -> Tuple[bool, str, Dict]:
        status = self.worker_service.get_status()
        if status.get('is_online'):
            return True, 'Worker da online', status
        if status.get('status') == 'starting' and status.get('pid'):
            return True, 'Worker dang khoi dong', status
        return self.worker_service.start_worker()

    def attach_account_runtime(self, account) -> None:
        try:
            client = self.build_exchange_client(account)
            client.timeout = min(getattr(client, 'timeout', 15), 5)
            balance = client.get_account_balance('USDT')
            account.live_balance_summary = balance or {'asset': 'USDT'}
        except Exception as exc:
            account.live_balance_summary = {
                'asset': 'USDT',
                'error': str(exc),
            }
