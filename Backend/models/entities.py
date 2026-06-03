"""
Data Models - Represent database entities
"""
from datetime import datetime
from typing import Optional, Dict, Any

class Candle:
    """Candlestick data model"""
    
    def __init__(self, 
                 open_time: datetime,
                 open_price: float,
                 high_price: float,
                 low_price: float,
                 close_price: float,
                 volume: float,
                 symbol: str = 'BTCUSDT',
                 interval: str = '1h',
                 close_time: Optional[datetime] = None,
                 quote_asset_vol: Optional[float] = None,
                 number_of_trades: Optional[int] = None,
                 taker_buy_base_asset_vol: Optional[float] = None,
                 taker_buy_quote_asset_vol: Optional[float] = None,
                 avg_price: Optional[float] = None):
        self.open_time = open_time
        self.open_price = open_price
        self.high_price = high_price
        self.low_price = low_price
        self.close_price = close_price
        self.volume = volume
        self.symbol = symbol
        self.interval = interval
        self.close_time = close_time
        self.quote_asset_vol = quote_asset_vol
        self.number_of_trades = number_of_trades
        self.taker_buy_base_asset_vol = taker_buy_base_asset_vol
        self.taker_buy_quote_asset_vol = taker_buy_quote_asset_vol
        self.avg_price = avg_price or (high_price + low_price) / 2
        
        # Extrema flags
        self.is_peak: bool = False
        self.is_bottom: bool = False
        self.is_sh: bool = False  # Structure High
        self.is_sl: bool = False  # Structure Low
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for database insert"""
        return {
            'Open_time': self.open_time,
            'Open_price': self.open_price,
            'High_price': self.high_price,
            'Low_price': self.low_price,
            'Close_price': self.close_price,
            'Volume': self.volume,
            'Close_time': self.close_time,
            'Quote_asset_vol': self.quote_asset_vol,
            'Number_of_trades': self.number_of_trades,
            'Taker_buy_base_asset_vol': self.taker_buy_base_asset_vol,
            'Taker_buy_quote_asset_vol': self.taker_buy_quote_asset_vol,
            'Avg_price': self.avg_price,
            'Symbol': self.symbol,
            'Interval': self.interval,
            'IsPeak': 1 if self.is_peak else 0,
            'IsBottom': 1 if self.is_bottom else 0,
            'IsSH': 1 if self.is_sh else 0,
            'IsSL': 1 if self.is_sl else 0,
        }
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> 'Candle':
        """Create from database row dictionary"""
        candle = cls(
            open_time=data.get('Open_time'),
            open_price=data.get('Open_price'),
            high_price=data.get('High_price'),
            low_price=data.get('Low_price'),
            close_price=data.get('Close_price'),
            volume=data.get('Volume'),
            symbol=data.get('Symbol', 'BTCUSDT'),
            interval=data.get('Interval', '1h'),
            close_time=data.get('Close_time'),
            quote_asset_vol=data.get('Quote_asset_vol'),
            number_of_trades=data.get('Number_of_trades'),
            taker_buy_base_asset_vol=data.get('Taker_buy_base_asset_vol'),
            taker_buy_quote_asset_vol=data.get('Taker_buy_quote_asset_vol'),
            avg_price=data.get('Avg_price')
        )
        
        # Set extrema flags
        candle.is_peak = bool(data.get('IsPeak'))
        candle.is_bottom = bool(data.get('IsBottom'))
        candle.is_sh = bool(data.get('IsSH'))
        candle.is_sl = bool(data.get('IsSL'))
        
        return candle


class Order:
    """Trading order model"""
    
    def __init__(self,
                 symbol: str,
                 side: str,
                 price: float,
                 quantity: float,
                 order_id: Optional[int] = None,
                 status: str = 'PENDING',
                 order_type: str = 'LIMIT',
                 time_in_force: str = 'GTC'):
        self.order_id = order_id
        self.symbol = symbol
        self.side = side  # BUY or SELL
        self.price = price
        self.quantity = quantity
        self.status = status  # PENDING, EXECUTED, CANCELLED, etc.
        self.order_type = order_type  # LIMIT, MARKET, STOP
        self.time_in_force = time_in_force  # GTC, immediate-or-cancel, etc.
        self.created_at: Optional[datetime] = None
        self.updated_at: Optional[datetime] = None
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary"""
        return {
            'symbol': self.symbol,
            'side': self.side,
            'price': self.price,
            'quantity': self.quantity,
            'status': self.status,
            'type': self.order_type,
            'time_in_force': self.time_in_force,
            'created_at': self.created_at,
            'updated_at': self.updated_at,
        }


class BacktestRun:
    """Backtest run result model"""
    
    def __init__(self,
                 strategy: str,
                 version_name: str,
                 provider: str,
                 symbol: str,
                 start_date: datetime,
                 end_date: datetime,
                 run_id: Optional[str] = None):
        self.run_id = run_id
        self.strategy = strategy
        self.version_name = version_name
        self.provider = provider
        self.symbol = symbol
        self.start_date = start_date
        self.end_date = end_date
        
        # Summary metrics
        self.net_profit: Optional[float] = None
        self.win_rate: Optional[float] = None
        self.total_trades: Optional[int] = None
        self.total_setups: Optional[int] = None
        self.max_drawdown: Optional[float] = None
        self.profit_factor: Optional[float] = None
        
        self.created_at: Optional[datetime] = None
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary"""
        return {
            'run_id': self.run_id,
            'strategy': self.strategy,
            'version_name': self.version_name,
            'provider': self.provider,
            'symbol': self.symbol,
            'start_date': self.start_date,
            'end_date': self.end_date,
            'net_profit': self.net_profit,
            'win_rate': self.win_rate,
            'total_trades': self.total_trades,
            'total_setups': self.total_setups,
            'max_drawdown': self.max_drawdown,
            'profit_factor': self.profit_factor,
            'created_at': self.created_at,
        }


class Extrema:
    """Extrema points model (peaks, bottoms, SH, SL)"""
    
    def __init__(self, 
                 timestamp: datetime,
                 price: float,
                 extrema_type: str,  # 'PEAK', 'BOTTOM', 'SH', 'SL'
                 index: int = None):
        self.timestamp = timestamp
        self.price = price
        self.extrema_type = extrema_type
        self.index = index  # Index in candle array
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary"""
        return {
            'timestamp': self.timestamp,
            'price': self.price,
            'extrema_type': self.extrema_type,
            'index': self.index,
        }


class ManagedTradeAccount:
    """Managed exchange account configuration for live trading."""

    def __init__(self,
                 account_name: str,
                 api_key: str,
                 api_secret: str,
                 account_id: Optional[str] = None,
                 operator_user_id: Optional[str] = None,
                 exchange: str = 'BINGX',
                 is_testnet: bool = False,
                 is_active: bool = True,
                 allocated_capital_usd: float = 0.0,
                 max_risk_per_trade_pct: float = 1.0,
                 max_daily_loss_pct: float = 5.0,
                 notes: Optional[str] = None):
        self.account_id = account_id
        self.operator_user_id = operator_user_id
        self.account_name = account_name
        self.exchange = exchange
        self.api_key = api_key
        self.api_secret = api_secret
        self.is_testnet = is_testnet
        self.is_active = is_active
        self.allocated_capital_usd = allocated_capital_usd
        self.max_risk_per_trade_pct = max_risk_per_trade_pct
        self.max_daily_loss_pct = max_daily_loss_pct
        self.notes = notes
        self.created_at: Optional[datetime] = None
        self.updated_at: Optional[datetime] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            'account_id': self.account_id,
            'operator_user_id': self.operator_user_id,
            'account_name': self.account_name,
            'exchange': self.exchange,
            'api_key': self.api_key,
            'api_secret': self.api_secret,
            'is_testnet': 1 if self.is_testnet else 0,
            'is_active': 1 if self.is_active else 0,
            'allocated_capital_usd': self.allocated_capital_usd,
            'max_risk_per_trade_pct': self.max_risk_per_trade_pct,
            'max_daily_loss_pct': self.max_daily_loss_pct,
            'notes': self.notes,
            'created_at': self.created_at,
            'updated_at': self.updated_at,
        }


class StrategyPreset:
    """Live-trading strategy preset registry entry."""

    def __init__(self,
                 strategy_key: str,
                 display_name: str,
                 strategy_name: str,
                 module_path: str,
                 file_path: str,
                 symbol: str = 'BTCUSDT',
                 is_live_ready: bool = True,
                 is_active: bool = True,
                 base_ratio: Optional[float] = None,
                 tp_r_multiple: Optional[float] = None,
                 config_json: Optional[str] = None):
        self.strategy_key = strategy_key
        self.display_name = display_name
        self.strategy_name = strategy_name
        self.module_path = module_path
        self.file_path = file_path
        self.symbol = symbol
        self.is_live_ready = is_live_ready
        self.is_active = is_active
        self.base_ratio = base_ratio
        self.tp_r_multiple = tp_r_multiple
        self.config_json = config_json
        self.created_at: Optional[datetime] = None
        self.updated_at: Optional[datetime] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            'strategy_key': self.strategy_key,
            'display_name': self.display_name,
            'strategy_name': self.strategy_name,
            'module_path': self.module_path,
            'file_path': self.file_path,
            'symbol': self.symbol,
            'is_live_ready': 1 if self.is_live_ready else 0,
            'is_active': 1 if self.is_active else 0,
            'base_ratio': self.base_ratio,
            'tp_r_multiple': self.tp_r_multiple,
            'config_json': self.config_json,
            'created_at': self.created_at,
            'updated_at': self.updated_at,
        }


class BotInstance:
    """Assigned live bot configuration for an account and strategy."""

    def __init__(self,
                 bot_id: str,
                 account_id: str,
                 strategy_key: str,
                 operator_user_id: Optional[str] = None,
                 symbol: str = 'BTCUSDT',
                 mode: str = 'LIVE',
                 status: str = 'READY',
                 allocated_capital_usd: float = 0.0,
                 notes: Optional[str] = None,
                 config_json: Optional[str] = None):
        self.bot_id = bot_id
        self.account_id = account_id
        self.strategy_key = strategy_key
        self.operator_user_id = operator_user_id
        self.symbol = symbol
        self.mode = mode
        self.status = status
        self.allocated_capital_usd = allocated_capital_usd
        self.notes = notes
        self.config_json = config_json
        self.started_at: Optional[datetime] = None
        self.stopped_at: Optional[datetime] = None
        self.last_heartbeat: Optional[datetime] = None
        self.archived_at: Optional[datetime] = None
        self.created_at: Optional[datetime] = None
        self.updated_at: Optional[datetime] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            'bot_id': self.bot_id,
            'account_id': self.account_id,
            'strategy_key': self.strategy_key,
            'operator_user_id': self.operator_user_id,
            'symbol': self.symbol,
            'mode': self.mode,
            'status': self.status,
            'allocated_capital_usd': self.allocated_capital_usd,
            'notes': self.notes,
            'config_json': self.config_json,
            'started_at': self.started_at,
            'stopped_at': self.stopped_at,
            'last_heartbeat': self.last_heartbeat,
            'archived_at': self.archived_at,
            'created_at': self.created_at,
            'updated_at': self.updated_at,
        }


class AppUser:
    """Application user for admin dashboard authentication and management."""

    def __init__(self,
                 username: str,
                 password_hash: str,
                 full_name: str,
                 role: str = 'USER',
                 user_id: Optional[str] = None,
                 is_active: bool = True):
        self.user_id = user_id
        self.username = username
        self.password_hash = password_hash
        self.full_name = full_name
        self.role = role
        self.is_active = is_active
        self.last_login_at: Optional[datetime] = None
        self.created_at: Optional[datetime] = None
        self.updated_at: Optional[datetime] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            'user_id': self.user_id,
            'username': self.username,
            'password_hash': self.password_hash,
            'full_name': self.full_name,
            'role': self.role,
            'is_active': 1 if self.is_active else 0,
            'last_login_at': self.last_login_at,
            'created_at': self.created_at,
            'updated_at': self.updated_at,
        }


BinanceAccount = ManagedTradeAccount
BingXAccount = ManagedTradeAccount


class BotEvent:
    """Runtime event emitted by a live bot."""

    def __init__(self,
                 bot_id: str,
                 event_type: str,
                 message: str,
                 event_id: Optional[int] = None,
                 details_json: Optional[str] = None):
        self.event_id = event_id
        self.bot_id = bot_id
        self.event_type = event_type
        self.message = message
        self.details_json = details_json
        self.created_at: Optional[datetime] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            'event_id': self.event_id,
            'bot_id': self.bot_id,
            'event_type': self.event_type,
            'message': self.message,
            'details_json': self.details_json,
            'created_at': self.created_at,
        }


class LiveBotExchangeOrder:
    """Exchange order ledger row scoped to a live bot and setup group."""

    def __init__(self,
                 bot_id: str,
                 account_id: str,
                 symbol: str,
                 order_role: str,
                 order_group_id: str,
                 client_order_id: str,
                 record_id: Optional[int] = None):
        self.record_id = record_id
        self.bot_id = bot_id
        self.account_id = account_id
        self.symbol = symbol
        self.order_role = order_role
        self.order_group_id = order_group_id
        self.client_order_id = client_order_id
        self.exchange_order_id: Optional[int] = None
        self.position_side: Optional[str] = None
        self.side: Optional[str] = None
        self.order_type: Optional[str] = None
        self.lifecycle_status: str = 'PENDING_SUBMIT'
        self.exchange_status: Optional[str] = None
        self.trigger_price: Optional[float] = None
        self.price: Optional[float] = None
        self.quantity: Optional[float] = None
        self.source_state: Optional[str] = None
        self.metadata_json: Optional[str] = None
        self.created_at: Optional[datetime] = None
        self.updated_at: Optional[datetime] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            'record_id': self.record_id,
            'bot_id': self.bot_id,
            'account_id': self.account_id,
            'symbol': self.symbol,
            'order_role': self.order_role,
            'order_group_id': self.order_group_id,
            'client_order_id': self.client_order_id,
            'exchange_order_id': self.exchange_order_id,
            'position_side': self.position_side,
            'side': self.side,
            'order_type': self.order_type,
            'lifecycle_status': self.lifecycle_status,
            'exchange_status': self.exchange_status,
            'trigger_price': self.trigger_price,
            'price': self.price,
            'quantity': self.quantity,
            'source_state': self.source_state,
            'metadata_json': self.metadata_json,
            'created_at': self.created_at,
            'updated_at': self.updated_at,
        }


class AuditLog:
    """Admin-visible audit log for dashboard actions."""

    def __init__(self,
                 actor_username: str,
                 actor_role: str,
                 action_type: str,
                 resource_type: str,
                 message: str,
                 log_id: Optional[int] = None,
                 actor_user_id: Optional[str] = None,
                 resource_id: Optional[str] = None,
                 details_json: Optional[str] = None,
                 ip_address: Optional[str] = None):
        self.log_id = log_id
        self.actor_user_id = actor_user_id
        self.actor_username = actor_username
        self.actor_role = actor_role
        self.action_type = action_type
        self.resource_type = resource_type
        self.resource_id = resource_id
        self.message = message
        self.details_json = details_json
        self.ip_address = ip_address
        self.created_at: Optional[datetime] = None
