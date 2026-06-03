"""
Fetch Service - Handle all Binance data fetching and persistence
Replaces: fetch_binance_futures_candles(), fetch_all_binance_futures(), etc.
"""
from typing import List, Dict, Optional, Tuple
from datetime import datetime, timedelta
import requests
from repositories.candle_repository import CandleRepository
from repositories.order_repository import OrderRepository
from models.entities import Candle
from utils.time_utils import hcm_naive_to_utc_timestamp_ms, hcm_now_naive, utc_ms_to_hcm_naive
import logging

logger = logging.getLogger(__name__)

class FetchService:
    """Service for fetching and persisting candlestick data"""
    
    def __init__(self, binance_api_url: str = "https://fapi.binance.com"):
        """Initialize fetch service"""
        self.api_url = binance_api_url
        self.candle_repo = CandleRepository()
        self.order_repo = OrderRepository()
        self.timeout = 10
        self.max_retries = 3
    
    def fetch_candles_from_binance(self,
                                   symbol: str,
                                   interval: str,
                                   start_time: datetime,
                                   end_time: datetime) -> Optional[List[Dict]]:
        """
        Fetch candlestick data from Binance API
        
        Args:
            symbol: Trading pair (e.g., 'BTCUSDT')
            interval: Candle interval (1m, 5m, 15m, 1h, 4h, 1d)
            start_time: Start datetime
            end_time: End datetime
        
        Returns:
            List of candles or None if failed
        """
        endpoint = f"{self.api_url}/fapi/v1/klines"
        
        params = {
            'symbol': symbol,
            'interval': interval,
            'startTime': hcm_naive_to_utc_timestamp_ms(start_time),
            'endTime': hcm_naive_to_utc_timestamp_ms(end_time),
            'limit': 1500  # Binance limit per request
        }
        
        all_candles = []
        
        for attempt in range(self.max_retries):
            try:
                response = requests.get(endpoint, params=params, timeout=self.timeout)
                response.raise_for_status()
                
                data = response.json()
                if not data:
                    logger.info(f"No data returned for {symbol} {interval}")
                    return None if not all_candles else all_candles
                
                all_candles.extend(data)
                
                # Check if we got all data or need more requests
                if len(data) < 1500:
                    break
                
                # Prepare next request from last candle's close time
                last_candle_time = data[-1][6]  # Close time
                params['startTime'] = last_candle_time + 1
                
            except requests.exceptions.RequestException as e:
                logger.error(f"Attempt {attempt + 1}/{self.max_retries} failed: {e}")
                if attempt == self.max_retries - 1:
                    return None
                continue
        
        return all_candles if all_candles else None
    
    def save_candles(self, 
                     symbol: str,
                     interval: str,
                     candles_data: List[List]) -> bool:
        """
        Save fetched candles to database (with upsert logic)
        
        Args:
            symbol: Trading pair
            interval: Candle interval
            candles_data: Raw candle data from Binance (list of lists)
        
        Returns:
            True if save successful
        """
        if not candles_data:
            logger.warning(f"No candles to save for {symbol} {interval}")
            return False
        
        # Convert Binance format to Candle models
        candles = []
        for candle_raw in candles_data:
            try:
                candle = Candle(
                    open_time=utc_ms_to_hcm_naive(candle_raw[0]),
                    open_price=float(candle_raw[1]),
                    high_price=float(candle_raw[2]),
                    low_price=float(candle_raw[3]),
                    close_price=float(candle_raw[4]),
                    volume=float(candle_raw[7]),
                    interval=interval,
                    symbol=symbol,
                    quote_asset_volume=float(candle_raw[7])
                )
                candles.append(candle)
            except (ValueError, IndexError) as e:
                logger.error(f"Failed to parse candle: {e}")
                continue
        
        if not candles:
            return False
        
        # Save using repository (handles upsert)
        return self.candle_repo.save_candles(
            table_name=f"{symbol.replace('USDT', '')}_FUTURE",
            candles=candles
        )
    
    def fetch_and_save(self,
                       symbol: str,
                       interval: str,
                       start_time: datetime,
                       end_time: datetime) -> Tuple[bool, Optional[str]]:
        """
        Fetch from Binance and save to database in one operation
        
        Returns:
            Tuple of (success: bool, message: str)
        """
        try:
            logger.info(f"Fetching {symbol} {interval} from {start_time} to {end_time}")
            
            # Fetch from API
            candles = self.fetch_candles_from_binance(symbol, interval, start_time, end_time)
            
            if not candles:
                return False, "No data fetched from Binance or API error"
            
            success = self.save_candles(symbol, interval, candles)
            
            if success:
                count = len(candles)
                msg = f"Successfully fetched and saved {count} candles for {symbol} {interval}"
                logger.info(msg)
                return True, msg
            else:
                return False, f"Failed to save candles for {symbol} to database"
        
        except Exception as e:
            msg = f"Error during fetch_and_save: {str(e)}"
            logger.error(msg)
            return False, msg
    
    def get_latest_db_timestamp(self, symbol: str, interval: str) -> Optional[datetime]:
        """Get latest candlestick timestamp in database"""
        return self.candle_repo.get_latest_timestamp(interval, symbol=symbol)
    
    def get_earliest_db_timestamp(self, symbol: str, interval: str) -> Optional[datetime]:
        """Get earliest candlestick timestamp in database"""
        return self.candle_repo.get_earliest_timestamp(interval, symbol=symbol)
    
    def fetch_latest_candles(self, symbol: str, interval: str, days: int = 1) -> Tuple[bool, Optional[str]]:
        """Fetch only latest candles since last DB entry"""
        try:
            last_time = self.get_latest_db_timestamp(symbol, interval)
            
            if not last_time:
                # No data in DB, fetch last N days
                start = hcm_now_naive() - timedelta(days=days)
            else:
                # Fetch from last saved time
                start = last_time
            
            end = hcm_now_naive()
            
            return self.fetch_and_save(symbol, interval, start, end)
        
        except Exception as e:
            msg = f"Error fetching latest candles: {str(e)}"
            logger.error(msg)
            return False, msg
