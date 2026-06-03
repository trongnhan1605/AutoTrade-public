"""Repository for user chart drawings."""
from __future__ import annotations

import json
from typing import Dict, List, Optional
from uuid import uuid4

from repositories.base_repository import BaseRepository
from utils.time_utils import hcm_now_naive


class ChartDrawingRepository(BaseRepository):
    def __init__(self):
        self.table_name = 'CHART_DRAWINGS'
        super().__init__(self.table_name)
        self._ensure_table_exists()

    def _ensure_table_exists(self):
        self.db.execute_write(f"""
        IF NOT EXISTS (
            SELECT 1 FROM INFORMATION_SCHEMA.TABLES
            WHERE TABLE_NAME = ?
        )
        BEGIN
            CREATE TABLE [{self.table_name}] (
                [drawing_id] NVARCHAR(50) PRIMARY KEY,
                [user_id] NVARCHAR(50) NOT NULL,
                [provider] NVARCHAR(30) NOT NULL,
                [symbol] NVARCHAR(40) NOT NULL,
                [interval] NVARCHAR(10) NOT NULL,
                [drawing_type] NVARCHAR(30) NOT NULL,
                [payload_json] NVARCHAR(MAX) NOT NULL,
                [created_at] DATETIME DEFAULT (DATEADD(hour, 7, SYSUTCDATETIME())),
                [updated_at] DATETIME DEFAULT (DATEADD(hour, 7, SYSUTCDATETIME()))
            )
            CREATE INDEX [IX_CHART_DRAWINGS_SCOPE]
                ON [{self.table_name}] ([user_id], [provider], [symbol], [interval])
        END
        """, (self.table_name,))

    def list_for_scope(self, *, user_id: str, provider: str, symbol: str, interval: str) -> List[Dict]:
        rows = self.db.execute_query(f"""
            SELECT [drawing_id], [user_id], [provider], [symbol], [interval],
                   [drawing_type], [payload_json], [created_at], [updated_at]
            FROM [{self.table_name}]
            WHERE [user_id] = ?
              AND [provider] = ?
              AND [symbol] = ?
              AND [interval] = ?
            ORDER BY [updated_at] ASC
        """, (user_id, provider.lower(), symbol.upper(), interval))
        return [self._map_row(row) for row in rows]

    def replace_scope(self, *, user_id: str, provider: str, symbol: str, interval: str, drawings: List[Dict]) -> List[Dict]:
        normalized_provider = provider.lower()
        normalized_symbol = symbol.upper()
        now = hcm_now_naive()
        self.db.execute_write(f"""
            DELETE FROM [{self.table_name}]
            WHERE [user_id] = ?
              AND [provider] = ?
              AND [symbol] = ?
              AND [interval] = ?
        """, (user_id, normalized_provider, normalized_symbol, interval))

        saved = []
        for drawing in drawings:
            drawing_type = str(drawing.get('type') or drawing.get('drawing_type') or '').strip().lower()
            if drawing_type not in {'trendline', 'ray', 'fib', 'long-position', 'short-position'}:
                continue
            drawing_id = str(drawing.get('id') or drawing.get('drawing_id') or uuid4())
            payload = dict(drawing)
            payload['id'] = drawing_id
            payload['type'] = drawing_type
            row = {
                'drawing_id': drawing_id,
                'user_id': user_id,
                'provider': normalized_provider,
                'symbol': normalized_symbol,
                'interval': interval,
                'drawing_type': drawing_type,
                'payload_json': json.dumps(payload, ensure_ascii=False),
                'created_at': now,
                'updated_at': now,
            }
            self.insert(row)
            saved.append({
                **payload,
                'drawing_id': drawing_id,
                'provider': normalized_provider,
                'symbol': normalized_symbol,
                'interval': interval,
            })
        return saved

    def delete_one(self, *, user_id: str, drawing_id: str) -> bool:
        return self.db.execute_write(f"""
            DELETE FROM [{self.table_name}]
            WHERE [user_id] = ? AND [drawing_id] = ?
        """, (user_id, drawing_id))

    @staticmethod
    def _map_row(row: Dict) -> Dict:
        try:
            payload = json.loads(row.get('payload_json') or '{}')
        except json.JSONDecodeError:
            payload = {}
        return {
            **payload,
            'id': payload.get('id') or row.get('drawing_id'),
            'drawing_id': row.get('drawing_id'),
            'type': payload.get('type') or row.get('drawing_type'),
            'provider': row.get('provider'),
            'symbol': row.get('symbol'),
            'interval': row.get('interval'),
            'created_at': row.get('created_at'),
            'updated_at': row.get('updated_at'),
        }
