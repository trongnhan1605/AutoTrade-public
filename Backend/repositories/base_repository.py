"""
Base Repository Class - Repository Pattern Implementation
Tất cả repositories sẽ inherit từ class này
"""
from typing import List, Dict, Any, Optional
from datetime import datetime
from utils.db.database import get_db

class BaseRepository:
    """Base class cho tất cả repositories"""
    
    def __init__(self, table_name: str):
        self.db = get_db()
        self.table_name = table_name
    
    def get_all(self, limit: int = None) -> List[Dict]:
        """Get tất cả records từ table"""
        query = f"SELECT * FROM [{self.table_name}]"
        if limit:
            query += f" LIMIT {limit}"
        return self.db.execute_query(query)
    
    def get_by_id(self, id_field: str, id_value: Any) -> Optional[Dict]:
        """Get single record by ID"""
        query = f"SELECT * FROM [{self.table_name}] WHERE [{id_field}] = ?"
        rows = self.db.execute_query(query, (id_value,))
        return rows[0] if rows else None
    
    def get_where(self, conditions: Dict[str, Any]) -> List[Dict]:
        """
        Get records matching conditions
        
        Example:
            get_where({'interval': '1h', 'provider': 'binance'})
        """
        where_clauses = [f"[{k}] = ?" for k in conditions.keys()]
        where_sql = " AND ".join(where_clauses)
        query = f"SELECT * FROM [{self.table_name}] WHERE {where_sql}"
        return self.db.execute_query(query, tuple(conditions.values()))
    
    def insert(self, data: Dict[str, Any]) -> bool:
        """Insert single record"""
        columns = ','.join([f"[{k}]" for k in data.keys()])
        values = ','.join(['?' for _ in data])
        query = f"INSERT INTO [{self.table_name}] ({columns}) VALUES ({values})"
        return self.db.execute_write(query, tuple(data.values()))
    
    def insert_batch(self, data_list: List[Dict[str, Any]]) -> bool:
        """Insert multiple records"""
        if not data_list:
            return True
        
        # All records must have same structure
        keys = data_list[0].keys()
        columns = ','.join([f"[{k}]" for k in keys])
        values_placeholder = ','.join(['?' for _ in keys])
        query = f"INSERT INTO [{self.table_name}] ({columns}) VALUES ({values_placeholder})"
        
        params_list = [tuple(record[k] for k in keys) for record in data_list]
        return self.db.execute_write_batch(query, params_list)
    
    def update(self, id_field: str, id_value: Any, data: Dict[str, Any]) -> bool:
        """Update single record"""
        set_clauses = [f"[{k}] = ?" for k in data.keys()]
        set_sql = ','.join(set_clauses)
        query = f"UPDATE [{self.table_name}] SET {set_sql} WHERE [{id_field}] = ?"
        
        params = list(data.values()) + [id_value]
        return self.db.execute_write(query, tuple(params))
    
    def delete(self, id_field: str, id_value: Any) -> bool:
        """Delete single record"""
        query = f"DELETE FROM [{self.table_name}] WHERE [{id_field}] = ?"
        return self.db.execute_write(query, (id_value,))
    
    def count(self, conditions: Dict[str, Any] = None) -> int:
        """Count total records"""
        query = f"SELECT COUNT(*) as cnt FROM [{self.table_name}]"
        
        if conditions:
            where_clauses = [f"[{k}] = ?" for k in conditions.keys()]
            where_sql = " AND ".join(where_clauses)
            query += f" WHERE {where_sql}"
            result = self.db.execute_query(query, tuple(conditions.values()))
        else:
            result = self.db.execute_query(query)
        
        return result[0]['cnt'] if result else 0
    
    def exists(self, conditions: Dict[str, Any]) -> bool:
        """Check if record exists"""
        return self.count(conditions) > 0
    
    def truncate(self) -> bool:
        """Delete all records from table"""
        query = f"TRUNCATE TABLE [{self.table_name}]"
        return self.db.execute_write(query)
