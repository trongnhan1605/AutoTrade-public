"""Controller for managed live-trading accounts and bot instances."""
from __future__ import annotations

from flask import request
from flask import session
import logging

from controllers.base_controller import BaseController
from controllers.auth_controller import AuthController
from services.audit_log_service import AuditLogService
from services.live_admin_service import LiveAdminService
from services.live_trade_service import LiveTradeService
from services.live_worker_service import LiveWorkerService

logger = logging.getLogger(__name__)


class LiveTradeController(BaseController):
    def __init__(self):
        self.live_trade_service = LiveTradeService()
        self.audit_log_service = AuditLogService()
        self.live_admin_service = LiveAdminService()
        self.live_worker_service = LiveWorkerService()

    @staticmethod
    def _auth_user():
        return session.get('auth_user') or {}

    def list_accounts(self):
        include_inactive = str(request.args.get('include_inactive', 'false')).lower() == 'true'
        accounts = self.live_trade_service.list_accounts(self._auth_user(), include_inactive=include_inactive)
        return self.success({'count': len(accounts), 'accounts': accounts})

    def create_account(self):
        body = request.get_json(silent=True) or {}
        success, msg, account = self.live_trade_service.create_account(
            auth_user=self._auth_user(),
            account_name=body.get('account_name', ''),
            api_key=body.get('api_key', ''),
            api_secret=body.get('api_secret', ''),
            is_testnet=bool(body.get('is_testnet', False)),
            allocated_capital_usd=body.get('allocated_capital_usd', 0.0),
            max_risk_per_trade_pct=body.get('max_risk_per_trade_pct', 1.0),
            max_daily_loss_pct=body.get('max_daily_loss_pct', 5.0),
            notes=body.get('notes'),
            exchange=body.get('exchange', 'BINGX'),
        )
        if not success:
            return self.error(msg, 400)
        self.audit_log_service.log(
            actor=self._auth_user(),
            action_type='CREATE_ACCOUNT',
            resource_type='ACCOUNT',
            resource_id=account.get('account_id'),
            message=f"Created account {account.get('account_name')}",
            details={'account_name': account.get('account_name'), 'is_demo': account.get('is_testnet')},
            ip_address=request.remote_addr,
        )
        return self.success({'account': account}, msg, 201)

    def update_account(self, account_id):
        body = request.get_json(silent=True) or {}
        success, msg, account = self.live_trade_service.update_account(account_id, body, self._auth_user())
        if not success:
            return self.error(msg, 403 if 'quyền' in msg else (400 if msg != 'Account not found' else 404))
        self.audit_log_service.log(
            actor=self._auth_user(),
            action_type='UPDATE_ACCOUNT',
            resource_type='ACCOUNT',
            resource_id=account_id,
            message=f"Updated account {account.get('account_name')}",
            details={'fields': sorted(list(body.keys()))},
            ip_address=request.remote_addr,
        )
        return self.success({'account': account}, msg)

    def delete_account(self, account_id):
        success, msg = self.live_trade_service.delete_account(account_id, self._auth_user())
        if not success:
            return self.error(msg, 403 if 'quyền' in msg else (400 if msg != 'Account not found' else 404))
        self.audit_log_service.log(
            actor=self._auth_user(),
            action_type='DELETE_ACCOUNT',
            resource_type='ACCOUNT',
            resource_id=account_id,
            message=f"Deleted account {account_id}",
            ip_address=request.remote_addr,
        )
        return self.success({'account_id': account_id}, msg)

    def list_strategies(self):
        include_inactive = str(request.args.get('include_inactive', 'false')).lower() == 'true'
        strategies = self.live_trade_service.list_all_strategies() if include_inactive and self._auth_user().get('role') == 'ADMIN' else self.live_trade_service.list_strategies()
        return self.success({'count': len(strategies), 'strategies': strategies})

    def create_strategy(self):
        body = request.get_json(silent=True) or {}
        success, msg, strategy = self.live_trade_service.create_strategy(body)
        if not success:
            return self.error(msg, 400)
        self.audit_log_service.log(
            actor=self._auth_user(),
            action_type='CREATE_STRATEGY',
            resource_type='STRATEGY',
            resource_id=strategy.get('strategy_key'),
            message=f"Created strategy {strategy.get('strategy_key')}",
            details={'module_path': strategy.get('module_path')},
            ip_address=request.remote_addr,
        )
        return self.success({'strategy': strategy}, msg, 201)

    def update_strategy(self, strategy_key):
        body = request.get_json(silent=True) or {}
        success, msg, strategy = self.live_trade_service.update_strategy(strategy_key, body)
        if not success:
            return self.error(msg, 400 if msg != 'Strategy preset not found' else 404)
        self.audit_log_service.log(
            actor=self._auth_user(),
            action_type='UPDATE_STRATEGY',
            resource_type='STRATEGY',
            resource_id=strategy_key,
            message=f"Updated strategy {strategy.get('strategy_key')}",
            details={'fields': sorted(list(body.keys()))},
            ip_address=request.remote_addr,
        )
        return self.success({'strategy': strategy}, msg)

    def list_bots(self):
        status = request.args.get('status')
        include_archived = str(request.args.get('include_archived') or '').lower() in {'1', 'true', 'yes'}
        bots = self.live_trade_service.list_bots(self._auth_user(), status=status, include_archived=include_archived)
        return self.success({'count': len(bots), 'bots': bots})

    def start_bot(self):
        body = request.get_json(silent=True) or {}
        success, msg, bot = self.live_trade_service.start_bot(
            auth_user=self._auth_user(),
            bot_name=body.get('bot_name'),
            account_id=body.get('account_id', ''),
            strategy_key=body.get('strategy_key', ''),
            symbol=body.get('symbol', 'BTCUSDT'),
            allocated_capital_usd=body.get('allocated_capital_usd'),
            mode=body.get('mode', 'LIVE'),
            notes=body.get('notes'),
        )
        if not success:
            return self.error(msg, 403 if 'quyền' in msg else (400 if msg not in {'Account not found', 'Bot not found'} else 404))
        self.audit_log_service.log(
            actor=self._auth_user(),
            action_type='START_BOT',
            resource_type='BOT',
            resource_id=bot.get('bot_id'),
            message=f"Started bot {bot.get('bot_id')} for {bot.get('strategy_key')}",
            details={'account_id': bot.get('account_id'), 'strategy_key': bot.get('strategy_key')},
            ip_address=request.remote_addr,
        )
        return self.success({'bot': bot}, msg, 201)

    def update_bot(self, bot_id):
        body = request.get_json(silent=True) or {}
        success, msg, bot = self.live_trade_service.update_bot(bot_id, body, self._auth_user())
        if not success:
            return self.error(msg, 403 if 'quyền' in msg else (400 if msg != 'Bot not found' else 404))
        self.audit_log_service.log(
            actor=self._auth_user(),
            action_type='UPDATE_BOT',
            resource_type='BOT',
            resource_id=bot_id,
            message=f"Updated bot {bot_id}",
            details={'fields': sorted(list(body.keys()))},
            ip_address=request.remote_addr,
        )
        return self.success({'bot': bot}, msg)

    def stop_bot(self, bot_id):
        body = request.get_json(silent=True) or {}
        stop_action = body.get('stop_action') or body.get('action') or 'emergency_flatten'
        success, msg, bot = self.live_trade_service.stop_bot(bot_id, self._auth_user(), stop_action=stop_action)
        if not success:
            return self.error(msg, 403 if 'quyền' in msg else (400 if msg != 'Bot not found' else 404))
        self.audit_log_service.log(
            actor=self._auth_user(),
            action_type=f"STOP_BOT_{str(stop_action).upper()}",
            resource_type='BOT',
            resource_id=bot_id,
            message=f"Requested {stop_action} for bot {bot_id}",
            details={'strategy_key': bot.get('strategy_key'), 'account_id': bot.get('account_id')},
            ip_address=request.remote_addr,
        )
        return self.success({'bot': bot}, msg)

    def resume_bot(self, bot_id):
        success, msg, bot = self.live_trade_service.resume_bot(bot_id, self._auth_user())
        if not success:
            return self.error(msg, 403 if 'quyền' in msg else (400 if msg not in {'Bot not found', 'Account not found'} else 404))
        self.audit_log_service.log(
            actor=self._auth_user(),
            action_type='RESUME_BOT',
            resource_type='BOT',
            resource_id=bot_id,
            message=f"Resumed bot {bot_id}",
            details={'strategy_key': bot.get('strategy_key'), 'account_id': bot.get('account_id')},
            ip_address=request.remote_addr,
        )
        return self.success({'bot': bot}, msg)

    def archive_bot(self, bot_id):
        body = request.get_json(silent=True) or {}
        archived = bool(body.get('archived', True))
        success, msg, bot = self.live_trade_service.archive_bot(bot_id, self._auth_user(), archived=archived)
        if not success:
            return self.error(msg, 403 if 'quyền' in msg else (400 if msg != 'Bot not found' else 404))
        self.audit_log_service.log(
            actor=self._auth_user(),
            action_type='ARCHIVE_BOT' if archived else 'RESTORE_BOT',
            resource_type='BOT',
            resource_id=bot_id,
            message=f"{'Archived' if archived else 'Restored'} bot {bot_id}",
            details={'strategy_key': bot.get('strategy_key'), 'account_id': bot.get('account_id')},
            ip_address=request.remote_addr,
        )
        return self.success({'bot': bot}, msg)

    def dashboard(self):
        overview = self.live_trade_service.get_dashboard_overview(self._auth_user())
        return self.success(overview)

    def order_history(self):
        history = self.live_trade_service.get_trade_history(
            self._auth_user(),
            account_id=request.args.get('account_id') or None,
            bot_id=request.args.get('bot_id') or None,
            symbol=request.args.get('symbol', 'BTCUSDT'),
            limit_per_account=request.args.get('limit', 50),
        )
        return self.success({'count': len(history), 'orders': history})

    def unmanaged_orders(self):
        result = self.live_trade_service.get_unmanaged_orders(
            self._auth_user(),
            account_id=request.args.get('account_id') or None,
            symbol=request.args.get('symbol', 'BTCUSDT'),
            limit_per_account=request.args.get('limit', 100),
        )
        return self.success({
            'count': len(result.get('orders') or []),
            'orders': result.get('orders') or [],
            'errors': result.get('errors') or [],
            'source': result.get('source'),
            'source_endpoint': result.get('source_endpoint'),
            'fetched_at': result.get('fetched_at'),
        })

    def performance(self):
        result = self.live_trade_service.get_live_performance(
            self._auth_user(),
            symbol=request.args.get('symbol', 'BTCUSDT'),
            limit_per_account=request.args.get('limit', 120),
        )
        return self.success(result)

    def worker_status(self):
        worker = self.live_worker_service.get_status()
        if self._auth_user().get('role') != 'ADMIN':
            worker = {
                'is_online': bool(worker.get('is_online')),
                'status': worker.get('status'),
                'last_seen_at': worker.get('last_seen_at'),
                'updated_at': worker.get('updated_at'),
                'scan_interval_seconds': worker.get('scan_interval_seconds'),
                'age_seconds': worker.get('age_seconds'),
                'note': worker.get('note'),
            }
        return self.success({'worker': worker})

    def worker_logs(self):
        limit = request.args.get('limit', 120)
        return self.success({'logs': self.live_worker_service.get_logs(limit)})

    def clear_worker_logs(self):
        logs = self.live_worker_service.clear_logs()
        self.audit_log_service.log(
            actor=self._auth_user(),
            action_type='CLEAR_WORKER_LOGS',
            resource_type='LIVE_WORKER',
            message='Cleared live worker log file from dashboard',
            details={'log_path': logs.get('log_path')},
            ip_address=request.remote_addr,
        )
        return self.success({'logs': logs}, 'Worker logs cleared')

    def start_worker(self):
        success, msg, worker = self.live_worker_service.start_worker()
        if success:
            self.audit_log_service.log(
                actor=self._auth_user(),
                action_type='START_WORKER',
                resource_type='LIVE_WORKER',
                message='Started live worker from dashboard',
                details={'worker': worker},
                ip_address=request.remote_addr,
            )
            return self.success({'worker': worker}, msg)
        return self.error(msg, 400)

    def stop_worker(self):
        success, msg, worker = self.live_worker_service.stop_worker()
        if success:
            self.audit_log_service.log(
                actor=self._auth_user(),
                action_type='STOP_WORKER',
                resource_type='LIVE_WORKER',
                message='Stopped live worker from dashboard',
                details={'worker': worker},
                ip_address=request.remote_addr,
            )
            return self.success({'worker': worker}, msg)
        return self.error(msg, 400)

    def reset_live_state(self):
        cleared_tables = self.live_admin_service.clear_live_data()
        self.audit_log_service.log(
            actor=self._auth_user(),
            action_type='RESET_LIVE_STATE',
            resource_type='LIVE_DASHBOARD',
            message='Reset live dashboard state',
            details={'tables': cleared_tables},
            ip_address=request.remote_addr,
        )
        return self.success({'tables': cleared_tables}, 'Live dashboard state cleared')


def create_live_trade_routes(app, live_trade_controller):
    @app.route('/api/live/accounts', methods=['GET'])
    @AuthController.require_login
    def route_list_live_accounts():
        return live_trade_controller.list_accounts()

    @app.route('/api/live/accounts', methods=['POST'])
    @AuthController.require_login
    def route_create_live_account():
        return live_trade_controller.create_account()

    @app.route('/api/live/accounts/<account_id>', methods=['PUT'])
    @AuthController.require_login
    def route_update_live_account(account_id):
        return live_trade_controller.update_account(account_id)

    @app.route('/api/live/accounts/<account_id>', methods=['DELETE'])
    @AuthController.require_login
    def route_delete_live_account(account_id):
        return live_trade_controller.delete_account(account_id)

    @app.route('/api/live/strategies', methods=['GET'])
    @AuthController.require_login
    def route_list_live_strategies():
        return live_trade_controller.list_strategies()

    @app.route('/api/live/bots', methods=['GET'])
    @AuthController.require_login
    def route_list_live_bots():
        return live_trade_controller.list_bots()

    @app.route('/api/live/bots/start', methods=['POST'])
    @AuthController.require_login
    def route_start_live_bot():
        return live_trade_controller.start_bot()

    @app.route('/api/live/bots/<bot_id>', methods=['PUT'])
    @AuthController.require_login
    def route_update_live_bot(bot_id):
        return live_trade_controller.update_bot(bot_id)

    @app.route('/api/live/bots/<bot_id>/stop', methods=['POST'])
    @AuthController.require_login
    def route_stop_live_bot(bot_id):
        return live_trade_controller.stop_bot(bot_id)

    @app.route('/api/live/bots/<bot_id>/start', methods=['POST'])
    @AuthController.require_login
    def route_resume_live_bot(bot_id):
        return live_trade_controller.resume_bot(bot_id)

    @app.route('/api/live/bots/<bot_id>/archive', methods=['POST'])
    @AuthController.require_login
    def route_archive_live_bot(bot_id):
        return live_trade_controller.archive_bot(bot_id)

    @app.route('/api/live/dashboard', methods=['GET'])
    @AuthController.require_login
    def route_live_dashboard():
        return live_trade_controller.dashboard()

    @app.route('/api/live/order-history', methods=['GET'])
    @AuthController.require_login
    def route_live_order_history():
        return live_trade_controller.order_history()

    @app.route('/api/live/unmanaged-orders', methods=['GET'])
    @AuthController.require_login
    def route_live_unmanaged_orders():
        return live_trade_controller.unmanaged_orders()

    @app.route('/api/live/performance', methods=['GET'])
    @AuthController.require_login
    def route_live_performance():
        return live_trade_controller.performance()

    @app.route('/api/live/worker/status', methods=['GET'])
    @AuthController.require_login
    def route_live_worker_status():
        return live_trade_controller.worker_status()

    @app.route('/api/live/worker/logs', methods=['GET'])
    @AuthController.require_admin
    def route_live_worker_logs():
        return live_trade_controller.worker_logs()

    @app.route('/api/live/worker/logs/clear', methods=['POST'])
    @AuthController.require_admin
    def route_live_worker_logs_clear():
        return live_trade_controller.clear_worker_logs()

    @app.route('/api/live/worker/start', methods=['POST'])
    @AuthController.require_admin
    def route_live_worker_start():
        return live_trade_controller.start_worker()

    @app.route('/api/live/worker/stop', methods=['POST'])
    @AuthController.require_admin
    def route_live_worker_stop():
        return live_trade_controller.stop_worker()

    @app.route('/api/live/admin/reset', methods=['POST'])
    @AuthController.require_admin
    def route_live_admin_reset():
        return live_trade_controller.reset_live_state()
