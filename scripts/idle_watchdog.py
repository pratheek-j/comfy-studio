#!/usr/bin/env python3
"""Idle watchdog: stops the plugin-owned ComfyUI when no image job has run for a while.

Started in the background by `comfy-server.sh start` (never run by hand, never touches ComfyUI Desktop).
Why: on Apple chips ComfyUI keeps the model weights (about 15 GB) in the Mac's shared memory after a job,
so an idle server still holds most of a 24 GB machine. Stopping the process is the only thing that gives
that memory back (offloading to "CPU" frees nothing on unified memory).

Rules, in order of importance:
  1. Never stop while a job is running or queued (checked again right before acting).
  2. Idle clock = last time the queue was non-empty, the last job's finish time, or the server start.
  3. If the server cannot be reached at all for UNREACHABLE_STOP_S, treat it as hung and stop it.
  4. Exit quietly when the server process is gone.

Usage: idle_watchdog.py <server pid> <path to comfy-server.sh>
Idle time: env COMFY_IDLE_MINUTES, else config.json "idle_minutes", else 5 (0 disables). See studio_env.idle_minutes.
The launcher (comfy-server.sh) writes the watchdog's pidfile; this script only removes it on exit.
Log: ~/ComfyStudio/logs/watchdog.log. Stdlib only; Python 3.9 compatible.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from studio_env import BASE_URL, RUNTIME, STUDIO, idle_minutes

POLL_SECONDS = 5
HTTP_TIMEOUT_S = 3
UNREACHABLE_STOP_S = 600
LOG_FILE = STUDIO / "logs" / "watchdog.log"
OWN_PIDFILE = RUNTIME / "watchdog.pid"
SERVER_MARKER = "ComfyUI/main.py"


def log(message: str) -> None:
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    with open(LOG_FILE, "a") as handle:
        handle.write(f"{stamp} {message}\n")


def server_alive(pid: int) -> bool:
    """True when pid is alive AND is ComfyUI's main.py (guards against pid reuse)."""
    out = subprocess.run(["ps", "-p", str(pid), "-o", "command="], capture_output=True, text=True).stdout
    return SERVER_MARKER in out


def fetch(path: str) -> dict:
    return json.load(urllib.request.urlopen(f"{BASE_URL}{path}", timeout=HTTP_TIMEOUT_S))


def queue_busy() -> bool | None:
    """True if a job is running or waiting, False if idle, None if the server did not answer."""
    try:
        queue = fetch("/queue")
    except (urllib.error.URLError, OSError, ValueError):
        return None
    return bool(queue.get("queue_running") or queue.get("queue_pending"))


def last_finish_time() -> float | None:
    """Wall-clock seconds of the newest timestamp ComfyUI recorded for its latest finished job."""
    try:
        history = fetch("/history?max_items=1")
    except (urllib.error.URLError, OSError, ValueError):
        return None
    stamps = []
    for entry in history.values():
        for message in entry.get("status", {}).get("messages", []):
            if len(message) == 2 and isinstance(message[1], dict) and isinstance(message[1].get("timestamp"), (int, float)):
                stamps.append(message[1]["timestamp"] / 1000)
    return max(stamps) if stamps else None


def stop_server(stop_script: str) -> None:
    # The flag tells `stop` not to kill this watchdog while it is still running the command.
    env = dict(os.environ, COMFY_WATCHDOG_CALLER="1")
    result = subprocess.run(["bash", stop_script, "stop"], env=env, capture_output=True, text=True)
    log(f"stop command exit {result.returncode}: {(result.stdout + result.stderr).strip()}")


def watch(server_pid: int, stop_script: str, idle_seconds: float) -> None:
    last_activity = time.time()
    unreachable_since: float | None = None
    while True:
        time.sleep(POLL_SECONDS)
        if not server_alive(server_pid):
            log("server process is gone; watchdog exits")
            return
        now = time.time()
        busy = queue_busy()
        if busy is None:
            unreachable_since = unreachable_since or now
            if now - unreachable_since >= UNREACHABLE_STOP_S:
                log(f"server did not answer for {UNREACHABLE_STOP_S} s; treating it as hung and stopping it")
                stop_server(stop_script)
                return
            continue
        unreachable_since = None
        if busy:
            last_activity = now
            continue
        finished = last_finish_time()
        if finished and finished > last_activity:
            last_activity = min(finished, now)
        if now - last_activity < idle_seconds:
            continue
        if queue_busy() is not False:  # a job may have been submitted just now
            continue
        log(f"no image job for {idle_seconds / 60:g} min; stopping ComfyUI to free memory")
        stop_server(stop_script)
        return


def main() -> int:
    server_pid, stop_script = int(sys.argv[1]), sys.argv[2]
    minutes = idle_minutes()
    if minutes <= 0:
        log("idle watchdog disabled (idle minutes is 0)")
        return 0
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))  # let `finally` clean up when `stop` ends us
    log(f"watching pid {server_pid} at {BASE_URL}; stops it after {minutes:g} idle min")
    try:
        watch(server_pid, stop_script, minutes * 60)
    finally:
        if OWN_PIDFILE.exists() and OWN_PIDFILE.read_text().strip() == str(os.getpid()):
            OWN_PIDFILE.unlink()
    return 0


if __name__ == "__main__":
    sys.exit(main())
