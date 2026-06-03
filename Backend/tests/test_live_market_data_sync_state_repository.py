from datetime import datetime

from repositories.market_data_sync_state_repository import MarketDataSyncStateRepository


class FakeDb:
    def __init__(self):
        self.writes = []
        self.query_result = []

    def execute_write(self, query, params=None):
        self.writes.append({"query": query, "params": params})
        return True

    def execute_query(self, query, params=None):
        self.last_query = {"query": query, "params": params}
        return self.query_result


def test_market_data_sync_state_repository_upserts_normalized_state():
    db = FakeDb()
    repo = MarketDataSyncStateRepository(db=db)

    repo.upsert_state(
        provider="BINGX",
        symbol="btcusdt",
        interval="15m",
        slot="2026-04-24T12:00:00",
        status="synced",
        rows=4,
        started_at=datetime(2026, 4, 24, 12, 0, 1),
        finished_at=datetime(2026, 4, 24, 12, 0, 2),
    )

    assert len(db.writes) == 2
    params = db.writes[-1]["params"]
    assert params[0] == "bingx"
    assert params[1] == "BTCUSDT"
    assert params[2] == "15m"
    assert params[4] == "SYNCED"
    assert params[5] == 4


def test_market_data_sync_state_repository_serializes_state_row():
    db = FakeDb()
    db.query_result = [{
        "provider": "bingx",
        "symbol": "BTCUSDT",
        "interval": "15m",
        "last_slot": "2026-04-24T12:00:00",
        "last_status": "SYNCED",
        "last_rows": 4,
        "last_error": None,
        "last_started_at": datetime(2026, 4, 24, 12, 0, 1),
        "last_finished_at": datetime(2026, 4, 24, 12, 0, 2),
        "updated_at": datetime(2026, 4, 24, 12, 0, 3),
    }]
    repo = MarketDataSyncStateRepository(db=db)

    state = repo.get_state(provider="bingx", symbol="BTCUSDT", interval="15m")

    assert state["last_status"] == "SYNCED"
    assert state["last_rows"] == 4
    assert state["last_started_at"] == "2026-04-24T12:00:01"
    assert db.last_query["params"] == ("bingx", "BTCUSDT", "15m")
