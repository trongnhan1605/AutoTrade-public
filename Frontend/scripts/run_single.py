#!/usr/bin/env python3
"""
AutoTrade unified local launcher.

Builds the frontend if needed, then starts the backend server that serves the
built frontend.
"""
import subprocess
import sys
from pathlib import Path


def run_command(cmd, cwd=None, description=""):
    print(f"\n{'=' * 70}")
    if description:
        print(f"  {description}")
    print(f"{'=' * 70}\n")

    try:
        result = subprocess.run(cmd, cwd=cwd, shell=True)
    except Exception as exc:
        print(f"\n[ERROR] Error running command: {exc}")
        return False

    if result.returncode != 0:
        print(f"\n[ERROR] Command failed: {cmd}")
        return False
    return True


def main():
    frontend_dir = Path(__file__).resolve().parents[1]
    repo_dir = frontend_dir.parent
    backend_dir = repo_dir / 'Backend'

    print("\n" + "=" * 70)
    print("  AUTOTRADE - UNIFIED LOCAL SERVER")
    print("=" * 70)
    print(f"\nFrontend Dir: {frontend_dir}")
    print(f"Backend Dir:  {backend_dir}")
    print("\nStructure:")
    print("  - Frontend/ (Vite React app)")
    print("  - Backend/ (Flask API and shared services)")
    print("  - Worker/ (live bot worker entry point)")

    print("\n[1/2] Building Frontend...")
    dist_dir = frontend_dir / 'dist'

    if not dist_dir.exists():
        build_command = 'npm.cmd run build' if sys.platform == 'win32' else 'npm run build'
        if not run_command(build_command, cwd=str(frontend_dir), description='Building frontend with Vite'):
            print("[ERROR] Failed to build frontend")
            return 1
        print("[OK] Frontend built successfully")
    else:
        print("[OK] Frontend already built (dist folder exists)")

    print("\n[2/2] Starting backend server...")
    print("  Starting: python main.py")
    print("  Running at: http://localhost:5000")

    if not run_command('python main.py', cwd=str(backend_dir), description='Starting backend server'):
        print("[ERROR] Failed to start server")
        return 1

    return 0


if __name__ == '__main__':
    raise SystemExit(main())
