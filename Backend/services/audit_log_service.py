"""Service for admin audit log persistence and listing."""
from __future__ import annotations

import json
from typing import Dict, List, Optional

from repositories.audit_log_repository import AuditLogRepository


class AuditLogService:
    def __init__(self):
        self.repo = AuditLogRepository()

    def log(
        self,
        *,
        actor: Optional[Dict],
        action_type: str,
        resource_type: str,
        message: str,
        resource_id: Optional[str] = None,
        details: Optional[Dict] = None,
        ip_address: Optional[str] = None,
    ) -> None:
        actor = actor or {}
        self.repo.add_log({
            'actor_user_id': actor.get('user_id'),
            'actor_username': actor.get('username') or 'anonymous',
            'actor_role': actor.get('role') or 'UNKNOWN',
            'action_type': action_type,
            'resource_type': resource_type,
            'resource_id': resource_id,
            'message': message,
            'details_json': details or {},
            'ip_address': ip_address,
        })

    def list_recent(self, limit: int = 100) -> List[Dict]:
        items = self.repo.list_recent(limit=limit)
        result = []
        for item in items:
            details = {}
            if item.details_json:
                try:
                    details = json.loads(item.details_json)
                except Exception:
                    details = {'raw': item.details_json}
            result.append({
                'log_id': item.log_id,
                'actor_user_id': item.actor_user_id,
                'actor_username': item.actor_username,
                'actor_role': item.actor_role,
                'action_type': item.action_type,
                'resource_type': item.resource_type,
                'resource_id': item.resource_id,
                'message': item.message,
                'details': details,
                'ip_address': item.ip_address,
                'created_at': item.created_at.isoformat() if getattr(item.created_at, 'isoformat', None) else item.created_at,
            })
        return result
