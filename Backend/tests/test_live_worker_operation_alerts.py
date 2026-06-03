from services.live_worker_runtime import build_worker_operation_alerts
from services.live_worker_service import LiveWorkerService


def alert_codes(alerts):
    return {alert["code"] for alert in alerts}


def test_worker_alerts_detect_duplicate_processes():
    alerts = build_worker_operation_alerts(
        {"is_online": True, "pid": 100, "age_seconds": 1},
        [100, 200],
    )

    assert "DUPLICATE_WORKER_PROCESS" in alert_codes(alerts)
    assert alerts[0]["level"] == "danger"


def test_worker_alerts_detect_stale_process_with_offline_heartbeat():
    alerts = build_worker_operation_alerts(
        {"is_online": False, "pid": 100, "age_seconds": 90},
        [100],
    )

    assert "WORKER_PROCESS_WITH_STALE_HEARTBEAT" in alert_codes(alerts)


def test_worker_alerts_detect_pid_mismatch():
    alerts = build_worker_operation_alerts(
        {"is_online": True, "pid": 100, "age_seconds": 1},
        [200],
    )

    assert "HEARTBEAT_PID_NOT_RUNNING" in alert_codes(alerts)


def test_worker_process_pids_collapse_windows_venv_launcher_pair():
    processes = [
        {
            "ProcessId": 8660,
            "ParentProcessId": 6160,
            "ExecutablePath": r"C:\repo\.venv\Scripts\python.exe",
            "CommandLine": r"C:\repo\.venv\Scripts\python.exe worker_main.py",
        },
        {
            "ProcessId": 18228,
            "ParentProcessId": 8660,
            "ExecutablePath": r"C:\Python314\python.exe",
            "CommandLine": r"C:\repo\.venv\Scripts\python.exe worker_main.py",
        },
    ]

    assert LiveWorkerService._collapse_worker_launcher_pids(processes) == [18228]
