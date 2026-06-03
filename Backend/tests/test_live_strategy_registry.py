import pytest
import importlib
from flask import Flask

from controllers.live_trade_controller import create_live_trade_routes
from services.live_strategy_registry import LiveStrategyRegistryService

LIVE_STRATEGY_KEY = 'SHSL_1H_BARRIER_BREAKOUT_TRAILING_V1_BASE_2P4_SELL_ONLY_GAP_FILTER_META_LGBM'
LIVE_STRATEGY_MODULE = 'strategies.live.shsl_1h_barrier_breakout_trailing_v1_base_2p4_sell_only_gap_filter_meta_lgbm'

LIVE_META_LGBM_MODULES = [
    'strategies.live.shsl_1h_barrier_breakout_trailing_v1_base_2p4_sell_only_gap_filter_meta_lgbm',
    'strategies.live.shsl_1h_barrier_breakout_trailing_v1_base_2p6_buy_only_gap_filter_meta_lgbm',
    'strategies.live.triangle_peak_bottom_1h_sell_breakout_trailing_v1_base_2p4_meta_lgbm',
    'strategies.live.triangle_peak_bottom_1h_long_breakout_trailing_v1_base_3p6_meta_lgbm',
]


@pytest.mark.unit
class TestLiveStrategyRegistryService:
    def test_list_strategies_loads_live_modules(self):
        service = LiveStrategyRegistryService()

        strategies = service.list_strategies()

        assert len(strategies) >= 1
        strategy = next(
            item for item in strategies
            if item.strategy_key == LIVE_STRATEGY_KEY
        )
        assert strategy.display_name == 'SHSL 1H Barrier Breakout Base 2.4 SELL Meta-LGBM'
        assert strategy.symbol == 'BTCUSDT'
        assert strategy.module_path == LIVE_STRATEGY_MODULE
        assert strategy.is_live_ready is True
        assert strategy.is_active is True

    def test_get_by_key_returns_live_strategy(self):
        service = LiveStrategyRegistryService()

        strategy = service.get_by_key(LIVE_STRATEGY_KEY)

        assert strategy is not None
        assert strategy.strategy_name == 'SHSL_1H_Barrier_Breakout_Trailing_V1_Base_2p4_SELL_Only_Gap_Filter_Meta_LGBM_Live'

    @pytest.mark.parametrize('module_name', LIVE_META_LGBM_MODULES)
    def test_live_meta_lgbm_model_bundle_loads(self, module_name):
        module = importlib.import_module(module_name)

        assert module.MODEL_PATH.is_file()
        bundle = module._model_bundle()

        assert 'model' in bundle
        assert 'feature_cols' in bundle
        assert bundle['feature_cols']


@pytest.mark.integration
class TestLiveStrategyRoutes:
    @pytest.fixture
    def live_app(self):
        app = Flask(__name__)
        app.config['TESTING'] = True
        app.secret_key = 'test-secret'
        controller = type('DummyLiveTradeController', (), {
            'list_accounts': lambda self: None,
            'create_account': lambda self: None,
            'update_account': lambda self, account_id: None,
            'delete_account': lambda self, account_id: None,
            'list_strategies': lambda self: None,
            'list_bots': lambda self: None,
            'start_bot': lambda self: None,
            'update_bot': lambda self, bot_id: None,
            'stop_bot': lambda self, bot_id: None,
            'resume_bot': lambda self, bot_id: None,
            'archive_bot': lambda self, bot_id: None,
            'dashboard': lambda self: None,
            'order_history': lambda self: None,
            'unmanaged_orders': lambda self: None,
            'performance': lambda self: None,
            'worker_status': lambda self: None,
            'worker_logs': lambda self: None,
            'clear_worker_logs': lambda self: None,
            'start_worker': lambda self: None,
            'stop_worker': lambda self: None,
            'reset_live_state': lambda self: None,
        })()
        create_live_trade_routes(app, controller)
        return app

    def test_strategy_write_routes_are_not_registered(self, live_app):
        with live_app.test_client() as client:
            post_response = client.post('/api/live/strategies', json={})
            put_response = client.put('/api/live/strategies/ANY', json={})

        assert post_response.status_code == 405
        assert put_response.status_code == 404
