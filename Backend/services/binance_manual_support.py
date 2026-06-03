import hashlib
import hmac
import os
import time

import requests


class BinanceManualOrderSupport:
    def __init__(self, *, get_config, ensure_orders_table, upsert_order, log_print=print):
        self.get_config = get_config
        self.ensure_orders_table = ensure_orders_table
        self.upsert_order = upsert_order
        self.log_print = log_print
        self.ensure_orders_table()

    @staticmethod
    def safe_float(value, default=None):
        try:
            if value is None or value == '':
                return default
            return float(value)
        except (TypeError, ValueError):
            return default

    @staticmethod
    def build_headers(api_key):
        return {
            'X-MBX-APIKEY': api_key,
            'Content-Type': 'application/x-www-form-urlencoded',
        }

    @staticmethod
    def sign_params(params, secret):
        query = '&'.join(f"{k}={params[k]}" for k in sorted(params.keys()))
        signature = hmac.new(secret.encode('utf-8'), query.encode('utf-8'), hashlib.sha256).hexdigest()
        return f"{query}&signature={signature}"

    def get_lot_step(self, symbol='BTCUSDT'):
        try:
            res = requests.get('https://fapi.binance.com/fapi/v1/exchangeInfo', timeout=10)
            if res.status_code != 200:
                return None
            payload = res.json()
            for item in payload.get('symbols', []):
                if item.get('symbol') != symbol:
                    continue
                for flt in item.get('filters', []):
                    if flt.get('filterType') == 'LOT_SIZE':
                        step_size = self.safe_float(flt.get('stepSize'), 0.001)
                        min_qty = self.safe_float(flt.get('minQty'), step_size)
                        return {'step_size': step_size, 'min_qty': min_qty}
            return None
        except Exception as exc:
            self.log_print(f"[ORDER] Failed to fetch exchangeInfo: {exc}")
            return None

    def normalize_qty(self, raw_qty, symbol='BTCUSDT'):
        lot = self.get_lot_step(symbol) or {'step_size': 0.001, 'min_qty': 0.001}
        step = lot['step_size'] if lot['step_size'] and lot['step_size'] > 0 else 0.001
        qty = max(lot['min_qty'], raw_qty)
        steps = int(qty / step)
        normalized = steps * step
        decimals = max(0, len(str(step).split('.')[-1].rstrip('0')))
        return round(normalized, decimals)

    def place_limit_order(self, side, symbol, price, quantity, api_key, api_secret, position_side=None):
        endpoint = 'https://fapi.binance.com/fapi/v1/order'
        params = {
            'symbol': symbol,
            'side': side,
            'type': 'LIMIT',
            'timeInForce': 'GTC',
            'price': f"{price:.2f}",
            'quantity': f"{quantity}",
            'recvWindow': 5000,
            'timestamp': int(time.time() * 1000),
        }
        if position_side:
            params['positionSide'] = position_side

        signed_query = self.sign_params(params, api_secret)
        headers = self.build_headers(api_key)
        response = requests.post(f"{endpoint}?{signed_query}", headers=headers, timeout=15)
        try:
            data = response.json()
        except Exception:
            data = {'raw': response.text}

        if response.status_code >= 400 and position_side and isinstance(data, dict):
            if 'position side' in str(data.get('msg', '')).lower():
                self.log_print("    [ORDER] positionSide failed, retrying without it...")
                params_retry = {
                    'symbol': symbol,
                    'side': side,
                    'type': 'LIMIT',
                    'timeInForce': 'GTC',
                    'price': f"{price:.2f}",
                    'quantity': f"{quantity}",
                    'recvWindow': 5000,
                    'timestamp': int(time.time() * 1000),
                }
                signed_query = self.sign_params(params_retry, api_secret)
                response = requests.post(f"{endpoint}?{signed_query}", headers=headers, timeout=15)
                try:
                    data = response.json()
                except Exception:
                    data = {'raw': response.text}
        return response.status_code, data

    def signed_get(self, path, params, api_key, api_secret):
        endpoint = f"https://fapi.binance.com{path}"
        signed_query = self.sign_params(params, api_secret)
        headers = self.build_headers(api_key)
        response = requests.get(f"{endpoint}?{signed_query}", headers=headers, timeout=15)
        try:
            data = response.json()
        except Exception:
            data = {'raw': response.text}
        return response.status_code, data

    def sync_orders_from_exchange(self, symbol='BTCUSDT', source='SYNC', limit=100):
        cfg = self.get_config()
        api_key = cfg.get('BINANCE_API_KEY') or os.getenv('BINANCE_API_KEY', '')
        api_secret = cfg.get('BINANCE_API_SECRET') or os.getenv('BINANCE_API_SECRET', '')
        if not api_key or not api_secret:
            return {'ok': False, 'error': 'Missing BINANCE_API_KEY or BINANCE_API_SECRET', 'saved': 0}

        params = {
            'symbol': symbol,
            'limit': max(1, min(1000, int(limit))),
            'recvWindow': 5000,
            'timestamp': int(time.time() * 1000),
        }

        status_code, payload = self.signed_get('/fapi/v1/allOrders', params, api_key, api_secret)
        if status_code >= 400:
            return {'ok': False, 'error': payload, 'saved': 0}

        saved = 0
        if isinstance(payload, list):
            for order in payload:
                if self.upsert_order(order, source=source):
                    saved += 1
        return {'ok': True, 'saved': saved, 'total': len(payload) if isinstance(payload, list) else 0}
