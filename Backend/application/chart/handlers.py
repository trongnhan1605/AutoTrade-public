import contextlib
import importlib.util
import io
import json
import os
import sys
from datetime import datetime

from flask import jsonify, request, session

from config import EXPANSION_RATIO


class ChartRouteHandler:
    def __init__(self, *, status_capture):
        self.status_capture = status_capture

    @staticmethod
    def _safe_int(value, default=None, minimum=None, maximum=None):
        try:
            parsed = int(value)
        except (TypeError, ValueError):
            return default
        if minimum is not None:
            parsed = max(minimum, parsed)
        if maximum is not None:
            parsed = min(maximum, parsed)
        return parsed

    @staticmethod
    def _normalize_provider(value):
        provider = str(value or 'binance').lower()
        return 'bitget' if provider == 'bitgate' else provider

    @staticmethod
    def _collect_extrema_indices(data):
        peaks_idx = []
        bottoms_idx = []
        sh_idx = []
        sl_idx = []
        for idx, row in enumerate(data):
            if row.get('IsPeak'):
                peaks_idx.append(idx)
            if row.get('IsBottom'):
                bottoms_idx.append(idx)
            if row.get('IsSH'):
                sh_idx.append(idx)
            if row.get('IsSL'):
                sl_idx.append(idx)
        return peaks_idx, bottoms_idx, sh_idx, sl_idx

    @staticmethod
    def _collect_extrema_indices_from_details(extrema_details):
        details = extrema_details or {}

        def collect(key):
            result = []
            for item in details.get(key) or []:
                try:
                    idx = int(item.get('idx'))
                except (AttributeError, TypeError, ValueError):
                    continue
                if idx >= 0:
                    result.append(idx)
            return result

        return collect('peaks'), collect('bottoms'), collect('sh'), collect('sl')

    @staticmethod
    def _log_new_extrema(label, indices, rows):
        for idx in indices:
            if idx < 0 or idx >= len(rows):
                continue
            row = rows[idx]
            print(
                f"[EXTREMA] {label} idx={idx} time={row.get('timestamp')} "
                f"H={row.get('High_price')} L={row.get('Low_price')} C={row.get('Close_price')}"
            )

    @staticmethod
    def _load_utils_module():
        if 'utils_module' not in sys.modules:
            utils_file = os.path.join(os.path.dirname(__file__), '..', '..', 'utils.py')
            utils_file = os.path.abspath(utils_file)
            spec = importlib.util.spec_from_file_location('utils_module', utils_file)
            utils_module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(utils_module)
            sys.modules['utils_module'] = utils_module
            return utils_module
        return sys.modules['utils_module']

    def update_extrema(self):
        from DB import get_chart_data as fetch_from_db, update_extrema_flags_full

        utils_module = self._load_utils_module()
        find_extrema_by_method = utils_module.find_extrema_by_method
        body = request.get_json(silent=True) or {}
        provider = self._normalize_provider(body.get('provider', 'binance'))
        symbol = body.get('symbol', 'BTCUSDT')
        interval = body.get('interval')
        start_date = body.get('start_date')
        end_date = body.get('end_date')
        extrema_method = str(body.get('extrema_method') or 'peak_bottom').strip().lower().replace('-', '_')
        fractal_lookback = self._safe_int(body.get('fractal_lookback'), default=2, minimum=1, maximum=20)
        zigzag_threshold_type = str(body.get('zigzag_threshold_type') or 'atr').strip().lower()
        if zigzag_threshold_type not in {'atr', 'percent'}:
            zigzag_threshold_type = 'atr'
        try:
            zigzag_atr_multiplier = float(body.get('zigzag_atr_multiplier', 0.8))
        except (TypeError, ValueError):
            zigzag_atr_multiplier = 0.8
        zigzag_atr_multiplier = max(0.01, min(20.0, zigzag_atr_multiplier))
        try:
            zigzag_percent = float(body.get('zigzag_percent', 0.5))
        except (TypeError, ValueError):
            zigzag_percent = 0.5
        zigzag_percent = max(0.01, min(20.0, zigzag_percent))

        if not interval:
            return jsonify({'error': 'interval is required'}), 400

        full_data = fetch_from_db(
            symbol=symbol,
            interval=interval,
            provider=provider,
            start_date=start_date,
            end_date=end_date,
        )
        if not full_data:
            return jsonify({'error': 'No data found for interval'}), 404

        self.status_capture.add(
            f"Range update extrema provider={provider} interval={interval} method={extrema_method} candles={len(full_data)}"
        )

        try:
            with contextlib.redirect_stdout(io.StringIO()):
                extrema_details = find_extrema_by_method(
                    full_data,
                    method=extrema_method,
                    expansion_ratio=EXPANSION_RATIO,
                    fractal_lookback=fractal_lookback,
                    zigzag_threshold_type=zigzag_threshold_type,
                    zigzag_atr_multiplier=zigzag_atr_multiplier,
                    zigzag_percent=zigzag_percent,
                )
        except ValueError as exc:
            return jsonify({'error': str(exc)}), 400
        peaks_idx = [item['idx'] for item in extrema_details['peaks']]
        bottoms_idx = [item['idx'] for item in extrema_details['bottoms']]
        sh_idx = [item['idx'] for item in extrema_details['sh']]
        sl_idx = [item['idx'] for item in extrema_details['sl']]
        update_extrema_flags_full(
            full_data,
            peaks_idx,
            bottoms_idx,
            sh_idx,
            sl_idx,
            provider,
            interval,
            start_date=start_date,
            end_date=end_date,
            symbol=symbol,
        )

        self._log_new_extrema('PEAK', peaks_idx, full_data)
        self._log_new_extrema('BOTTOM', bottoms_idx, full_data)
        self._log_new_extrema('SH', sh_idx, full_data)
        self._log_new_extrema('SL', sl_idx, full_data)

        return jsonify({
            'status': 'ok',
            'provider': provider,
            'symbol': symbol,
            'interval': interval,
            'extrema_method': extrema_method,
            'settings': {
                'fractal_lookback': fractal_lookback,
                'zigzag_threshold_type': zigzag_threshold_type,
                'zigzag_atr_multiplier': zigzag_atr_multiplier,
                'zigzag_percent': zigzag_percent,
            },
            'counts': {
                'peaks': len(peaks_idx),
                'bottoms': len(bottoms_idx),
                'sh': len(sh_idx),
                'sl': len(sl_idx),
            },
            'extrema': {
                'peaks': peaks_idx,
                'bottoms': bottoms_idx,
                'sh': sh_idx,
                'sl': sl_idx,
            },
            'extrema_details': extrema_details,
        })

    def get_chart_data(self):
        from DB import get_chart_data as fetch_from_db, parse_date_bound
        from services.market_indicator_service import MarketIndicatorService

        symbol = request.args.get('symbol', 'BTCUSDT')
        provider = self._normalize_provider(request.args.get('provider', 'binance'))
        interval = request.args.get('interval', '1h')
        start_date = request.args.get('start_date')
        end_date = request.args.get('end_date')
        limit = self._safe_int(request.args.get('limit'))
        include_indicators = str(request.args.get('include_indicators', '1')).lower() not in {'0', 'false', 'no'}

        data = fetch_from_db(
            symbol=symbol,
            interval=interval,
            start_date=start_date,
            end_date=end_date,
            limit=limit,
            provider=provider,
            include_flags=True,
        )

        if not data:
            return jsonify({
                'symbol': symbol,
                'interval': interval,
                'data': [],
                'indicators': [],
                'message': 'No data found in database',
            }), 200

        peaks_idx, bottoms_idx, sh_idx, sl_idx = self._collect_extrema_indices(data)
        indicators = []
        if include_indicators:
            try:
                indicators = MarketIndicatorService().get_or_compute_for_range(
                    provider=provider,
                    symbol=symbol,
                    interval=interval,
                    start_date=parse_date_bound(start_date),
                    end_date=parse_date_bound(end_date, end_of_day=True),
                    limit=limit,
                    expected_count=len(data),
                )
            except Exception as exc:
                print(f"[WARN] Failed to load chart indicators: {exc}")
                indicators = []
        extrema_source = 'stored_flags'
        extrema_details = None
        try:
            utils_module = self._load_utils_module()
            with contextlib.redirect_stdout(io.StringIO()):
                extrema_details = utils_module.find_extrema_streaming_detailed(
                    data,
                    expansion_ratio=EXPANSION_RATIO,
                )
            if not any((peaks_idx, bottoms_idx, sh_idx, sl_idx)):
                computed_peaks, computed_bottoms, computed_sh, computed_sl = self._collect_extrema_indices_from_details(
                    extrema_details
                )
                if any((computed_peaks, computed_bottoms, computed_sh, computed_sl)):
                    peaks_idx, bottoms_idx, sh_idx, sl_idx = (
                        computed_peaks,
                        computed_bottoms,
                        computed_sh,
                        computed_sl,
                    )
                    extrema_source = 'computed_fallback'
        except Exception:
            extrema_details = None
        return jsonify({
            'symbol': symbol,
            'interval': interval,
            'provider': provider,
            'count': len(data),
            'data': data,
            'indicators': indicators,
            'extrema': {
                'peaks': peaks_idx,
                'bottoms': bottoms_idx,
                'sh': sh_idx,
                'sl': sl_idx,
            },
            'extrema_source': extrema_source,
            'extrema_details': extrema_details,
        })

    def get_market_data_health(self):
        from DB import get_chart_data as fetch_from_db
        from repositories.market_data_sync_state_repository import MarketDataSyncStateRepository
        from services.market_data_health import MarketDataHealthService

        symbol = request.args.get('symbol', 'BTCUSDT')
        provider = self._normalize_provider(request.args.get('provider', 'bingx'))
        interval = request.args.get('interval', '1h')
        start_date = request.args.get('start_date')
        end_date = request.args.get('end_date')
        max_gap_samples = self._safe_int(request.args.get('max_gap_samples'), default=20, minimum=0, maximum=100)

        data = fetch_from_db(
            symbol=symbol,
            interval=interval,
            start_date=start_date,
            end_date=end_date,
            provider=provider,
            include_flags=False,
        )
        health = MarketDataHealthService().audit_rows(
            data,
            provider=provider,
            symbol=symbol,
            interval=interval,
            max_gap_samples=max_gap_samples,
        )
        sync_state = None
        sync_state_error = None
        try:
            sync_state = MarketDataSyncStateRepository().get_state(
                provider=provider,
                symbol=symbol,
                interval=interval,
            )
        except Exception as exc:
            sync_state_error = str(exc)
        return jsonify({
            'status': 'ok',
            'data': {
                'health': {
                    **health,
                    'sync_state': sync_state,
                    'sync_state_error': sync_state_error,
                },
            },
        })

    def get_market_data_overview(self):
        from DB import connect_to_sql_server

        provider = request.args.get('provider')
        symbol = request.args.get('symbol')
        market_type = request.args.get('market_type') or 'perpetual'
        interval = request.args.get('interval')

        where = ['1 = 1']
        params = []
        if provider:
            where.append('[provider] = ?')
            params.append(self._normalize_provider(provider))
        if symbol:
            where.append('[symbol] = ?')
            params.append(str(symbol).upper())
        if market_type:
            where.append('[market_type] = ?')
            params.append(str(market_type))
        if interval:
            where.append('[interval] = ?')
            params.append(str(interval))

        conn = connect_to_sql_server()
        if conn is None:
            return jsonify({'status': 'error', 'error': 'Cannot connect to database'}), 500

        cursor = None
        try:
            cursor = conn.cursor()
            cursor.execute(f"""
                ;WITH ordered AS (
                    SELECT
                        [provider],
                        [symbol],
                        [market_type],
                        [interval],
                        [open_time],
                        LEAD([open_time]) OVER (
                            PARTITION BY [provider], [symbol], [market_type], [interval]
                            ORDER BY [open_time]
                        ) AS [next_open_time]
                    FROM [dbo].[MARKET_CANDLES]
                    WHERE {' AND '.join(where)}
                ),
                grouped AS (
                    SELECT
                        [provider],
                        [symbol],
                        [market_type],
                        [interval],
                        COUNT_BIG(1) AS [candle_count],
                        MIN([open_time]) AS [first_open_time],
                        MAX([open_time]) AS [last_open_time],
                        SUM(CASE
                            WHEN [next_open_time] IS NULL THEN 0
                            WHEN [interval] = '5m'
                             AND DATEDIFF_BIG(MINUTE, [open_time], [next_open_time]) > 5 THEN 1
                            WHEN [interval] = '15m'
                             AND DATEDIFF_BIG(MINUTE, [open_time], [next_open_time]) > 15 THEN 1
                            WHEN [interval] = '1h'
                             AND DATEDIFF_BIG(MINUTE, [open_time], [next_open_time]) > 60 THEN 1
                            WHEN [interval] = '4h'
                             AND DATEDIFF_BIG(MINUTE, [open_time], [next_open_time]) > 240 THEN 1
                            WHEN [interval] = '1d'
                             AND DATEDIFF_BIG(MINUTE, [open_time], [next_open_time]) > 1440 THEN 1
                            WHEN [interval] = '1w'
                             AND DATEDIFF_BIG(MINUTE, [open_time], [next_open_time]) > 10080 THEN 1
                            WHEN [interval] = '1M'
                             AND DATEDIFF(MONTH, [open_time], [next_open_time]) > 1 THEN 1
                            ELSE 0
                        END) AS [gap_count]
                    FROM ordered
                    GROUP BY [provider], [symbol], [market_type], [interval]
                )
                SELECT
                    [provider],
                    [symbol],
                    [market_type],
                    [interval],
                    [candle_count],
                    [first_open_time],
                    [last_open_time],
                    [gap_count]
                FROM grouped
                ORDER BY
                    [provider],
                    [symbol],
                    CASE [interval]
                        WHEN '5m' THEN 1
                        WHEN '15m' THEN 2
                        WHEN '1h' THEN 3
                        WHEN '4h' THEN 4
                        WHEN '1d' THEN 5
                        WHEN '1w' THEN 6
                        WHEN '1M' THEN 7
                        ELSE 99
                    END
            """, params)
            rows = cursor.fetchall()
        finally:
            if cursor is not None:
                cursor.close()
            conn.close()

        def iso(value):
            return value.isoformat() if value is not None else None

        data = [
            {
                'provider': row[0],
                'symbol': row[1],
                'market_type': row[2],
                'interval': row[3],
                'candle_count': int(row[4] or 0),
                'first_open_time': iso(row[5]),
                'last_open_time': iso(row[6]),
                'gap_count': int(row[7] or 0),
            }
            for row in rows
        ]
        return jsonify({'status': 'ok', 'data': data})

    def get_chart_drawings(self):
        from repositories.chart_drawing_repository import ChartDrawingRepository

        auth_user = session.get('auth_user') or {}
        user_id = auth_user.get('user_id') or auth_user.get('username') or 'default'
        provider = self._normalize_provider(request.args.get('provider', 'binance'))
        symbol = str(request.args.get('symbol', 'BTCUSDT')).upper()
        interval = request.args.get('interval', '1h')
        drawings = ChartDrawingRepository().list_for_scope(
            user_id=user_id,
            provider=provider,
            symbol=symbol,
            interval=interval,
        )
        return jsonify({'status': 'ok', 'data': {'drawings': drawings}})

    def save_chart_drawings(self):
        from repositories.chart_drawing_repository import ChartDrawingRepository

        auth_user = session.get('auth_user') or {}
        user_id = auth_user.get('user_id') or auth_user.get('username') or 'default'
        body = request.get_json(silent=True) or {}
        provider = self._normalize_provider(body.get('provider', 'binance'))
        symbol = str(body.get('symbol', 'BTCUSDT')).upper()
        interval = body.get('interval', '1h')
        drawings = body.get('drawings') or []
        if not isinstance(drawings, list):
            return jsonify({'status': 'error', 'error': 'drawings must be a list'}), 400
        saved = ChartDrawingRepository().replace_scope(
            user_id=user_id,
            provider=provider,
            symbol=symbol,
            interval=interval,
            drawings=drawings,
        )
        return jsonify({'status': 'ok', 'data': {'drawings': saved, 'count': len(saved)}})

    def delete_chart_drawing(self, drawing_id: str):
        from repositories.chart_drawing_repository import ChartDrawingRepository

        auth_user = session.get('auth_user') or {}
        user_id = auth_user.get('user_id') or auth_user.get('username') or 'default'
        ChartDrawingRepository().delete_one(user_id=user_id, drawing_id=drawing_id)
        return jsonify({'status': 'ok', 'data': {'drawing_id': drawing_id}})

    def backfill_market_data_gap(self):
        from scripts.backfill_binance_5m_gaps import GapWindow, backfill_gap, interval_delta

        body = request.get_json(silent=True) or {}
        provider = self._normalize_provider(body.get('provider') or 'binance')
        symbol = str(body.get('symbol') or 'BTCUSDT').upper()
        interval = str(body.get('interval') or '5m')
        after = body.get('after')
        before = body.get('before')
        missing_count = self._safe_int(body.get('missing_count'), default=0, minimum=0)

        if provider != 'binance' or symbol != 'BTCUSDT':
            return jsonify({'status': 'error', 'error': 'Backfill hiện chỉ hỗ trợ Binance BTCUSDT'}), 400
        if interval not in {'5m', '15m'}:
            return jsonify({'status': 'error', 'error': 'Backfill gap hiện chỉ hỗ trợ interval 5m/15m'}), 400
        try:
            after_dt = datetime.fromisoformat(str(after).replace('Z', ''))
            before_dt = datetime.fromisoformat(str(before).replace('Z', ''))
        except (TypeError, ValueError):
            return jsonify({'status': 'error', 'error': 'after/before không hợp lệ'}), 400

        step = interval_delta(interval)
        start = after_dt + step
        end = before_dt
        if start >= end:
            return jsonify({'status': 'error', 'error': 'Gap window không có nến thiếu để backfill'}), 400

        expected_missing = int((end - start) / step)
        gap = GapWindow(
            index=1,
            start=start,
            end=end,
            missing_candles=missing_count or expected_missing,
            kind='ui_gap',
        )
        try:
            result = backfill_gap(interval, gap, 1, 1)
        except Exception as exc:
            return jsonify({'status': 'error', 'error': str(exc)}), 500

        return jsonify({
            'status': 'ok',
            'data': {
                'result': result,
            },
        })

    def detect_fvg(self):
        from DB import get_chart_data as fetch_from_db
        from utils import detect_fvg as detect_fvg_util

        body = request.get_json(silent=True) or {}
        symbol = body.get('symbol', 'BTCUSDT')
        provider = self._normalize_provider(body.get('provider', 'binance'))
        interval = body.get('interval', '1h')
        start_date = body.get('start_date')
        end_date = body.get('end_date')
        limit = self._safe_int(body.get('limit'))
        lookback_bars = body.get('lookback_bars', 5)

        data = fetch_from_db(
            symbol=symbol,
            interval=interval,
            start_date=start_date,
            end_date=end_date,
            limit=limit,
            provider=provider,
            include_flags=True,
        )
        if not data:
            return jsonify({'error': 'No data found'}), 404

        peaks_idx, bottoms_idx, sh_idx, sl_idx = self._collect_extrema_indices(data)
        peaks_like = sorted(set(peaks_idx) | set(sh_idx))
        bottoms_like = sorted(set(bottoms_idx) | set(sl_idx))
        fvg_result = detect_fvg_util(data, peaks_like, bottoms_like, lookback_bars=lookback_bars)

        return jsonify({
            'status': 'ok',
            'interval': interval,
            'provider': provider,
            'lookback_bars': lookback_bars,
            'bullish_fvg': fvg_result['bullish_fvg'],
            'bearish_fvg': fvg_result['bearish_fvg'],
            'total_candles': len(data),
        })

    def detect_triangles(self):
        import traceback
        from DB import get_chart_data as fetch_from_db
        from utils import detect_triangles as detect_triangles_util

        try:
            payload = request.get_json(silent=True) or {} if request.method == 'POST' else request.args
            symbol = payload.get('symbol', 'BTCUSDT')
            provider = self._normalize_provider(payload.get('provider', 'binance'))
            interval = payload.get('interval', '1h')
            start_date = payload.get('start_date')
            end_date = payload.get('end_date')
            limit = self._safe_int(payload.get('limit'))
            min_span = self._safe_int(payload.get('min_span', 8), default=8, minimum=6)
            max_patterns = self._safe_int(payload.get('max_patterns', 10), default=10, minimum=1, maximum=50)
            allow_overlap = str(payload.get('allow_overlap', 'false')).lower() in ('1', 'true', 'yes', 'on')

            data = fetch_from_db(
                symbol=symbol,
                interval=interval,
                start_date=start_date,
                end_date=end_date,
                limit=limit,
                provider=provider,
                include_flags=True,
            )
            if not data:
                return jsonify({'error': 'No data found'}), 404

            peaks_idx, bottoms_idx, _, _ = self._collect_extrema_indices(data)
            patterns = detect_triangles_util(
                data,
                peaks_idx=peaks_idx,
                bottoms_idx=bottoms_idx,
                min_span=min_span,
                max_patterns=max_patterns,
                allow_overlap=allow_overlap,
            )
            return jsonify({
                'status': 'ok',
                'symbol': symbol,
                'provider': provider,
                'interval': interval,
                'range': {'start_date': start_date, 'end_date': end_date, 'limit': limit},
                'settings': {
                    'min_span': min_span,
                    'max_patterns': max_patterns,
                    'allow_overlap': allow_overlap,
                },
                'summary': {
                    'candles': len(data),
                    'peaks': len(peaks_idx),
                    'bottoms': len(bottoms_idx),
                    'triangles': len(patterns),
                    'type_counts': {
                        'symmetrical': sum(1 for pattern in patterns if pattern.get('triangle_type') == 'symmetrical'),
                        'ascending': sum(1 for pattern in patterns if pattern.get('triangle_type') == 'ascending'),
                        'descending': sum(1 for pattern in patterns if pattern.get('triangle_type') == 'descending'),
                    },
                    'breakout_counts': {
                        'up': sum(1 for pattern in patterns if (pattern.get('breakout') or {}).get('direction') == 'up'),
                        'down': sum(1 for pattern in patterns if (pattern.get('breakout') or {}).get('direction') == 'down'),
                        'none': sum(1 for pattern in patterns if (pattern.get('breakout') or {}).get('direction') == 'none'),
                    },
                },
                'patterns': patterns,
            })
        except Exception as exc:
            return jsonify({'error': str(exc), 'traceback': traceback.format_exc()}), 500

    def get_strategy_report(self):
        file_name = (request.args.get('file') or '').strip()
        if not file_name:
            return jsonify({'error': 'file is required'}), 400

        safe_name = os.path.basename(file_name)
        if safe_name != file_name:
            return jsonify({'error': 'invalid file name'}), 400
        if not safe_name.lower().endswith('.json'):
            return jsonify({'error': 'only .json reports are supported'}), 400

        strategies_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', 'strategies'))
        candidate_paths = [
            os.path.join(strategies_dir, safe_name),
            os.path.join(strategies_dir, 'reports', safe_name),
            os.path.join(strategies_dir, 'archive', 'reports', safe_name),
        ]
        report_path = next((path for path in candidate_paths if os.path.isfile(path)), None)
        if report_path is None:
            return jsonify({'error': 'report file not found'}), 404

        try:
            with open(report_path, 'r', encoding='utf-8') as handle:
                payload = json.load(handle)
        except Exception as exc:
            return jsonify({'error': f'failed to load report: {exc}'}), 500

        return jsonify({'status': 'ok', 'file': safe_name, 'report': payload})

    def detect_streaming_triangles(self):
        import traceback
        from DB import get_chart_data as fetch_from_db
        from strategies.triangle_macd_end_15m_shsl import detect_streaming_triangles as detect_streaming_triangles_util

        try:
            payload = request.get_json(silent=True) or {} if request.method == 'POST' else request.args
            symbol = payload.get('symbol', 'BTCUSDT')
            provider = self._normalize_provider(payload.get('provider', 'binance'))
            interval = payload.get('interval', '1h')
            start_date = payload.get('start_date')
            end_date = payload.get('end_date')
            limit = self._safe_int(payload.get('limit'))

            data = fetch_from_db(
                symbol=symbol,
                interval=interval,
                start_date=start_date,
                end_date=end_date,
                limit=limit,
                provider=provider,
                include_flags=True,
            )
            if not data:
                return jsonify({'error': 'No data found'}), 404

            detection_result = detect_streaming_triangles_util(data)
            return jsonify({
                'status': 'ok',
                'symbol': symbol,
                'provider': provider,
                'interval': interval,
                'range': {'start_date': start_date, 'end_date': end_date, 'limit': limit},
                'settings': {
                    'mode': 'stream_shsl_all_filtered',
                    'limit': limit,
                    'candidate_body_ratio_min': detection_result.get('summary', {}).get('candidate_body_ratio_min'),
                },
                'summary': detection_result.get('summary', {}),
                'extrema': detection_result.get('extrema', {'peaks': [], 'bottoms': [], 'sh': [], 'sl': []}),
                'patterns': detection_result.get('patterns', []),
            })
        except Exception as exc:
            traceback.print_exc()
            return jsonify({'error': str(exc)}), 500
