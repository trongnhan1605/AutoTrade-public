from application.manual_orders import ManualOrderRouteHandler
from controllers.auth_controller import AuthController


def register_manual_order_routes(
    app,
    *,
    safe_float,
    normalize_qty,
    place_binance_limit_order,
    sync_binance_orders_from_exchange,
):
    handler = ManualOrderRouteHandler(
        safe_float=safe_float,
        normalize_qty=normalize_qty,
        place_binance_limit_order=place_binance_limit_order,
        sync_binance_orders_from_exchange=sync_binance_orders_from_exchange,
    )

    @app.route('/api/manual-orders/place', methods=['POST'])
    @AuthController.require_admin
    def place_manual_order():
        return handler.place_manual_order()

    @app.route('/api/manual-orders', methods=['GET'])
    @AuthController.require_admin
    def get_manual_orders():
        return handler.get_manual_orders()

    @app.route('/api/manual-orders/refresh', methods=['POST'])
    @AuthController.require_admin
    def refresh_manual_orders():
        return handler.refresh_manual_orders()
