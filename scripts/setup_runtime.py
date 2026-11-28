"""First-run setup of the plugin-owned ComfyUI: checks, runtime build, resumable model download.

Called through `studio.py setup`. Without --yes it only reports the plan (what is missing, how much it
downloads, whether the disk can hold it) and changes nothing. With --yes it performs the missing steps.
Every step detects what is already done, so re-running after an interruption continues where it stopped.

Runtime layout under STUDIO/runtime:
    bootstrap/  tiny venv from the system python3, holds only `uv` (system python may be too old)
    tools/      python 3.13 venv with comfy-cli (the thing studio.py drives)
    venv/       python 3.13 venv with torch + ComfyUI requirements
    ComfyUI/    git clone pinned to the version in models.lock.json
Models go to STUDIO/models/<folder>/<file>.

Stdlib only; compatible with Python 3.9.
"""
from __future__ import annotations

import hashlib
import http.client
import platform
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from studio_env import (BOOTSTRAP, COMFY_CLI, COMFY_DIR, COMFY_VENV, MODELS, RUNTIME, STUDIO, TOOLS, UV, StudioError,
                        load_lock, note, ram_bytes)

MIN_RAM_BYTES = 24 * 1024**3
RUNTIME_BYTES_ESTIMATE = 4 * 1024**3  # measured about 1.7 GB for clone + venvs; margin for pip caches
HEADROOM_BYTES = 5 * 1024**3  # macOS also swaps to disk
PYTHON_VERSION = "3.13"
COMFYUI_REPO = "https://github.com/Comfy-Org/ComfyUI.git"
DOWNLOAD_ATTEMPTS = 5
SOCKET_TIMEOUT_S = 60
PROGRESS_EVERY_S = 10
CHUNK = 1 << 20


# ---------------------------------------------------------------- checks

def check_hardware() -> None:
    if platform.system() != "Darwin" or platform.machine() != "arm64":
        raise StudioError(f"This plugin supports Apple Silicon Macs only (found {platform.system()} {platform.machine()}).")
    ram = ram_bytes()
    if not ram or ram < MIN_RAM_BYTES:
        found = f"{ram / 1024**3:.0f} GB" if ram else "unknown memory"
        raise StudioError(f"This plugin needs a Mac with at least 24 GB of memory for the image model (found {found}).")


def check_tools() -> None:
    if not shutil.which("git"):
        raise StudioError("git is not installed. Install Apple's command line tools (run `xcode-select --install` and wait "
                          "for it to finish), then run setup again.")
    if sys.version_info < (3, 9):
        raise StudioError(f"python3 is too old ({platform.python_version()}); 3.9 or newer is needed to run setup. "
                          "Install a newer one (https://www.python.org/downloads/ or `brew install python`).")


# ---------------------------------------------------------------- state detection

def model_path(model: dict) -> Path:
    return MODELS / model["folder"] / model["file"]


def model_complete(model: dict) -> bool:
    path = model_path(model)
    return path.exists() and path.stat().st_size == model["bytes"]


def model_bytes_missing(model: dict) -> int:
    if model_complete(model):
        return 0
    part = Path(str(model_path(model)) + ".part")
    have = part.stat().st_size if part.exists() else 0
    return max(model["bytes"] - min(have, model["bytes"]), 0)


def run_quiet(cmd: list[str], **kwargs) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, **kwargs)


def clone_done(lock: dict) -> bool:
    if not (COMFY_DIR / "main.py").exists():
        return False
    head = run_quiet(["git", "-C", str(COMFY_DIR), "rev-parse", "HEAD"]).stdout.strip()
    return bool(head) and head.startswith(lock["comfyui"]["commit"])


def venv_done(lock: dict) -> bool:
    python = COMFY_VENV / "bin" / "python"
    if not python.exists():
        return False
    out = run_quiet([str(python), "-c", "import torch; print(torch.__version__)"]).stdout.strip()
    return out.split("+")[0] == lock["comfyui"]["torch"]


def tools_done() -> bool:
    return COMFY_CLI.exists() and UV.exists()


def build_plan(lock: dict) -> dict:
    steps = [
        {"step": "bootstrap_uv", "todo": not UV.exists()},
        {"step": "tools_env", "todo": not COMFY_CLI.exists()},
        {"step": "comfyui_clone", "todo": not clone_done(lock)},
        {"step": "comfyui_env", "todo": not venv_done(lock)},
    ]
    model_steps = [{"step": f"model:{m['file']}", "todo": not model_complete(m), "bytes_to_download": model_bytes_missing(m)}
                   for m in lock["models"]]
    runtime_todo = any(s["todo"] for s in steps)
    download_bytes = sum(s["bytes_to_download"] for s in model_steps)
    needed = download_bytes + (RUNTIME_BYTES_ESTIMATE if runtime_todo else 0)
    probe = STUDIO if STUDIO.exists() else Path.home()
    free = shutil.disk_usage(probe).free
    return {"steps": steps + model_steps, "download_gb": round(download_bytes / 1024**3, 1),
            "disk_needed_gb": round((needed + HEADROOM_BYTES) / 1024**3, 1), "disk_free_gb": round(free / 1024**3, 1),
            "disk_ok": free >= needed + HEADROOM_BYTES, "nothing_to_do": not any(s["todo"] for s in steps + model_steps)}


# ---------------------------------------------------------------- steps

def run_visible(cmd: list[str], **kwargs) -> None:
    """Run a long command with its output on stderr so the caller sees progress."""
    note("$ " + " ".join(str(part) for part in cmd))
    proc = subprocess.run(cmd, stdout=sys.stderr, stderr=sys.stderr, **kwargs)
    if proc.returncode != 0:
        raise StudioError(f"command failed (exit {proc.returncode}): {' '.join(str(part) for part in cmd)}")


def step_bootstrap_uv() -> None:
    note("step: bootstrap environment (installs uv from PyPI)")
    if not (BOOTSTRAP / "bin" / "python").exists():
        run_visible([sys.executable, "-m", "venv", str(BOOTSTRAP)])
    run_visible([str(BOOTSTRAP / "bin" / "python"), "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "uv"])


def step_tools_env(lock: dict) -> None:
    note(f"step: comfy-cli {lock['comfyui']['comfy_cli']} in a Python {PYTHON_VERSION} environment")
    run_visible([str(UV), "venv", "--python", PYTHON_VERSION, "--allow-existing", str(TOOLS)])
    run_visible([str(UV), "pip", "install", "--python", str(TOOLS / "bin" / "python"), f"comfy-cli=={lock['comfyui']['comfy_cli']}"])


def step_comfyui_clone(lock: dict) -> None:
    version = lock["comfyui"]["version"]
    note(f"step: ComfyUI {version} (git clone, pinned)")
    if COMFY_DIR.exists():
        raise StudioError(f"{COMFY_DIR} exists but is not ComfyUI {version} ({lock['comfyui']['commit']}). "
                          "Move or delete that folder, then run setup again.")
    run_visible(["git", "clone", "--depth", "1", "--branch", version, COMFYUI_REPO, str(COMFY_DIR)])
    head = run_quiet(["git", "-C", str(COMFY_DIR), "rev-parse", "HEAD"]).stdout.strip()
    if not head.startswith(lock["comfyui"]["commit"]):
        raise StudioError(f"cloned ComfyUI is at {head[:12]} but the lock expects {lock['comfyui']['commit']}; "
                          "the upstream tag may have moved. Not continuing.")


def step_comfyui_env(lock: dict) -> None:
    pins = lock["comfyui"]
    note(f"step: ComfyUI Python {PYTHON_VERSION} environment with torch {pins['torch']} (a few GB; takes several minutes)")
    run_visible([str(UV), "venv", "--python", PYTHON_VERSION, "--allow-existing", str(COMFY_VENV)])
    python = str(COMFY_VENV / "bin" / "python")
    run_visible([str(UV), "pip", "install", "--python", python,
                 f"torch=={pins['torch']}", f"torchvision=={pins['torchvision']}", f"torchaudio=={pins['torchaudio']}"])
    run_visible([str(UV), "pip", "install", "--python", python, "-r", str(COMFY_DIR / "requirements.txt")])


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(CHUNK * 16), b""):
            digest.update(chunk)
    return digest.hexdigest()


def stream_to_part(url: str, part: Path, total: int, label: str) -> None:
    """One download attempt: continue `part` with an HTTP Range request."""
    have = part.stat().st_size if part.exists() else 0
    request = urllib.request.Request(url, headers={"Range": f"bytes={have}-"} if have else {})
    with urllib.request.urlopen(request, timeout=SOCKET_TIMEOUT_S) as response:
        if have and response.status != 206:
            have = 0  # server ignored the range: start over
        mode = "ab" if have else "wb"
        last_report = time.monotonic()
        with open(part, mode) as out:
            while True:
                block = response.read(CHUNK)
                if not block:
                    break
                out.write(block)
                have += len(block)
                if time.monotonic() - last_report >= PROGRESS_EVERY_S:
                    note(f"  {label}: {have / 1024**3:.2f} of {total / 1024**3:.2f} GB ({100 * have // total}%)")
                    last_report = time.monotonic()


def download_model(model: dict) -> None:
    dest = model_path(model)
    part = Path(str(dest) + ".part")
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and dest.stat().st_size != model["bytes"]:
        dest.unlink()  # wrong-size file in our own models folder: replace it
    label = f"{model['folder']}/{model['file']}"
    note(f"step: download {label} ({model['bytes'] / 1024**3:.2f} GB, resumable)")
    for attempt in range(1, DOWNLOAD_ATTEMPTS + 1):
        if part.exists() and part.stat().st_size > model["bytes"]:
            part.unlink()
        if not part.exists() or part.stat().st_size < model["bytes"]:
            try:
                stream_to_part(model["url"], part, model["bytes"], label)
            except (OSError, http.client.HTTPException) as error:
                note(f"  interrupted ({error}); attempt {attempt} of {DOWNLOAD_ATTEMPTS}")
                if attempt == DOWNLOAD_ATTEMPTS:
                    raise StudioError(f"download of {label} keeps failing ({error}). Check the internet connection and run "
                                      "setup again; it resumes where it stopped.")
                time.sleep(min(30, 2 ** attempt))
                continue
        if part.stat().st_size == model["bytes"]:
            break
    note(f"  verifying {label} (sha256)")
    if sha256_file(part) != model["sha256"]:
        part.unlink()
        raise StudioError(f"{label} failed its checksum and was deleted. Run setup again to re-download it.")
    part.rename(dest)


# ---------------------------------------------------------------- entry point

def run_setup(yes: bool) -> dict:
    """Return a JSON-able report. Raises StudioError for refusals."""
    check_hardware()
    check_tools()
    lock = load_lock()
    plan = build_plan(lock)
    if not plan["disk_ok"]:
        raise StudioError(f"Not enough free disk space: setup needs about {plan['disk_needed_gb']} GB (including 5 GB headroom) "
                          f"and only {plan['disk_free_gb']} GB is free. Free some space and run setup again.")
    if plan["nothing_to_do"]:
        return {"ok": True, "applied": False, "already_set_up": True, "plan": plan}
    if not yes:
        return {"ok": True, "applied": False, "plan": plan,
                "next": "Tell the user what will be installed and downloaded, then re-run with --yes once they agree."}

    RUNTIME.mkdir(parents=True, exist_ok=True)
    todo = {s["step"] for s in plan["steps"] if s["todo"]}
    if "bootstrap_uv" in todo:
        step_bootstrap_uv()
    if "tools_env" in todo:
        step_tools_env(lock)
    if "comfyui_clone" in todo:
        step_comfyui_clone(lock)
    if "comfyui_env" in todo:
        step_comfyui_env(lock)
    for model in lock["models"]:
        if not model_complete(model):
            download_model(model)

    final = build_plan(lock)
    if not final["nothing_to_do"]:
        raise StudioError("setup finished but some parts still look incomplete: " + ", ".join(s["step"] for s in final["steps"] if s["todo"]))
    return {"ok": True, "applied": True, "plan": final}
