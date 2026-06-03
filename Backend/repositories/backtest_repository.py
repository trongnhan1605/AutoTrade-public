"""
Backtest Repository - Handle all backtest run history and results
Replaces: save_backtest_run(), list_backtest_runs(), get_backtest_run(), etc.
"""
from typing import List, Dict, Optional
from datetime import datetime
from uuid import uuid4
import json
from repositories.base_repository import BaseRepository
from models.entities import BacktestRun
from utils.db.database import get_db

class BacktestRepository(BaseRepository):
    """Repository for BACKTEST_RUNS table"""
    
    def __init__(self):
        """Initialize backtest repository"""
        self.table_name = 'BACKTEST_RUNS'
        super().__init__(self.table_name)
        self._ensure_table_exists()
    
    def _ensure_table_exists(self):
        """Ensure backtest tables exist"""
        # Main backtest runs table
        runs_query = f"""
        IF NOT EXISTS (
            SELECT 1 FROM INFORMATION_SCHEMA.TABLES 
            WHERE TABLE_NAME = ?
        )
        BEGIN
            CREATE TABLE [{self.table_name}] (
                [run_id] NVARCHAR(50) PRIMARY KEY,
                [strategy] NVARCHAR(50) NOT NULL,
                [version_name] NVARCHAR(50),
                [provider] NVARCHAR(20) NOT NULL,
                [symbol] NVARCHAR(20) NOT NULL,
                [start_date] DATETIME NOT NULL,
                [end_date] DATETIME NOT NULL,
                [bias_interval] NVARCHAR(10),
                [signal_interval] NVARCHAR(10),
                [net_profit] FLOAT,
                [win_rate] FLOAT,
                [total_trades] INT,
                [total_setups] INT,
                [max_drawdown] FLOAT,
                [profit_factor] FLOAT,
                [gross_profit] FLOAT,
                [gross_loss] FLOAT,
                [params_json] NVARCHAR(MAX),
                [created_at] DATETIME DEFAULT (DATEADD(hour, 7, SYSUTCDATETIME()))
            )
        END
        """
        self.db.execute_write(runs_query, (self.table_name,))
        
        # Backtest trades table
        trades_table = 'BACKTEST_TRADES'
        trades_query = f"""
        IF NOT EXISTS (
            SELECT 1 FROM INFORMATION_SCHEMA.TABLES 
            WHERE TABLE_NAME = ?
        )
        BEGIN
            CREATE TABLE [{trades_table}] (
                [id] INT PRIMARY KEY IDENTITY(1,1),
                [run_id] NVARCHAR(50) NOT NULL,
                [signal_time] DATETIME,
                [exit_time] DATETIME,
                [side] NVARCHAR(10),
                [entry_price] FLOAT,
                [stop_price] FLOAT,
                [take_profit_price] FLOAT,
                [exit_price] FLOAT,
                [quantity] FLOAT,
                [pnl] FLOAT,
                [status] NVARCHAR(20) DEFAULT 'CLOSED',
                [exit_reason] NVARCHAR(100),
                FOREIGN KEY ([run_id]) REFERENCES [{self.table_name}]([run_id])
            )
        END
        """
        self.db.execute_write(trades_query, (trades_table,))
    
    def create_run(self,
                   strategy: str,
                   version_name: str,
                   provider: str,
                   symbol: str,
                   start_date: datetime,
                   end_date: datetime,
                   bias_interval: str,
                   signal_interval: str,
                   summary: Dict = None,
                   params: Dict = None) -> Optional[str]:
        """
        Create new backtest run
        
        Returns:
            run_id (UUID) or None if failed
        """
        run_id = str(uuid4())
        
        run_data = {
            'run_id': run_id,
            'strategy': strategy,
            'version_name': version_name,
            'provider': provider,
            'symbol': symbol,
            'start_date': start_date,
            'end_date': end_date,
            'bias_interval': bias_interval,
            'signal_interval': signal_interval,
            'net_profit': summary.get('net_profit') if summary else None,
            'win_rate': summary.get('win_rate') if summary else None,
            'total_trades': summary.get('total_trades') if summary else None,
            'total_setups': summary.get('total_setups') if summary else None,
            'max_drawdown': summary.get('max_drawdown') if summary else None,
            'profit_factor': summary.get('profit_factor') if summary else None,
            'gross_profit': summary.get('gross_profit') if summary else None,
            'gross_loss': summary.get('gross_loss') if summary else None,
            'params_json': json.dumps(params) if params else None,
        }
        
        if self.insert(run_data):
            return run_id
        return None
    
    def get_run(self, run_id: str) -> Optional[BacktestRun]:
        """Get backtest run by ID"""
        rows = self.get_by_id('run_id', run_id)
        if rows:
            return self._map_to_backtest_run(rows)
        return None
    
    def get_by_strategy(self, strategy: str, limit: int = 20) -> List[BacktestRun]:
        """Get backtest runs for strategy"""
        query = f"""
        SELECT TOP {limit} * FROM [{self.table_name}]
        WHERE [strategy] = ?
        ORDER BY [created_at] DESC
        """
        rows = self.db.execute_query(query, (strategy,))
        return [self._map_to_backtest_run(row) for row in rows]
    
    def get_recent(self, limit: int = 20) -> List[BacktestRun]:
        """Get recent backtest runs"""
        query = f"""
        SELECT TOP {limit} * FROM [{self.table_name}]
        ORDER BY [created_at] DESC
        """
        rows = self.db.execute_query(query)
        return [self._map_to_backtest_run(row) for row in rows]
    
    def save_trade(self, run_id: str, trade: Dict) -> bool:
        """Save single trade result for backtest"""
        trade_data = {
            'run_id': run_id,
            'signal_time': trade.get('signal_time'),
            'exit_time': trade.get('exit_time'),
            'side': trade.get('side'),
            'entry_price': trade.get('entry_price'),
            'stop_price': trade.get('stop_price'),
            'take_profit_price': trade.get('take_profit_price'),
            'exit_price': trade.get('exit_price'),
            'quantity': trade.get('quantity'),
            'pnl': trade.get('pnl'),
            'status': trade.get('status', 'CLOSED'),
            'exit_reason': trade.get('exit_reason'),
        }
        
        query = """
        INSERT INTO [BACKTEST_TRADES] 
        (run_id, signal_time, exit_time, side, entry_price, stop_price, 
         take_profit_price, exit_price, quantity, pnl, status, exit_reason)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """
        params = tuple(trade_data.values())
        return self.db.execute_write(query, params)
    
    def save_trades_batch(self, run_id: str, trades: List[Dict]) -> bool:
        """Save multiple trades for backtest"""
        query = """
        INSERT INTO [BACKTEST_TRADES] 
        (run_id, signal_time, exit_time, side, entry_price, stop_price, 
         take_profit_price, exit_price, quantity, pnl, status, exit_reason)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """
        
        params_list = []
        for trade in trades:
            params = (
                run_id,
                trade.get('signal_time'),
                trade.get('exit_time'),
                trade.get('side'),
                trade.get('entry_price'),
                trade.get('stop_price'),
                trade.get('take_profit_price'),
                trade.get('exit_price'),
                trade.get('quantity'),
                trade.get('pnl'),
                trade.get('status', 'CLOSED'),
                trade.get('exit_reason'),
            )
            params_list.append(params)
        
        return self.db.execute_write_batch(query, params_list)
    
    def get_trades(self, run_id: str, limit: int = None) -> List[Dict]:
        """Get trades for backtest run"""
        query = """
        SELECT * FROM [BACKTEST_TRADES]
        WHERE [run_id] = ?
        ORDER BY [signal_time] ASC
        """
        if limit:
            query += f" LIMIT {limit}"
        
        return self.db.execute_query(query, (run_id,))
    
    def _map_to_backtest_run(self, row: Dict) -> BacktestRun:
        """Map database row to BacktestRun model"""
        run = BacktestRun(
            strategy=row.get('strategy'),
            version_name=row.get('version_name'),
            provider=row.get('provider'),
            symbol=row.get('symbol'),
            start_date=row.get('start_date'),
            end_date=row.get('end_date'),
            run_id=row.get('run_id')
        )
        
        run.net_profit = row.get('net_profit')
        run.win_rate = row.get('win_rate')
        run.total_trades = row.get('total_trades')
        run.total_setups = row.get('total_setups')
        run.max_drawdown = row.get('max_drawdown')
        run.profit_factor = row.get('profit_factor')
        run.created_at = row.get('created_at')
        
        return run
    
    def count_by_strategy(self, strategy: str) -> int:
        """Count backtest runs for strategy"""
        query = f"""
        SELECT COUNT(*) as cnt FROM [{self.table_name}]
        WHERE [strategy] = ?
        """
        rows = self.db.execute_query(query, (strategy,))
        return rows[0]['cnt'] if rows else 0
