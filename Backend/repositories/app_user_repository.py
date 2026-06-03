"""Repository for dashboard users and admin accounts."""
from __future__ import annotations

from typing import Dict, List, Optional

from models.entities import AppUser
from repositories.base_repository import BaseRepository
from utils.time_utils import hcm_now_naive


class AppUserRepository(BaseRepository):
    def __init__(self):
        self.table_name = 'APP_USERS'
        super().__init__(self.table_name)
        self._ensure_table_exists()

    def _ensure_table_exists(self):
        query = f"""
        IF NOT EXISTS (
            SELECT 1 FROM INFORMATION_SCHEMA.TABLES
            WHERE TABLE_NAME = ?
        )
        BEGIN
            CREATE TABLE [{self.table_name}] (
                [user_id] NVARCHAR(50) PRIMARY KEY,
                [username] NVARCHAR(80) NOT NULL UNIQUE,
                [password_hash] NVARCHAR(255) NOT NULL,
                [full_name] NVARCHAR(120) NOT NULL,
                [role] NVARCHAR(20) NOT NULL DEFAULT 'USER',
                [is_active] BIT NOT NULL DEFAULT 1,
                [last_login_at] DATETIME NULL,
                [created_at] DATETIME DEFAULT (DATEADD(hour, 7, SYSUTCDATETIME())),
                [updated_at] DATETIME DEFAULT (DATEADD(hour, 7, SYSUTCDATETIME()))
            )
        END
        """
        self.db.execute_write(query, (self.table_name,))

    def get_by_user_id(self, user_id: str) -> Optional[AppUser]:
        row = self.get_by_id('user_id', user_id)
        return self._map_to_user(row) if row else None

    def get_by_username(self, username: str) -> Optional[AppUser]:
        rows = self.get_where({'username': username})
        return self._map_to_user(rows[0]) if rows else None

    def get_all_users(self) -> List[AppUser]:
        query = f"SELECT * FROM [{self.table_name}] ORDER BY [created_at] DESC"
        rows = self.db.execute_query(query)
        return [self._map_to_user(row) for row in rows]

    def create_user(self, data: Dict) -> bool:
        payload = dict(data)
        payload.setdefault('created_at', hcm_now_naive())
        payload['updated_at'] = hcm_now_naive()
        return self.insert(payload)

    def update_user(self, user_id: str, data: Dict) -> bool:
        payload = dict(data)
        payload['updated_at'] = hcm_now_naive()
        return self.update('user_id', user_id, payload)

    def _map_to_user(self, row: Dict) -> AppUser:
        user = AppUser(
            user_id=row.get('user_id'),
            username=row.get('username', ''),
            password_hash=row.get('password_hash', ''),
            full_name=row.get('full_name', ''),
            role=row.get('role', 'USER'),
            is_active=bool(row.get('is_active')),
        )
        user.last_login_at = row.get('last_login_at')
        user.created_at = row.get('created_at')
        user.updated_at = row.get('updated_at')
        return user
