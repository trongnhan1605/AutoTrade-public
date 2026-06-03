from flask import jsonify, request

from utils.time_utils import format_hcm_iso, parse_hcm_input_datetime


class FetchRouteHandler:
    FETCH_TARGETS = {
        'binance': ('BTCUSDT', 'XAUUSDT'),
        'bingx': ('BTCUSDT', 'XAUUSDT'),
        'bitget': ('BTCUSDT', 'XAUUSDT'),
    }

    def __init__(
        self,
        *,
        backend_dir,
        jobs,
        job_queue,
        queue_cv,
        enqueue_fetch_job,
        serialize_job,
        get_default_status_payload,
        select_status_job_locked,
    ):
        self.backend_dir = backend_dir
        self.jobs = jobs
        self.job_queue = job_queue
        self.queue_cv = queue_cv
        self.enqueue_fetch_job = enqueue_fetch_job
        self.serialize_job = serialize_job
        self.get_default_status_payload = get_default_status_payload
        self.select_status_job_locked = select_status_job_locked

    @staticmethod
    def _parse_date(raw_value):
        return parse_hcm_input_datetime(raw_value)

    @staticmethod
    def _parse_intervals(raw_value):
        supported = ['5m', '15m', '1h', '4h', '1d', '1w', '1M']
        raw_text = str(raw_value or 'all').strip()
        if raw_text.lower() == 'all':
            return supported
        return [raw_text] if raw_text in supported else None

    def fetch_market_data(self):
        body = request.get_json(silent=True) or {}
        start_date = self._parse_date(body.get('start_date'))
        provider = str(body.get('provider') or 'binance').strip().lower()
        if provider == 'bitgate':
            provider = 'bitget'
        symbol = str(body.get('symbol') or 'BTCUSDT').strip().upper()
        intervals = self._parse_intervals(body.get('interval'))
        if provider not in {'binance', 'bingx', 'bitget', 'all'}:
            return jsonify({'error': f'Unsupported provider: {provider}'}), 400
        if intervals is None:
            return jsonify({'error': f"Unsupported interval: {body.get('interval')}"}), 400

        providers = list(self.FETCH_TARGETS) if provider == 'all' else [provider]
        jobs = []
        first_queue_position = None
        for target_provider in providers:
            supported_symbols = self.FETCH_TARGETS[target_provider]
            symbols = supported_symbols if symbol == 'ALL' else (symbol,)
            for target_symbol in symbols:
                if target_symbol not in supported_symbols:
                    return jsonify({'error': f'{target_symbol} fetch is not enabled for {target_provider}'}), 400
                job, queue_position = self.enqueue_fetch_job(
                    target_provider,
                    start_date,
                    intervals,
                    symbol=target_symbol,
                )
                if first_queue_position is None:
                    first_queue_position = queue_position
                jobs.append(job)

        if len(jobs) > 1:
            return jsonify({
                'message': f"Queued {len(jobs)} market fetch jobs",
                'status': 'queued',
                'jobs': [self.serialize_job(job) for job in jobs],
                'queue_position': first_queue_position,
            }), 202

        job = jobs[0]
        provider_label = {'bingx': 'BingX', 'bitget': 'Bitget'}.get(job['provider'], 'Binance')
        return jsonify({
            'message': f"{provider_label} {job.get('symbol')} fetch job queued at position {first_queue_position}",
            'status': 'queued',
            'job': self.serialize_job(job),
        }), 202

    def get_fetch_status(self):
        job_id = request.args.get('job_id')

        with self.queue_cv:
            if job_id:
                job = self.jobs.get(job_id)
                if not job:
                    return jsonify({'error': 'Job not found'}), 404
                queue_size = len(self.job_queue)
                payload = self.serialize_job(job)
            else:
                target = self.select_status_job_locked()
                queue_size = len(self.job_queue)
                payload = self.serialize_job(target) if target else None

        if not payload:
            return jsonify(self.get_default_status_payload())

        return jsonify({
            'is_running': payload['status'] in ('queued', 'running'),
            'progress': payload['progress'],
            'logs': payload['logs'],
            'current_provider': payload['provider'],
            'job_id': payload['job_id'],
            'job_status': payload['status'],
            'queue_size': queue_size,
            'error': payload.get('error'),
        })

    def get_fetch_job(self, job_id):
        with self.queue_cv:
            job = self.jobs.get(job_id)
            if not job:
                return jsonify({'error': 'Job not found'}), 404
            return jsonify(self.serialize_job(job))

    def get_latest_db_date(self):
        from DB import get_latest_candle_time_any

        provider = request.args.get('provider', 'binance')
        if str(provider).lower() == 'bitgate':
            provider = 'bitget'
        symbol = request.args.get('symbol', 'BTCUSDT')
        latest_time = get_latest_candle_time_any(provider, symbol=symbol)
        if latest_time:
            return jsonify({'last_date': format_hcm_iso(latest_time)})
        return jsonify({'last_date': None})

    def get_earliest_db_date(self):
        try:
            from DB import get_earliest_candle_time_any

            provider = request.args.get('provider', 'binance')
            if str(provider).lower() == 'bitgate':
                provider = 'bitget'
            symbol = request.args.get('symbol', 'BTCUSDT')
            print(f"[API] /api/earliest-db-date called with provider={provider} symbol={symbol}")

            earliest_time = get_earliest_candle_time_any(provider, symbol=symbol)
            print(f"[API] earliest_time result: {earliest_time} (type: {type(earliest_time)})")

            if earliest_time:
                response = jsonify({'first_date': format_hcm_iso(earliest_time)})
                print(f"[API] Returning: {response.get_json()}")
                return response

            response = jsonify({'first_date': None})
            print(f"[API] Returning: {response.get_json()}")
            return response
        except Exception as exc:
            print(f"[API] ERROR in get_earliest_db_date: {exc}")
            import traceback

            traceback.print_exc()
            return jsonify({'error': str(exc)}), 500
