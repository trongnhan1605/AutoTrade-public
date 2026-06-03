"""
Order Controller - Handle manual order placement and management
Maps: /api/manual-orders/place, /api/manual-orders, /api/manual-orders/refresh
"""
from flask import request
from controllers.base_controller import BaseController
from services.order_service import OrderService
from repositories.order_repository import OrderRepository
import logging

logger = logging.getLogger(__name__)

class OrderController(BaseController):
    """Controller for order operations"""
    
    def __init__(self):
        self.order_service = OrderService()
        self.order_repo = OrderRepository()
    
    def place_order(self):
        """
        POST /api/manual-orders/place
        Place a new limit order
        
        Body:
            - symbol: Trading pair (e.g., 'BTCUSDT')
            - side: BUY or SELL
            - price: Limit price
            - quantity: Order quantity
            - stop_loss: Optional stop loss price
            - take_profit: Optional take profit price
        """
        try:
            body = request.get_json(silent=True) or {}
            symbol = body.get('symbol', 'BTCUSDT').upper()
            side = body.get('side', '').upper()
            price = body.get('price')
            quantity = body.get('quantity')
            stop_loss = body.get('stop_loss')
            take_profit = body.get('take_profit')
            
            # Validate inputs
            if not side or side not in ['BUY', 'SELL']:
                return self.error("Invalid side: must be BUY or SELL", 400)
            
            if not price or not quantity:
                return self.error("Missing required fields: price, quantity", 400)
            
            try:
                price = float(price)
                quantity = float(quantity)
                if stop_loss:
                    stop_loss = float(stop_loss)
                if take_profit:
                    take_profit = float(take_profit)
            except ValueError:
                return self.error("Invalid numeric values", 400)
            
            # Place order via service
            success, msg, order_id = self.order_service.place_limit_order(
                symbol=symbol,
                side=side,
                price=price,
                quantity=quantity,
                stop_loss=stop_loss,
                take_profit=take_profit
            )
            
            if not success:
                return self.error(msg, 400)
            
            logger.info(f"Order placed: {symbol} {side} {quantity} @ {price}")
            
            return self.success(
                data={
                    'order_id': order_id,
                    'symbol': symbol,
                    'side': side,
                    'price': price,
                    'quantity': quantity
                },
                message=msg,
                status_code=201
            )
        
        except Exception as e:
            logger.error(f"Error in place_order: {str(e)}")
            return self.error(f"Failed to place order: {str(e)}", 500)
    
    def get_orders(self):
        """
        GET /api/manual-orders
        Get order history
        
        Query params:
            - symbol: Optional trading pair filter
            - status: Optional order status filter (NEW, PARTIALLY_FILLED, FILLED, CANCELLED)
            - limit: Maximum records to return (default 100)
        """
        try:
            symbol = request.args.get('symbol')
            status = request.args.get('status')
            limit = request.args.get('limit', 100)
            
            try:
                limit = int(limit)
            except ValueError:
                return self.error("Invalid limit parameter", 400)
            
            # Fetch orders from repository
            if status:
                orders = self.order_repo.get_by_status(status, symbol)
            elif symbol:
                orders = self.order_repo.get_by_symbol(symbol, limit)
            else:
                orders = self.order_repo.get_all()
            
            # Convert to dict format for response
            orders_data = [o.to_dict() if hasattr(o, 'to_dict') else o for o in orders]
            
            return self.success(
                data={
                    'count': len(orders_data),
                    'orders': orders_data[:limit]
                }
            )
        
        except Exception as e:
            logger.error(f"Error in get_orders: {str(e)}")
            return self.error(f"Failed to get orders: {str(e)}", 500)
    
    def refresh_orders(self):
        """
        POST /api/manual-orders/refresh
        Sync orders from Binance exchange
        
        Body:
            - symbol: Optional trading pair to sync
            - limit: Optional record limit (default 200)
        """
        try:
            body = request.get_json(silent=True) or {}
            symbol = body.get('symbol')
            limit = body.get('limit', 200)
            
            # Sync with Binance
            success, msg = self.order_service.sync_binance_orders(symbol)
            
            if not success:
                return self.error(msg, 400)
            
            logger.info(f"Orders synced: {msg}")
            
            return self.success(
                data={'message': msg},
                message=msg
            )
        
        except Exception as e:
            logger.error(f"Error in refresh_orders: {str(e)}")
            return self.error(f"Failed to refresh orders: {str(e)}", 500)
    
    def cancel_order(self, order_id):
        """
        DELETE /api/manual-orders/<order_id>
        Cancel an open order
        
        URL params:
            - order_id: Order ID to cancel
        """
        try:
            # This would need symbol from order lookup
            order = self.order_repo.get_by_order_id(order_id)
            if not order:
                return self.error("Order not found", 404)
            
            success, msg = self.order_service.cancel_order(
                symbol=order.symbol,
                order_id=order_id
            )
            
            if not success:
                return self.error(msg, 400)
            
            logger.info(f"Order cancelled: {order_id}")
            
            return self.success(message=msg)
        
        except Exception as e:
            logger.error(f"Error in cancel_order: {str(e)}")
            return self.error(f"Failed to cancel order: {str(e)}", 500)
    
    def get_open_positions(self):
        """
        GET /api/orders/open-positions
        Get all currently open positions
        
        Query params:
            - symbol: Optional trading pair filter
        """
        try:
            symbol = request.args.get('symbol')
            
            positions = self.order_service.get_open_positions(symbol)
            positions_data = [p.to_dict() if hasattr(p, 'to_dict') else p for p in positions]
            
            return self.success(
                data={
                    'count': len(positions_data),
                    'positions': positions_data
                }
            )
        
        except Exception as e:
            logger.error(f"Error in get_open_positions: {str(e)}")
            return self.error(f"Failed to get positions: {str(e)}", 500)


def create_order_routes(app, order_controller):
    """Register order routes with Flask app"""
    
    @app.route('/api/manual-orders/place', methods=['POST'])
    def route_place_order():
        return order_controller.place_order()
    
    @app.route('/api/manual-orders', methods=['GET'])
    def route_get_orders():
        return order_controller.get_orders()
    
    @app.route('/api/manual-orders/refresh', methods=['POST'])
    def route_refresh_orders():
        return order_controller.refresh_orders()
    
    @app.route('/api/manual-orders/<order_id>', methods=['DELETE'])
    def route_cancel_order(order_id):
        return order_controller.cancel_order(order_id)
    
    @app.route('/api/orders/open-positions', methods=['GET'])
    def route_get_open_positions():
        return order_controller.get_open_positions()
