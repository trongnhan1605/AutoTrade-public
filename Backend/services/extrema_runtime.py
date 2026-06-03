import importlib.util
import os
import sys

from config import EXPANSION_RATIO


class ExtremaRuntimeSupport:
    def __init__(self, *, log_print=print):
        self.log_print = log_print

    @staticmethod
    def _load_utils_module():
        if 'utils_module' not in sys.modules:
            utils_file = os.path.join(os.path.dirname(__file__), '..', 'utils.py')
            spec = importlib.util.spec_from_file_location('utils_module', utils_file)
            utils_module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(utils_module)
            sys.modules['utils_module'] = utils_module
            return utils_module
        return sys.modules['utils_module']

    @staticmethod
    def _find_last_extrema_index(data):
        for idx in range(len(data) - 1, -1, -1):
            row = data[idx]
            if (
                row.get('IsPeak') == 1
                or row.get('IsBottom') == 1
                or row.get('IsSH') == 1
                or row.get('IsSL') == 1
            ):
                return idx
        return None

    def _log_new_extrema(self, label, indices, rows):
        for idx in indices:
            if idx < 0 or idx >= len(rows):
                continue
            row = rows[idx]
            self.log_print(
                f"[EXTREMA] {label} idx={idx} time={row.get('timestamp')} "
                f"H={row.get('High_price')} L={row.get('Low_price')} C={row.get('Close_price')}"
            )

    def update_extrema_for_provider(self, provider, intervals, job_capture, symbol='BTCUSDT', force=False):
        from DB import (
            get_chart_data as fetch_from_db,
            update_extrema_flags_incremental,
            get_last_extrema_times,
            get_latest_candle_time,
            parse_timestamp,
        )

        compute_extrema_incremental = self._load_utils_module().compute_extrema_incremental

        for interval in intervals:
            latest_time = get_latest_candle_time(provider, interval, symbol=symbol)
            last_times = get_last_extrema_times(provider, interval, symbol=symbol)
            last_flag_time = last_times.get('last_flag')

            needs_update = latest_time and (last_flag_time is None or latest_time > last_flag_time)
            if force:
                needs_update = True
            job_capture.add(f"[START] {provider} {interval} latest={latest_time} last_flag={last_flag_time}")
            self.log_print(
                f"[EXTREMA] provider={provider} symbol={symbol} interval={interval} latest={latest_time} "
                f"last_flag={last_flag_time} update={needs_update}"
            )
            if not needs_update:
                job_capture.add(f"[SKIP] {interval} (no new data)")
                continue

            start_from_time = None
            last_sh_time = last_times.get('last_sh')
            last_sl_time = last_times.get('last_sl')
            if last_sh_time and last_sl_time:
                start_from_time = max(last_sh_time, last_sl_time)
            elif last_sh_time:
                start_from_time = last_sh_time
            elif last_sl_time:
                start_from_time = last_sl_time

            full_data = fetch_from_db(symbol=symbol, interval=interval, provider=provider, start_date=start_from_time)
            if not full_data:
                job_capture.add(f"[WARN] No data {interval} {provider}")
                continue

            last_extrema_idx = self._find_last_extrema_index(full_data)
            job_capture.add(f"[EXTREMA] {provider} {interval} candles={len(full_data)} from_idx={last_extrema_idx or 0}")

            time_to_index = {}
            for idx, row in enumerate(full_data):
                ts = parse_timestamp(row.get('timestamp'))
                if ts:
                    time_to_index[ts] = idx

            last_indices = {
                'last_peak': time_to_index.get(last_times.get('last_peak')),
                'last_bottom': time_to_index.get(last_times.get('last_bottom')),
                'last_sh': time_to_index.get(last_times.get('last_sh')),
                'last_sl': time_to_index.get(last_times.get('last_sl')),
            }

            peaks_idx, bottoms_idx, sh_idx, sl_idx = compute_extrema_incremental(
                full_data,
                last_indices,
                expansion_ratio=EXPANSION_RATIO,
            )
            update_extrema_flags_incremental(full_data, peaks_idx, bottoms_idx, sh_idx, sl_idx, provider, interval, symbol=symbol)
            job_capture.add(f"[OK] Done {provider} {interval}")
            self._log_new_extrema('PEAK', peaks_idx, full_data)
            self._log_new_extrema('BOTTOM', bottoms_idx, full_data)
            self._log_new_extrema('SH', sh_idx, full_data)
            self._log_new_extrema('SL', sl_idx, full_data)
