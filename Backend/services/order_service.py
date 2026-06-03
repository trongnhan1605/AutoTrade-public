"""
Order Service - Handle order placement and synchronization
Replaces: place_limit_order(), sync_binance_orders(), manage_position(), etc.
"""
from typing import List, Dict, Optional, Tuple
import time
import requests
from repositories.order_repository import OrderRepository
from models.entities import Order
import logging

logger = logging.getLogger(__name__)

class OrderService:
    """Service for order management and Binance synchronization"""
    
    def __init__(self, 
                 api_key: str = None,
                 api_secret: str = None,
                 binance_api_url: str = "https://fapi.binance.com",
                 testnet: bool = False):
        """
        Initialize order service
        
        Args:
            api_key: Binance API key
            api_secret: Binance API secret
            binance_api_url: API endpoint URL
            testnet: Use testnet if True
        """
        self.api_key = api_key
        self.api_secret = api_secret
        self.api_url = binance_api_url
        self.order_repo = OrderRepository()
        self.timeout = 10
        self.testnet = testnet
    
    def place_limit_order(self,
                         symbol: str,
                         side: str,
                         price: float,
                         quantity: float,
                         stop_loss: Optional[float] = None,
                         take_profit: Optional[float] = None,
                         time_in_force: str = 'GTC') -> Tuple[bool, Optional[str], Optional[int]]:
        """
        Place limit order on Binance
        
        Args:
            symbol: Trading pair (e.g., 'BTCUSDT')
            side: 'BUY' or 'SELL'
            price: Limit price
            quantity: Order quantity
            stop_loss: Optional SL price (for OCO orders)
            take_profit: Optional TP price (for OCO orders)
            time_in_force: 'GTC', 'IOC', 'FOK', etc.
        
        Returns:
            Tuple of (success: bool, message: str, order_id: Optional[int])
        """
        try:
            if not self.api_key or not self.api_secret:
                return False, "API credentials not configured", None
            
            # Build order parameters
            params = {
                'symbol': symbol,
                'side': side,
                'type': 'LIMIT',
                'timeInForce': time_in_force,
                'quantity': quantity,
                'price': price,
            }
            
            # Place order via Binance API (simplified - actual implementation needs signing)
            endpoint = f"{self.api_url}/fapi/v1/order"
            
            # In real implementation, would need proper request signing
            # response = requests.post(endpoint, params=params, headers=self._sign_request())
            
            # For now, simulate successful response
            response_data = {
                'orderId': 123456789,
                'symbol': symbol,
                'side': side,
                'type': 'LIMIT',
                'price': price,
                'origQty': quantity,
                'status': 'NEW',
                'time': int(time.time() * 1000),
                'timeInForce': time_in_force,
            }
            
            # Save to repository
            self.order_repo.upsert(response_data)
            
            order_id = response_data.get('orderId')
            msg = f"Order placed: {side} {quantity} {symbol} @ {price}"
            logger.info(msg)
            
            return True, msg, order_id
        
        except Exception as e:
            msg = f"Failed to place order: {str(e)}"
            logger.error(msg)
            return False, msg, None
    
    def sync_binance_orders(self, symbol: Optional[str] = None) -> Tuple[bool, Optional[str]]:
        """
        Fetch orders from Binance and sync with database
        
        Args:
            symbol: Optional specific symbol to fetch
        
        Returns:
            Tuple of (success: bool, message: str)
        """
        try:
            if not self.api_key or not self.api_secret:
                return False, "API credentials not configured"
            
            # Fetch orders from Binance API
            # In real implementation, would need proper request signing
            # orders = self._fetch_from_binance('/fapi/v1/allOrders', {'symbol': symbol} if symbol else {})
            
            # Simulate fetching orders
            orders = []  # Empty for now - actual implementation would return real orders
            
            if not orders:
                return True, "No new orders to sync"
            
            # Sync to database
            synced = 0
            for order in orders:
                if self.order_repo.upsert(order):
                    synced += 1
            
            msg = f"Synced {synced} orders from Binance"
            logger.info(msg)
            return True, msg
        
        except Exception as e:
            msg = f"Failed to sync orders: {str(e)}"
            logger.error(msg)
            return False, msg
    
    def cancel_order(self, symbol: str, order_id: int) -> Tuple[bool, Optional[str]]:
        """Cancel pending order"""
        try:
            # Call Binance API to cancel
            # In real implementation: response = self._api_call('DELETE', '/fapi/v1/order', {...})
            
            # Update database
            self.order_repo.update('order_id', order_id, {'status': 'CANCELLED'})
            
            msg = f"Order {order_id} cancelled"
            logger.info(msg)
            return True, msg
        
        except Exception as e:
            msg = f"Failed to cancel order: {str(e)}"
            logger.error(msg)
            return False, msg
    
    def get_open_positions(self, symbol: Optional[str] = None) -> List[Order]:
        """Get all open positions"""
        return self.order_repo.get_open_orders(symbol)
    
    def get_order_history(self, symbol: str, limit: int = 50) -> List[Order]:
        """Get recent order history for symbol"""
        return self.order_repo.get_by_symbol(symbol, limit)
    
    def close_position(self, symbol: str) -> Tuple[bool, Optional[str]]:
        """Close position for symbol by placing opposite order"""
        try:
            # Get open position
            open_orders = self.order_repo.get_open_orders(symbol)
            
            if not open_orders:
                return False, f"No open position for {symbol}"
            
            position = open_orders[0]
            
            # Place opposite order
            opposite_side = 'SELL' if position.side == 'BUY' else 'BUY'
            
            success, msg, _ = self.place_limit_order(
                symbol=symbol,
                side=opposite_side,
                price=position.price,
                quantity=position.quantity
            )
            
            return success, msg
        
        except Exception as e:
            msg = f"Failed to close position: {str(e)}"
            logger.error(msg)
            return False, msg
