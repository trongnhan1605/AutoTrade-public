"""
Backtest Service - Handle backtest execution and result persistence
Replaces: run_backtest(), save_backtest_results(), analyze_backtest(), etc.
"""
from typing import List, Dict, Optional, Tuple
from datetime import datetime
from repositories.backtest_repository import BacktestRepository
from repositories.candle_repository import CandleRepository
from models.entities import BacktestRun
import logging

logger = logging.getLogger(__name__)

class BacktestService:
    """Service for backtest execution and result management"""
    
    def __init__(self):
        """Initialize backtest service"""
        self.backtest_repo = BacktestRepository()
        self.candle_repo = CandleRepository()
    
    def run_backtest(self,
                     strategy: str,
                     version_name: str,
                     symbol: str,
                     start_date: datetime,
                     end_date: datetime,
                     bias_interval: str,
                     signal_interval: str,
                     params: Dict = None) -> Tuple[bool, Optional[str], Optional[str]]:
        """
        Run backtest with given parameters
        
        Args:
            strategy: Strategy name (e.g., 'SH_SL', 'FVG')
            version_name: Version identifier
            symbol: Trading pair (e.g., 'BTCUSDT')
            start_date: Backtest start date
            end_date: Backtest end date
            bias_interval: Bias detection interval (1h, 4h, 1d)
            signal_interval: Candle interval for entries (5m, 15m, 1h)
            params: Strategy parameters
        
        Returns:
            Tuple of (success: bool, message: str, run_id: Optional[str])
        """
        try:
            logger.info(f"Starting backtest: {strategy} {version_name} for {symbol}")
            
            # Create run record
            run_id = self.backtest_repo.create_run(
                strategy=strategy,
                version_name=version_name,
                provider='BINANCE',
                symbol=symbol,
                start_date=start_date,
                end_date=end_date,
                bias_interval=bias_interval,
                signal_interval=signal_interval,
                params=params or {}
            )
            
            if not run_id:
                return False, "Failed to create backtest run", None
            
            # Execute backtest logic (simplified)
            # In real implementation, would run strategy engine here
            summary = self._execute_strategy(
                strategy, symbol, start_date, end_date,
                bias_interval, signal_interval, params
            )
            
            # Save results
            self.backtest_repo.update(
                'run_id', run_id,
                {
                    'net_profit': summary.get('net_profit'),
                    'win_rate': summary.get('win_rate'),
                    'total_trades': summary.get('total_trades'),
                    'total_setups': summary.get('total_setups'),
                    'max_drawdown': summary.get('max_drawdown'),
                    'profit_factor': summary.get('profit_factor'),
                }
            )
            
            # Save individual trades
            if summary.get('trades'):
                self.backtest_repo.save_trades_batch(run_id, summary['trades'])
            
            msg = f"Backtest completed: {summary.get('total_trades', 0)} trades, " \
                  f"Profit: {summary.get('net_profit', 0):.2f}"
            logger.info(msg)
            
            return True, msg, run_id
        
        except Exception as e:
            msg = f"Backtest failed: {str(e)}"
            logger.error(msg)
            return False, msg, None
    
    def _execute_strategy(self,
                         strategy: str,
                         symbol: str,
                         start_date: datetime,
                         end_date: datetime,
                         bias_interval: str,
                         signal_interval: str,
                         params: Dict) -> Dict:
        """
        Execute backtest strategy (simplified implementation)
        
        Returns:
            Dictionary with:
            - net_profit: Total P&L
            - win_rate: Percentage of winning trades
            - total_trades: Number of completed trades
            - total_setups: Number of setup signals generated
            - max_drawdown: Maximum drawdown percentage
            - profit_factor: Gross profit / Gross loss
            - trades: List of individual trade results
        """
        logger.info(f"Executing {strategy} strategy for {symbol}")
        
        # Simplified summary (real implementation would run full strategy engine)
        summary = {
            'net_profit': 0.0,
            'win_rate': 0.0,
            'total_trades': 0,
            'total_setups': 0,
            'max_drawdown': 0.0,
            'profit_factor': 0.0,
            'gross_profit': 0.0,
            'gross_loss': 0.0,
            'trades': []
        }
        
        return summary
    
    def get_backtest_results(self, run_id: str) -> Optional[Dict]:
        """Get detailed backtest results"""
        try:
            run = self.backtest_repo.get_run(run_id)
            
            if not run:
                return None
            
            # Get trades for this run
            trades = self.backtest_repo.get_trades(run_id)
            
            return {
                'run': run,
                'trades': trades,
                'summary': {
                    'net_profit': run.net_profit,
                    'win_rate': run.win_rate,
                    'total_trades': run.total_trades,
                    'total_setups': run.total_setups,
                    'max_drawdown': run.max_drawdown,
                    'profit_factor': run.profit_factor,
                }
            }
        
        except Exception as e:
            logger.error(f"Failed to get backtest results: {str(e)}")
            return None
    
    def get_backtest_history(self, strategy: str, limit: int = 20) -> List[Dict]:
        """Get recent backtest runs for strategy"""
        try:
            runs = self.backtest_repo.get_by_strategy(strategy, limit)
            
            return [
                {
                    'run_id': run.run_id,
                    'strategy': run.strategy,
                    'version_name': run.version_name,
                    'symbol': run.symbol,
                    'start_date': run.start_date,
                    'end_date': run.end_date,
                    'net_profit': run.net_profit,
                    'win_rate': run.win_rate,
                    'total_trades': run.total_trades,
                    'created_at': run.created_at,
                }
                for run in runs
            ]
        
        except Exception as e:
            logger.error(f"Failed to get backtest history: {str(e)}")
            return []
    
    def compare_backtests(self, run_ids: List[str]) -> Optional[Dict]:
        """Compare multiple backtest runs"""
        try:
            runs = [self.backtest_repo.get_run(run_id) for run_id in run_ids]
            runs = [r for r in runs if r is not None]
            
            if not runs:
                return None
            
            return {
                'comparison': [
                    {
                        'run_id': run.run_id,
                        'strategy': run.strategy,
                        'net_profit': run.net_profit,
                        'win_rate': run.win_rate,
                        'total_trades': run.total_trades,
                        'profit_factor': run.profit_factor,
                    }
                    for run in runs
                ],
                'best_profit': max(runs, key=lambda r: r.net_profit or 0),
                'best_win_rate': max(runs, key=lambda r: r.win_rate or 0),
            }
        
        except Exception as e:
            logger.error(f"Failed to compare backtests: {str(e)}")
            return None
