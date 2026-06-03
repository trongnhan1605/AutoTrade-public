from flask import jsonify, request


class BacktestRouteHandler:
    @staticmethod
    def _resolve_provider_mode(body):
        purpose = str(body.get('purpose') or body.get('run_purpose') or 'research_backtest').strip().lower()
        provider = str(body.get('provider') or '').strip().lower()

        if purpose in {'research', 'research_backtest', 'backtest'}:
            if provider and provider != 'binance':
                return None, None, (
                    "Research/backtest must use provider='binance'. "
                    "Use purpose='bingx_pnl_validation' when validating real PnL on BingX."
                )
            return 'research_backtest', 'binance', None

        if purpose in {'bingx_validation', 'bingx_pnl_validation', 'real_pnl_validation', 'pnl_validation'}:
            if provider and provider != 'bingx':
                return None, None, "BingX PnL validation must use provider='bingx'."
            return 'bingx_pnl_validation', 'bingx', None

        return None, None, (
            "Unsupported backtest purpose. Use 'research_backtest' for Binance "
            "or 'bingx_pnl_validation' for BingX real-PnL validation."
        )

    def run_backtest(self):
        import traceback
        from DB import get_chart_data as fetch_from_db, ensure_backtest_tables, save_backtest_run
        from backtesting.backtest import (
            STRATEGY_FVG_SH_SL_V01,
            STRATEGY_PBHL_V1,
            run_fvg_sh_sl_version_01_backtest,
            run_pbhl_version1_backtest,
        )
        from strategy_orb_mtf import STRATEGY_ORB_MTF_V1, run_orb_mtf_v1_backtest

        try:
            body = request.get_json(silent=True) or {}
            strategy = (body.get('strategy') or STRATEGY_PBHL_V1).strip()
            version_name = (body.get('version_name') or 'v1').strip()
            run_purpose, provider, provider_error = self._resolve_provider_mode(body)
            if provider_error:
                return jsonify({'error': provider_error}), 400
            symbol = (body.get('symbol') or 'BTCUSDT').upper()
            start_date = body.get('start_date') or '2020-01-01'
            end_date = body.get('end_date') or '2025-12-31'
            bias_interval = body.get('bias_interval') or '4h'
            signal_interval = body.get('signal_interval') or '15m'
            debug_logs = body.get('debug_logs', True)
            volume_per_order_usd = body.get('volume_per_order_usd', 1000)

            try:
                volume_per_order_usd = float(volume_per_order_usd)
            except (TypeError, ValueError):
                volume_per_order_usd = 1000.0
            if volume_per_order_usd <= 0:
                volume_per_order_usd = 1000.0

            supported_strategies = {STRATEGY_PBHL_V1, STRATEGY_FVG_SH_SL_V01, STRATEGY_ORB_MTF_V1}
            if strategy not in supported_strategies:
                return jsonify({'error': f'Unsupported strategy: {strategy}'}), 400

            data_4h = fetch_from_db(
                symbol=symbol,
                interval=bias_interval,
                start_date=start_date,
                end_date=end_date,
                provider=provider,
                include_flags=False,
            )
            data_15m = fetch_from_db(
                symbol=symbol,
                interval=signal_interval,
                start_date=start_date,
                end_date=end_date,
                provider=provider,
                include_flags=False,
            )

            if not data_4h or not data_15m:
                return jsonify({
                    'error': 'No chart data found for backtest range. Please fetch data first.',
                    'count_4h': len(data_4h or []),
                    'count_15m': len(data_15m or []),
                }), 404

            if strategy == STRATEGY_FVG_SH_SL_V01:
                result = run_fvg_sh_sl_version_01_backtest(
                    data_4h,
                    data_15m,
                    verbose=bool(debug_logs),
                    logger=lambda msg: print(msg),
                    order_notional_usd=volume_per_order_usd,
                )
            elif strategy == STRATEGY_ORB_MTF_V1:
                result = run_orb_mtf_v1_backtest(
                    data_4h,
                    data_15m,
                    verbose=bool(debug_logs),
                    logger=lambda msg: print(msg),
                    order_notional_usd=volume_per_order_usd,
                )
            else:
                result = run_pbhl_version1_backtest(
                    data_4h,
                    data_15m,
                    verbose=bool(debug_logs),
                    logger=lambda msg: print(msg),
                    order_notional_usd=volume_per_order_usd,
                )

            summary = result.get('summary', {})
            trades = result.get('trades', [])
            meta = result.get('meta', {})

            if not ensure_backtest_tables():
                return jsonify({'error': 'Cannot initialize backtest tables'}), 500

            params = {
                'strategy': strategy,
                'version_name': version_name,
                'provider': provider,
                'run_purpose': run_purpose,
                'symbol': symbol,
                'start_date': start_date,
                'end_date': end_date,
                'bias_interval': bias_interval,
                'signal_interval': signal_interval,
                'stop_buffer_usd': 5.0,
                'tp2_r_multiple': 4.0,
                'debug_logs': bool(debug_logs),
                'volume_per_order_usd': volume_per_order_usd,
            }

            run_id, save_error = save_backtest_run(
                strategy_name=strategy,
                version_name=version_name,
                provider=provider,
                symbol=symbol,
                start_date=start_date,
                end_date=end_date,
                bias_interval=bias_interval,
                signal_interval=signal_interval,
                summary=summary,
                meta=meta,
                params=params,
                trades=trades,
            )

            if not run_id:
                return jsonify({'error': f'Backtest completed but failed to save run: {save_error or "unknown"}'}), 500

            return jsonify({
                'status': 'ok',
                'run_id': run_id,
                'strategy': strategy,
                'version_name': version_name,
                'summary': summary,
                'meta': meta,
                'provider': provider,
                'run_purpose': run_purpose,
                'sample_trades': trades[:100],
            })
        except Exception as exc:
            print('[BACKTEST-API] ERROR in /api/backtest/run')
            print(f'[BACKTEST-API] message={exc}')
            print(traceback.format_exc())
            return jsonify({'error': f'Backtest crashed: {str(exc)}'}), 500

    def list_backtests(self):
        from DB import ensure_backtest_tables, list_backtest_runs

        limit = request.args.get('limit', 20)
        strategy = request.args.get('strategy')
        if not ensure_backtest_tables():
            return jsonify({'error': 'Cannot initialize backtest tables'}), 500

        items = list_backtest_runs(limit=limit, strategy_name=strategy)
        return jsonify({'count': len(items), 'runs': items})
