from __future__ import annotations

from datetime import datetime
import importlib
import json
from typing import Dict, Optional, Tuple
from uuid import uuid4

from application.live_trade.context import LiveTradeContext
from utils.credential_crypto import encrypt_credential
from utils.time_utils import hcm_now_naive


class LiveTradeCommandService:
    """Command-side application service for managed accounts, strategies, and bots."""

    def __init__(self, context: LiveTradeContext):
        self.context = context

    @staticmethod
    def _non_negative_float(value, field_name: str) -> Tuple[bool, str, Optional[float]]:
        try:
            parsed = float(value or 0.0)
        except (TypeError, ValueError):
            return False, f'{field_name} must be a valid number', None
        if parsed < 0:
            return False, f'{field_name} must be greater than or equal to 0', None
        return True, 'ok', parsed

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
        if not account_name or not api_key or not api_secret:
            return False, 'account_name, api_key, and api_secret are required', None

        exchange_value = str(exchange or 'BINGX').strip().upper()
        if exchange_value != 'BINGX':
            return False, 'Live trading is BingX-only. Use BINGX account credentials.', None
        for field_name, value in {
            'allocated_capital_usd': allocated_capital_usd,
            'max_risk_per_trade_pct': max_risk_per_trade_pct,
            'max_daily_loss_pct': max_daily_loss_pct,
        }.items():
            ok, message, parsed = self._non_negative_float(value, field_name)
            if not ok:
                return False, message, None
            if field_name == 'allocated_capital_usd':
                allocated_capital_usd = parsed
            elif field_name == 'max_risk_per_trade_pct':
                max_risk_per_trade_pct = parsed
            else:
                max_daily_loss_pct = parsed

        repo = self.context.bingx_account_repo
        account_id = str(uuid4())
        success = repo.create_account({
            'account_id': account_id,
            'operator_user_id': auth_user.get('user_id'),
            'account_name': account_name.strip(),
            'exchange': exchange_value,
            'api_key': encrypt_credential(api_key.strip()),
            'api_secret': encrypt_credential(api_secret.strip()),
            'is_testnet': 1 if is_testnet else 0,
            'is_active': 1,
            'allocated_capital_usd': allocated_capital_usd,
            'max_risk_per_trade_pct': max_risk_per_trade_pct,
            'max_daily_loss_pct': max_daily_loss_pct,
            'notes': notes,
        })
        if not success:
            return False, f'Failed to create {exchange_value} account record', None

        account = repo.get_by_account_id(account_id)
        return True, f'{exchange_value} account created', self.context.serialize_account(account)

    def update_account(self, account_id: str, payload: Dict, auth_user: Optional[Dict]) -> Tuple[bool, str, Optional[Dict]]:
        account, error = self.context.require_owned_account(account_id, auth_user)
        if error:
            return False, error, None

        if 'is_active' in payload and not bool(payload.get('is_active')):
            active_bots = self.context.bot_repo.get_active_for_account(account_id)
            if active_bots:
                return False, 'Cannot disable account while managed bots are still running', None

        allowed_fields = {
            'account_name',
            'is_testnet',
            'is_active',
            'allocated_capital_usd',
            'max_risk_per_trade_pct',
            'max_daily_loss_pct',
            'notes',
            'api_key',
            'api_secret',
        }
        update_data = {}
        for key, value in payload.items():
            if key not in allowed_fields:
                continue
            if key in {'is_testnet', 'is_active'}:
                update_data[key] = 1 if bool(value) else 0
            elif key in {'allocated_capital_usd', 'max_risk_per_trade_pct', 'max_daily_loss_pct'}:
                ok, message, parsed = self._non_negative_float(value, key)
                if not ok:
                    return False, message, None
                update_data[key] = parsed
            elif key in {'api_key', 'api_secret'}:
                clean_value = str(value or '').strip()
                if clean_value:
                    update_data[key] = encrypt_credential(clean_value)
            else:
                update_data[key] = value

        if not update_data:
            return False, 'No valid account fields provided', None

        if str(account.exchange or '').upper() != 'BINGX':
            return False, 'Live trading is BingX-only. Non-BingX accounts are read-only for live management.', None

        if not self.context.update_account_record(account_id, update_data):
            return False, 'Failed to update account', None

        updated = self.context.get_account_by_id(account_id)
        return True, 'Account updated', self.context.serialize_account(updated)

    def delete_account(self, account_id: str, auth_user: Optional[Dict]) -> Tuple[bool, str]:
        account, error = self.context.require_owned_account(account_id, auth_user)
        if error:
            return False, error

        active_bots = self.context.bot_repo.get_active_for_account(account_id)
        if active_bots:
            return False, 'Cannot delete account while managed bots are still running'

        if not self.context.delete_account_record(account_id):
            return False, 'Failed to delete account'
        return True, 'Account deleted'

    def validate_strategy_payload(self, payload: Dict, existing_key: Optional[str] = None) -> Tuple[bool, str, Optional[Dict]]:
        strategy_key = str(payload.get('strategy_key') or existing_key or '').strip().upper()
        display_name = str(payload.get('display_name') or '').strip()
        strategy_name = str(payload.get('strategy_name') or '').strip()
        module_path = str(payload.get('module_path') or '').strip()
        file_path = str(payload.get('file_path') or '').strip()
        symbol = str(payload.get('symbol') or 'BTCUSDT').strip().upper()

        if symbol != 'BTCUSDT':
            return False, 'Current live runtime only supports BTCUSDT market data storage', None
        if not strategy_key or not display_name or not strategy_name or not module_path or not file_path:
            return False, 'strategy_key, display_name, strategy_name, module_path, file_path are required', None

        try:
            module = importlib.import_module(module_path)
        except Exception as exc:
            return False, f'Cannot import strategy module: {exc}', None

        if not hasattr(module, 'evaluate_live_state'):
            return False, 'Strategy module must expose evaluate_live_state for live trading', None
        provider = str(getattr(module, 'PROVIDER', 'bingx')).strip().lower()
        if provider != 'bingx':
            return False, 'Live strategy provider must be BingX. Run Binance research backtest separately.', None

        intervals_payload = payload.get('intervals') or {}
        intervals = {
            'signal': str(intervals_payload.get('signal') or getattr(module, 'SIGNAL_INTERVAL', '4h')).strip(),
            'intrabar': str(intervals_payload.get('intrabar') or getattr(module, 'INTRABAR_INTERVAL', '15m')).strip(),
        }
        base_ratio_value = payload.get('base_ratio')
        tp_multiple_value = payload.get('tp_r_multiple')
        base_ratio = float(base_ratio_value) if base_ratio_value is not None and str(base_ratio_value) != '' else getattr(module, 'BASE_RATIO', None)
        tp_r_multiple = float(tp_multiple_value) if tp_multiple_value is not None and str(tp_multiple_value) != '' else getattr(module, 'TP_R_MULTIPLE', None)

        validated = {
            'strategy_key': strategy_key,
            'display_name': display_name,
            'strategy_name': strategy_name,
            'module_path': module_path,
            'file_path': file_path,
            'symbol': symbol,
            'is_live_ready': 1 if bool(payload.get('is_live_ready', True)) else 0,
            'is_active': 1 if bool(payload.get('is_active', True)) else 0,
            'base_ratio': base_ratio,
            'tp_r_multiple': tp_r_multiple,
            'config_json': json.dumps({
                'base_ratio': base_ratio,
                'tp_r_multiple': tp_r_multiple,
                'provider': provider,
                'intervals': intervals,
            }),
        }
        return True, 'ok', validated

    def create_strategy(self, payload: Dict) -> Tuple[bool, str, Optional[Dict]]:
        return False, 'Strategy management moved to strategies/live filesystem registry', None

    def update_strategy(self, strategy_key: str, payload: Dict) -> Tuple[bool, str, Optional[Dict]]:
        return False, 'Strategy management moved to strategies/live filesystem registry', None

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
        if str(mode or 'LIVE').upper() != 'LIVE':
            return False, 'Only LIVE mode is supported in managed autotrade', None

        account, error = self.context.require_owned_account(account_id, auth_user)
        if error:
            return False, error, None
        if not account.is_active:
            return False, 'Account is inactive', None
        if str(account.exchange or '').upper() != 'BINGX':
            return False, 'Live bots can only run on BingX accounts', None

        preset = self.context.strategy_registry.get_by_key(strategy_key)
        if not preset or not preset.is_active or not preset.is_live_ready:
            return False, 'Strategy preset is not available for live management', None
        try:
            preset_config = json.loads(preset.config_json) if preset.config_json else {}
        except json.JSONDecodeError:
            preset_config = {}
        if str(preset_config.get('provider') or 'bingx').lower() != 'bingx':
            return False, 'Live strategy provider must be BingX. Run Binance research backtest separately.', None

        existing = self.context.bot_repo.get_active_for_account(account_id)
        for bot in existing:
            if bot.symbol == symbol and bot.strategy_key == strategy_key:
                return False, 'An active bot already exists for this account and strategy', None

        capital = float(allocated_capital_usd or 0.0)
        if capital <= 0:
            return False, 'Bot capital must be greater than 0', None
        worker_ready, worker_message, worker_status = self.context.ensure_worker_available()
        if not worker_ready:
            return False, f'Worker is unavailable: {worker_message}', None

        bot_id = str(uuid4())
        resolved_bot_name = str(bot_name or '').strip() or None
        config = {
            'bot_name': resolved_bot_name,
            'strategy_key': strategy_key,
            'strategy_name': preset.strategy_name,
            'exchange': 'BINGX',
            'provider': 'bingx',
            'module_path': preset.module_path,
            'file_path': preset.file_path,
            'base_ratio': preset.base_ratio,
            'tp_r_multiple': preset.tp_r_multiple,
            'executor_attached': False,
            'phase': 'awaiting-worker',
            'runtime': {
                'active_order': None,
                'last_action': 'QUEUED_FOR_WORKER',
                'status_label': 'QUEUED_FOR_WORKER',
            },
            'worker': {
                'status': worker_status.get('status'),
                'message': worker_message,
            },
        }
        success = self.context.bot_repo.create_bot({
            'bot_id': bot_id,
            'operator_user_id': auth_user.get('user_id'),
            'account_id': account_id,
            'strategy_key': strategy_key,
            'symbol': symbol,
            'mode': 'LIVE',
            'status': 'READY',
            'allocated_capital_usd': capital,
            'notes': resolved_bot_name or notes,
            'config_json': json.dumps(config),
            'started_at': hcm_now_naive(),
            'last_heartbeat': None,
            'stopped_at': None,
        })
        if not success:
            return False, 'Failed to create bot instance', None

        bot = self.context.bot_repo.get_by_bot_id(bot_id)
        return True, f'Bot instance created and queued for worker runtime ({worker_message})', self.context.serialize_bot(bot)

    def resume_bot(self, bot_id: str, auth_user: Optional[Dict]) -> Tuple[bool, str, Optional[Dict]]:
        bot, error = self.context.require_owned_bot(bot_id, auth_user)
        if error:
            return False, error, None

        account = self.context.get_account_by_id(bot.account_id)
        if not account:
            return False, 'Account not found', None
        if not account.is_active:
            return False, 'Account is inactive', None
        if str(account.exchange or '').upper() != 'BINGX':
            return False, 'Live bots can only run on BingX accounts', None

        preset = self.context.strategy_registry.get_by_key(bot.strategy_key)
        if not preset or not preset.is_active or not preset.is_live_ready:
            return False, 'Strategy preset is not available for live management', None
        try:
            preset_config = json.loads(preset.config_json) if preset.config_json else {}
        except json.JSONDecodeError:
            preset_config = {}
        if str(preset_config.get('provider') or 'bingx').lower() != 'bingx':
            return False, 'Live strategy provider must be BingX. Run Binance research backtest separately.', None

        existing = self.context.bot_repo.get_active_for_account(bot.account_id)
        for other in existing:
            if other.bot_id == bot_id:
                continue
            if other.symbol == bot.symbol and other.strategy_key == bot.strategy_key:
                return False, 'Another active bot already exists for this account and strategy', None
        worker_ready, worker_message, worker_status = self.context.ensure_worker_available()
        if not worker_ready:
            return False, f'Worker is unavailable: {worker_message}', None

        config = json.loads(bot.config_json) if bot.config_json else {}
        config['executor_attached'] = False
        config['phase'] = 'awaiting-worker'
        runtime = config.setdefault('runtime', {})
        runtime['last_action'] = 'QUEUED_FOR_WORKER'
        runtime['status_label'] = 'QUEUED_FOR_WORKER'
        runtime.pop('last_error', None)
        config['worker'] = {
            'status': worker_status.get('status'),
            'message': worker_message,
        }

        success = self.context.bot_repo.update_bot(bot_id, {
            'status': 'READY',
            'stopped_at': None,
            'started_at': bot.started_at or hcm_now_naive(),
            'config_json': json.dumps(config),
        })
        if not success:
            return False, 'Failed to resume bot', None

        updated = self.context.bot_repo.get_by_bot_id(bot_id)
        return True, f'Bot resumed and queued for worker runtime ({worker_message})', self.context.serialize_bot(updated)

    def update_bot(self, bot_id: str, payload: Dict, auth_user: Optional[Dict]) -> Tuple[bool, str, Optional[Dict]]:
        bot, error = self.context.require_owned_bot(bot_id, auth_user)
        if error:
            return False, error, None

        config = json.loads(bot.config_json) if bot.config_json else {}

        update_data = {}

        if 'bot_name' in payload:
            requested_name = str(payload.get('bot_name') or '').strip()
            if not requested_name:
                return False, 'bot_name is required', None
            config['bot_name'] = requested_name
            update_data['notes'] = requested_name

        if 'allocated_capital_usd' in payload:
            capital = float(payload.get('allocated_capital_usd') or 0.0)
            if capital <= 0:
                return False, 'allocated_capital_usd must be greater than 0', None
            update_data['allocated_capital_usd'] = capital

        if not update_data:
            return False, 'No valid bot fields provided', None

        update_data['config_json'] = json.dumps(config)

        success = self.context.bot_repo.update_bot(bot_id, update_data)
        if not success:
            return False, 'Failed to update bot', None

        updated = self.context.bot_repo.get_by_bot_id(bot_id)
        return True, 'Bot updated', self.context.serialize_bot(updated)

    def stop_bot(self, bot_id: str, auth_user: Optional[Dict], stop_action: str = 'emergency_flatten') -> Tuple[bool, str, Optional[Dict]]:
        bot, error = self.context.require_owned_bot(bot_id, auth_user)
        if error:
            return False, error, None

        if bot.status == 'STOPPED':
            return False, 'Bot is already stopped', None
        if bot.status == 'STOPPING':
            return False, 'Bot stop is already in progress', None

        normalized_action = str(stop_action or 'emergency_flatten').strip().lower()
        if normalized_action not in {'stop_only', 'stop_and_cancel', 'emergency_flatten'}:
            return False, 'Invalid stop action', None

        config = json.loads(bot.config_json) if bot.config_json else {}
        config['executor_attached'] = False
        config['phase'] = 'stop-requested'
        runtime = config.setdefault('runtime', {})
        runtime['stop_action'] = normalized_action
        runtime['last_action'] = f'STOP_REQUESTED_BY_USER {normalized_action}'
        success = self.context.bot_repo.update_bot(bot_id, {
            'status': 'STOPPING',
            'stopped_at': None,
            'config_json': json.dumps(config),
        })
        if not success:
            return False, 'Failed to stop bot', None

        updated = self.context.bot_repo.get_by_bot_id(bot_id)
        if normalized_action == 'stop_only':
            return True, 'Bot stop-only requested; worker will detach without exchange cleanup', self.context.serialize_bot(updated)
        if normalized_action == 'stop_and_cancel':
            return True, 'Bot stop-and-cancel requested; worker will cancel owned orders without flattening position', self.context.serialize_bot(updated)
        return True, 'Emergency flatten requested; worker will cancel owned orders and close owned position', self.context.serialize_bot(updated)

    def archive_bot(self, bot_id: str, auth_user: Optional[Dict], archived: bool = True) -> Tuple[bool, str, Optional[Dict]]:
        bot, error = self.context.require_owned_bot(bot_id, auth_user)
        if error:
            return False, error, None

        if archived and bot.status != 'STOPPED':
            return False, 'Only STOPPED bots can be archived', None

        success = self.context.bot_repo.update_bot(bot_id, {
            'archived_at': hcm_now_naive() if archived else None,
        })
        if not success:
            return False, 'Failed to archive bot' if archived else 'Failed to restore bot', None

        updated = self.context.bot_repo.get_by_bot_id(bot_id)
        return True, 'Bot archived' if archived else 'Bot restored from archive', self.context.serialize_bot(updated)
