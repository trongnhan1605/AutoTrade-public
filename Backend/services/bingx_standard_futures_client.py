"""BingX Standard Futures client used by managed live bots."""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal, ROUND_DOWN
import hashlib
import hmac
import re
import time
from typing import Any, Dict, List, Optional

import requests

from utils.time_utils import hcm_naive_to_utc_timestamp_ms, utc_ms_to_hcm_naive


FINAL_ORDER_STATUSES = {'FILLED', 'CANCELED', 'CANCELLED', 'EXPIRED', 'REJECTED', 'FAILED'}
OPEN_ORDER_STATUSES = {'NEW', 'PARTIALLY_FILLED', 'PENDING', 'TRIGGERED'}


def _should_try_next_path(message: str) -> bool:
    text = str(message or '').lower()
    return (
        'api is not exist' in text
        or '404' in text
        or 'not found' in text
    )


class BingXStandardFuturesClient:
    def __init__(self, api_key: str, api_secret: str, demo: bool = False, base_url: Optional[str] = None):
        self.api_key = (api_key or '').strip()
        self.api_secret = (api_secret or '').strip()
        self.base_url = (base_url or 'https://open-api.bingx.com').rstrip('/')
        self.demo = bool(demo)
        self.session = requests.Session()
        self.timeout = 15
        self._contracts_cache: Optional[List[Dict[str, Any]]] = None
        self._resolved_symbols: Dict[str, str] = {}

    def _headers(self) -> Dict[str, str]:
        return {
            'X-BX-APIKEY': self.api_key,
            'Content-Type': 'application/x-www-form-urlencoded',
        }

    def _normalize_symbol_token(self, value: str) -> str:
        return re.sub(r'[^A-Z0-9]', '', str(value or '').upper())

    @staticmethod
    def _extract_single_order(payload: Any) -> Dict[str, Any]:
        if isinstance(payload, dict):
            order = payload.get('order')
            if isinstance(order, dict):
                return order
        return payload if isinstance(payload, dict) else {}

    @staticmethod
    def _extract_order_list(payload: Any) -> List[Dict[str, Any]]:
        if isinstance(payload, list):
            return payload
        if not isinstance(payload, dict):
            return []
        for key in ('orders', 'list', 'items'):
            value = payload.get(key)
            if isinstance(value, list):
                return value
        return []

    def _sign_params(self, params: Dict[str, Any]) -> str:
        query = '&'.join(f'{key}={params[key]}' for key in sorted(params.keys()))
        signature = hmac.new(
            self.api_secret.encode('utf-8'),
            query.encode('utf-8'),
            hashlib.sha256,
        ).hexdigest()
        return f'{query}&signature={signature}'

    def _request(self, method: str, paths: List[str], params: Optional[Dict[str, Any]] = None, signed: bool = False) -> Any:
        if signed and (not self.api_key or not self.api_secret):
            raise RuntimeError('Missing BingX API credentials')

        params = dict(params or {})
        if signed:
            params.setdefault('recvWindow', 5000)
            params['timestamp'] = int(time.time() * 1000)

        last_error: Optional[Exception] = None
        for path in paths:
            try:
                if signed:
                    query = self._sign_params(params)
                    url = f'{self.base_url}{path}?{query}'
                    response = self.session.request(method, url, headers=self._headers(), timeout=self.timeout)
                else:
                    url = f'{self.base_url}{path}'
                    response = self.session.request(method, url, params=params, timeout=self.timeout)

                payload = response.json() if response.text else {}
                if response.status_code >= 400:
                    message = payload.get('msg') if isinstance(payload, dict) else str(payload)
                    runtime_error = RuntimeError(message or f'HTTP {response.status_code}')
                    if not _should_try_next_path(str(runtime_error)):
                        raise runtime_error
                    raise runtime_error
                code = str(payload.get('code', '0')) if isinstance(payload, dict) else '0'
                if isinstance(payload, dict) and code not in {'0', ''} and payload.get('success') is not True:
                    runtime_error = RuntimeError(payload.get('msg') or payload.get('message') or str(payload))
                    if not _should_try_next_path(str(runtime_error)):
                        raise runtime_error
                    raise runtime_error
                return payload.get('data', payload) if isinstance(payload, dict) else payload
            except Exception as exc:
                if not _should_try_next_path(str(exc)):
                    raise
                last_error = exc
                continue
        raise RuntimeError(str(last_error) if last_error else 'BingX request failed')

    @staticmethod
    def _normalize_value(value: float, step: float) -> float:
        if step <= 0:
            return float(value)
        decimal_value = Decimal(str(value))
        decimal_step = Decimal(str(step))
        normalized = (decimal_value / decimal_step).to_integral_value(rounding=ROUND_DOWN) * decimal_step
        return float(normalized)

    def get_contracts(self) -> List[Dict[str, Any]]:
        if self._contracts_cache is not None:
            return self._contracts_cache
        payload = self._request('GET', [
            '/openApi/swap/v2/quote/contracts',
            '/openApi/swap/v3/quote/contracts',
        ])
        contracts = payload.get('symbols') if isinstance(payload, dict) else payload
        if not isinstance(contracts, list):
            contracts = payload.get('data', []) if isinstance(payload, dict) else []
        self._contracts_cache = contracts or []
        return self._contracts_cache

    def resolve_symbol(self, symbol: str) -> str:
        token = self._normalize_symbol_token(symbol)
        alias_tokens = {token}
        if token == 'XAUUSDT':
            alias_tokens.add('GOLDXAUUSDT')
        if token in self._resolved_symbols:
            return self._resolved_symbols[token]

        for item in self.get_contracts():
            resolved_candidate = item.get('symbol') or item.get('contractCode') or item.get('ticker')
            candidates = [
                resolved_candidate,
                item.get('displayName'),
                item.get('asset'),
            ]
            if any(self._normalize_symbol_token(candidate) in alias_tokens for candidate in candidates):
                self._resolved_symbols[token] = resolved_candidate or symbol
                return self._resolved_symbols[token]

        self._resolved_symbols[token] = symbol
        return symbol

    def get_symbol_rules(self, symbol: str) -> Dict[str, float]:
        resolved = self.resolve_symbol(symbol)
        for item in self.get_contracts():
            candidate = item.get('symbol') or item.get('contractCode') or item.get('ticker')
            if candidate != resolved:
                continue
            quantity_precision = item.get('quantityPrecision')
            price_precision = item.get('pricePrecision')

            if quantity_precision is not None:
                quantity_step = 10 ** (-int(quantity_precision))
            else:
                quantity_step = float(item.get('lotSize') or item.get('sizeIncrement') or item.get('size') or 0.001)

            if price_precision is not None and item.get('tickSize') is None:
                price_step = 10 ** (-int(price_precision))
            else:
                price_step = float(item.get('tickSize') or 0.1)

            min_qty = float(
                item.get('tradeMinQuantity')
                or item.get('minQty')
                or item.get('minOrderSize')
                or item.get('size')
                or quantity_step
                or 0.001
            )
            return {
                'step_size': quantity_step,
                'min_qty': min_qty,
                'tick_size': price_step,
            }
        return {'step_size': 0.001, 'min_qty': 0.001, 'tick_size': 0.1}

    def normalize_quantity(self, symbol: str, quantity: float) -> float:
        rules = self.get_symbol_rules(symbol)
        normalized = max(rules['min_qty'], quantity)
        return self._normalize_value(normalized, rules['step_size'])

    def normalize_price(self, symbol: str, price: float) -> float:
        rules = self.get_symbol_rules(symbol)
        return self._normalize_value(price, rules['tick_size'])

    @staticmethod
    def _add_interval(value: datetime, interval: str) -> datetime:
        from datetime import timedelta

        interval_value = str(interval or '')
        if interval_value.endswith('m') and interval_value[:-1].isdigit():
            return value + timedelta(minutes=int(interval_value[:-1]))
        if interval_value.endswith('h') and interval_value[:-1].isdigit():
            return value + timedelta(hours=int(interval_value[:-1]))
        if interval_value.endswith('d') and interval_value[:-1].isdigit():
            return value + timedelta(days=int(interval_value[:-1]))
        if interval_value.endswith('w') and interval_value[:-1].isdigit():
            return value + timedelta(weeks=int(interval_value[:-1]))
        if interval_value == '1M':
            year = value.year + (1 if value.month == 12 else 0)
            month = 1 if value.month == 12 else value.month + 1
            return value.replace(year=year, month=month)
        return value + timedelta(minutes=15)

    def _build_protection_payload(
        self,
        resolved_symbol: str,
        order_type: str,
        trigger_price: Optional[float],
        quantity: float,
        working_type: str,
    ) -> Optional[str]:
        if trigger_price is None:
            return None
        normalized_trigger = self.normalize_price(resolved_symbol, trigger_price)
        normalized_qty = self.normalize_quantity(resolved_symbol, quantity)
        return str({
            'type': order_type,
            'quantity': normalized_qty,
            'stopPrice': normalized_trigger,
            'price': normalized_trigger,
            'workingType': working_type,
        }).replace("'", '"')

    def fetch_klines(self, symbol: str, interval: str, start_ms: int, end_ms: int, limit: int = 1000) -> List[Dict[str, Any]]:
        resolved_symbol = self.resolve_symbol(symbol)
        payload = self._request('GET', [
            '/openApi/swap/v3/quote/klines',
            '/openApi/swap/v2/quote/klines',
        ], params={
            'symbol': resolved_symbol,
            'interval': interval,
            'startTime': int(start_ms),
            'endTime': int(end_ms),
            'limit': max(1, min(int(limit or 1000), 1000)),
        })
        candles = payload if isinstance(payload, list) else payload.get('list', [])
        result = []
        for item in candles or []:
            open_time_ms = int(item.get('openTime') or item.get('time') or item.get('timestamp') or 0)
            open_dt = utc_ms_to_hcm_naive(open_time_ms)
            if open_dt is None:
                continue
            raw_close_time = item.get('closeTime')
            if raw_close_time:
                close_time_ms = int(raw_close_time)
                close_dt = utc_ms_to_hcm_naive(close_time_ms)
                if close_dt is None:
                    continue
            else:
                close_dt = self._add_interval(open_dt, interval)
                close_time_ms = hcm_naive_to_utc_timestamp_ms(close_dt) or (open_time_ms + 1)
            if end_ms and close_time_ms > int(end_ms):
                continue
            open_price = float(item.get('open') or item.get('openPrice') or 0.0)
            high_price = float(item.get('high') or item.get('highPrice') or 0.0)
            low_price = float(item.get('low') or item.get('lowPrice') or 0.0)
            close_price = float(item.get('close') or item.get('closePrice') or 0.0)
            volume = float(item.get('volume') or item.get('vol') or 0.0)
            result.append({
                'Open_time': open_dt,
                'Open_price': open_price,
                'High_price': high_price,
                'Low_price': low_price,
                'Close_price': close_price,
                'Volume': volume,
                'Close_time': close_dt,
                'Symbol': self._normalize_symbol_token(symbol),
                'Interval': interval,
                'Avg_price': (open_price + high_price + low_price + close_price) / 4 if close_price else close_price,
            })
        result.sort(key=lambda row: row.get('Open_time') or datetime.min)
        return result

    def place_limit_order(
        self,
        symbol: str,
        side: str,
        price: float,
        quantity: float,
        client_order_id: Optional[str] = None,
        position_side: Optional[str] = None,
        stop_loss_price: Optional[float] = None,
        take_profit_price: Optional[float] = None,
        working_type: str = 'MARK_PRICE',
    ) -> Dict[str, Any]:
        resolved_symbol = self.resolve_symbol(symbol)
        params = {
            'symbol': resolved_symbol,
            'side': side.upper(),
            'type': 'LIMIT',
            'price': self.normalize_price(resolved_symbol, price),
            'quantity': self.normalize_quantity(resolved_symbol, quantity),
            'timeInForce': 'GTC',
        }
        if client_order_id:
            params['clientOrderID'] = client_order_id[:40]
        if position_side:
            params['positionSide'] = position_side.upper()
        stop_loss_payload = self._build_protection_payload(
            resolved_symbol,
            'STOP_MARKET',
            stop_loss_price,
            quantity,
            working_type,
        )
        take_profit_payload = self._build_protection_payload(
            resolved_symbol,
            'TAKE_PROFIT_MARKET',
            take_profit_price,
            quantity,
            working_type,
        )
        if stop_loss_payload:
            params['stopLoss'] = stop_loss_payload
        if take_profit_payload:
            params['takeProfit'] = take_profit_payload
        payload = self._request('POST', [
            '/openApi/swap/v2/trade/order',
            '/openApi/swap/v3/trade/order',
        ], params=params, signed=True)
        return self._extract_single_order(payload)

    def place_market_order(
        self,
        symbol: str,
        side: str,
        quantity: float,
        client_order_id: Optional[str] = None,
        position_side: Optional[str] = None,
        stop_loss_price: Optional[float] = None,
        take_profit_price: Optional[float] = None,
        working_type: str = 'MARK_PRICE',
    ) -> Dict[str, Any]:
        resolved_symbol = self.resolve_symbol(symbol)
        params = {
            'symbol': resolved_symbol,
            'side': side.upper(),
            'type': 'MARKET',
            'quantity': self.normalize_quantity(resolved_symbol, quantity),
        }
        if client_order_id:
            params['clientOrderID'] = client_order_id[:40]
        if position_side:
            params['positionSide'] = position_side.upper()
        stop_loss_payload = self._build_protection_payload(
            resolved_symbol,
            'STOP_MARKET',
            stop_loss_price,
            quantity,
            working_type,
        )
        take_profit_payload = self._build_protection_payload(
            resolved_symbol,
            'TAKE_PROFIT_MARKET',
            take_profit_price,
            quantity,
            working_type,
        )
        if stop_loss_payload:
            params['stopLoss'] = stop_loss_payload
        if take_profit_payload:
            params['takeProfit'] = take_profit_payload
        payload = self._request('POST', [
            '/openApi/swap/v2/trade/order',
            '/openApi/swap/v3/trade/order',
        ], params=params, signed=True)
        return self._extract_single_order(payload)

    def place_protective_market_order(
        self,
        symbol: str,
        side: str,
        trigger_price: float,
        quantity: float,
        order_type: str,
        client_order_id: Optional[str] = None,
        position_side: Optional[str] = None,
        position_id: Optional[str] = None,
        working_type: str = 'MARK_PRICE',
    ) -> Dict[str, Any]:
        resolved_symbol = self.resolve_symbol(symbol)
        params = {
            'symbol': resolved_symbol,
            'side': side.upper(),
            'type': order_type,
            'stopPrice': self.normalize_price(resolved_symbol, trigger_price),
            'quantity': self.normalize_quantity(resolved_symbol, quantity),
            'workingType': working_type,
        }
        if client_order_id:
            params['clientOrderID'] = client_order_id[:40]
        if position_side:
            params['positionSide'] = position_side.upper()
        if position_id:
            params['positionId'] = str(position_id)
        payload = self._request('POST', [
            '/openApi/swap/v2/trade/order',
            '/openApi/swap/v3/trade/order',
        ], params=params, signed=True)
        return self._extract_single_order(payload)

    def cancel_order(self, symbol: str, order_id: int) -> Dict[str, Any]:
        payload = self._request('DELETE', [
            '/openApi/swap/v2/trade/order',
            '/openApi/swap/v3/trade/order',
        ], params={'symbol': self.resolve_symbol(symbol), 'orderId': int(order_id)}, signed=True)
        return self._extract_single_order(payload) or (payload if isinstance(payload, dict) else {})

    def get_order(self, symbol: str, order_id: int) -> Dict[str, Any]:
        payload = self._request('GET', [
            '/openApi/swap/v2/trade/order',
            '/openApi/swap/v3/trade/order',
        ], params={'symbol': self.resolve_symbol(symbol), 'orderId': int(order_id)}, signed=True)
        return self._extract_single_order(payload)

    def get_open_orders(self, symbol: str, limit: int = 50) -> List[Dict[str, Any]]:
        payload = self._request('GET', [
            '/openApi/swap/v2/trade/openOrders',
            '/openApi/swap/v3/trade/openOrders',
        ], params={
            'symbol': self.resolve_symbol(symbol),
            'limit': max(1, min(int(limit or 50), 100)),
        }, signed=True)
        return self._extract_order_list(payload)

    def get_all_orders(self, symbol: str, limit: int = 50) -> Any:
        payload = self._request('GET', [
            '/openApi/swap/v2/trade/allOrders',
            '/openApi/swap/v3/trade/allOrders',
        ], params={
            'symbol': self.resolve_symbol(symbol),
            'limit': max(1, min(int(limit or 50), 100)),
        }, signed=True)
        return self._extract_order_list(payload)

    def get_positions(self, symbol: Optional[str] = None) -> List[Dict[str, Any]]:
        params = {}
        if symbol:
            params['symbol'] = self.resolve_symbol(symbol)
        payload = self._request('GET', [
            '/openApi/swap/v2/user/positions',
            '/openApi/swap/v3/user/positions',
        ], params=params, signed=True)
        positions = payload if isinstance(payload, list) else payload.get('list', [])
        return positions or []

    def get_position(self, symbol: str, position_id: Optional[str] = None) -> Dict[str, Any]:
        positions = self.get_positions(symbol)
        if position_id:
            for item in positions:
                if str(item.get('positionId') or item.get('positionID') or item.get('id') or '') == str(position_id):
                    return item
        return positions[0] if positions else {}

    @staticmethod
    def _extract_balance_rows(payload: Any) -> List[Dict[str, Any]]:
        if isinstance(payload, list):
            return payload
        if not isinstance(payload, dict):
            return []
        if isinstance(payload.get('list'), list):
            return payload.get('list') or []
        balance = payload.get('balance')
        if isinstance(balance, dict):
            return [balance]
        if isinstance(balance, list):
            return balance
        return []

    def get_balances(self) -> List[Dict[str, Any]]:
        for path in [
            '/openApi/swap/v2/user/balance',
            '/openApi/swap/v3/user/balance',
            '/openApi/contract/v1/balance',
        ]:
            try:
                payload = self._request('GET', [path], signed=True)
            except Exception:
                continue
            balances = self._extract_balance_rows(payload)
            if balances:
                return balances
        return []

    def get_account_balance(self, asset: str = 'USDT') -> Dict[str, Any]:
        normalized_asset = str(asset or 'USDT').upper()
        for item in self.get_balances():
            candidate_asset = str(item.get('asset') or item.get('currency') or '').upper()
            if candidate_asset == normalized_asset:
                return item
        return {}

    def close_position(self, symbol: str, position_id: str) -> Dict[str, Any]:
        params = {
            'symbol': self.resolve_symbol(symbol),
            'positionId': position_id,
        }
        return self._request('POST', [
            '/openApi/swap/v1/trade/closePosition',
            '/openApi/swap/v2/trade/closePosition',
        ], params=params, signed=True)
