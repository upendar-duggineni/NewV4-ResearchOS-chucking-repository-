"""Host API independently of the single ingestion worker."""
import os
import signal
import subprocess
import sys
import time
from dotenv import load_dotenv

def main():
    load_dotenv()
    if os.getenv("INGESTION_MODE") != "worker":
        raise SystemExit("Set INGESTION_MODE=worker")
    stopping = False
    def shutdown(signum, frame):
        nonlocal stopping
        stopping = True
    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    api = worker = None
    retry_at = 0
    try:
        api = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app",
                                "--host", "0.0.0.0", "--port", os.getenv("PORT", "8000")])
        while not stopping:
            if api.poll() is not None:
                raise SystemExit("API process exited; inspect logs")
            if worker is not None and worker.poll() is not None:
                print("Ingestion worker exited; API stays online. Retrying in 30 seconds.", flush=True)
                worker = None
                retry_at = time.monotonic() + 30
            if worker is None and time.monotonic() >= retry_at:
                try:
                    worker = subprocess.Popen([sys.executable, "-m", "scripts.ingestion_worker"])
                except OSError as exc:
                    print("Worker launch failed:", exc, flush=True)
                    retry_at = time.monotonic() + 30
            time.sleep(1)
    finally:
        for p in (worker, api):
            if p is not None and p.poll() is None:
                try:
                    p.terminate()
                except ProcessLookupError:
                    pass
        for p in (worker, api):
            if p is not None:
                try:
                    p.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait()

if __name__ == "__main__":
    main()
