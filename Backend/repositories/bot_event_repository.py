"""Repository for runtime events emitted by live bots."""
from __future__ import annotations

import json
from typing import Dict, List

from models.entities import BotEvent
from repositories.base_repository import BaseRepository
from utils.time_utils import hcm_now_naive


class BotEventRepository(BaseRepository):
    def __init__(self):
        self.table_name = 'LIVE_BOT_EVENTS'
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
                [event_id] INT IDENTITY(1,1) PRIMARY KEY,
                [bot_id] NVARCHAR(50) NOT NULL,
                [event_type] NVARCHAR(50) NOT NULL,
                [message] NVARCHAR(500) NOT NULL,
                [details_json] NVARCHAR(MAX) NULL,
                [created_at] DATETIME NOT NULL DEFAULT (DATEADD(hour, 7, SYSUTCDATETIME()))
            )
        END
        """
        self.db.execute_write(query, (self.table_name,))

    def add_event(self, bot_id: str, event_type: str, message: str, details: Dict | None = None) -> bool:
        payload = {
            'bot_id': bot_id,
            'event_type': event_type,
            'message': message[:500],
            'details_json': json.dumps(details or {}, ensure_ascii=False),
            'created_at': hcm_now_naive(),
        }
        return self.insert(payload)

    def get_recent_events(self, bot_id: str | None = None, limit: int = 50) -> List[BotEvent]:
        safe_limit = max(1, min(int(limit or 50), 200))
        if bot_id:
            query = f"""
            SELECT TOP {safe_limit} * FROM [{self.table_name}]
            WHERE [bot_id] = ?
            ORDER BY [created_at] DESC, [event_id] DESC
            """
            rows = self.db.execute_query(query, (bot_id,))
        else:
            query = f"""
            SELECT TOP {safe_limit} * FROM [{self.table_name}]
            ORDER BY [created_at] DESC, [event_id] DESC
            """
            rows = self.db.execute_query(query)
        return [self._map_to_event(row) for row in rows]

    def _map_to_event(self, row: Dict) -> BotEvent:
        event = BotEvent(
            event_id=row.get('event_id'),
            bot_id=row.get('bot_id', ''),
            event_type=row.get('event_type', ''),
            message=row.get('message', ''),
            details_json=row.get('details_json'),
        )
        event.created_at = row.get('created_at')
        return event
