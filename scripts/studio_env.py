"""Paths, ports and small helpers shared by studio.py and setup_runtime.py.

Stdlib only and compatible with Python 3.9 (the python3 that ships with macOS developer tools).

User data lives in STUDIO (default ~/ComfyStudio, override COMFY_STUDIO_HOME). The plugin folder itself
(ROOT) is read-only code and may be replaced on plugin updates, so nothing the user keeps and nothing
that must survive an update is stored there. The ComfyUI runtime lives in STUDIO/runtime.
"""
from __future__ import annotations

import json
import os
import platform
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STUDIO = Path(os.environ.get("COMFY_STUDIO_HOME", Path.home() / "ComfyStudio")).expanduser()
PROJECTS = STUDIO / "projects"
MODELS = STUDIO / "models"
RUNTIME = Path(os.environ.get("COMFY_RUNTIME", STUDIO / "runtime")).expanduser()
BOOTSTRAP = RUNTIME / "bootstrap"  # tiny venv from the system python; only holds `uv`
UV = BOOTSTRAP / "bin" / "uv"
TOOLS = RUNTIME / "tools"  # python 3.13 venv holding comfy-cli
COMFY_CLI = TOOLS / "bin" / "comfy"
COMFY_VENV = RUNTIME / "venv"  # python 3.13 venv holding torch + ComfyUI requirements
COMFY_DIR = RUNTIME / "ComfyUI"
LOCK_FILE = ROOT / "models.lock.json"

HOST = os.environ.get("COMFY_HOST", "127.0.0.1")


def _resolve_port() -> str:
    """COMFY_PORT wins; else the port comfy-server.sh chose when 8188 was busy; else 8188."""
    if os.environ.get("COMFY_PORT"):
        return os.environ["COMFY_PORT"]
    port_file = RUNTIME / "port"
    if port_file.exists() and port_file.read_text().strip().isdigit():
        return port_file.read_text().strip()
    return "8188"


PORT = _resolve_port()
BASE_URL = f"http://{HOST}:{PORT}"

EXIT_REFUSED, EXIT_NO_SERVER, EXIT_JOB_FAILED = 1, 3, 4


class StudioError(Exception):
    def __init__(self, message: str, code: int = EXIT_REFUSED):
        super().__init__(message)
        self.code = code


def note(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def load_json(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return None


DEFAULT_IDLE_MINUTES = 5.0


def idle_minutes() -> float:
    """Minutes without an image job after which the idle watchdog stops ComfyUI (0 = never).

    Precedence: env COMFY_IDLE_MINUTES, then "idle_minutes" in config.json, then the default.
    """
    raw = os.environ.get("COMFY_IDLE_MINUTES")
    if raw is None:
        raw = (load_json(STUDIO / "config.json") or {}).get("idle_minutes")
    try:
        return max(float(raw), 0.0) if raw is not None else DEFAULT_IDLE_MINUTES
    except (TypeError, ValueError):
        return DEFAULT_IDLE_MINUTES


def load_lock() -> dict:
    lock = load_json(LOCK_FILE)
    if not lock:
        raise StudioError(f"{LOCK_FILE} is missing or unreadable (it pins ComfyUI and the model files)")
    return lock


def sysctl(key: str) -> str:
    out = subprocess.run(["sysctl", "-n", key], capture_output=True, text=True)
    return out.stdout.strip()


def ram_bytes() -> int | None:
    value = sysctl("hw.memsize")
    return int(value) if value.isdigit() else None


def hardware() -> dict:
    ram = ram_bytes()
    return {"chip": sysctl("machdep.cpu.brand_string") or platform.processor(),
            "ram_gb": round(ram / 1024**3) if ram else None,
            "os": f"{platform.system()} {platform.mac_ver()[0]}"}
