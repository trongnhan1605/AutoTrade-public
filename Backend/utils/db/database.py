"""
Database Connection Wrapper with Stored Procedure Support
Giản lược và secure SQL Server interactions
"""
import os
import pyodbc
from typing import Dict, List, Any, Optional, Tuple

class Database:
    """SQL Server Database Connection Manager"""
    
    def __init__(self):
        self.driver = os.getenv('DB_DRIVER', 'ODBC Driver 17 for SQL Server')
        self.server = os.getenv('DB_SERVER', '.')
        self.database = os.getenv('DB_NAME', 'AutoTrade')
        self.user = os.getenv('DB_USER', '')
        self.password = os.getenv('DB_PASSWORD', '')
        self.encrypt = os.getenv('DB_ENCRYPT', 'no')
        self.trust_server_certificate = os.getenv('DB_TRUST_SERVER_CERTIFICATE', 'yes')
    
    def _build_connection_string(self) -> str:
        """Build connection string from environment variables"""
        if self.user and self.password:
            conn_str = (
                f'DRIVER={{{self.driver}}};'
                f'SERVER={self.server};'
                f'DATABASE={self.database};'
                f'UID={self.user};'
                f'PWD={self.password};'
                f'Encrypt={self.encrypt};'
                f'TrustServerCertificate={self.trust_server_certificate};'
            )
        else:
            conn_str = (
                f'DRIVER={{{self.driver}}};'
                f'SERVER={self.server};'
                f'DATABASE={self.database};'
                f'Trusted_Connection=yes;'
                f'Encrypt={self.encrypt};'
                f'TrustServerCertificate={self.trust_server_certificate};'
            )
        return conn_str

    @staticmethod
    def _should_retry(error: pyodbc.Error) -> bool:
        text = str(error).lower()
        retry_markers = [
            '1205',
            'deadlock',
            '08s01',
            '08001',
            'connection is busy',
            'communication link failure',
            'connection was closed',
            'server closed the connection',
            'connection reset',
        ]
        return any(marker in text for marker in retry_markers)
    
    def connect(self) -> bool:
        """Connect to SQL Server"""
        try:
            conn_str = self._build_connection_string()
            conn = pyodbc.connect(conn_str)
            conn.setdecoding(pyodbc.SQL_CHAR, encoding='utf-8')
            conn.setdecoding(pyodbc.SQL_WCHAR, encoding='utf-8')
            conn.setencoding(encoding='utf-8')
            conn.close()
            print("[DB] Connected to SQL Server successfully")
            return True
        except pyodbc.Error as e:
            print(f"[DB] Connection error: {e}")
            return False

    def _create_connection(self):
        conn_str = self._build_connection_string()
        conn = pyodbc.connect(conn_str)
        conn.setdecoding(pyodbc.SQL_CHAR, encoding='utf-8')
        conn.setdecoding(pyodbc.SQL_WCHAR, encoding='utf-8')
        conn.setencoding(encoding='utf-8')
        return conn
    
    def execute_query(self, query: str, params: tuple = None) -> List[Dict]:
        """
        Execute SELECT query
        
        Returns:
            List of dictionaries (Row as dict)
        """
        for attempt in range(2):
            conn = None
            cursor = None
            try:
                conn = self._create_connection()
                cursor = conn.cursor()
                if params:
                    cursor.execute(query, params)
                else:
                    cursor.execute(query)

                columns = [description[0] for description in cursor.description] if cursor.description else []
                rows = cursor.fetchall()
                result = [dict(zip(columns, row)) for row in rows]
                cursor.close()
                conn.close()
                return result
            except pyodbc.Error as e:
                if cursor:
                    try:
                        cursor.close()
                    except Exception:
                        pass
                if conn:
                    try:
                        conn.close()
                    except Exception:
                        pass
                print(f"[DB] Query error: {e}")
                if attempt == 0 and self._should_retry(e):
                    continue
                raise RuntimeError(f"Database query failed: {e}") from e
    
    def execute_query_scalar(self, query: str, params: tuple = None) -> Any:
        """Execute query and return single value"""
        rows = self.execute_query(query, params)
        if rows and len(rows) > 0:
            # Get first value of first row
            return next(iter(rows[0].values()))
        return None
    
    def execute_write(self, query: str, params: tuple = None) -> bool:
        """
        Execute INSERT/UPDATE/DELETE query
        
        Returns:
            True if successful, False otherwise
        """
        for attempt in range(2):
            conn = None
            cursor = None
            try:
                conn = self._create_connection()
                cursor = conn.cursor()
                if params:
                    cursor.execute(query, params)
                else:
                    cursor.execute(query)
                conn.commit()
                cursor.close()
                conn.close()
                return True
            except pyodbc.Error as e:
                print(f"[DB] Write error: {e}")
                if conn:
                    try:
                        conn.rollback()
                    except Exception:
                        pass
                if cursor:
                    try:
                        cursor.close()
                    except Exception:
                        pass
                if conn:
                    try:
                        conn.close()
                    except Exception:
                        pass
                if attempt == 0 and self._should_retry(e):
                    continue
                raise RuntimeError(f"Database write failed: {e}") from e
    
    def execute_write_batch(self, query: str, params_list: List[tuple]) -> bool:
        """Execute batch INSERT/UPDATE/DELETE"""
        for attempt in range(2):
            conn = None
            cursor = None
            try:
                conn = self._create_connection()
                cursor = conn.cursor()
                for params in params_list:
                    cursor.execute(query, params)
                conn.commit()
                cursor.close()
                conn.close()
                return True
            except pyodbc.Error as e:
                print(f"[DB] Batch write error: {e}")
                if conn:
                    try:
                        conn.rollback()
                    except Exception:
                        pass
                if cursor:
                    try:
                        cursor.close()
                    except Exception:
                        pass
                if conn:
                    try:
                        conn.close()
                    except Exception:
                        pass
                if attempt == 0 and self._should_retry(e):
                    continue
                raise RuntimeError(f"Database batch write failed: {e}") from e
    
    def call_procedure(self, proc_name: str, params: tuple = None) -> Tuple[bool, Any]:
        """
        Call Stored Procedure
        
        Returns:
            (success: bool, result: any or list)
        """
        for attempt in range(2):
            conn = None
            cursor = None
            try:
                conn = self._create_connection()
                cursor = conn.cursor()
                param_count = len(params) if params else 0
                placeholders = ','.join(['?' for _ in range(param_count)])

                if placeholders:
                    call_stmt = f"EXEC {proc_name} {placeholders}"
                    cursor.execute(call_stmt, params)
                else:
                    call_stmt = f"EXEC {proc_name}"
                    cursor.execute(call_stmt)

                conn.commit()
                rows = cursor.fetchall() if cursor.description else None
                columns = [description[0] for description in cursor.description] if cursor.description else []
                cursor.close()
                conn.close()

                if rows:
                    result = [dict(zip(columns, row)) for row in rows]
                    return True, result

                return True, None
            except pyodbc.Error as e:
                print(f"[DB] Procedure error: {e}")
                if conn:
                    try:
                        conn.rollback()
                    except Exception:
                        pass
                if cursor:
                    try:
                        cursor.close()
                    except Exception:
                        pass
                if conn:
                    try:
                        conn.close()
                    except Exception:
                        pass
                if attempt == 0 and self._should_retry(e):
                    continue
                raise RuntimeError(f"Database procedure failed: {e}") from e
    
    def table_exists(self, table_name: str) -> bool:
        """Check if table exists"""
        query = """
        SELECT COUNT(*) as cnt FROM INFORMATION_SCHEMA.TABLES 
        WHERE TABLE_NAME = ?
        """
        result = self.execute_query_scalar(query, (table_name,))
        return result > 0 if result else False
    
    def procedure_exists(self, proc_name: str) -> bool:
        """Check if stored procedure exists"""
        query = """
        SELECT COUNT(*) as cnt FROM INFORMATION_SCHEMA.ROUTINES
        WHERE ROUTINE_NAME = ? AND ROUTINE_TYPE = 'PROCEDURE'
        """
        result = self.execute_query_scalar(query, (proc_name,))
        return result > 0 if result else False


# Singleton instance
_db_instance: Optional[Database] = None

def get_db() -> Database:
    """Get or create database instance (singleton)"""
    global _db_instance
    if _db_instance is None:
        _db_instance = Database()
    return _db_instance
