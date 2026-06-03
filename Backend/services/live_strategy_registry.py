"""Filesystem-backed registry for live trading strategies."""
from __future__ import annotations

import importlib
import json
from pathlib import Path
from typing import List, Optional

from models.entities import StrategyPreset
from utils.time_utils import hcm_now_naive


class LiveStrategyRegistryService:
    """Loads live strategy metadata directly from strategies/live modules."""

    def __init__(self):
        self._live_dir = Path(__file__).resolve().parents[1] / 'strategies' / 'live'
        self._package_prefix = 'strategies.live'

    def list_strategies(self, include_inactive: bool = False) -> List[StrategyPreset]:
        strategies: List[StrategyPreset] = []
        if not self._live_dir.exists():
            return strategies

        for file_path in sorted(self._live_dir.glob('*.py')):
            if file_path.name.startswith('_'):
                continue
            strategy = self._load_strategy_from_file(file_path)
            if not strategy:
                continue
            if include_inactive or strategy.is_active:
                strategies.append(strategy)

        strategies.sort(key=lambda item: (item.display_name or item.strategy_key or '').lower())
        return strategies

    def get_by_key(self, strategy_key: str) -> Optional[StrategyPreset]:
        normalized_key = str(strategy_key or '').strip().upper()
        if not normalized_key:
            return None
        for strategy in self.list_strategies(include_inactive=True):
            if str(strategy.strategy_key or '').strip().upper() == normalized_key:
                return strategy
        return None

    def _load_strategy_from_file(self, file_path: Path) -> Optional[StrategyPreset]:
        module_name = f'{self._package_prefix}.{file_path.stem}'
        try:
            module = importlib.import_module(module_name)
        except Exception:
            return None

        if not hasattr(module, 'evaluate_live_state'):
            return None

        strategy_key = str(
            getattr(module, 'STRATEGY_KEY', '') or getattr(module, 'STRATEGY_NAME', '') or file_path.stem
        ).strip().upper()
        if not strategy_key:
            return None

        display_name = str(
            getattr(module, 'DISPLAY_NAME', '') or getattr(module, 'STRATEGY_NAME', '') or strategy_key
        ).strip()
        strategy_name = str(getattr(module, 'STRATEGY_NAME', strategy_key)).strip()
        symbol = str(getattr(module, 'SYMBOL', 'BTCUSDT')).strip().upper()
        signal_interval = str(getattr(module, 'SIGNAL_INTERVAL', '4h')).strip()
        intrabar_interval = str(getattr(module, 'INTRABAR_INTERVAL', '15m')).strip()
        is_live_ready = bool(getattr(module, 'IS_LIVE_READY', True))
        is_active = bool(getattr(module, 'IS_ACTIVE', True))
        base_ratio = getattr(module, 'BASE_RATIO', None)
        tp_r_multiple = getattr(module, 'TP_R_MULTIPLE', None)
        provider = str(getattr(module, 'PROVIDER', 'bingx')).strip().lower()
        if provider != 'bingx':
            return None

        preset = StrategyPreset(
            strategy_key=strategy_key,
            display_name=display_name,
            strategy_name=strategy_name,
            module_path=module_name,
            file_path=str(file_path).replace('\\', '/'),
            symbol=symbol,
            is_live_ready=is_live_ready,
            is_active=is_active,
            base_ratio=base_ratio,
            tp_r_multiple=tp_r_multiple,
            config_json=json.dumps({
                'base_ratio': base_ratio,
                'tp_r_multiple': tp_r_multiple,
                'provider': provider,
                'intervals': {
                    'signal': signal_interval,
                    'intrabar': intrabar_interval,
                },
            }),
        )
        now = hcm_now_naive()
        preset.created_at = now
        preset.updated_at = now
        return preset
