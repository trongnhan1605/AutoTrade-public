"""Authentication and dashboard user management service."""
from __future__ import annotations

from typing import Dict, List, Optional, Tuple
from uuid import uuid4

from werkzeug.security import check_password_hash, generate_password_hash

from config import get_config
from repositories.app_user_repository import AppUserRepository
from repositories.exchange_account_repository import ExchangeAccountRepository
from repositories.bot_instance_repository import BotInstanceRepository
from utils.time_utils import hcm_now_naive


class AuthService:
    def __init__(self):
        self.user_repo = AppUserRepository()
        self.account_repo = ExchangeAccountRepository()
        self.bot_repo = BotInstanceRepository()
        self.runtime_config = get_config()
        self.ensure_admin_user()

    def ensure_admin_user(self) -> None:
        username = self.runtime_config['ADMIN_USERNAME'].strip()
        password = self.runtime_config['ADMIN_PASSWORD'].strip()
        full_name = self.runtime_config['ADMIN_FULL_NAME'].strip()

        if not username or not password:
            return

        existing = self.user_repo.get_by_username(username)
        if existing:
            return

        self.user_repo.create_user({
            'user_id': str(uuid4()),
            'username': username,
            'password_hash': generate_password_hash(password),
            'full_name': full_name or username,
            'role': 'ADMIN',
            'is_active': 1,
        })

    def _get_admin_users(self):
        return [user for user in self.user_repo.get_all_users() if user.role == 'ADMIN']

    def get_default_admin_user(self):
        username = self.runtime_config['ADMIN_USERNAME'].strip()
        if not username:
            return None
        return self.user_repo.get_by_username(username)

    def authenticate(self, username: str, password: str) -> Tuple[bool, str, Optional[Dict]]:
        user = self.user_repo.get_by_username(username.strip())
        if not user or not user.is_active:
            return False, 'Invalid username or password', None
        if not check_password_hash(user.password_hash, password):
            return False, 'Invalid username or password', None

        self.user_repo.update_user(user.user_id, {'last_login_at': hcm_now_naive()})
        refreshed = self.user_repo.get_by_user_id(user.user_id)
        return True, 'Login successful', self.serialize_user(refreshed)

    def serialize_user(self, user) -> Dict:
        return {
            'user_id': user.user_id,
            'username': user.username,
            'full_name': user.full_name,
            'role': user.role,
            'is_active': bool(user.is_active),
            'last_login_at': user.last_login_at.isoformat() if getattr(user.last_login_at, 'isoformat', None) else user.last_login_at,
            'created_at': user.created_at.isoformat() if getattr(user.created_at, 'isoformat', None) else user.created_at,
            'updated_at': user.updated_at.isoformat() if getattr(user.updated_at, 'isoformat', None) else user.updated_at,
        }

    def list_users(self) -> List[Dict]:
        return [self.serialize_user(user) for user in self.user_repo.get_all_users()]

    def create_user(self, username: str, password: str, full_name: str, role: str = 'USER', is_active: bool = True) -> Tuple[bool, str, Optional[Dict]]:
        username = (username or '').strip()
        full_name = (full_name or '').strip()
        role = (role or 'USER').strip().upper()
        if not username or not password or not full_name:
            return False, 'username, password and full_name are required', None
        if self.user_repo.get_by_username(username):
            return False, 'Username already exists', None
        if role not in {'ADMIN', 'USER'}:
            return False, 'Invalid role', None
        if role == 'ADMIN' and self._get_admin_users():
            return False, 'Only one admin account is allowed', None

        created = self.user_repo.create_user({
            'user_id': str(uuid4()),
            'username': username,
            'password_hash': generate_password_hash(password),
            'full_name': full_name,
            'role': role,
            'is_active': 1 if is_active else 0,
        })
        if not created:
            return False, 'Failed to create user', None
        user = self.user_repo.get_by_username(username)
        return True, 'User created', self.serialize_user(user)

    def update_user(self, user_id: str, payload: Dict) -> Tuple[bool, str, Optional[Dict]]:
        user = self.user_repo.get_by_user_id(user_id)
        if not user:
            return False, 'User not found', None

        admin_users = self._get_admin_users()
        is_sole_admin = user.role == 'ADMIN' and len(admin_users) == 1 and admin_users[0].user_id == user.user_id
        configured_admin_username = self.runtime_config['ADMIN_USERNAME'].strip()

        update_data = {}
        if 'username' in payload:
            username = str(payload['username']).strip()
            if not username:
                return False, 'Username is required', None
            existing = self.user_repo.get_by_username(username)
            if existing and existing.user_id != user.user_id:
                return False, 'Username already exists', None
            if user.role == 'ADMIN' and configured_admin_username and user.username == configured_admin_username and username != user.username:
                return False, 'Admin mặc định không được đổi username', None
            update_data['username'] = username
        if 'full_name' in payload:
            update_data['full_name'] = str(payload['full_name']).strip()
        if 'role' in payload:
            role = str(payload['role']).strip().upper()
            if role not in {'ADMIN', 'USER'}:
                return False, 'Invalid role', None
            if role == 'ADMIN' and any(item.user_id != user.user_id for item in admin_users):
                return False, 'Only one admin account is allowed', None
            if is_sole_admin and role != 'ADMIN':
                return False, 'Cannot remove the only admin account', None
            update_data['role'] = role
        if 'is_active' in payload:
            if is_sole_admin and not bool(payload['is_active']):
                return False, 'Cannot disable the only admin account', None
            update_data['is_active'] = 1 if bool(payload['is_active']) else 0
        if 'password' in payload and payload['password']:
            update_data['password_hash'] = generate_password_hash(str(payload['password']))

        if not update_data:
            return False, 'No valid user fields provided', None
        if not self.user_repo.update_user(user_id, update_data):
            return False, 'Failed to update user', None
        updated = self.user_repo.get_by_user_id(user_id)
        return True, 'User updated', self.serialize_user(updated)

    def delete_user(self, user_id: str, actor_user_id: Optional[str] = None) -> Tuple[bool, str]:
        user = self.user_repo.get_by_user_id(user_id)
        if not user:
            return False, 'User not found'
        if user.role == 'ADMIN':
            return False, 'Admin mặc định không được xóa'
        if actor_user_id and actor_user_id == user_id:
            return False, 'Không thể tự xóa tài khoản đang đăng nhập'
        if self.account_repo.get_accounts_for_user(user_id, include_inactive=True):
            return False, 'Không thể xóa user đang còn BingX account'
        if self.bot_repo.get_bots_for_user(user_id):
            return False, 'Không thể xóa user đang còn bot'
        if not self.user_repo.delete('user_id', user_id):
            return False, 'Failed to delete user'
        return True, 'User deleted'

    def change_password(self, user_id: str, current_password: str, new_password: str) -> Tuple[bool, str, Optional[Dict]]:
        user = self.user_repo.get_by_user_id(user_id)
        if not user or not user.is_active:
            return False, 'User not found', None

        if not current_password or not new_password:
            return False, 'Current password and new password are required', None

        if not check_password_hash(user.password_hash, current_password):
            return False, 'Current password is incorrect', None

        if len(new_password) < 8:
            return False, 'New password must be at least 8 characters', None

        if check_password_hash(user.password_hash, new_password):
            return False, 'New password must be different from current password', None

        if not self.user_repo.update_user(user_id, {'password_hash': generate_password_hash(new_password)}):
            return False, 'Failed to change password', None

        updated = self.user_repo.get_by_user_id(user_id)
        return True, 'Password changed', self.serialize_user(updated)
