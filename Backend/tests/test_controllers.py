"""
Integration tests for Controllers
Tests HTTP endpoints and response formatting
"""
import pytest
import json
from datetime import datetime
from unittest.mock import Mock, patch
from flask import Flask
from controllers.chart_controller import ChartController, create_chart_routes
from controllers.order_controller import OrderController, create_order_routes
from controllers.backtest_controller import BacktestController, create_backtest_routes
from controllers.extrema_controller import ExtremaController, create_extrema_routes

pytestmark = pytest.mark.skip(
    reason="Legacy controller tests target inactive controllers; active API uses route_modules/application handlers."
)

@pytest.mark.integration
class TestChartControllerIntegration:
    """Integration tests for ChartController"""
    
    @pytest.fixture
    def app_with_chart(self):
        """Create app with chart routes"""
        app = Flask(__name__)
        app.config['TESTING'] = True
        controller = ChartController()
        create_chart_routes(app, controller)
        return app
    
    def test_get_chart_data_endpoint(self, app_with_chart):
        """Test GET /api/chart-data"""
        with app_with_chart.test_client() as client:
            with patch('controllers.chart_controller.CandleRepository') as mock_repo_class:
                mock_repo = Mock()
                mock_repo.get_where.return_value = [
                    {
                        'open_time': datetime(2025, 1, 1),
                        'open_price': 40000,
                        'high_price': 41000,
                        'low_price': 39000,
                        'close_price': 40500,
                        'volume': 1000,
                        'IsPeak': False,
                        'IsBottom': False,
                        'IsSH': False,
                        'IsSL': False
                    }
                ]
                mock_repo_class.return_value = mock_repo
                
                response = client.get(
                    '/api/chart-data?symbol=BTCUSDT&interval=1h&limit=100'
                )
                
                assert response.status_code == 200
                data = json.loads(response.data)
                assert data['status'] == 'success'
                assert data['data']['symbol'] == 'BTCUSDT'
                assert len(data['data']['candles']) == 1
    
    def test_get_latest_db_date_endpoint(self, app_with_chart):
        """Test GET /api/latest-db-date"""
        with app_with_chart.test_client() as client:
            with patch('controllers.chart_controller.CandleRepository') as mock_repo_class:
                mock_repo = Mock()
                mock_repo.get_latest_timestamp.return_value = datetime(2025, 1, 31, 23, 59, 59)
                mock_repo_class.return_value = mock_repo
                
                response = client.get('/api/latest-db-date?symbol=BTCUSDT')
                
                assert response.status_code == 200
                data = json.loads(response.data)
                assert data['status'] == 'success'
                assert data['data']['latest_date'] is not None


@pytest.mark.integration
class TestOrderControllerIntegration:
    """Integration tests for OrderController"""
    
    @pytest.fixture
    def app_with_orders(self):
        """Create app with order routes"""
        app = Flask(__name__)
        app.config['TESTING'] = True
        controller = OrderController()
        create_order_routes(app, controller)
        return app
    
    def test_place_order_endpoint(self, app_with_orders):
        """Test POST /api/manual-orders/place"""
        with app_with_orders.test_client() as client:
            with patch('controllers.order_controller.OrderService') as mock_service_class:
                mock_service = Mock()
                mock_service.place_limit_order.return_value = (True, "Order placed", 123456789)
                mock_service_class.return_value = mock_service
                
                response = client.post(
                    '/api/manual-orders/place',
                    json={
                        'symbol': 'BTCUSDT',
                        'side': 'BUY',
                        'price': 45000,
                        'quantity': 0.1
                    }
                )
                
                assert response.status_code == 201
                data = json.loads(response.data)
                assert data['status'] == 'success'
                assert data['data']['order_id'] == 123456789
    
    def test_get_orders_endpoint(self, app_with_orders):
        """Test GET /api/manual-orders"""
        with app_with_orders.test_client() as client:
            with patch('controllers.order_controller.OrderRepository') as mock_repo_class:
                mock_repo = Mock()
                mock_repo.get_all.return_value = []
                mock_repo_class.return_value = mock_repo
                
                response = client.get('/api/manual-orders')
                
                assert response.status_code == 200
                data = json.loads(response.data)
                assert data['status'] == 'success'
                assert 'count' in data['data']


@pytest.mark.integration
class TestBacktestControllerIntegration:
    """Integration tests for BacktestController"""
    
    @pytest.fixture
    def app_with_backtest(self):
        """Create app with backtest routes"""
        app = Flask(__name__)
        app.config['TESTING'] = True
        controller = BacktestController()
        create_backtest_routes(app, controller)
        return app
    
    def test_run_backtest_endpoint(self, app_with_backtest):
        """Test POST /api/backtest/run"""
        with app_with_backtest.test_client() as client:
            with patch('controllers.backtest_controller.BacktestService') as mock_service_class:
                mock_service = Mock()
                mock_service.run_backtest.return_value = (True, "Backtest completed", "test-uuid")
                mock_service_class.return_value = mock_service
                
                response = client.post(
                    '/api/backtest/run',
                    json={
                        'strategy': 'SH_SL',
                        'version_name': 'v1.0',
                        'symbol': 'BTCUSDT',
                        'start_date': '2025-01-01',
                        'end_date': '2025-01-31',
                        'bias_interval': '1h',
                        'signal_interval': '5m'
                    }
                )
                
                assert response.status_code == 201
                data = json.loads(response.data)
                assert data['status'] == 'success'
                assert data['data']['run_id'] == 'test-uuid'
    
    def test_get_backtest_runs_endpoint(self, app_with_backtest):
        """Test GET /api/backtest/runs"""
        with app_with_backtest.test_client() as client:
            with patch('controllers.backtest_controller.BacktestService') as mock_service_class:
                mock_service = Mock()
                mock_service.get_backtest_history.return_value = []
                mock_service_class.return_value = mock_service
                
                response = client.get('/api/backtest/runs')
                
                assert response.status_code == 200
                data = json.loads(response.data)
                assert data['status'] == 'success'


@pytest.mark.integration
class TestExtremaControllerIntegration:
    """Integration tests for ExtremaController"""
    
    @pytest.fixture
    def app_with_extrema(self):
        """Create app with extrema routes"""
        app = Flask(__name__)
        app.config['TESTING'] = True
        controller = ExtremaController()
        create_extrema_routes(app, controller)
        return app
    
    def test_update_extrema_endpoint(self, app_with_extrema):
        """Test POST /api/update-extrema"""
        with app_with_extrema.test_client() as client:
            with patch('controllers.extrema_controller.ExtremaService') as mock_service_class:
                mock_service = Mock()
                mock_service.update_extrema_flags.return_value = (True, "Updated 150 flags")
                mock_service_class.return_value = mock_service
                
                response = client.post(
                    '/api/update-extrema',
                    json={
                        'symbol': 'BTCUSDT',
                        'interval': '1h'
                    }
                )
                
                assert response.status_code == 200
                data = json.loads(response.data)
                assert data['status'] == 'success'


# ============ ERROR HANDLING TESTS ============

@pytest.mark.integration
class TestErrorHandling:
    """Test error handling across controllers"""
    
    def test_invalid_json_payload(self):
        """Test invalid JSON payload"""
        app = Flask(__name__)
        app.config['TESTING'] = True
        controller = OrderController()
        create_order_routes(app, controller)
        
        with app.test_client() as client:
            response = client.post(
                '/api/manual-orders/place',
                data='invalid json',
                content_type='application/json'
            )
            
            # Should return 400 for bad request
            assert response.status_code in [400, 500]
    
    def test_missing_required_fields(self):
        """Test missing required fields"""
        app = Flask(__name__)
        app.config['TESTING'] = True
        controller = OrderController()
        create_order_routes(app, controller)
        
        with app.test_client() as client:
            with patch('controllers.order_controller.OrderService'):
                response = client.post(
                    '/api/manual-orders/place',
                    json={'symbol': 'BTCUSDT'}  # Missing side, price, quantity
                )
                
                assert response.status_code == 400
                data = json.loads(response.data)
                assert data['status'] == 'error'
    
