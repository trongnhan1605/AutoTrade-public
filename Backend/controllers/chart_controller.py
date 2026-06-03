"""
Chart Controller - Handle chart data and candlestick queries
Maps: /api/chart-data, /api/latest-db-date, /api/earliest-db-date, /api/detect-fvg
"""
from flask import request
from controllers.base_controller import BaseController
from services.fetch_service import FetchService
import logging
from utils.time_utils import format_hcm_iso, parse_hcm_input_datetime
from DB import get_chart_data as fetch_market_chart_data
from DB import get_earliest_candle_time, get_latest_candle_time

logger = logging.getLogger(__name__)

class ChartController(BaseController):
    """Controller for chart data operations"""
    
    def __init__(self):
        self.fetch_service = FetchService()
    
    def get_chart_data(self):
        """
        GET /api/chart-data
        Get chart data from database
        
        Query params:
            - symbol: Trading pair (default: BTCUSDT)
            - interval: Candle interval (default: 1h)
            - start_date: Optional start date (ISO format)
            - end_date: Optional end date (ISO format)
            - limit: Maximum number of candles to return
        """
        try:
            symbol = request.args.get('symbol', 'BTCUSDT').upper()
            interval = request.args.get('interval', '1h')
            provider = request.args.get('provider', 'binance').lower()
            start_date_str = request.args.get('start_date')
            end_date_str = request.args.get('end_date')
            limit = request.args.get('limit')
            
            if limit:
                try:
                    limit = int(limit)
                except ValueError:
                    return self.error("Invalid limit parameter", 400)
            
            # Parse dates
            start_date = None
            end_date = None
            
            if start_date_str:
                start_date = parse_hcm_input_datetime(start_date_str)
                if start_date is None:
                    return self.error(f"Invalid start_date format: {start_date_str}", 400)
            
            if end_date_str:
                end_date = parse_hcm_input_datetime(end_date_str)
                if end_date is None:
                    return self.error(f"Invalid end_date format: {end_date_str}", 400)
            
            candles = fetch_market_chart_data(
                symbol=symbol,
                interval=interval,
                start_date=start_date,
                end_date=end_date,
                limit=limit,
                provider=provider,
                include_flags=True,
            )
            
            if not candles:
                return self.success(
                    data={
                        'symbol': symbol,
                        'provider': provider,
                        'interval': interval,
                        'count': 0,
                        'candles': [],
                        'extrema': {
                            'peaks': [],
                            'bottoms': [],
                            'sh': [],
                            'sl': []
                        }
                    },
                    message="No data found in database"
                )
            
            # Extract extrema indices
            peaks_idx = []
            bottoms_idx = []
            sh_idx = []
            sl_idx = []
            
            for idx, candle in enumerate(candles):
                if candle.get('IsPeak'):
                    peaks_idx.append(idx)
                if candle.get('IsBottom'):
                    bottoms_idx.append(idx)
                if candle.get('IsSH'):
                    sh_idx.append(idx)
                if candle.get('IsSL'):
                    sl_idx.append(idx)
            
            return self.success(
                data={
                    'symbol': symbol,
                    'provider': provider,
                    'interval': interval,
                    'count': len(candles),
                    'candles': candles,
                    'extrema': {
                        'peaks': peaks_idx,
                        'bottoms': bottoms_idx,
                        'sh': sh_idx,
                        'sl': sl_idx
                    }
                }
            )
        
        except Exception as e:
            logger.error(f"Error in get_chart_data: {str(e)}")
            return self.error(f"Failed to get chart data: {str(e)}", 500)
    
    def get_latest_db_date(self):
        """
        GET /api/latest-db-date
        Get latest candle date stored in database
        
        Query params:
            - symbol: Trading pair (default: BTCUSDT)
            - interval: Candle interval (default: 1h)
        """
        try:
            symbol = request.args.get('symbol', 'BTCUSDT').upper()
            interval = request.args.get('interval', '1h')
            provider = request.args.get('provider', 'binance').lower()
            
            latest_time = get_latest_candle_time(provider, interval, symbol=symbol)
            
            return self.success(
                data={
                    'symbol': symbol,
                    'provider': provider,
                    'interval': interval,
                    'latest_date': format_hcm_iso(latest_time) if latest_time else None
                }
            )
        
        except Exception as e:
            logger.error(f"Error in get_latest_db_date: {str(e)}")
            return self.error(f"Failed to get latest date: {str(e)}", 500)
    
    def get_earliest_db_date(self):
        """
        GET /api/earliest-db-date
        Get earliest candle date stored in database
        
        Query params:
            - symbol: Trading pair (default: BTCUSDT)
            - interval: Candle interval (default: 1h)
        """
        try:
            symbol = request.args.get('symbol', 'BTCUSDT').upper()
            interval = request.args.get('interval', '1h')
            provider = request.args.get('provider', 'binance').lower()
            
            earliest_time = get_earliest_candle_time(provider, interval, symbol=symbol)
            
            return self.success(
                data={
                    'symbol': symbol,
                    'provider': provider,
                    'interval': interval,
                    'earliest_date': format_hcm_iso(earliest_time) if earliest_time else None
                }
            )
        
        except Exception as e:
            logger.error(f"Error in get_earliest_db_date: {str(e)}")
            return self.error(f"Failed to get earliest date: {str(e)}", 500)


def create_chart_routes(app, chart_controller):
    """Register chart routes with Flask app"""
    
    @app.route('/api/chart-data', methods=['GET'])
    def route_get_chart_data():
        return chart_controller.get_chart_data()
    
    @app.route('/api/latest-db-date', methods=['GET'])
    def route_get_latest_db_date():
        return chart_controller.get_latest_db_date()
    
    @app.route('/api/earliest-db-date', methods=['GET'])
    def route_get_earliest_db_date():
        return chart_controller.get_earliest_db_date()
