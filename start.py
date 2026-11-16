#!/usr/bin/env python3
"""
Single-command launcher for Autonomous Farming Agents platform.
Starts both the FastAPI backend and Vite frontend concurrently.

Usage:
    python start.py
"""

import os
import signal
import subprocess
import sys
import time

# Ensure UTF-8 stdout encoding on Windows
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
BACKEND_DIR = os.path.join(ROOT_DIR, "backend")
FRONTEND_DIR = os.path.join(ROOT_DIR, "frontend")

# Locate virtual environment Python or fallback
VENV_PYTHON_WIN = os.path.join(BACKEND_DIR, ".venv", "Scripts", "python.exe")
VENV_PYTHON_UNIX = os.path.join(BACKEND_DIR, ".venv", "bin", "python")

if os.name == "nt" and os.path.isfile(VENV_PYTHON_WIN):
    PYTHON_EXE = VENV_PYTHON_WIN
elif os.path.isfile(VENV_PYTHON_UNIX):
    PYTHON_EXE = VENV_PYTHON_UNIX
else:
    PYTHON_EXE = sys.executable

NPM_EXE = "npm.cmd" if os.name == "nt" else "npm"


def main():
    print("=" * 70)
    print("Starting Autonomous Farming Agents Platform (Full-Stack)")
    print("=" * 70)
    print(f"Backend Python: {PYTHON_EXE}")
    print(f"Root Directory: {ROOT_DIR}")
    print("-" * 70)

    # 1. Start Backend FastAPI
    print("[1/2] Launching FastAPI Backend on http://localhost:8080 ...")
    backend_cmd = [
        PYTHON_EXE,
        "-m",
        "uvicorn",
        "app.main:app",
        "--reload",
        "--host",
        "0.0.0.0",
        "--port",
        "8080",
    ]
    backend_proc = subprocess.Popen(
        backend_cmd,
        cwd=BACKEND_DIR,
    )

    # Short pause to let backend initialize database checks
    time.sleep(2)

    # 2. Start Frontend Vite Dev Server
    print("[2/2] Launching Vite Frontend on http://localhost:3000 ...")
    frontend_cmd = [NPM_EXE, "run", "dev"]
    frontend_proc = subprocess.Popen(
        frontend_cmd,
        cwd=FRONTEND_DIR,
    )

    print("=" * 70)
    print("System successfully started and connected!")
    print("   * Interactive Frontend:        http://localhost:3000")
    print("   * Decision Console:            http://localhost:3000/irrigation/decision")
    print("   * Virtual Farm & Digital Twin: http://localhost:3000")
    print("   * Swagger API Documentation:   http://localhost:8080/docs")
    print("   * System Health Probe:         http://localhost:8080/api/v1/health")
    print("=" * 70)
    print("Press Ctrl+C to stop both servers simultaneously.\n")

    processes = [backend_proc, frontend_proc]

    def cleanup(signum=None, frame=None):
        print("\nShutting down backend and frontend servers...")
        for p in processes:
            try:
                if p.poll() is None:
                    if os.name == "nt":
                        subprocess.call(
                            ["taskkill", "/F", "/T", "/PID", str(p.pid)],
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                        )
                    else:
                        p.terminate()
            except Exception:
                pass
        print("All processes stopped cleanly. Goodbye!")
        sys.exit(0)

    signal.signal(signal.SIGINT, cleanup)
    signal.signal(signal.SIGTERM, cleanup)

    try:
        while True:
            # Check if any process exited prematurely
            if backend_proc.poll() is not None:
                print(f"Backend process exited with code {backend_proc.returncode}")
                cleanup()
            if frontend_proc.poll() is not None:
                print(f"Frontend process exited with code {frontend_proc.returncode}")
                cleanup()
            time.sleep(1)
    except KeyboardInterrupt:
        cleanup()


if __name__ == "__main__":
    main()
