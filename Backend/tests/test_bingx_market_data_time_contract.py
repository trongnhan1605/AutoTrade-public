from datetime import datetime

from services.bingx_standard_futures_client import BingXStandardFuturesClient
from utils.time_utils import hcm_naive_to_utc_timestamp_ms


def test_bingx_klines_convert_api_utc_ms_to_hcm_naive(monkeypatch):
    client = BingXStandardFuturesClient(api_key='', api_secret='')

    monkeypatch.setattr(client, 'resolve_symbol', lambda symbol: 'BTC-USDT')

    def fake_request(method, paths, params=None, signed=False):
        assert params['startTime'] == hcm_naive_to_utc_timestamp_ms(datetime(2026, 5, 10, 11, 0))
        assert params['endTime'] == hcm_naive_to_utc_timestamp_ms(datetime(2026, 5, 10, 12, 0))
        return [
            {
                'time': hcm_naive_to_utc_timestamp_ms(datetime(2026, 5, 10, 11, 0)),
                'open': '100',
                'high': '110',
                'low': '95',
                'close': '105',
                'volume': '1.5',
            },
        ]

    monkeypatch.setattr(client, '_request', fake_request)

    rows = client.fetch_klines(
        symbol='BTCUSDT',
        interval='1h',
        start_ms=hcm_naive_to_utc_timestamp_ms(datetime(2026, 5, 10, 11, 0)),
        end_ms=hcm_naive_to_utc_timestamp_ms(datetime(2026, 5, 10, 12, 0)),
    )

    assert rows[0]['Open_time'] == datetime(2026, 5, 10, 11, 0)
    assert rows[0]['Close_time'] == datetime(2026, 5, 10, 12, 0)


def test_bingx_klines_skip_unclosed_candle(monkeypatch):
    client = BingXStandardFuturesClient(api_key='', api_secret='')
    monkeypatch.setattr(client, 'resolve_symbol', lambda symbol: 'BTC-USDT')

    def fake_request(method, paths, params=None, signed=False):
        return [
            {
                'time': hcm_naive_to_utc_timestamp_ms(datetime(2026, 5, 10, 11, 0)),
                'open': '100',
                'high': '110',
                'low': '95',
                'close': '105',
                'volume': '1.5',
            },
        ]

    monkeypatch.setattr(client, '_request', fake_request)

    rows = client.fetch_klines(
        symbol='BTCUSDT',
        interval='1h',
        start_ms=hcm_naive_to_utc_timestamp_ms(datetime(2026, 5, 10, 11, 0)),
        end_ms=hcm_naive_to_utc_timestamp_ms(datetime(2026, 5, 10, 11, 30)),
    )

    assert rows == []
