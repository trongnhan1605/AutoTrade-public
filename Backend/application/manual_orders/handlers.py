import os

from flask import jsonify, request


class ManualOrderRouteHandler:
    def __init__(
        self,
        *,
        safe_float,
        normalize_qty,
        place_binance_limit_order,
        sync_binance_orders_from_exchange,
    ):
        self.safe_float = safe_float
        self.normalize_qty = normalize_qty
        self.place_binance_limit_order = place_binance_limit_order
        self.sync_binance_orders_from_exchange = sync_binance_orders_from_exchange

    def place_manual_order(self):
        from DB import upsert_binance_futures_order
        from config import get_config

        body = request.get_json(silent=True) or {}
        provider = (body.get('provider') or 'binance').lower()
        symbol = (body.get('symbol') or 'BTCUSDT').upper()
        order_type = (body.get('type') or '').upper()
        volume_usdt = self.safe_float(body.get('volume'), 1000.0)
        entry1 = self.safe_float(body.get('entry1'))
        entry2 = self.safe_float(body.get('entry2'))
        stop_loss = self.safe_float(body.get('stl'))
        tp1 = self.safe_float(body.get('tp1'))
        tp2 = self.safe_float(body.get('tp2'))
        tp3 = self.safe_float(body.get('tp3'))

        if provider != 'binance':
            return jsonify({'error': 'Only binance is supported for manual placement'}), 400
        if order_type not in ('BUY', 'SELL'):
            return jsonify({'error': f'type must be BUY or SELL, got: {order_type}'}), 400
        if entry1 is None or stop_loss is None or tp1 is None:
            return jsonify({'error': f'Missing required: entry1={entry1}, stl={stop_loss}, tp1={tp1}'}), 400

        cfg = get_config()
        if not cfg.get('ENABLE_LEGACY_BINANCE_MANUAL_ORDERS'):
            return jsonify({
                'error': (
                    'Manual Binance placement is disabled by policy. '
                    'Live execution is BingX-only; set ENABLE_LEGACY_BINANCE_MANUAL_ORDERS=true only for legacy maintenance.'
                )
            }), 403

        api_key = cfg.get('BINANCE_API_KEY') or os.getenv('BINANCE_API_KEY', '')
        api_secret = cfg.get('BINANCE_API_SECRET') or os.getenv('BINANCE_API_SECRET', '')
        if not api_key or not api_secret:
            return jsonify({'error': 'Missing BINANCE_API_KEY or BINANCE_API_SECRET in environment'}), 400

        side = order_type
        position_side = 'LONG' if order_type == 'BUY' else 'SHORT'
        placed_orders = []
        failed_orders = []

        try:
            if entry2 is None:
                quantity1 = self.normalize_qty(volume_usdt / entry1, symbol)
                code1, data1 = self.place_binance_limit_order(
                    side, symbol, entry1, quantity1, api_key, api_secret, position_side
                )
                if code1 >= 400:
                    error_msg = data1.get('msg', str(data1)) if isinstance(data1, dict) else str(data1)
                    failed_orders.append({'entry': 1, 'error': error_msg})
                else:
                    placed_orders.append(data1)
            else:
                quantity1 = self.normalize_qty((volume_usdt / 2.0) / entry1, symbol)
                quantity2 = self.normalize_qty((volume_usdt / 2.0) / entry2, symbol)
                code1, data1 = self.place_binance_limit_order(
                    side, symbol, entry1, quantity1, api_key, api_secret, position_side
                )
                code2, data2 = self.place_binance_limit_order(
                    side, symbol, entry2, quantity2, api_key, api_secret, position_side
                )
                if code1 >= 400:
                    error_msg = data1.get('msg', str(data1)) if isinstance(data1, dict) else str(data1)
                    failed_orders.append({'entry': 1, 'error': error_msg})
                else:
                    placed_orders.append(data1)
                if code2 >= 400:
                    error_msg = data2.get('msg', str(data2)) if isinstance(data2, dict) else str(data2)
                    failed_orders.append({'entry': 2, 'error': error_msg})
                else:
                    placed_orders.append(data2)
        except Exception as exc:
            import traceback

            print(f"Exception during order placement: {exc}")
            traceback.print_exc()
            failed_orders.append({'entry': 'request', 'error': str(exc)})

        saved_count = 0
        for order_payload in placed_orders:
            if upsert_binance_futures_order(order_payload, source='MANUAL_PLACE'):
                saved_count += 1

        sync_result = self.sync_binance_orders_from_exchange(symbol=symbol, source='MANUAL_SYNC', limit=200)

        if not placed_orders and failed_orders:
            return jsonify({
                'status': 'PLACE_FAILED',
                'message': 'No order was placed successfully on Binance',
                'errors': failed_orders,
            }), 400

        return jsonify({
            'status': 'ok' if not failed_orders else 'partial',
            'message': 'Manual order processed and Binance orders synced to DB',
            'placed': len(placed_orders),
            'saved_from_place_response': saved_count,
            'sync_saved': sync_result.get('saved', 0) if sync_result.get('ok') else 0,
            'sync_error': None if sync_result.get('ok') else sync_result.get('error'),
            'errors': failed_orders,
            'manual_params': {
                'type': order_type,
                'volume': volume_usdt,
                'entry1': entry1,
                'entry2': entry2,
                'stl': stop_loss,
                'tp1': tp1,
                'tp2': tp2,
                'tp3': tp3,
            },
        }), 200

    def get_manual_orders(self):
        from DB import list_binance_futures_orders

        limit = request.args.get('limit', 100)
        symbol = request.args.get('symbol')
        exchange = request.args.get('exchange') or 'BINANCE'
        items = list_binance_futures_orders(limit=limit, symbol=symbol, exchange=exchange)
        return jsonify({'orders': items, 'count': len(items)})

    def refresh_manual_orders(self):
        body = request.get_json(silent=True) or {}
        symbol = (body.get('symbol') or 'BTCUSDT').upper()
        limit = body.get('limit', 200)
        sync_result = self.sync_binance_orders_from_exchange(symbol=symbol, source='MANUAL_REFRESH', limit=limit)
        if not sync_result.get('ok'):
            return jsonify({'status': 'error', 'error': sync_result.get('error')}), 400
        return jsonify({'status': 'ok', 'updated': sync_result.get('saved', 0), 'total': sync_result.get('total', 0)})
