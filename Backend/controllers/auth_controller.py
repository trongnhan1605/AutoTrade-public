"""Controller for dashboard authentication and user management."""
from __future__ import annotations

from functools import wraps

from flask import request, session

from controllers.base_controller import BaseController
from services.auth_service import AuthService
from services.audit_log_service import AuditLogService


class AuthController(BaseController):
    def __init__(self):
        self.auth_service = AuthService()
        self.audit_log_service = AuditLogService()

    @staticmethod
    def current_session_user():
        return session.get('auth_user') or {}

    @staticmethod
    def require_login(handler):
        @wraps(handler)
        def wrapped(*args, **kwargs):
            if not session.get('auth_user'):
                return BaseController.error('Authentication required', 401)
            return handler(*args, **kwargs)
        return wrapped

    @staticmethod
    def require_admin(handler):
        @wraps(handler)
        def wrapped(*args, **kwargs):
            auth_user = session.get('auth_user') or {}
            if not auth_user:
                return BaseController.error('Authentication required', 401)
            if auth_user.get('role') != 'ADMIN':
                return BaseController.error('Admin access required', 403)
            return handler(*args, **kwargs)
        return wrapped

    def login(self):
        body = request.get_json(silent=True) or {}
        success, msg, user = self.auth_service.authenticate(body.get('username', ''), body.get('password', ''))
        if not success:
            return self.error(msg, 401)
        session['auth_user'] = user
        self.audit_log_service.log(
            actor=user,
            action_type='LOGIN',
            resource_type='AUTH',
            message=f"{user.get('username')} logged in",
            resource_id=user.get('user_id'),
            ip_address=request.remote_addr,
        )
        return self.success({'user': user}, msg)

    def logout(self):
        user = session.get('auth_user')
        session.pop('auth_user', None)
        if user:
            self.audit_log_service.log(
                actor=user,
                action_type='LOGOUT',
                resource_type='AUTH',
                message=f"{user.get('username')} logged out",
                resource_id=user.get('user_id'),
                ip_address=request.remote_addr,
            )
        return self.success(message='Logged out')

    def current_user(self):
        user = session.get('auth_user')
        if not user:
            return self.error('Authentication required', 401)
        return self.success({'user': user})

    def change_password(self):
        auth_user = session.get('auth_user')
        if not auth_user:
            return self.error('Authentication required', 401)

        body = request.get_json(silent=True) or {}
        success, msg, user = self.auth_service.change_password(
            auth_user.get('user_id', ''),
            body.get('current_password', ''),
            body.get('new_password', ''),
        )
        if not success:
            return self.error(msg, 400)

        session['auth_user'] = user
        self.audit_log_service.log(
            actor=user,
            action_type='CHANGE_PASSWORD',
            resource_type='USER',
            message=f"{user.get('username')} changed password",
            resource_id=user.get('user_id'),
            ip_address=request.remote_addr,
        )
        return self.success({'user': user}, msg)

    def list_users(self):
        return self.success({'users': self.auth_service.list_users()})

    def list_audit_logs(self):
        limit = request.args.get('limit', 100)
        return self.success({'logs': self.audit_log_service.list_recent(limit=int(limit or 100))})

    def create_user(self):
        body = request.get_json(silent=True) or {}
        success, msg, user = self.auth_service.create_user(
            username=body.get('username', ''),
            password=body.get('password', ''),
            full_name=body.get('full_name', ''),
            role=body.get('role', 'USER'),
            is_active=bool(body.get('is_active', True)),
        )
        if not success:
            return self.error(msg, 400)
        self.audit_log_service.log(
            actor=self.current_session_user(),
            action_type='CREATE_USER',
            resource_type='USER',
            resource_id=user.get('user_id'),
            message=f"Created user {user.get('username')}",
            details={'username': user.get('username'), 'role': user.get('role')},
            ip_address=request.remote_addr,
        )
        return self.success({'user': user}, msg, 201)

    def update_user(self, user_id: str):
        body = request.get_json(silent=True) or {}
        success, msg, user = self.auth_service.update_user(user_id, body)
        if not success:
            return self.error(msg, 400 if msg != 'User not found' else 404)
        self.audit_log_service.log(
            actor=self.current_session_user(),
            action_type='UPDATE_USER',
            resource_type='USER',
            resource_id=user_id,
            message=f"Updated user {user.get('username')}",
            details={'fields': sorted(list(body.keys()))},
            ip_address=request.remote_addr,
        )
        return self.success({'user': user}, msg)

    def delete_user(self, user_id: str):
        actor_user = self.current_session_user()
        success, msg = self.auth_service.delete_user(user_id, actor_user_id=actor_user.get('user_id'))
        if not success:
            return self.error(msg, 400 if msg != 'User not found' else 404)
        self.audit_log_service.log(
            actor=actor_user,
            action_type='DELETE_USER',
            resource_type='USER',
            resource_id=user_id,
            message=f"Deleted user {user_id}",
            ip_address=request.remote_addr,
        )
        return self.success(message=msg)


def create_auth_routes(app, auth_controller):
    @app.route('/api/auth/login', methods=['POST'])
    def route_auth_login():
        return auth_controller.login()

    @app.route('/api/auth/logout', methods=['POST'])
    def route_auth_logout():
        return auth_controller.logout()

    @app.route('/api/auth/me', methods=['GET'])
    def route_auth_me():
        return auth_controller.current_user()

    @app.route('/api/auth/change-password', methods=['POST'])
    @AuthController.require_login
    def route_auth_change_password():
        return auth_controller.change_password()

    @app.route('/api/admin/users', methods=['GET'])
    @AuthController.require_admin
    def route_admin_list_users():
        return auth_controller.list_users()

    @app.route('/api/admin/audit-logs', methods=['GET'])
    @AuthController.require_admin
    def route_admin_list_audit_logs():
        return auth_controller.list_audit_logs()

    @app.route('/api/admin/users', methods=['POST'])
    @AuthController.require_admin
    def route_admin_create_user():
        return auth_controller.create_user()

    @app.route('/api/admin/users/<user_id>', methods=['PUT'])
    @AuthController.require_admin
    def route_admin_update_user(user_id):
        return auth_controller.update_user(user_id)

    @app.route('/api/admin/users/<user_id>', methods=['DELETE'])
    @AuthController.require_admin
    def route_admin_delete_user(user_id):
        return auth_controller.delete_user(user_id)
