"""
Order Repository - Handle all order-related database operations
Replaces: place_binance_limit_order(), upsert_binance_futures_order(), list_binance_futures_orders(), etc.
"""
from typing import List, Dict, Optional
from repositories.base_repository import BaseRepository
from models.entities import Order
from utils.db.database import get_db
from utils.time_utils import hcm_now_naive, utc_ms_to_hcm_naive

class OrderRepository(BaseRepository):
    """Repository for BINANCE_FUTURES_ORDERS table"""
    
    def __init__(self):
        """Initialize order repository"""
        self.table_name = 'BINANCE_FUTURES_ORDERS'
        super().__init__(self.table_name)
        self._ensure_table_exists()
    
    def _ensure_table_exists(self):
        """Ensure table exists with proper schema"""
        query = f"""
        IF NOT EXISTS (
            SELECT 1 FROM INFORMATION_SCHEMA.TABLES 
            WHERE TABLE_NAME = ?
        )
        BEGIN
            CREATE TABLE [{self.table_name}] (
                [id] INT PRIMARY KEY IDENTITY(1,1),
                [order_id] BIGINT UNIQUE,
                [symbol] NVARCHAR(20) NOT NULL,
                [side] NVARCHAR(10) NOT NULL,
                [type] NVARCHAR(20) NOT NULL DEFAULT 'LIMIT',
                [price] FLOAT,
                [quantity] FLOAT NOT NULL,
                [status] NVARCHAR(20) NOT NULL DEFAULT 'PENDING',
                [time_in_force] NVARCHAR(10) NOT NULL DEFAULT 'GTC',
                [created_at] DATETIME DEFAULT (DATEADD(hour, 7, SYSUTCDATETIME())),
                [updated_at] DATETIME DEFAULT (DATEADD(hour, 7, SYSUTCDATETIME())),
                [source] NVARCHAR(50) DEFAULT 'MANUAL'
            )
        END
        """
        self.db.execute_write(query, (self.table_name,))
    
    def get_by_order_id(self, order_id: int) -> Optional[Order]:
        """Get order by Binance order ID"""
        query = f"""
        SELECT * FROM [{self.table_name}]
        WHERE [order_id] = ?
        """
        rows = self.db.execute_query(query, (order_id,))
        if rows:
            return self._map_to_order(rows[0])
        return None
    
    def get_by_symbol(self, symbol: str, limit: int = 100) -> List[Order]:
        """Get recent orders for symbol"""
        query = f"""
        SELECT TOP {limit} * FROM [{self.table_name}]
        WHERE [symbol] = ?
        ORDER BY [created_at] DESC
        """
        rows = self.db.execute_query(query, (symbol,))
        return [self._map_to_order(row) for row in rows]
    
    def get_by_status(self, status: str, symbol: Optional[str] = None) -> List[Order]:
        """Get orders by status (PENDING, EXECUTED, CANCELLED, etc.)"""
        if symbol:
            query = f"""
            SELECT * FROM [{self.table_name}]
            WHERE [status] = ? AND [symbol] = ?
            ORDER BY [created_at] DESC
            """
            rows = self.db.execute_query(query, (status, symbol))
        else:
            query = f"""
            SELECT * FROM [{self.table_name}]
            WHERE [status] = ?
            ORDER BY [created_at] DESC
            """
            rows = self.db.execute_query(query, (status,))
        
        return [self._map_to_order(row) for row in rows]
    
    def upsert(self, order_data: Dict) -> bool:
        """
        Insert or update order (upsert)
        Used for syncing orders from Binance
        """
        order_id = order_data.get('orderId') or order_data.get('order_id')
        
        if not order_id:
            # No order_id, just insert
            return self.insert(self._prepare_order_data(order_data))
        
        # Check if exists
        existing = self.get_by_order_id(order_id)
        
        if existing:
            # Update
            prepared = self._prepare_order_data(order_data)
            prepared['updated_at'] = hcm_now_naive()
            return self.update('order_id', order_id, prepared)
        else:
            # Insert
            return self.insert(self._prepare_order_data(order_data))
    
    def _prepare_order_data(self, raw_data: Dict) -> Dict:
        """Convert raw Binance response to DB schema"""
        return {
            'order_id': raw_data.get('orderId') or raw_data.get('order_id'),
            'symbol': raw_data.get('symbol'),
            'side': raw_data.get('side'),
            'type': raw_data.get('type', 'LIMIT'),
            'price': float(raw_data.get('price', 0)),
            'quantity': float(raw_data.get('origQty') or raw_data.get('quantity', 0)),
            'status': raw_data.get('status', 'PENDING'),
            'time_in_force': raw_data.get('timeInForce', 'GTC'),
            'created_at': utc_ms_to_hcm_naive(raw_data.get('time')) if raw_data.get('time') else hcm_now_naive(),
            'source': raw_data.get('source', 'BINANCE'),
        }
    
    def _map_to_order(self, row: Dict) -> Order:
        """Map database row to Order model"""
        order = Order(
            symbol=row.get('symbol'),
            side=row.get('side'),
            price=row.get('price'),
            quantity=row.get('quantity'),
            order_id=row.get('id'),
            status=row.get('status'),
            order_type=row.get('type'),
            time_in_force=row.get('time_in_force')
        )
        order.created_at = row.get('created_at')
        order.updated_at = row.get('updated_at')
        return order
    
    def get_open_orders(self, symbol: Optional[str] = None) -> List[Order]:
        """Get all open orders (not filled/cancelled)"""
        open_statuses = ('NEW', 'PARTIALLY_FILLED', 'PENDING', 'PENDING_CANCEL')
        
        if symbol:
            query = f"""
            SELECT * FROM [{self.table_name}]
            WHERE [status] IN ({','.join(['?']*len(open_statuses))})
            AND [symbol] = ?
            ORDER BY [created_at] DESC
            """
            rows = self.db.execute_query(query, (*open_statuses, symbol))
        else:
            query = f"""
            SELECT * FROM [{self.table_name}]
            WHERE [status] IN ({','.join(['?']*len(open_statuses))})
            ORDER BY [created_at] DESC
            """
            rows = self.db.execute_query(query, open_statuses)
        
        return [self._map_to_order(row) for row in rows]
    
    def get_filled_orders(self, symbol: Optional[str] = None) -> List[Order]:
        """Get all filled orders"""
        if symbol:
            query = f"""
            SELECT * FROM [{self.table_name}]
            WHERE [status] = 'FILLED' AND [symbol] = ?
            ORDER BY [created_at] DESC
            """
            rows = self.db.execute_query(query, (symbol,))
        else:
            query = f"""
            SELECT * FROM [{self.table_name}]
            WHERE [status] = 'FILLED'
            ORDER BY [created_at] DESC
            """
            rows = self.db.execute_query(query)
        
        return [self._map_to_order(row) for row in rows]
    
    def count_by_status(self, status: str) -> int:
        """Count orders by status"""
        query = f"""
        SELECT COUNT(*) as cnt FROM [{self.table_name}]
        WHERE [status] = ?
        """
        rows = self.db.execute_query(query, (status,))
        return rows[0]['cnt'] if rows else 0
