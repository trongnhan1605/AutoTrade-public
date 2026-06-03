from application.backtest import BacktestRouteHandler
from controllers.auth_controller import AuthController


def register_backtest_routes(app):
    handler = BacktestRouteHandler()

    @app.route('/api/backtest/run', methods=['POST'])
    @AuthController.require_admin
    def run_backtest():
        return handler.run_backtest()

    @app.route('/api/backtest/runs', methods=['GET'])
    @AuthController.require_admin
    def list_backtests():
        return handler.list_backtests()
