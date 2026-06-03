"""
Extrema Controller - Handle peak/bottom/SH/SL detection and updates
Maps: /api/update-extrema, /api/detect-fvg (moved to extrema)
"""
from flask import request
from controllers.base_controller import BaseController
from services.extrema_service import ExtremaService
import logging

logger = logging.getLogger(__name__)

class ExtremaController(BaseController):
    """Controller for extrema operations"""
    
    def __init__(self):
        self.extrema_service = ExtremaService()
    
    def update_extrema(self):
        """
        POST /api/update-extrema
        Update extrema flags (peaks, bottoms, SH, SL) for candles
        
        Body:
            - symbol: Trading pair (e.g., 'BTCUSDT')
            - interval: Candle interval (e.g., '1h', '5m')
            - lookback: Optional lookback period (default 5)
            - force_recalculate: Optional force full recalculation (default false)
        """
        try:
            body = request.get_json(silent=True) or {}
            symbol = body.get('symbol', 'BTCUSDT').upper()
            interval = body.get('interval', '1h')
            lookback = body.get('lookback', 5)
            force_recalculate = body.get('force_recalculate', False)
            
            table_name = f"{symbol.replace('USDT', '')}_FUTURE"
            
            # Update extrema flags
            success, msg = self.extrema_service.update_extrema_flags(
                table_name=table_name,
                interval=interval,
                force_recalculate=force_recalculate
            )
            
            if not success:
                return self.error(msg, 400)
            
            logger.info(f"Updated extrema for {table_name} {interval}: {msg}")
            
            return self.success(
                data={'message': msg},
                message=msg
            )
        
        except Exception as e:
            logger.error(f"Error in update_extrema: {str(e)}")
            return self.error(f"Failed to update extrema: {str(e)}", 500)
    
    def detect_peaks(self):
        """
        POST /api/extrema/detect-peaks
        Detect peak points (local highs)
        
        Body:
            - symbol: Trading pair
            - interval: Candle interval
            - lookback: Optional lookback period (default 5)
        """
        try:
            body = request.get_json(silent=True) or {}
            symbol = body.get('symbol', 'BTCUSDT').upper()
            interval = body.get('interval', '1h')
            lookback = body.get('lookback', 5)
            
            table_name = f"{symbol.replace('USDT', '')}_FUTURE"
            
            peaks = self.extrema_service.detect_peaks(
                table_name=table_name,
                interval=interval,
                lookback=lookback
            )
            
            return self.success(
                data={
                    'symbol': symbol,
                    'interval': interval,
                    'count': len(peaks),
                    'peaks': [
                        {
                            'index': p[0],
                            'timestamp': p[1].isoformat() if hasattr(p[1], 'isoformat') else str(p[1]),
                            'price': p[2]
                        }
                        for p in peaks
                    ]
                }
            )
        
        except Exception as e:
            logger.error(f"Error in detect_peaks: {str(e)}")
            return self.error(f"Failed to detect peaks: {str(e)}", 500)
    
    def detect_bottoms(self):
        """
        POST /api/extrema/detect-bottoms
        Detect bottom points (local lows)
        
        Body:
            - symbol: Trading pair
            - interval: Candle interval
            - lookback: Optional lookback period (default 5)
        """
        try:
            body = request.get_json(silent=True) or {}
            symbol = body.get('symbol', 'BTCUSDT').upper()
            interval = body.get('interval', '1h')
            lookback = body.get('lookback', 5)
            
            table_name = f"{symbol.replace('USDT', '')}_FUTURE"
            
            bottoms = self.extrema_service.detect_bottoms(
                table_name=table_name,
                interval=interval,
                lookback=lookback
            )
            
            return self.success(
                data={
                    'symbol': symbol,
                    'interval': interval,
                    'count': len(bottoms),
                    'bottoms': [
                        {
                            'index': b[0],
                            'timestamp': b[1].isoformat() if hasattr(b[1], 'isoformat') else str(b[1]),
                            'price': b[2]
                        }
                        for b in bottoms
                    ]
                }
            )
        
        except Exception as e:
            logger.error(f"Error in detect_bottoms: {str(e)}")
            return self.error(f"Failed to detect bottoms: {str(e)}", 500)
    
    def detect_sh(self):
        """
        POST /api/extrema/detect-sh
        Detect supply points (SH - Short Selling High)
        
        Body:
            - symbol: Trading pair
            - interval: Candle interval
        """
        try:
            body = request.get_json(silent=True) or {}
            symbol = body.get('symbol', 'BTCUSDT').upper()
            interval = body.get('interval', '1h')
            
            table_name = f"{symbol.replace('USDT', '')}_FUTURE"
            
            sh_points = self.extrema_service.detect_sh(
                table_name=table_name,
                interval=interval
            )
            
            return self.success(
                data={
                    'symbol': symbol,
                    'interval': interval,
                    'count': len(sh_points),
                    'sh_points': [
                        {
                            'index': s[0],
                            'timestamp': s[1].isoformat() if hasattr(s[1], 'isoformat') else str(s[1])
                        }
                        for s in sh_points
                    ]
                }
            )
        
        except Exception as e:
            logger.error(f"Error in detect_sh: {str(e)}")
            return self.error(f"Failed to detect SH: {str(e)}", 500)
    
    def detect_sl(self):
        """
        POST /api/extrema/detect-sl
        Detect support level points (SL)
        
        Body:
            - symbol: Trading pair
            - interval: Candle interval
        """
        try:
            body = request.get_json(silent=True) or {}
            symbol = body.get('symbol', 'BTCUSDT').upper()
            interval = body.get('interval', '1h')
            
            table_name = f"{symbol.replace('USDT', '')}_FUTURE"
            
            sl_points = self.extrema_service.detect_sl(
                table_name=table_name,
                interval=interval
            )
            
            return self.success(
                data={
                    'symbol': symbol,
                    'interval': interval,
                    'count': len(sl_points),
                    'sl_points': [
                        {
                            'index': s[0],
                            'timestamp': s[1].isoformat() if hasattr(s[1], 'isoformat') else str(s[1])
                        }
                        for s in sl_points
                    ]
                }
            )
        
        except Exception as e:
            logger.error(f"Error in detect_sl: {str(e)}")
            return self.error(f"Failed to detect SL: {str(e)}", 500)


def create_extrema_routes(app, extrema_controller):
    """Register extrema routes with Flask app"""
    
    @app.route('/api/update-extrema', methods=['POST'])
    def route_update_extrema():
        return extrema_controller.update_extrema()
    
    @app.route('/api/extrema/detect-peaks', methods=['POST'])
    def route_detect_peaks():
        return extrema_controller.detect_peaks()
    
    @app.route('/api/extrema/detect-bottoms', methods=['POST'])
    def route_detect_bottoms():
        return extrema_controller.detect_bottoms()
    
    @app.route('/api/extrema/detect-sh', methods=['POST'])
    def route_detect_sh():
        return extrema_controller.detect_sh()
    
    @app.route('/api/extrema/detect-sl', methods=['POST'])
    def route_detect_sl():
        return extrema_controller.detect_sl()
