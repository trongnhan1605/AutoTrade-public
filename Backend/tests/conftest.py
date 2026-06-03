"""
Pytest configuration and shared fixtures
"""
import pytest
import os
import sys
from datetime import datetime
from unittest.mock import Mock, MagicMock, patch

# Add backend to path
backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, backend_dir)

# ============ FIXTURES ============

@pytest.fixture
def mock_db():
    """Mock database for testing"""
    db = Mock()
    db.execute_query = Mock(return_value=[])
    db.execute_write = Mock(return_value=True)
    db.execute_write_batch = Mock(return_value=True)
    db.call_procedure = Mock(return_value=[])
    return db


@pytest.fixture
def sample_candle_data():
    """Sample candle data for testing"""
    return {
        'open_time': datetime(2025, 1, 1, 0, 0, 0),
        'open_price': 40000.0,
        'high_price': 41000.0,
        'low_price': 39000.0,
        'close_price': 40500.0,
        'volume': 1000.0,
        'interval': '1h',
        'symbol': 'BTCUSDT'
    }


@pytest.fixture
def sample_order_data():
    """Sample order data for testing"""
    return {
        'orderId': 123456789,
        'symbol': 'BTCUSDT',
        'side': 'BUY',
        'type': 'LIMIT',
        'price': 45000.0,
        'origQty': 0.1,
        'status': 'NEW',
        'time': int(datetime.utcnow().timestamp() * 1000),
        'timeInForce': 'GTC'
    }


@pytest.fixture
def sample_backtest_data():
    """Sample backtest data for testing"""
    return {
        'strategy': 'SH_SL',
        'version_name': 'v1.0',
        'provider': 'BINANCE',
        'symbol': 'BTCUSDT',
        'start_date': datetime(2025, 1, 1),
        'end_date': datetime(2025, 1, 31),
        'bias_interval': '1h',
        'signal_interval': '5m',
        'net_profit': 1500.50,
        'win_rate': 0.65,
        'total_trades': 20,
        'total_setups': 25,
        'max_drawdown': 0.05,
        'profit_factor': 2.5
    }


@pytest.fixture
def app():
    """Create Flask test app"""
    from flask import Flask
    from flask_cors import CORS
    
    app = Flask(__name__)
    app.config['TESTING'] = True
    CORS(app)
    
    return app


@pytest.fixture
def client(app):
    """Create Flask test client"""
    return app.test_client()


@pytest.fixture
def request_context(app):
    """Create Flask request context"""
    with app.test_request_context():
        yield


# ============ PYTEST CONFIGURATION ============

def pytest_configure(config):
    """Configure pytest"""
    config.addinivalue_line(
        "markers", "unit: mark test as unit test"
    )
    config.addinivalue_line(
        "markers", "integration: mark test as integration test"
    )
    config.addinivalue_line(
        "markers", "slow: mark test as slow running"
    )


# ============ CUSTOM ASSERTIONS ============

class AssertionHelpers:
    """Custom assertion helpers for tests"""
    
    @staticmethod
    def assert_success_response(response, expected_status=200):
        """Assert standardized success response"""
        assert response[1] == expected_status, f"Expected status {expected_status}, got {response[1]}"
        json_data = response[0].get_json()
        assert json_data['status'] == 'success', f"Expected status 'success', got {json_data.get('status')}"
        return json_data
    
    @staticmethod
    def assert_error_response(response, expected_status=400):
        """Assert standardized error response"""
        assert response[1] == expected_status, f"Expected status {expected_status}, got {response[1]}"
        json_data = response[0].get_json()
        assert json_data['status'] == 'error', f"Expected status 'error', got {json_data.get('status')}"
        assert 'error' in json_data, "Missing 'error' field in error response"
        return json_data


@pytest.fixture
def helpers():
    """Provide assertion helpers"""
    return AssertionHelpers()
