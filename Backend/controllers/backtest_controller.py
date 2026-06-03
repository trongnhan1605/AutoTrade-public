"""
Backtest Controller - Handle backtest execution and analysis
Maps: /api/backtest/run, /api/backtest/runs
"""
from flask import request
from datetime import datetime
from controllers.base_controller import BaseController
from services.backtest_service import BacktestService
import logging

logger = logging.getLogger(__name__)

class BacktestController(BaseController):
    """Controller for backtest operations"""
    
    def __init__(self):
        self.backtest_service = BacktestService()
    
    def run_backtest(self):
        """
        POST /api/backtest/run
        Run a backtest with given strategy and parameters
        
        Body:
            - strategy: Strategy name (e.g., 'SH_SL', 'FVG')
            - version_name: Version identifier
            - symbol: Trading pair (default: BTCUSDT)
            - start_date: Backtest start date (ISO format)
            - end_date: Backtest end date (ISO format)
            - bias_interval: Bias detection interval (1h, 4h, 1d)
            - signal_interval: Signal/entry interval (5m, 15m, 1h)
            - params: Optional strategy parameters (dict)
        """
        try:
            body = request.get_json(silent=True) or {}
            
            # Required fields
            strategy = body.get('strategy')
            version_name = body.get('version_name')
            
            if not strategy or not version_name:
                return self.error("Missing required fields: strategy, version_name", 400)
            
            symbol = body.get('symbol', 'BTCUSDT').upper()
            bias_interval = body.get('bias_interval', '1h')
            signal_interval = body.get('signal_interval', '5m')
            params = body.get('params', {})
            
            # Parse dates
            start_date_str = body.get('start_date')
            end_date_str = body.get('end_date')
            
            if not start_date_str or not end_date_str:
                return self.error("Missing required fields: start_date, end_date", 400)
            
            try:
                start_date = datetime.fromisoformat(start_date_str)
                end_date = datetime.fromisoformat(end_date_str)
            except ValueError:
                return self.error("Invalid date format (use ISO format)", 400)
            
            if start_date >= end_date:
                return self.error("start_date must be before end_date", 400)
            
            # Run backtest
            success, msg, run_id = self.backtest_service.run_backtest(
                strategy=strategy,
                version_name=version_name,
                symbol=symbol,
                start_date=start_date,
                end_date=end_date,
                bias_interval=bias_interval,
                signal_interval=signal_interval,
                params=params
            )
            
            if not success:
                return self.error(msg, 400)
            
            logger.info(f"Backtest {run_id} completed: {msg}")
            
            return self.success(
                data={
                    'run_id': run_id,
                    'strategy': strategy,
                    'version_name': version_name,
                    'symbol': symbol,
                    'message': msg
                },
                message=msg,
                status_code=201
            )
        
        except Exception as e:
            logger.error(f"Error in run_backtest: {str(e)}")
            return self.error(f"Backtest failed: {str(e)}", 500)
    
    def get_backtest_runs(self):
        """
        GET /api/backtest/runs
        Get backtest run history
        
        Query params:
            - strategy: Optional strategy filter
            - limit: Maximum records (default 20)
        """
        try:
            strategy = request.args.get('strategy')
            limit = request.args.get('limit', 20)
            
            try:
                limit = int(limit)
            except ValueError:
                return self.error("Invalid limit parameter", 400)
            
            if strategy:
                runs = self.backtest_service.get_backtest_history(strategy, limit)
            else:
                runs = self.backtest_service.get_backtest_history('ALL', limit)
            
            return self.success(
                data={
                    'count': len(runs),
                    'runs': runs
                }
            )
        
        except Exception as e:
            logger.error(f"Error in get_backtest_runs: {str(e)}")
            return self.error(f"Failed to get backtest runs: {str(e)}", 500)
    
    def get_backtest_result(self, run_id):
        """
        GET /api/backtest/<run_id>
        Get detailed backtest results
        
        URL params:
            - run_id: Backtest run ID
        """
        try:
            result = self.backtest_service.get_backtest_results(run_id)
            
            if not result:
                return self.error("Backtest run not found", 404)
            
            return self.success(data=result)
        
        except Exception as e:
            logger.error(f"Error in get_backtest_result: {str(e)}")
            return self.error(f"Failed to get backtest result: {str(e)}", 500)
    
    def compare_backtests(self):
        """
        POST /api/backtest/compare
        Compare multiple backtest runs
        
        Body:
            - run_ids: List of run IDs to compare
        """
        try:
            body = request.get_json(silent=True) or {}
            run_ids = body.get('run_ids', [])
            
            if not run_ids or not isinstance(run_ids, list):
                return self.error("Invalid run_ids: must be a non-empty list", 400)
            
            comparison = self.backtest_service.compare_backtests(run_ids)
            
            if not comparison:
                return self.error("No valid runs found for comparison", 404)
            
            return self.success(data=comparison)
        
        except Exception as e:
            logger.error(f"Error in compare_backtests: {str(e)}")
            return self.error(f"Failed to compare backtests: {str(e)}", 500)


def create_backtest_routes(app, backtest_controller):
    """Register backtest routes with Flask app"""
    
    @app.route('/api/backtest/run', methods=['POST'])
    def route_run_backtest():
        return backtest_controller.run_backtest()
    
    @app.route('/api/backtest/runs', methods=['GET'])
    def route_get_backtest_runs():
        return backtest_controller.get_backtest_runs()
    
    @app.route('/api/backtest/<run_id>', methods=['GET'])
    def route_get_backtest_result(run_id):
        return backtest_controller.get_backtest_result(run_id)
    
    @app.route('/api/backtest/compare', methods=['POST'])
    def route_compare_backtests():
        return backtest_controller.compare_backtests()
