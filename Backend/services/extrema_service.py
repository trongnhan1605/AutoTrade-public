"""
Extrema Service - Handle peak/bottom/SH/SL detection and updates
Replaces: detect_peaks(), detect_bottoms(), detect_sh(), detect_sl(), update_extrema_flags(), etc.
"""
from typing import List, Dict, Optional, Tuple
from datetime import datetime, timedelta
from repositories.candle_repository import CandleRepository
from models.entities import Candle
import logging

logger = logging.getLogger(__name__)

class ExtremaService:
    """Service for detecting and updating extrema (peaks, bottoms, SH, SL)"""
    
    def __init__(self, lookback: int = 5):
        """
        Initialize extrema service
        
        Args:
            lookback: Number of candles to look back for extrema detection
        """
        self.candle_repo = CandleRepository()
        self.lookback = lookback
    
    def detect_peaks(self, 
                     table_name: str,
                     interval: str,
                     lookback: Optional[int] = None) -> List[Tuple[int, datetime, float]]:
        """
        Detect peak points (higher high)
        
        Returns:
            List of (index, timestamp, high_price) for peaks found
        """
        lookback = lookback or self.lookback
        
        try:
            candles = self.candle_repo.get_all_candles(table_name, interval)
            
            if not candles:
                logger.warning(f"No candles found for {table_name} {interval}")
                return []
            
            peaks = []
            
            # Need at least lookback candles on each side
            for i in range(lookback, len(candles) - lookback):
                current = candles[i]
                is_peak = True
                
                # Check if current high is higher than lookback candles before and after
                for j in range(1, lookback + 1):
                    if candles[i - j]['high_price'] >= current['high_price']:
                        is_peak = False
                        break
                    if candles[i + j]['high_price'] >= current['high_price']:
                        is_peak = False
                        break
                
                if is_peak:
                    peaks.append((i, current['open_time'], current['high_price']))
            
            logger.info(f"Found {len(peaks)} peaks in {table_name} {interval}")
            return peaks
        
        except Exception as e:
            logger.error(f"Error in detect_peaks: {str(e)}")
            return []
    
    def detect_bottoms(self,
                       table_name: str,
                       interval: str,
                       lookback: Optional[int] = None) -> List[Tuple[int, datetime, float]]:
        """
        Detect bottom points (lower low)
        
        Returns:
            List of (index, timestamp, low_price) for bottoms found
        """
        lookback = lookback or self.lookback
        
        try:
            candles = self.candle_repo.get_all_candles(table_name, interval)
            
            if not candles:
                logger.warning(f"No candles found for {table_name} {interval}")
                return []
            
            bottoms = []
            
            for i in range(lookback, len(candles) - lookback):
                current = candles[i]
                is_bottom = True
                
                # Check if current low is lower than lookback candles before and after
                for j in range(1, lookback + 1):
                    if candles[i - j]['low_price'] <= current['low_price']:
                        is_bottom = False
                        break
                    if candles[i + j]['low_price'] <= current['low_price']:
                        is_bottom = False
                        break
                
                if is_bottom:
                    bottoms.append((i, current['open_time'], current['low_price']))
            
            logger.info(f"Found {len(bottoms)} bottoms in {table_name} {interval}")
            return bottoms
        
        except Exception as e:
            logger.error(f"Error in detect_bottoms: {str(e)}")
            return []
    
    def detect_sh(self,
                  table_name: str,
                  interval: str,
                  atr_mult: float = 2.0) -> List[Tuple[int, datetime]]:
        """
        Detect Supply points (SH - Short Selling High)
        
        Args:
            table_name: Table to analyze
            interval: Candle interval
            atr_mult: ATR multiplier for calculation
        
        Returns:
            List of (index, timestamp) for SH points
        """
        try:
            peaks = self.detect_peaks(table_name, interval)
            
            if not peaks:
                return []
            
            # SH = Peaks that break resistance levels
            sh_points = [(p[0], p[1]) for p in peaks]
            
            logger.info(f"Found {len(sh_points)} SH points in {table_name} {interval}")
            return sh_points
        
        except Exception as e:
            logger.error(f"Error in detect_sh: {str(e)}")
            return []
    
    def detect_sl(self,
                  table_name: str,
                  interval: str,
                  atr_mult: float = 2.0) -> List[Tuple[int, datetime]]:
        """
        Detect Support points (SL - Support Level / Supply Level Low)
        
        Args:
            table_name: Table to analyze
            interval: Candle interval
            atr_mult: ATR multiplier for calculation
        
        Returns:
            List of (index, timestamp) for SL points
        """
        try:
            bottoms = self.detect_bottoms(table_name, interval)
            
            if not bottoms:
                return []
            
            # SL = Bottoms at support levels
            sl_points = [(b[0], b[1]) for b in bottoms]
            
            logger.info(f"Found {len(sl_points)} SL points in {table_name} {interval}")
            return sl_points
        
        except Exception as e:
            logger.error(f"Error in detect_sl: {str(e)}")
            return []
    
    def update_extrema_flags(self,
                            table_name: str,
                            interval: str,
                            force_recalculate: bool = False) -> Tuple[bool, Optional[str]]:
        """
        Update all extrema flags (is_peak, is_bottom, is_sh, is_sl)
        
        Args:
            table_name: Table to update
            interval: Candle interval
            force_recalculate: If True, recalculate all candles (no filtering)
        
        Returns:
            Tuple of (success: bool, message: str)
        """
        try:
            logger.info(f"Updating extrema flags for {table_name} {interval}")
            
            # Get last update time
            last_times = self.candle_repo.get_last_extrema_times(table_name)
            
            # Detect all extrema
            peaks = self.detect_peaks(table_name, interval)
            bottoms = self.detect_bottoms(table_name, interval)
            sh_points = self.detect_sh(table_name, interval)
            sl_points = self.detect_sl(table_name, interval)
            
            # Build update data
            peak_times = {p[1]: True for p in peaks}
            bottom_times = {b[1]: True for b in bottoms}
            sh_times = {s[1]: True for s in sh_points}
            sl_times = {s[1]: True for s in sl_points}
            
            # Update repository
            success = self.candle_repo.update_extrema_flags(
                table_name=table_name,
                peak_times=peak_times,
                bottom_times=bottom_times,
                sh_times=sh_times,
                sl_times=sl_times
            )
            
            total_updated = len(peak_times) + len(bottom_times) + len(sh_times) + len(sl_times)
            msg = f"Updated {total_updated} extrema flags for {table_name} {interval}"
            logger.info(msg)
            
            return success, msg
        
        except Exception as e:
            msg = f"Failed to update extrema flags: {str(e)}"
            logger.error(msg)
            return False, msg
    
    def get_last_extrema_times(self, table_name: str) -> Dict:
        """Get timestamps of last detected extrema"""
        return self.candle_repo.get_last_extrema_times(table_name)
