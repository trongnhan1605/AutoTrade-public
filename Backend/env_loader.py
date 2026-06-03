"""Load AutoTrade environment files consistently for backend entrypoints."""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv


BACKEND_DIR = Path(__file__).resolve().parent
ROOT_DIR = BACKEND_DIR.parent


def load_autotrade_env() -> Path | None:
    """Load the first configured env file that exists.

    Precedence:
    1. AUTOTRADE_ENV_FILE, when explicitly set.
    2. root .env.dev for terminal development.
    3. root .env for local live/Docker-like runs.

    Docker Compose also injects root .env values as process environment, and
    python-dotenv does not override existing process values by default.
    """
    explicit = os.getenv("AUTOTRADE_ENV_FILE")
    candidates = []
    if explicit:
        explicit_path = Path(explicit)
        candidates.append(explicit_path if explicit_path.is_absolute() else explicit_path.resolve())
    candidates.extend([ROOT_DIR / ".env.dev", ROOT_DIR / ".env"])

    for path in candidates:
        if path.exists():
            load_dotenv(path)
            return path
    return None
