"""Run app and both contractual mocks without Docker."""
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.chdir(ROOT)
env = os.environ.copy()
env.setdefault("DATA_DIR", "data/official")
commands = [
    [sys.executable, "-m", "uvicorn", "mocks.ml_api:app", "--host", "127.0.0.1", "--port", "8101"],
    [sys.executable, "-m", "uvicorn", "mocks.toir_api:app", "--host", "127.0.0.1", "--port", "8102"],
    [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"],
]
processes = []
try:
    for command in commands:
        processes.append((command, subprocess.Popen(command, cwd=ROOT, env=env)))
    print("Digital Mechanic: http://127.0.0.1:8000", flush=True)
    print("Mock ML: http://127.0.0.1:8101/docs; Mock TOIR: http://127.0.0.1:8102/docs", flush=True)
    while True:
        time.sleep(1)
        for command, process in processes:
            if process.poll() is not None:
                raise RuntimeError(f"Service exited with code {process.returncode}: {command}")
except KeyboardInterrupt:
    pass
finally:
    for _, process in processes:
        if process.poll() is None:
            process.terminate()
    for _, process in processes:
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
