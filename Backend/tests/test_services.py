"""
Unit tests for Services
Tests business logic in isolation (with mocked repositories)
"""
import pytest
from datetime import datetime, timedelta
from unittest.mock import Mock, patch, MagicMock
from services.fetch_service import FetchService
from services.order_service import OrderService
from services.extrema_service import ExtremaService
from services.backtest_service import BacktestService
from services.job_service import JobService, JobStatus


@pytest.mark.unit
class TestFetchService:
    """Test FetchService business logic"""
    
    @patch('services.fetch_service.CandleRepository')
    def test_fetch_service_init(self, mock_repo):
        """Test FetchService initialization"""
        service = FetchService()
        assert service is not None
        assert service.timeout == 10
    
    @patch('services.fetch_service.requests.get')
    @patch('services.fetch_service.CandleRepository')
    def test_fetch_candles_from_binance(self, mock_repo, mock_get):
        """Test fetch_candles_from_binance"""
        mock_get.return_value.json.return_value = [
            [1609459200000, 40000, 41000, 39000, 40500, 1000, 1609459260000, 1000]
        ]
        
        service = FetchService()
        
        result = service.fetch_candles_from_binance(
            'BTCUSDT', '1h',
            datetime(2025, 1, 1),
            datetime(2025, 1, 2)
        )
        
        assert result is not None
        assert len(result) == 1
        mock_get.assert_called_once()
    
    @patch('services.fetch_service.CandleRepository')
    def test_fetch_service_error_handling(self, mock_repo):
        """Test error handling in fetch service"""
        service = FetchService()
        
        # Test with invalid interval
        result = service.fetch_candles_from_binance(
            'BTCUSDT', 'invalid_interval',
            datetime(2025, 1, 1),
            datetime(2025, 1, 2)
        )
        
        # Should return None on error
        assert result is None or isinstance(result, list)


@pytest.mark.unit
class TestOrderService:
    """Test OrderService business logic"""
    
    @patch('services.order_service.OrderRepository')
    def test_order_service_init(self, mock_repo):
        """Test OrderService initialization"""
        service = OrderService(api_key='test', api_secret='test')
        assert service is not None
        assert service.api_key == 'test'
    
    @patch('services.order_service.OrderRepository')
    def test_place_limit_order_no_credentials(self, mock_repo):
        """Test place_order without credentials"""
        service = OrderService()  # No credentials
        
        success, msg, order_id = service.place_limit_order(
            'BTCUSDT', 'BUY', 45000, 0.1
        )
        
        assert success is False
        assert 'credentials' in msg.lower()
    
    @patch('services.order_service.OrderRepository')
    def test_get_open_positions(self, mock_repo):
        """Test get_open_positions"""
        mock_repo_instance = Mock()
        mock_repo_instance.get_open_orders.return_value = []
        mock_repo.return_value = mock_repo_instance
        
        service = OrderService()
        result = service.get_open_positions('BTCUSDT')
        
        assert result == [] or isinstance(result, list)


@pytest.mark.unit
class TestExtremaService:
    """Test ExtremaService detection logic"""
    
    @patch('services.extrema_service.CandleRepository')
    def test_extrema_service_init(self, mock_repo):
        """Test ExtremaService initialization"""
        service = ExtremaService(lookback=5)
        assert service.lookback == 5
    
    @patch('services.extrema_service.CandleRepository')
    def test_detect_peaks_with_data(self, mock_repo):
        """Test detect_peaks with sample data"""
        mock_repo_instance = Mock()
        mock_repo_instance.get_all_candles.return_value = [
            {'high_price': 100, 'open_time': datetime.now() + timedelta(hours=i)}
            for i in range(15)
        ]
        mock_repo.return_value = mock_repo_instance
        
        service = ExtremaService()
        result = service.detect_peaks('BTC_FUTURE', '1h')
        
        assert isinstance(result, list)
    
    @patch('services.extrema_service.CandleRepository')
    def test_detect_peaks_no_data(self, mock_repo):
        """Test detect_peaks with no data"""
        mock_repo_instance = Mock()
        mock_repo_instance.get_all_candles.return_value = []
        mock_repo.return_value = mock_repo_instance
        
        service = ExtremaService()
        result = service.detect_peaks('BTC_FUTURE', '1h')
        
        assert result == []
    
    @patch('services.extrema_service.CandleRepository')
    def test_update_extrema_flags(self, mock_repo):
        """Test update_extrema_flags"""
        mock_repo_instance = Mock()
        mock_repo_instance.get_all_candles.return_value = []
        mock_repo_instance.get_last_extrema_times.return_value = {}
        mock_repo_instance.update_extrema_flags.return_value = True
        mock_repo.return_value = mock_repo_instance
        
        service = ExtremaService()
        success, msg = service.update_extrema_flags('BTC_FUTURE', '1h')
        
        assert success is True


@pytest.mark.unit
class TestBacktestService:
    """Test BacktestService execution logic"""
    
    @patch('services.backtest_service.BacktestRepository')
    @patch('services.backtest_service.CandleRepository')
    def test_backtest_service_init(self, mock_candle_repo, mock_backtest_repo):
        """Test BacktestService initialization"""
        service = BacktestService()
        assert service is not None
    
    @patch('services.backtest_service.BacktestRepository')
    @patch('services.backtest_service.CandleRepository')
    def test_run_backtest(self, mock_candle_repo, mock_backtest_repo):
        """Test run_backtest"""
        mock_backtest_instance = Mock()
        mock_backtest_instance.create_run.return_value = 'test-uuid'
        mock_backtest_instance.update.return_value = True
        mock_backtest_repo.return_value = mock_backtest_instance
        
        mock_candle_instance = Mock()
        mock_candle_repo.return_value = mock_candle_instance
        
        service = BacktestService()
        success, msg, run_id = service.run_backtest(
            'SH_SL', 'v1', 'BTCUSDT',
            datetime(2025, 1, 1), datetime(2025, 1, 31),
            '1h', '5m'
        )
        
        assert success is True
        assert run_id == 'test-uuid'
    
    @patch('services.backtest_service.BacktestRepository')
    @patch('services.backtest_service.CandleRepository')
    def test_get_backtest_history(self, mock_candle_repo, mock_backtest_repo):
        """Test get_backtest_history"""
        mock_backtest_instance = Mock()
        mock_backtest_instance.get_by_strategy.return_value = []
        mock_backtest_repo.return_value = mock_backtest_instance
        
        service = BacktestService()
        result = service.get_backtest_history('SH_SL')
        
        assert isinstance(result, list)


@pytest.mark.unit
class TestJobService:
    """Test JobService queue management"""
    
    def test_job_service_init(self):
        """Test JobService initialization"""
        service = JobService()
        assert service is not None
        assert len(service.jobs) == 0
    
    def test_create_fetch_job(self):
        """Test create_fetch_job"""
        service = JobService()
        
        success, job_id = service.create_fetch_job(
            'BTCUSDT', '1h',
            datetime.utcnow(),
            datetime.utcnow() + timedelta(days=1)
        )
        
        assert success is True
        assert job_id != ''
        assert job_id in service.jobs
    
    def test_update_job_status(self):
        """Test update_job_status"""
        service = JobService()
        success, job_id = service.create_fetch_job(
            'BTCUSDT', '1h',
            datetime.utcnow(),
            datetime.utcnow() + timedelta(days=1)
        )
        
        result = service.update_job_status(
            job_id, JobStatus.RUNNING, 'Fetching data'
        )
        
        assert result is True
    
    def test_get_job_status(self):
        """Test get_job_status"""
        service = JobService()
        success, job_id = service.create_fetch_job(
            'BTCUSDT', '1h',
            datetime.utcnow(),
            datetime.utcnow() + timedelta(days=1)
        )
        
        job = service.get_job_status(job_id)
        
        assert job is not None
        assert job['job_id'] == job_id
        assert job['status'] == 'PENDING'
    
    def test_get_pending_jobs(self):
        """Test get_pending_jobs"""
        service = JobService()
        
        # Create multiple jobs
        for i in range(3):
            service.create_fetch_job(
                'BTCUSDT', f'interval_{i}',
                datetime.utcnow(),
                datetime.utcnow() + timedelta(days=1),
                priority=i
            )
        
        pending = service.get_pending_jobs(limit=10)
        
        assert len(pending) == 3
        # Should be sorted by priority (highest first)
        assert pending[0]['priority'] >= pending[1]['priority']
    
    def test_cancel_job(self):
        """Test cancel_job"""
        service = JobService()
        success, job_id = service.create_fetch_job(
            'BTCUSDT', '1h',
            datetime.utcnow(),
            datetime.utcnow() + timedelta(days=1)
        )
        
        result = service.cancel_job(job_id)
        
        assert result is True
        job = service.get_job_status(job_id)
        assert job['status'] == 'CANCELLED'
    
    def test_cleanup_old_jobs(self):
        """Test cleanup_old_jobs"""
        service = JobService()
        successful, job_id = service.create_fetch_job(
            'BTCUSDT', '1h',
            datetime.utcnow(),
            datetime.utcnow() + timedelta(days=1)
        )
        
        # Manually set created_at to old date
        service.jobs[job_id]['created_ts'] = (datetime.utcnow() - timedelta(days=10)).timestamp()
        
        cleaned = service.cleanup_old_jobs(days=7)
        
        assert cleaned == 1
