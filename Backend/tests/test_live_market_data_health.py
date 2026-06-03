from services.market_data_health import MarketDataHealthService, interval_to_timedelta, parse_candle_timestamp


def test_market_data_health_detects_missing_candles_and_duplicates():
    rows = [
        {"timestamp": "2026-04-24T07:00:00"},
        {"timestamp": "2026-04-24T07:15:00"},
        {"timestamp": "2026-04-24T07:15:00"},
        {"timestamp": "2026-04-24T08:00:00"},
    ]

    result = MarketDataHealthService().audit_rows(
        rows,
        provider="bingx",
        symbol="BTCUSDT",
        interval="15m",
    )

    assert result["status"] == "GAP"
    assert result["count"] == 3
    assert result["duplicate_count"] == 1
    assert result["expected_count"] == 5
    assert result["missing_count"] == 2
    assert result["gaps"] == [
        {
            "after": "2026-04-24T07:15:00",
            "before": "2026-04-24T08:00:00",
            "missing_count": 2,
        }
    ]


def test_market_data_health_reports_ok_for_contiguous_rows():
    rows = [
        {"timestamp": "2026-04-24T07:00:00"},
        {"timestamp": "2026-04-24T08:00:00"},
        {"timestamp": "2026-04-24T09:00:00"},
    ]

    result = MarketDataHealthService().audit_rows(
        rows,
        provider="binance",
        symbol="BTCUSDT",
        interval="1h",
    )

    assert result["status"] == "OK"
    assert result["expected_count"] == 3
    assert result["missing_count"] == 0
    assert result["gaps"] == []


def test_market_data_health_handles_no_data_and_month_interval():
    no_data = MarketDataHealthService().audit_rows(
        [],
        provider="bingx",
        symbol="BTCUSDT",
        interval="4h",
    )
    monthly = MarketDataHealthService().audit_rows(
        [{"timestamp": "2026-04-01T07:00:00"}],
        provider="bingx",
        symbol="BTCUSDT",
        interval="1M",
    )

    assert no_data["status"] == "NO_DATA"
    assert monthly["status"] == "UNSUPPORTED_INTERVAL"
    assert interval_to_timedelta("1M") is None
    assert parse_candle_timestamp("bad timestamp") is None
