"""Process control for the managed live-bot worker."""
from __future__ import annotations

import os
import json
from pathlib import Path
import signal
import subprocess
import sys
import threading
from typing import Dict, List, Optional, Tuple

from services.live_worker_runtime import (
    LOG_PATH,
    build_worker_operation_alerts,
    build_worker_status_payload,
    read_worker_heartbeat,
    write_worker_heartbeat,
)


class LiveWorkerService:
    _start_lock = threading.Lock()

    def __init__(self):
        self.backend_dir = Path(__file__).resolve().parent.parent
        self.worker_dir = self.backend_dir.parent / 'Worker'
        self.process_control_enabled = str(os.getenv('ENABLE_DASHBOARD_WORKER_PROCESS_CONTROL', 'false')).lower() == 'true'

    def get_status(self) -> Dict:
        state = read_worker_heartbeat()
        status = build_worker_status_payload(state)
        process_pids = [] if not self.process_control_enabled else self._find_worker_process_pids()
        status['process_control_enabled'] = self.process_control_enabled
        status['managed_by'] = 'process' if self.process_control_enabled else 'docker-compose'
        status['process_pids'] = process_pids
        status['process_count'] = len(process_pids)
        pid = status.get('pid')
        if (
            self.process_control_enabled
            and pid
            and not self._is_pid_running(pid)
            and not status.get('is_online')
            and status.get('status') != 'offline'
        ):
            status['status'] = 'offline'
            status['note'] = 'Worker process is not running'
        status['operation_alerts'] = build_worker_operation_alerts(status, process_pids)
        return status

    def get_logs(self, limit: int = 120) -> Dict:
        try:
            normalized_limit = max(10, min(int(limit), 500))
        except (TypeError, ValueError):
            normalized_limit = 120

        lines: List[str] = []
        if LOG_PATH.exists():
            try:
                content = LOG_PATH.read_text(encoding='utf-8', errors='replace').splitlines()
                lines = content[-normalized_limit:]
            except Exception:
                lines = []

        return {
            'lines': lines,
            'count': len(lines),
            'limit': normalized_limit,
            'log_path': str(LOG_PATH),
        }

    def clear_logs(self) -> Dict:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        LOG_PATH.write_text('', encoding='utf-8')
        return {
            'lines': [],
            'count': 0,
            'limit': 120,
            'log_path': str(LOG_PATH),
        }

    def start_worker(self) -> Tuple[bool, str, Dict]:
        if not self.process_control_enabled:
            status = self.get_status()
            if status.get('is_online'):
                return True, 'Worker is already online and managed by Docker Compose', status
            return False, 'Worker process control is disabled in Docker; restart the worker container instead', status

        with self._start_lock:
            status = self.get_status()
            if status.get('is_online'):
                return True, 'Worker da online', status
            if status.get('status') == 'starting' and status.get('pid') and self._is_pid_running(status.get('pid')):
                return True, 'Worker dang khoi dong', status

            previous_state = read_worker_heartbeat()

            python_executable = sys.executable or 'python'
            command = [python_executable, 'worker_main.py']
            env = os.environ.copy()
            env['PYTHONPATH'] = str(self.backend_dir) + os.pathsep + env.get('PYTHONPATH', '')
            creationflags = 0
            if os.name == 'nt':
                creationflags = (
                    getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0)
                    | getattr(subprocess, 'DETACHED_PROCESS', 0)
                )

            LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
            log_handle = open(LOG_PATH, 'a', encoding='utf-8')
            try:
                process = subprocess.Popen(
                    command,
                    cwd=str(self.worker_dir),
                    env=env,
                    stdin=subprocess.DEVNULL,
                    stdout=log_handle,
                    stderr=log_handle,
                    creationflags=creationflags,
                    close_fds=True,
                )
            finally:
                log_handle.close()

            write_worker_heartbeat({
                'status': 'starting',
                'pid': process.pid,
                'started_at': previous_state.get('started_at'),
                'last_seen_at': previous_state.get('last_seen_at'),
                'scan_interval_seconds': previous_state.get('scan_interval_seconds'),
                'note': 'Worker process started by dashboard',
            })
            return True, 'Da gui lenh start worker', self.get_status()

    def stop_worker(self) -> Tuple[bool, str, Dict]:
        if not self.process_control_enabled:
            status = self.get_status()
            if status.get('is_online'):
                return True, 'Worker is managed by Docker Compose. Use docker compose stop worker to stop the container.', status
            return True, 'Worker is already offline or not reporting heartbeat', status

        status = self.get_status()
        pid = status.get('pid')
        stopped_pids = self._terminate_worker_processes(primary_pid=pid)
        if not stopped_pids and (not pid or not self._is_pid_running(pid)):
            next_status = write_worker_heartbeat({
                'status': 'offline',
                'pid': pid,
                'started_at': status.get('started_at'),
                'last_seen_at': status.get('last_seen_at'),
                'note': 'Worker is not running',
            })
            return True, 'Worker dang offline', build_worker_status_payload(next_status)

        next_status = write_worker_heartbeat({
            'status': 'offline',
            'pid': pid,
            'started_at': status.get('started_at'),
            'last_seen_at': status.get('last_seen_at'),
            'scan_interval_seconds': status.get('scan_interval_seconds'),
            'note': f"Worker stopped by dashboard; stopped_pids={','.join(str(item) for item in stopped_pids) or '-'}",
        })
        return True, 'Da stop worker', build_worker_status_payload(next_status)

    def _terminate_worker_processes(self, primary_pid: Optional[int] = None) -> List[int]:
        pids: List[int] = []
        try:
            if primary_pid and self._is_pid_running(primary_pid):
                pids.append(int(primary_pid))
        except (TypeError, ValueError):
            pass

        for pid in self._find_worker_process_pids(raw=True):
            if pid not in pids:
                pids.append(pid)

        for pid in pids:
            self._terminate_pid(pid)
        return pids

    @staticmethod
    def _collapse_worker_launcher_pids(processes: List[Dict]) -> List[int]:
        by_parent: Dict[int, List[Dict]] = {}
        by_pid: Dict[int, Dict] = {}
        for process in processes:
            try:
                pid = int(process.get('ProcessId'))
                parent_pid = int(process.get('ParentProcessId') or 0)
            except (TypeError, ValueError):
                continue
            normalized = {**process, 'ProcessId': pid, 'ParentProcessId': parent_pid}
            by_pid[pid] = normalized
            by_parent.setdefault(parent_pid, []).append(normalized)

        launcher_pids = set()
        for pid, process in by_pid.items():
            command_line = str(process.get('CommandLine') or '')
            executable_path = str(process.get('ExecutablePath') or '')
            for child in by_parent.get(pid, []):
                child_command_line = str(child.get('CommandLine') or '')
                child_executable_path = str(child.get('ExecutablePath') or '')
                if (
                    command_line == child_command_line
                    and 'worker_main.py' in command_line
                    and executable_path
                    and child_executable_path
                    and executable_path.lower() != child_executable_path.lower()
                ):
                    launcher_pids.add(pid)

        return [pid for pid in sorted(by_pid) if pid not in launcher_pids]

    def _find_worker_process_pids(self, *, raw: bool = False) -> List[int]:
        if os.name == 'nt':
            result = subprocess.run(
                [
                    'powershell',
                    '-NoProfile',
                    '-Command',
                    (
                        "Get-CimInstance Win32_Process | "
                        "Where-Object { $_.CommandLine -match 'worker_main\\.py' } | "
                        "Select-Object ProcessId,ParentProcessId,ExecutablePath,CommandLine | "
                        "ConvertTo-Json -Compress"
                    ),
                ],
                cwd=str(self.backend_dir),
                capture_output=True,
                text=True,
                check=False,
            )
            try:
                payload = json.loads(result.stdout or '[]')
                processes = payload if isinstance(payload, list) else ([payload] if isinstance(payload, dict) else [])
                if raw:
                    return sorted(
                        int(process.get('ProcessId'))
                        for process in processes
                        if process.get('ProcessId') is not None
                    )
                return self._collapse_worker_launcher_pids(processes)
            except Exception:
                pids: List[int] = []
                for line in (result.stdout or '').splitlines():
                    try:
                        pids.append(int(line.strip()))
                    except (TypeError, ValueError):
                        continue
                return pids

        try:
            result = subprocess.run(
                ['pgrep', '-f', 'worker_main.py'],
                cwd=str(self.backend_dir),
                capture_output=True,
                text=True,
                check=False,
            )
        except FileNotFoundError:
            return []
        pids = []
        for line in (result.stdout or '').splitlines():
            try:
                pids.append(int(line.strip()))
            except (TypeError, ValueError):
                continue
        return pids

    def _terminate_pid(self, pid: int) -> None:
        if os.name == 'nt':
            subprocess.run(
                ['taskkill', '/PID', str(pid), '/T', '/F'],
                cwd=str(self.backend_dir),
                capture_output=True,
                text=True,
                check=False,
            )
            return
        os.kill(int(pid), signal.SIGTERM)

    def _is_pid_running(self, pid: int) -> bool:
        try:
            numeric_pid = int(pid)
        except (TypeError, ValueError):
            return False

        if numeric_pid <= 0:
            return False

        if os.name == 'nt':
            result = subprocess.run(
                ['tasklist', '/FI', f'PID eq {numeric_pid}'],
                capture_output=True,
                text=True,
                check=False,
            )
            output = (result.stdout or '') + (result.stderr or '')
            return str(numeric_pid) in output and 'No tasks are running' not in output

        try:
            os.kill(numeric_pid, 0)
            return True
        except OSError:
            return False
