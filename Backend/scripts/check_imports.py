#!/usr/bin/env python3
from pathlib import Path
import sys

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

try:
    from flask import Flask
    print("1. Flask imported")
    from config import get_config, get_backend_dir, get_frontend_dist_dir, create_fetch_status, StatusCapture
    print("2. Config imported")
    from DB import drop_indicator_columns_all
    print("3. DB imported")
    from routes import init_routes
    print("4. Routes imported")
    print("\nAll imports successful!")
except Exception as e:
    print(f"Error: {e}", file=sys.stderr)
    import traceback
    traceback.print_exc()
