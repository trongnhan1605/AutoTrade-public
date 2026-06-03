"""Repository for admin audit logs."""
from __future__ import annotations

import json
from typing import Dict, List

from models.entities import AuditLog
from repositories.base_repository import BaseRepository
from utils.time_utils import hcm_now_naive


class AuditLogRepository(BaseRepository):
    def __init__(self):
        self.table_name = 'ADMIN_AUDIT_LOGS'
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
                [log_id] INT IDENTITY(1,1) PRIMARY KEY,
                [actor_user_id] NVARCHAR(50) NULL,
                [actor_username] NVARCHAR(80) NOT NULL,
                [actor_role] NVARCHAR(20) NOT NULL,
                [action_type] NVARCHAR(50) NOT NULL,
                [resource_type] NVARCHAR(50) NOT NULL,
                [resource_id] NVARCHAR(100) NULL,
                [message] NVARCHAR(500) NOT NULL,
                [details_json] NVARCHAR(MAX) NULL,
                [ip_address] NVARCHAR(64) NULL,
                [created_at] DATETIME NOT NULL DEFAULT (DATEADD(hour, 7, SYSUTCDATETIME()))
            )
        END
        """
        self.db.execute_write(query, (self.table_name,))

    def add_log(self, payload: Dict) -> bool:
        data = dict(payload)
        data['message'] = str(data.get('message') or '')[:500]
        details = data.get('details_json')
        if details is not None and not isinstance(details, str):
            data['details_json'] = json.dumps(details, ensure_ascii=False)
        data.setdefault('created_at', hcm_now_naive())
        return self.insert(data)

    def list_recent(self, limit: int = 100) -> List[AuditLog]:
        safe_limit = max(1, min(int(limit or 100), 500))
        query = f"""
        SELECT TOP {safe_limit} * FROM [{self.table_name}]
        ORDER BY [created_at] DESC, [log_id] DESC
        """
        rows = self.db.execute_query(query)
        return [self._map_to_log(row) for row in rows]

    def _map_to_log(self, row: Dict) -> AuditLog:
        item = AuditLog(
            log_id=row.get('log_id'),
            actor_user_id=row.get('actor_user_id'),
            actor_username=row.get('actor_username', ''),
            actor_role=row.get('actor_role', ''),
            action_type=row.get('action_type', ''),
            resource_type=row.get('resource_type', ''),
            resource_id=row.get('resource_id'),
            message=row.get('message', ''),
            details_json=row.get('details_json'),
            ip_address=row.get('ip_address'),
        )
        item.created_at = row.get('created_at')
        return item
