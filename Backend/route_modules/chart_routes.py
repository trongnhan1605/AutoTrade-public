from application.chart import ChartRouteHandler
from controllers.auth_controller import AuthController


def register_chart_routes(app, *, status_capture):
    handler = ChartRouteHandler(status_capture=status_capture)

    @app.route('/api/update-extrema', methods=['POST'])
    @AuthController.require_admin
    def update_extrema():
        return handler.update_extrema()

    @app.route('/api/chart-data', methods=['GET'])
    @AuthController.require_admin
    def get_chart_data():
        return handler.get_chart_data()

    @app.route('/api/market-data/health', methods=['GET'])
    @AuthController.require_admin
    def get_market_data_health():
        return handler.get_market_data_health()

    @app.route('/api/market-data/overview', methods=['GET'])
    @AuthController.require_admin
    def get_market_data_overview():
        return handler.get_market_data_overview()

    @app.route('/api/market-data/gaps/backfill', methods=['POST'])
    @AuthController.require_admin
    def backfill_market_data_gap():
        return handler.backfill_market_data_gap()

    @app.route('/api/chart-drawings', methods=['GET'])
    @AuthController.require_admin
    def get_chart_drawings():
        return handler.get_chart_drawings()

    @app.route('/api/chart-drawings', methods=['PUT'])
    @AuthController.require_admin
    def save_chart_drawings():
        return handler.save_chart_drawings()

    @app.route('/api/chart-drawings/<drawing_id>', methods=['DELETE'])
    @AuthController.require_admin
    def delete_chart_drawing(drawing_id):
        return handler.delete_chart_drawing(drawing_id)

    @app.route('/api/detect-fvg', methods=['POST'])
    @AuthController.require_admin
    def detect_fvg():
        return handler.detect_fvg()

    @app.route('/api/detect-triangles', methods=['GET', 'POST'])
    @AuthController.require_admin
    def detect_triangles_route():
        return handler.detect_triangles()

    @app.route('/api/strategy-report', methods=['GET'])
    @AuthController.require_admin
    def get_strategy_report():
        return handler.get_strategy_report()

    @app.route('/api/detect-streaming-triangles', methods=['GET', 'POST'])
    @AuthController.require_admin
    def detect_streaming_triangles_route():
        return handler.detect_streaming_triangles()
