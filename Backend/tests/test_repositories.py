"""
Unit tests for Repositories
Tests CRUD operations and query methods
"""
import pytest
from datetime import datetime, timedelta
from unittest.mock import Mock, patch, MagicMock
from repositories.base_repository import BaseRepository
from repositories.candle_repository import CandleRepository
from repositories.order_repository import OrderRepository
from repositories.backtest_repository import BacktestRepository
from models.entities import Candle, Order, BacktestRun


@pytest.mark.unit
class TestBaseRepository:
    """Test BaseRepository CRUD operations"""
    
    def test_init(self, mock_db):
        """Test repository initialization"""
        repo = BaseRepository('test_table')
        assert repo.table_name == 'test_table'
    
    def test_get_all(self, mock_db):
        """Test get_all method"""
        mock_db.execute_query.return_value = [
            {'id': 1, 'name': 'test1'},
            {'id': 2, 'name': 'test2'}
        ]
        
        repo = BaseRepository('test_table')
        repo.db = mock_db
        
        results = repo.get_all()
        
        assert len(results) == 2
        assert results[0]['id'] == 1
        mock_db.execute_query.assert_called_once()
    
    def test_insert_single(self, mock_db):
        """Test insert single record"""
        mock_db.execute_write.return_value = True
        
        repo = BaseRepository('test_table')
        repo.db = mock_db
        
        data = {'name': 'test', 'value': 100}
        result = repo.insert(data)
        
        assert result is True
        mock_db.execute_write.assert_called_once()
    
    def test_insert_batch(self, mock_db):
        """Test insert batch records"""
        mock_db.execute_write_batch.return_value = True
        
        repo = BaseRepository('test_table')
        repo.db = mock_db
        
        data = [
            {'name': 'test1', 'value': 100},
            {'name': 'test2', 'value': 200}
        ]
        result = repo.insert_batch(data)
        
        assert result is True
        mock_db.execute_write_batch.assert_called_once()
    
    def test_update(self, mock_db):
        """Test update record"""
        mock_db.execute_write.return_value = True
        
        repo = BaseRepository('test_table')
        repo.db = mock_db
        
        result = repo.update('id', 1, {'name': 'updated'})
        
        assert result is True
        mock_db.execute_write.assert_called_once()
    
    def test_delete(self, mock_db):
        """Test delete record"""
        mock_db.execute_write.return_value = True
        
        repo = BaseRepository('test_table')
        repo.db = mock_db
        
        result = repo.delete('id', 1)
        
        assert result is True
        mock_db.execute_write.assert_called_once()
    
    def test_count(self, mock_db):
        """Test count records"""
        mock_db.execute_query.return_value = [{'cnt': 42}]
        
        repo = BaseRepository('test_table')
        repo.db = mock_db
        
        result = repo.count()
        
        assert result == 42
    
    def test_exists(self, mock_db):
        """Test exists check"""
        mock_db.execute_query.return_value = [{'cnt': 1}]
        
        repo = BaseRepository('test_table')
        repo.db = mock_db
        
        result = repo.exists({'id': 1})
        
        assert result is True
    
    def test_exists_false(self, mock_db):
        """Test exists returns false"""
        mock_db.execute_query.return_value = [{'cnt': 0}]
        
        repo = BaseRepository('test_table')
        repo.db = mock_db
        
        result = repo.exists({'id': 999})
        
        assert result is False


@pytest.mark.unit
class TestCandleRepository:
    """Test CandleRepository specific methods"""
    
    def test_get_chart_data(self, mock_db, sample_candle_data):
        """Test get_chart_data"""
        mock_db.execute_query.return_value = [{
            'Open_time': sample_candle_data['open_time'],
            'Open_price': sample_candle_data['open_price'],
            'High_price': sample_candle_data['high_price'],
            'Low_price': sample_candle_data['low_price'],
            'Close_price': sample_candle_data['close_price'],
            'Volume': sample_candle_data['volume'],
            'Interval': sample_candle_data['interval'],
            'Symbol': sample_candle_data['symbol'],
        }]
        
        repo = CandleRepository()
        repo.db = mock_db
        
        result = repo.get_chart_data('BTCUSDT', '1h')
        
        assert len(result) == 1
        assert result[0].open_price == 40000.0
    
    def test_get_latest_timestamp(self, mock_db):
        """Test get_latest_timestamp"""
        latest_time = datetime(2025, 1, 31, 23, 59, 59)
        mock_db.execute_query.return_value = [{'latest_time': latest_time}]
        
        repo = CandleRepository()
        repo.db = mock_db
        
        result = repo.get_latest_timestamp('1h')
        
        assert result == latest_time
    
    def test_get_earliest_timestamp(self, mock_db):
        """Test get_earliest_timestamp"""
        earliest_time = datetime(2025, 1, 1, 0, 0, 0)
        mock_db.execute_query.return_value = [{'earliest_time': earliest_time}]
        
        repo = CandleRepository()
        repo.db = mock_db
        
        result = repo.get_earliest_timestamp('1h')
        
        assert result == earliest_time
    
    def test_save_candles(self, mock_db, sample_candle_data):
        """Test save_candles (upsert)"""
        mock_db.execute_write_batch.return_value = True
        
        repo = CandleRepository()
        repo.db = mock_db
        
        candle = Candle(**sample_candle_data)
        result = repo.save_candles([candle])
        
        assert result is True
    
    def test_update_extrema_flags(self, mock_db):
        """Test update_extrema_flags"""
        mock_db.execute_write_batch.return_value = True
        
        repo = CandleRepository()
        repo.db = mock_db
        
        candles = [
            Candle(
                open_time=datetime(2025, 1, 15, 10, 0, 0),
                open_price=40000,
                high_price=41000,
                low_price=39000,
                close_price=40500,
                volume=1000,
                interval='1h',
            )
        ]
        result = repo.update_extrema_flags([0], [], [], [], candles, '1h')
        
        assert result is True


@pytest.mark.unit
class TestOrderRepository:
    """Test OrderRepository specific methods"""
    
    def test_get_by_order_id(self, mock_db, sample_order_data):
        """Test get_by_order_id"""
        mock_db.execute_query.return_value = [sample_order_data]
        
        repo = OrderRepository()
        repo.db = mock_db
        
        result = repo.get_by_order_id(123456789)
        
        assert result is not None
        assert result.symbol == 'BTCUSDT'
    
    def test_get_by_symbol(self, mock_db, sample_order_data):
        """Test get_by_symbol"""
        mock_db.execute_query.return_value = [sample_order_data]
        
        repo = OrderRepository()
        repo.db = mock_db
        
        result = repo.get_by_symbol('BTCUSDT')
        
        assert len(result) == 1
        assert result[0].symbol == 'BTCUSDT'
    
    def test_get_by_status(self, mock_db, sample_order_data):
        """Test get_by_status"""
        sample_order_data['status'] = 'FILLED'
        mock_db.execute_query.return_value = [sample_order_data]
        
        repo = OrderRepository()
        repo.db = mock_db
        
        result = repo.get_by_status('FILLED')
        
        assert len(result) == 1
        assert result[0].status == 'FILLED'
    
    def test_upsert_insert(self, mock_db, sample_order_data):
        """Test upsert for new order"""
        mock_db.execute_query.return_value = []  # No existing
        mock_db.execute_write.return_value = True
        
        repo = OrderRepository()
        repo.db = mock_db
        
        result = repo.upsert(sample_order_data)
        
        assert result is True
    
    def test_upsert_update(self, mock_db, sample_order_data):
        """Test upsert for existing order"""
        mock_db.execute_query.return_value = [sample_order_data]  # Exists
        mock_db.execute_write.return_value = True
        
        repo = OrderRepository()
        repo.db = mock_db
        
        sample_order_data['status'] = 'FILLED'
        result = repo.upsert(sample_order_data)
        
        assert result is True
    
    def test_get_open_orders(self, mock_db, sample_order_data):
        """Test get_open_orders"""
        mock_db.execute_query.return_value = [sample_order_data]
        
        repo = OrderRepository()
        repo.db = mock_db
        
        result = repo.get_open_orders('BTCUSDT')
        
        assert len(result) == 1


@pytest.mark.unit
class TestBacktestRepository:
    """Test BacktestRepository specific methods"""
    
    def test_create_run(self, mock_db, sample_backtest_data):
        """Test create_run"""
        mock_db.execute_write.return_value = True
        
        repo = BacktestRepository()
        repo.db = mock_db
        
        summary_keys = {
            'net_profit',
            'win_rate',
            'total_trades',
            'total_setups',
            'max_drawdown',
            'profit_factor',
        }
        summary = {key: sample_backtest_data[key] for key in summary_keys}
        run_kwargs = {key: value for key, value in sample_backtest_data.items() if key not in summary_keys}
        run_id = repo.create_run(**run_kwargs, summary=summary)
        
        assert run_id is not None
        assert isinstance(run_id, str)
    
    def test_get_run(self, mock_db, sample_backtest_data):
        """Test get_run"""
        sample_backtest_data['run_id'] = 'test-uuid'
        mock_db.execute_query.return_value = [sample_backtest_data]
        
        repo = BacktestRepository()
        repo.db = mock_db
        
        result = repo.get_run('test-uuid')
        
        assert result is not None
        assert result.strategy == 'SH_SL'
    
    def test_get_by_strategy(self, mock_db, sample_backtest_data):
        """Test get_by_strategy"""
        sample_backtest_data['run_id'] = 'test-uuid'
        mock_db.execute_query.return_value = [sample_backtest_data]
        
        repo = BacktestRepository()
        repo.db = mock_db
        
        result = repo.get_by_strategy('SH_SL')
        
        assert len(result) == 1
    
    def test_save_trades_batch(self, mock_db):
        """Test save_trades_batch"""
        mock_db.execute_write_batch.return_value = True
        
        repo = BacktestRepository()
        repo.db = mock_db
        
        trades = [
            {
                'signal_time': datetime.now(),
                'exit_time': datetime.now(),
                'side': 'BUY',
                'entry_price': 45000,
                'exit_price': 46000,
                'quantity': 0.1,
                'pnl': 100
            }
        ]
        
        result = repo.save_trades_batch('test-uuid', trades)
        
        assert result is True
    
    def test_get_trades(self, mock_db):
        """Test get_trades"""
        trade_data = {
            'signal_time': datetime.now(),
            'exit_time': datetime.now(),
            'side': 'BUY',
            'pnl': 100
        }
        mock_db.execute_query.return_value = [trade_data]
        
        repo = BacktestRepository()
        repo.db = mock_db
        
        result = repo.get_trades('test-uuid')
        
        assert len(result) == 1
