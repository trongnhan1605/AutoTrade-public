"""
AutoTrade Configuration & Utilities
Helper functions and config setup
"""
import threading
from pathlib import Path
import os
from env_loader import load_autotrade_env

BACKEND_DIR = Path(__file__).resolve().parent

# Load root .env.dev for terminal development or root .env for live/Docker-like runs.
load_autotrade_env()

def _bool_env(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {'1', 'true', 'yes', 'on'}

# ==================== EXTREMA DETECTION CONFIG ====================
# Shared expansion ratio for Peak/Bottom/SH/SL range validation used by UI
# Update Extremas, chart overlays, and fetch-time extrema flag updates.
# Keep this aligned with the current SHSL live strategies.
EXPANSION_RATIO = 0.0
# When True, SH/SL are confirmed by break-of-swing only.
STRUCTURE_BREAK_ONLY = False
# ====================================================================

class StatusCapture:
    """Capture and manage fetch status messages"""
    def __init__(self, fetch_status=None):
        self.messages = []
        self.fetch_status = fetch_status
        self.last_message = None

    def _sync_logs(self):
        if not self.fetch_status:
            return
        with self.fetch_status['lock']:
            self.fetch_status['logs'] = list(self.messages)
    
    def add(self, msg):
        """Add log message"""
        if msg == self.last_message:
            return
        self.last_message = msg
        self.messages.append(msg)
        self._sync_logs()
        print(f"  [LOG] {msg}")
    
    def update_progress(self, pct):
        """Update progress percentage"""
        if self.fetch_status:
            with self.fetch_status['lock']:
                self.fetch_status['progress'] = int(pct)
        print(f"  [PROGRESS] {pct}%")
    
    def clear(self):
        """Clear all messages"""
        self.messages = []
        self.last_message = None
        self._sync_logs()

def create_fetch_status():
    """Create fetch status object"""
    return {
        'is_running': False,
        'progress': 0,
        'logs': [],
        'current_provider': None,
        'lock': threading.Lock()
    }

def get_backend_dir():
    """Get backend directory path"""
    return Path(__file__).parent

def get_frontend_dist_dir():
    """Get frontend dist directory path"""
    return Path(__file__).resolve().parents[1] / 'Frontend' / 'dist'

def get_cors_origins():
    """Get allowed CORS origins from environment"""
    raw_origins = os.getenv(
        'CORS_ORIGINS',
        'http://localhost:5173,http://localhost:5174,http://127.0.0.1:5173,http://127.0.0.1:5174,http://localhost:5000,http://127.0.0.1:5000'
    )
    origins = [origin.strip() for origin in raw_origins.split(',') if origin.strip()]
    return origins or ['http://localhost:5173', 'http://localhost:5174']

def _is_local_dev_origin(origin: str) -> bool:
    return origin.startswith(('http://localhost:', 'http://127.0.0.1:'))

def get_config():
    """Get configuration from environment"""
    debug = _bool_env('DEBUG', False)
    cors_origins = get_cors_origins()
    default_local_cookie = any(_is_local_dev_origin(origin) for origin in cors_origins)
    cookie_secure_default = False if default_local_cookie else not debug
    return {
        'PORT': int(os.getenv('PORT', 5000)),
        'HOST': os.getenv('HOST', '0.0.0.0'),
        'DEBUG': debug,
        'SECRET_KEY': os.getenv('SECRET_KEY', 'change-me'),
        'SESSION_COOKIE_SECURE': _bool_env('SESSION_COOKIE_SECURE', cookie_secure_default),
        'SESSION_COOKIE_SAMESITE': os.getenv('SESSION_COOKIE_SAMESITE', 'Lax' if default_local_cookie or debug else 'Strict'),
        'MAX_CONTENT_LENGTH': int(os.getenv('MAX_CONTENT_LENGTH', '1048576')),
        'CORS_ORIGINS': cors_origins,
        'DB_SERVER': os.getenv('DB_SERVER', '.'),
        'DB_NAME': os.getenv('DB_NAME', 'AutoTrade'),
        'DB_USER': os.getenv('DB_USER', ''),
        'DB_PASSWORD': os.getenv('DB_PASSWORD', ''),
        'BINGX_API_KEY': os.getenv('BINGX_API_KEY', ''),
        'BINGX_API_SECRET': os.getenv('BINGX_API_SECRET', ''),
        'BINANCE_API_KEY': os.getenv('BINANCE_API_KEY', ''),
        'BINANCE_API_SECRET': os.getenv('BINANCE_API_SECRET', ''),
        'ADMIN_USERNAME': os.getenv('ADMIN_USERNAME', 'trnhan1605'),
        'ADMIN_PASSWORD': os.getenv('ADMIN_PASSWORD', ''),
        'ADMIN_FULL_NAME': os.getenv('ADMIN_FULL_NAME', 'Trong Admin'),
    }

print("[OK] Configuration loaded")
