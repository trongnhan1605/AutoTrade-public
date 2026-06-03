"""Minimal Binance Futures client for managed live bots."""
from __future__ import annotations

from decimal import Decimal, ROUND_DOWN
import hashlib
import hmac
import time
from typing import Any, Dict, Optional

import requests


FINAL_ORDER_STATUSES = {'FILLED', 'CANCELED', 'CANCELLED', 'EXPIRED', 'REJECTED'}
OPEN_ORDER_STATUSES = {'NEW', 'PARTIALLY_FILLED', 'PENDING_CANCEL'}


class BinanceFuturesClient:
    def __init__(self, api_key: str, api_secret: str, testnet: bool = False):
        self.api_key = (api_key or '').strip()
        self.api_secret = (api_secret or '').strip()
        self.base_url = 'https://testnet.binancefuture.com' if testnet else 'https://fapi.binance.com'
        self.session = requests.Session()
        self.timeout = 15
        self._symbol_rules: Dict[str, Dict[str, float]] = {}

    def _headers(self) -> Dict[str, str]:
        return {
            'X-MBX-APIKEY': self.api_key,
            'Content-Type': 'application/x-www-form-urlencoded',
        }

    def _sign_params(self, params: Dict[str, Any]) -> str:
        query = '&'.join(f'{key}={params[key]}' for key in sorted(params.keys()))
        signature = hmac.new(
            self.api_secret.encode('utf-8'),
            query.encode('utf-8'),
            hashlib.sha256,
        ).hexdigest()
        return f'{query}&signature={signature}'

    def _request(self, method: str, path: str, params: Optional[Dict[str, Any]] = None, signed: bool = False) -> Any:
        if not self.api_key or not self.api_secret:
            raise RuntimeError('Missing Binance API credentials')

        params = dict(params or {})
        if signed:
            params.setdefault('recvWindow', 5000)
            params['timestamp'] = int(time.time() * 1000)
            query = self._sign_params(params)
            url = f'{self.base_url}{path}?{query}'
            response = self.session.request(method, url, headers=self._headers(), timeout=self.timeout)
        else:
            url = f'{self.base_url}{path}'
            response = self.session.request(method, url, params=params, timeout=self.timeout)

        payload = response.json() if response.text else {}
        if response.status_code >= 400:
            raise RuntimeError(payload.get('msg') if isinstance(payload, dict) else str(payload))
        return payload

    @staticmethod
    def _normalize_value(value: float, step: float) -> float:
        if step <= 0:
            return float(value)
        decimal_value = Decimal(str(value))
        decimal_step = Decimal(str(step))
        normalized = (decimal_value / decimal_step).to_integral_value(rounding=ROUND_DOWN) * decimal_step
        return float(normalized)

    def get_symbol_rules(self, symbol: str) -> Dict[str, float]:
        symbol = symbol.upper()
        if symbol in self._symbol_rules:
            return self._symbol_rules[symbol]

        payload = self._request('GET', '/fapi/v1/exchangeInfo', signed=False)
        for item in payload.get('symbols', []):
            if item.get('symbol') != symbol:
                continue
            result = {
                'step_size': 0.001,
                'min_qty': 0.001,
                'tick_size': 0.1,
            }
            for flt in item.get('filters', []):
                if flt.get('filterType') == 'LOT_SIZE':
                    result['step_size'] = float(flt.get('stepSize') or 0.001)
                    result['min_qty'] = float(flt.get('minQty') or 0.001)
                elif flt.get('filterType') == 'PRICE_FILTER':
                    result['tick_size'] = float(flt.get('tickSize') or 0.1)
            self._symbol_rules[symbol] = result
            return result
        raise RuntimeError(f'Cannot load exchange rules for {symbol}')

    def normalize_quantity(self, symbol: str, quantity: float) -> float:
        rules = self.get_symbol_rules(symbol)
        normalized = max(rules['min_qty'], quantity)
        return self._normalize_value(normalized, rules['step_size'])

    def normalize_price(self, symbol: str, price: float) -> float:
        rules = self.get_symbol_rules(symbol)
        return self._normalize_value(price, rules['tick_size'])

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
    ) -> Dict[str, Any]:
        symbol = symbol.upper()
        price = self.normalize_price(symbol, price)
        quantity = self.normalize_quantity(symbol, quantity)
        params = {
            'symbol': symbol,
            'side': side.upper(),
            'type': 'LIMIT',
            'timeInForce': 'GTC',
            'price': price,
            'quantity': quantity,
        }
        if client_order_id:
            params['newClientOrderId'] = client_order_id
        if position_side:
            params['positionSide'] = position_side

        try:
            return self._request('POST', '/fapi/v1/order', params=params, signed=True)
        except RuntimeError as exc:
            message = str(exc).lower()
            if position_side and 'position side' in message:
                params.pop('positionSide', None)
                return self._request('POST', '/fapi/v1/order', params=params, signed=True)
            raise

    def place_market_order(
        self,
        symbol: str,
        side: str,
        quantity: float,
        client_order_id: Optional[str] = None,
        position_side: Optional[str] = None,
        stop_loss_price: Optional[float] = None,
        take_profit_price: Optional[float] = None,
    ) -> Dict[str, Any]:
        symbol = symbol.upper()
        quantity = self.normalize_quantity(symbol, quantity)
        params = {
            'symbol': symbol,
            'side': side.upper(),
            'type': 'MARKET',
            'quantity': quantity,
        }
        if client_order_id:
            params['newClientOrderId'] = client_order_id
        if position_side:
            params['positionSide'] = position_side

        try:
            return self._request('POST', '/fapi/v1/order', params=params, signed=True)
        except RuntimeError as exc:
            message = str(exc).lower()
            if position_side and 'position side' in message:
                params.pop('positionSide', None)
                return self._request('POST', '/fapi/v1/order', params=params, signed=True)
            raise

    def place_protection_order(
        self,
        symbol: str,
        side: str,
        stop_price: float,
        order_type: str,
        client_order_id: Optional[str] = None,
        position_side: Optional[str] = None,
    ) -> Dict[str, Any]:
        symbol = symbol.upper()
        params = {
            'symbol': symbol,
            'side': side.upper(),
            'type': order_type,
            'stopPrice': self.normalize_price(symbol, stop_price),
            'closePosition': 'true',
            'workingType': 'MARK_PRICE',
            'priceProtect': 'true',
        }
        if client_order_id:
            params['newClientOrderId'] = client_order_id
        if position_side:
            params['positionSide'] = position_side

        try:
            return self._request('POST', '/fapi/v1/order', params=params, signed=True)
        except RuntimeError as exc:
            message = str(exc).lower()
            if position_side and 'position side' in message:
                params.pop('positionSide', None)
                return self._request('POST', '/fapi/v1/order', params=params, signed=True)
            raise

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
        return self.place_protection_order(
            symbol=symbol,
            side=side,
            stop_price=trigger_price,
            order_type=order_type,
            client_order_id=client_order_id,
            position_side=position_side,
        )

    def cancel_order(self, symbol: str, order_id: int) -> Dict[str, Any]:
        return self._request(
            'DELETE',
            '/fapi/v1/order',
            params={'symbol': symbol.upper(), 'orderId': int(order_id)},
            signed=True,
        )

    def get_order(self, symbol: str, order_id: int) -> Dict[str, Any]:
        return self._request(
            'GET',
            '/fapi/v1/order',
            params={'symbol': symbol.upper(), 'orderId': int(order_id)},
            signed=True,
        )

    def get_all_orders(self, symbol: str, limit: int = 50) -> Any:
        safe_limit = max(1, min(int(limit or 50), 100))
        return self._request(
            'GET',
            '/fapi/v1/allOrders',
            params={'symbol': symbol.upper(), 'limit': safe_limit},
            signed=True,
        )

    def get_open_orders(self, symbol: str, limit: int = 50) -> Any:
        return self._request(
            'GET',
            '/fapi/v1/openOrders',
            params={'symbol': symbol.upper()},
            signed=True,
        )

    def get_position(self, symbol: str) -> Dict[str, Any]:
        payload = self._request('GET', '/fapi/v2/positionRisk', params={'symbol': symbol.upper()}, signed=True)
        if isinstance(payload, list):
            for item in payload:
                if item.get('symbol') == symbol.upper():
                    enriched = dict(item)
                    enriched.setdefault('positionId', enriched.get('positionSide') or enriched.get('symbol'))
                    return enriched
        return {}

    def get_positions(self, symbol: Optional[str] = None) -> Any:
        params = {'symbol': symbol.upper()} if symbol else {}
        payload = self._request('GET', '/fapi/v2/positionRisk', params=params, signed=True)
        if not isinstance(payload, list):
            return []
        result = []
        for item in payload:
            enriched = dict(item)
            enriched.setdefault('positionId', enriched.get('positionSide') or enriched.get('symbol'))
            result.append(enriched)
        return result

    def get_account_balance(self, asset: str = 'USDT') -> Dict[str, Any]:
        payload = self._request('GET', '/fapi/v2/balance', signed=True)
        normalized_asset = str(asset or 'USDT').upper()
        if isinstance(payload, list):
            for item in payload:
                if str(item.get('asset') or '').upper() == normalized_asset:
                    return item
        return {}

    def close_position(self, symbol: str, position_id: str = '') -> Dict[str, Any]:
        position = self.get_position(symbol)
        qty = abs(float(position.get('positionAmt') or 0.0))
        if qty <= 0:
            return {'status': 'NO_POSITION', 'symbol': symbol.upper()}
        side = 'SELL' if float(position.get('positionAmt') or 0.0) > 0 else 'BUY'
        position_side = position.get('positionSide')
        return self.place_market_order(
            symbol=symbol,
            side=side,
            quantity=qty,
            position_side=position_side if position_side and position_side != 'BOTH' else None,
        )
