#!/usr/bin/env python3
"""AutoTrade launcher wrapper."""
import subprocess
import sys
from pathlib import Path

def main():
    script = Path(__file__).parent / 'scripts' / 'run_single.py'
    return subprocess.call([sys.executable, str(script)])

if __name__ == '__main__':
    raise SystemExit(main())
