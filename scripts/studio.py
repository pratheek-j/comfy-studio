#!/usr/bin/env python3
"""Studio helper for the plugin-owned ComfyUI: layout, naming, metadata, limits, runs.

Everything the user keeps lives under ~/ComfyStudio (override: COMFY_STUDIO_HOME):

    models/                                  model weights (shared, one copy)
    projects/<project>/images/<YYYY-MM-DD>/  generated images + one .json sidecar each
    projects/<project>/inputs/               reference images (hardlinked, never duplicated)
    catalog.jsonl                            one line per image, across all projects
    limits.json                              measured limits of this machine (benchmark)
    config.json, logs/

Subcommands: setup, init, doctor, check, generate, edit, adopt, benchmark. Results go to stdout as JSON,
human notes to stderr. Exit codes: 0 ok, 1 refused/usage, 3 ComfyUI not running, 4 job failed.
Stdlib only; compatible with Python 3.9 (the python3 shipped with macOS developer tools).
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import random
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import unicodedata
import urllib.error
import urllib.request
import zlib
from dataclasses import dataclass
from pathlib import Path

from setup_runtime import run_setup
from studio_env import (BASE_URL, COMFY_CLI, EXIT_JOB_FAILED, EXIT_NO_SERVER, EXIT_REFUSED, HOST, LOCK_FILE, PORT,
                        PROJECTS, ROOT, RUNTIME, STUDIO, StudioError, hardware, idle_minutes, load_json, note)

SERVER_SH = ROOT / "scripts" / "comfy-server.sh"
STUDIO_PY = ROOT / "scripts" / "studio.py"

WORKFLOW_FILES = {
    "t2i": ROOT / "workflows" / "flux2_klein_distilled_t2i.json",
    "edit": ROOT / "workflows" / "flux2_klein_edit_4b_distilled.json",
}
SLOTS = {
    "t2i": {"prompt": "76.value", "seed": "77.noise_seed", "width": "77.value", "height": "77.value_1",
            "batch": "77/66.batch_size", "prefix": "78.filename_prefix"},
    "edit": {"prompt": "75.text", "seed": "75.noise_seed", "image": "76.image", "prefix": "9.filename_prefix"},
}
KIND_LABEL = {"t2i": "text_to_image", "edit": "image_edit"}

SIZE_STEP = 16  # FLUX.2 latents need sizes divisible by 16
COMFORT_RATIO = 0.92  # comfortable = peak footprint (incl. GPU memory) under this share of RAM ...
COMFORT_SWAP_MB = 2048  # ... and the run grew swap by no more than this
MIN_FREE_BYTES = 5 * 1024**3  # below this: stop (macOS also writes swap to disk)
WARN_FREE_BYTES = 15 * 1024**3
SLUG_MAX = 40
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
CATALOG_PROMPT_CHARS = 200

# ---------------------------------------------------------------- small helpers

def slugify(text: str, max_len: int = SLUG_MAX) -> str:
    """Lowercase ascii words joined by '-', cut on a word boundary. Never empty, never path-like."""
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    words = re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-")
    if len(words) > max_len:
        words = words[:max_len].rsplit("-", 1)[0] or words[:max_len]
    return words.strip("-") or "image"


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 24), b""):
            digest.update(chunk)
    return digest.hexdigest()


def now_iso() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def round_size(value: int) -> int:
    return max(SIZE_STEP, round(value / SIZE_STEP) * SIZE_STEP)


def swap_used_mb() -> float | None:
    out = subprocess.run(["sysctl", "-n", "vm.swapusage"], capture_output=True, text=True).stdout
    found = re.search(r"used = ([\d.]+)M", out)
    return float(found.group(1)) if found else None


# ---------------------------------------------------------------- PNG metadata

def read_png(path: Path) -> tuple[int, int, dict]:
    """Return (width, height, tEXt chunks) without third-party libraries."""
    data = path.read_bytes()
    if not data.startswith(PNG_MAGIC):
        raise StudioError(f"{path} is not a PNG")
    width, height = struct.unpack(">II", data[16:24])
    texts: dict[str, str] = {}
    pos = len(PNG_MAGIC)
    while pos + 8 <= len(data):
        length, kind = struct.unpack(">I4s", data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + length]
        if kind == b"tEXt" and b"\x00" in body:
            key, _, value = body.partition(b"\x00")
            texts[key.decode("latin-1")] = value.decode("utf-8", "replace")
        elif kind == b"iTXt" and b"\x00" in body:
            key, _, rest = body.partition(b"\x00")
            flag, method = rest[0], rest[1]
            text = rest[2:].split(b"\x00", 2)[-1]
            texts[key.decode("latin-1")] = (zlib.decompress(text) if flag and method == 0 else text).decode("utf-8", "replace")
        elif kind == b"IEND":
            break
        pos += 12 + length
    return width, height, texts


def params_from_prompt(prompt_json: str | None) -> dict:
    """Pull the settings that matter out of the API-format prompt that ComfyUI embeds in a PNG."""
    found: dict = {}
    if not prompt_json:
        return found
    try:
        nodes = json.loads(prompt_json)
    except json.JSONDecodeError:
        return found
    for node in nodes.values():
        kind, inputs = node.get("class_type"), node.get("inputs", {})
        if kind == "RandomNoise":
            found["seed"] = inputs.get("noise_seed")
        elif kind == "Flux2Scheduler":
            found["steps"] = inputs.get("steps")
        elif kind == "CFGGuider":
            found["cfg"] = inputs.get("cfg")
        elif kind == "KSamplerSelect":
            found["sampler"] = inputs.get("sampler_name")
        elif kind == "UNETLoader":
            found["unet"] = inputs.get("unet_name")
        elif kind == "CLIPLoader":
            found["text_encoder"] = inputs.get("clip_name")
        elif kind == "VAELoader":
            found["vae"] = inputs.get("vae_name")
        elif kind in ("PrimitiveStringMultiline", "CLIPTextEncode"):
            text = inputs.get("value") if kind == "PrimitiveStringMultiline" else inputs.get("text")
            if isinstance(text, str) and text.strip():
                found.setdefault("prompt", text)
    return found


# ---------------------------------------------------------------- layout, config, limits

def ensure_layout() -> None:
    for sub in ("models", "projects", "workflows/custom", "logs"):
        (STUDIO / sub).mkdir(parents=True, exist_ok=True)
    config = STUDIO / "config.json"
    if not config.exists():
        config.write_text(json.dumps({"schema": 1, "created": now_iso(), "default_project": "default",
                                      "naming": "<date>_<slug>_s<seed>_<WxH>_<counter>.png"}, indent=2))


def disk_check(force: bool) -> None:
    free = shutil.disk_usage(STUDIO).free
    if free < MIN_FREE_BYTES and not force:
        raise StudioError(f"only {free / 1024**3:.1f} GB free on the disk holding {STUDIO}; need at least "
                          f"{MIN_FREE_BYTES / 1024**3:.0f} GB (macOS also swaps to disk). Free some space, or --force.")
    if free < WARN_FREE_BYTES:
        note(f"warning: {free / 1024**3:.1f} GB free on the disk holding {STUDIO}")


def assess(kind: str, width: int, height: int, count: int, batch: int, force: bool) -> dict:
    """Compare the ask with measured limits. Raises StudioError when it exceeds what was tested."""
    limits = load_json(STUDIO / "limits.json")
    verdict = {"kind": kind, "width": width, "height": height, "count": count, "batch": batch,
               "limits_known": bool(limits), "notes": [], "estimated_seconds": None}
    if width % SIZE_STEP or height % SIZE_STEP:
        raise StudioError(f"size {width}x{height} must be divisible by {SIZE_STEP}")
    if not limits:
        verdict["notes"].append(f"no limits.json yet (run: {STUDIO_PY} benchmark); sizes above ~1 megapixel are unmeasured")
        return verdict
    policy = limits["policy"]
    refusals = []
    if kind == "t2i":
        if width * height > policy["max_ok_pixels"]:
            refusals.append(f"{width}x{height} is bigger than the largest size that ran comfortably on this Mac ({policy['max_ok_size']}); bigger sizes may use heavy swap or crash ComfyUI.")
        if batch > policy["max_ok_batch"]:
            refusals.append(f"batch {batch} is more than the largest batch that ran comfortably ({policy['max_ok_batch']} at 1024x1024).")
        reference = min((m for m in limits["t2i"] if m["comfortable"] and m["batch"] == 1 and m["width"] * m["height"] >= width * height),
                        key=lambda m: m["width"] * m["height"], default=None)
        if reference:
            verdict["estimated_seconds"] = round(reference["seconds"] * (width * height) / (reference["width"] * reference["height"]) * batch * count)
    else:
        verdict["estimated_seconds"] = round(limits["edit"]["seconds"] * count) if limits.get("edit") else None
        verdict["notes"].append("edit input is rescaled to about 1 megapixel by the workflow")
        peak = (limits.get("edit") or {}).get("peak_footprint_gb")
        ram = (limits.get("hardware") or {}).get("ram_gb")
        if peak and ram and peak > COMFORT_RATIO * ram:
            verdict["notes"].append(f"edits peaked at {peak} GB of {ram} GB in the benchmark (memory-tight): ask the user to close heavy apps for best speed")
    if refusals and not force:
        raise StudioError(" ".join(refusals) + " Use a smaller ask, or pass --force to try anyway (it may swap heavily or crash ComfyUI).")
    verdict["notes"].extend(refusals)
    return verdict


# ---------------------------------------------------------------- talking to comfy-cli / ComfyUI

def server_up() -> bool:
    try:
        urllib.request.urlopen(f"{BASE_URL}/system_stats", timeout=2).read()
        return True
    except (urllib.error.URLError, OSError):
        return False


def require_server() -> None:
    if not server_up():
        raise StudioError(f"ComfyUI is not running at {BASE_URL} (it stops itself after {idle_minutes():g} idle minutes to free memory). "
                          f"Start it: {SERVER_SH} start", EXIT_NO_SERVER)
    if not COMFY_CLI.exists():
        raise StudioError(f"{COMFY_CLI} missing: the plugin is not set up yet. Run: python3 {STUDIO_PY} setup", EXIT_REFUSED)


def comfy_json(*args: str) -> dict:
    proc = subprocess.run([str(COMFY_CLI), "--skip-prompt", *args], capture_output=True, text=True)
    for line in reversed(proc.stdout.strip().splitlines()):
        if line.strip().startswith("{"):
            try:
                return json.loads(line)
            except json.JSONDecodeError:
                continue
    raise StudioError(f"comfy {' '.join(args[:2])} gave no JSON (exit {proc.returncode}): {proc.stderr[-300:]}", EXIT_JOB_FAILED)


def http_json(path: str) -> dict:
    return json.load(urllib.request.urlopen(f"{BASE_URL}{path}", timeout=10))


def server_pid() -> int | None:
    pidfile = RUNTIME / "comfyui.pid"
    return int(pidfile.read_text()) if pidfile.exists() and pidfile.read_text().strip().isdigit() else None


def build_workflow(kind: str, slots: dict[str, object]) -> Path:
    handle, name = tempfile.mkstemp(prefix=f"studio_{kind}_", suffix=".json")
    os.close(handle)
    shutil.copyfile(WORKFLOW_FILES[kind], name)
    pairs = [f"{SLOTS[kind][key]}={value}" for key, value in slots.items()]
    result = comfy_json("workflow", "set-slot", name, *pairs, "--in-place")
    if not result.get("ok"):
        raise StudioError(f"could not set workflow slots: {result.get('error')}", EXIT_JOB_FAILED)
    return Path(name)


def submit(workflow: Path) -> str:
    result = comfy_json("run", "--workflow", str(workflow), "--host", HOST, "--port", PORT, "--where", "local")
    data = result.get("data") or {}
    prompt_id = data.get("prompt_id")
    if not result.get("ok") or not prompt_id:
        raise StudioError(f"ComfyUI rejected the job: {result.get('error') or data}", EXIT_JOB_FAILED)
    return prompt_id


@dataclass
class JobResult:
    prompt_id: str
    ok: bool
    seconds: float | None
    files: list[Path]
    error: str | None
    peak_footprint_gb: float | None = None


def footprint_bytes(pid: int) -> int:
    """Physical footprint incl. GPU memory (ps RSS misses Apple GPU allocations; verified)."""
    out = subprocess.run(["footprint", "-p", str(pid), "-f", "bytes"], capture_output=True, text=True).stdout
    found = re.search(r"Footprint: (\d+) B", out)
    return int(found.group(1)) if found else 0


def await_job(prompt_id: str, timeout: int = 1800, sample_pid: int | None = None) -> JobResult:
    """Poll /history until the job finishes. Detects ComfyUI dying mid-job (usually out of memory)."""
    peak_bytes = 0
    deadline = time.time() + timeout
    while time.time() < deadline:
        if sample_pid:
            peak_bytes = max(peak_bytes, footprint_bytes(sample_pid))
        try:
            entry = http_json(f"/history/{prompt_id}").get(prompt_id)
        except (urllib.error.URLError, OSError):
            return JobResult(prompt_id, False, None, [], "ComfyUI stopped answering during the job (likely out of memory). "
                             f"Check {STUDIO / 'logs'}, then restart: {SERVER_SH} start")
        if entry and entry["status"].get("status_str") in ("success", "error"):
            return finish(prompt_id, entry, peak_bytes)
        time.sleep(1.5)
    return JobResult(prompt_id, False, None, [], f"timed out after {timeout} s (the job may still be running; poll /history/{prompt_id})")


def finish(prompt_id: str, entry: dict, peak_bytes: int) -> JobResult:
    messages = dict(entry["status"].get("messages", []))
    peak = round(peak_bytes / 1024**3, 2) if peak_bytes else None
    if entry["status"]["status_str"] == "error":
        failure = messages.get("execution_error", {})
        return JobResult(prompt_id, False, None, [], failure.get("exception_message", "execution error"), peak)
    start, end = messages.get("execution_start", {}).get("timestamp"), messages.get("execution_success", {}).get("timestamp")
    seconds = round((end - start) / 1000, 1) if start and end else None
    files = [PROJECTS / img["subfolder"] / img["filename"]
             for out in entry.get("outputs", {}).values() for img in out.get("images", []) if img.get("type") == "output"]
    return JobResult(prompt_id, True, seconds, files, None, peak)


# ---------------------------------------------------------------- inputs, sidecars, catalog

def stage_input(src: Path, project: str) -> str:
    """Make `src` loadable by ComfyUI without duplicating it. Returns the name relative to projects/.

    Files already inside projects/ are used in place. Others are HARDLINKED into
    projects/<project>/inputs/ (same disk, no extra space). ComfyUI rejects symlinks that point
    outside its input folder (verified), so a copy is the fallback only across disks.
    """
    src = src.expanduser().resolve()
    if not src.is_file():
        raise StudioError(f"image not found: {src}")
    if PROJECTS.resolve() in src.parents:
        return str(src.relative_to(PROJECTS.resolve()))
    inputs = PROJECTS / project / "inputs"
    inputs.mkdir(parents=True, exist_ok=True)
    digest = sha256_of(src)
    dest, n = inputs / src.name, 1
    while dest.exists():
        if sha256_of(dest) == digest:
            return str(dest.relative_to(PROJECTS))  # same content already there: reuse, no duplicate
        n += 1
        dest = inputs / f"{src.stem}-{n}{src.suffix}"
    try:
        os.link(src, dest)
    except OSError:
        shutil.copy2(src, dest)
        note(f"note: {src} is on another disk, so a single copy was made in {dest.parent}")
    return str(dest.relative_to(PROJECTS))


def lock_info() -> dict:
    lock = load_json(LOCK_FILE) or {}
    return {"comfyui": lock.get("comfyui"), "models": {m["file"]: m["sha256"] for m in lock.get("models", [])},
            "workflows": {w["file"]: w["sha256"] for w in lock.get("workflows", [])}}


def write_sidecar(png: Path, meta: dict) -> Path:
    sidecar = png.with_suffix(".json")
    sidecar.write_text(json.dumps(meta, indent=2, ensure_ascii=False))
    catalog = STUDIO / "catalog.jsonl"
    line = {"created": meta["created"], "image": meta["image"], "kind": meta["kind"], "project": meta["project"],
            "prompt": (meta.get("prompt") or "")[:CATALOG_PROMPT_CHARS], "seed": meta.get("seed"),
            "size": meta.get("size"), "sidecar": str(sidecar.relative_to(STUDIO))}
    with open(catalog, "a") as handle:
        handle.write(json.dumps(line, ensure_ascii=False) + "\n")
    return sidecar


def make_meta(kind: str, png: Path, project: str, job: JobResult | None, extra: dict) -> dict:
    width, height, texts = read_png(png)
    embedded = params_from_prompt(texts.get("prompt"))
    lock = lock_info()
    models = {key: {"file": embedded.get(key), "sha256": lock["models"].get(embedded.get(key))}
              for key in ("unet", "text_encoder", "vae")}
    workflow_name = WORKFLOW_FILES.get(kind, Path("custom")).name
    return {"schema": 1, "created": now_iso(), "kind": KIND_LABEL.get(kind, kind), "project": project,
            "image": str(png.relative_to(STUDIO)), "size": [width, height], "bytes": png.stat().st_size,
            "sha256": sha256_of(png), "prompt": embedded.get("prompt"), "seed": embedded.get("seed"),
            "steps": embedded.get("steps"), "cfg": embedded.get("cfg"), "sampler": embedded.get("sampler"),
            "models": models, "workflow": {"file": workflow_name, "sha256": lock["workflows"].get(workflow_name)},
            "comfyui": lock["comfyui"], "duration_seconds": job.seconds if job else None,
            "prompt_id": job.prompt_id if job else None, "hardware": hardware(), "tool": "studio.py 1", **extra}


# ---------------------------------------------------------------- commands

def today() -> str:
    return dt.date.today().isoformat()


def find_existing(kind: str, prompt: str, seed: int, size: tuple[int, int] | None, parent_sha: str | None) -> Path | None:
    """An image this exact request already produced (same kind, prompt, seed, size, parent), or None."""
    catalog = STUDIO / "catalog.jsonl"
    if not catalog.exists():
        return None
    for line in catalog.read_text().splitlines():
        entry = json.loads(line)
        if entry["kind"] != KIND_LABEL[kind] or entry["seed"] != seed or not (prompt or "").startswith(entry["prompt"]):
            continue
        sidecar = STUDIO / entry["sidecar"]
        image = STUDIO / entry["image"]
        if not (sidecar.exists() and image.exists()):
            continue
        meta = json.loads(sidecar.read_text())
        same_size = size is None or tuple(meta["size"]) == size
        same_parent = parent_sha is None or (meta.get("parent") or {}).get("sha256") == parent_sha
        if meta["prompt"] == prompt and same_size and same_parent and meta.get("batch", {}).get("size", 1) == 1:
            return image
    return None


def plan_jobs(args: argparse.Namespace, kind: str) -> list[dict]:
    project = slugify(args.project, 30)
    base_seed = args.seed if args.seed is not None else random.randrange(2**31)
    prompt_slug = slugify(args.slug or args.prompt)
    jobs = []
    for index in range(args.count):
        seed = base_seed + index
        if kind == "t2i":
            stem = f"{today()}_{prompt_slug}_s{seed}_{args.width}x{args.height}"
        else:
            stem = f"{today()}_edit_{prompt_slug}_s{seed}"
        jobs.append({"seed": seed, "prefix": f"{project}/images/{today()}/{stem}", "project": project})
    return jobs


def require_positive(**values: int) -> None:
    for name, value in values.items():
        if value < 1:
            raise StudioError(f"--{name} must be at least 1 (got {value})")


def run_kind(args: argparse.Namespace, kind: str) -> dict:
    require_positive(count=args.count, **({"batch": args.batch} if kind == "t2i" else {}))
    ensure_layout()
    if kind == "t2i":
        asked = (args.width, args.height)
        args.width, args.height = round_size(args.width), round_size(args.height)
        if asked != (args.width, args.height):
            note(f"note: size {asked[0]}x{asked[1]} rounded to {args.width}x{args.height} (sizes must be divisible by {SIZE_STEP})")
        batch = args.batch
    else:
        batch = 1
    verdict = assess(kind, getattr(args, "width", 1024), getattr(args, "height", 1024), args.count, batch, args.force)
    disk_check(args.force)
    require_server()
    for line in verdict["notes"]:
        note(f"note: {line}")

    parent_rel = None
    if kind == "edit":
        parent_rel = stage_input(Path(args.image), slugify(args.project, 30))
    jobs = plan_jobs(args, kind)
    parent_sha = sha256_of(PROJECTS / parent_rel) if parent_rel else None
    queued, results = [], []
    for job in jobs:
        existing = None if args.again or batch > 1 else find_existing(
            kind, args.prompt, job["seed"], (args.width, args.height) if kind == "t2i" else None, parent_sha)
        if existing:
            note(f"seed {job['seed']}: this exact request already produced {existing.name}; reusing it (pass --again to render a new copy)")
            results.append({"image": str(existing), "sidecar": str(existing.with_suffix(".json")), "seed": job["seed"], "reused": True})
            continue
        slots: dict[str, object] = {"prompt": args.prompt, "seed": job["seed"], "prefix": job["prefix"]}
        if kind == "t2i":
            slots.update(width=args.width, height=args.height, batch=batch)
        else:
            slots["image"] = parent_rel
        workflow = build_workflow(kind, slots)
        try:
            queued.append((job, submit(workflow)))
        finally:
            workflow.unlink(missing_ok=True)
        note(f"queued seed {job['seed']}")

    if queued and verdict["estimated_seconds"]:
        total = round(verdict["estimated_seconds"] * len(queued) / args.count)
        note(f"estimate: about {total} s for {len(queued)} job(s) (warm; the first run after starting ComfyUI adds ~40 s model loading)")
    failed = False
    for job, prompt_id in queued:
        outcome = await_job(prompt_id)
        if not outcome.ok:
            failed = True
            results.append({"seed": job["seed"], "error": outcome.error})
            note(f"failed: seed {job['seed']}: {outcome.error}")
            continue
        for position, png in enumerate(sorted(outcome.files)):
            if png.with_suffix(".json").exists():  # ComfyUI served a cached result: same file, nothing new was saved
                results.append({"image": str(png), "sidecar": str(png.with_suffix(".json")), "seed": job["seed"], "reused": True})
                continue
            extra = {"request": args.request, "batch": {"size": batch, "index": position}}
            if parent_rel:
                parent = PROJECTS / parent_rel
                extra["parent"] = {"image": str(parent.relative_to(STUDIO)), "sha256": sha256_of(parent)}
            sidecar = write_sidecar(png, make_meta(kind, png, job["project"], outcome, extra))
            results.append({"image": str(png), "sidecar": str(sidecar), "seed": job["seed"], "seconds": outcome.seconds})
    return {"ok": not failed, "images": results, "folder": str(PROJECTS / jobs[0]["project"] / "images" / today())}


def cmd_generate(args: argparse.Namespace) -> dict:
    return run_kind(args, "t2i")


def cmd_edit(args: argparse.Namespace) -> dict:
    return run_kind(args, "edit")


def cmd_check(args: argparse.Namespace) -> dict:
    require_positive(count=args.count, batch=args.batch)
    width, height = round_size(args.width), round_size(args.height)
    try:
        verdict = assess(args.kind, width, height, args.count, args.batch, force=False)
        verdict["allowed"] = True
    except StudioError as error:
        verdict = {"allowed": False, "reason": str(error)}
    free = shutil.disk_usage(STUDIO if STUDIO.exists() else Path.home()).free
    verdict["disk_free_gb"] = round(free / 1024**3, 1)
    verdict["disk_ok"] = free >= MIN_FREE_BYTES
    ok = verdict["allowed"] and verdict["disk_ok"]
    return {"ok": ok, "verdict": verdict, **({} if ok else {"exit_code": EXIT_REFUSED})}


def cmd_setup(args: argparse.Namespace) -> dict:
    """Plan (default) or perform the first-run install: ComfyUI runtime + model files."""
    report = run_setup(args.yes)
    if report.get("applied"):
        ensure_layout()
    return report


def cmd_init(_: argparse.Namespace) -> dict:
    ensure_layout()
    return {"ok": True, "studio": str(STUDIO)}


def cmd_doctor(_: argparse.Namespace) -> dict:
    lock = load_json(LOCK_FILE) or {}
    models = []
    for model in lock.get("models", []):
        path = STUDIO / "models" / model["folder"] / model["file"]
        models.append({"file": model["file"], "present": path.exists(), "size_ok": path.exists() and path.stat().st_size == model["bytes"]})
    free = shutil.disk_usage(STUDIO if STUDIO.exists() else Path.home()).free
    report = {"studio": str(STUDIO), "studio_exists": STUDIO.exists(), "models": models, "server_running": server_up(),
              "runtime_ready": (RUNTIME / "venv" / "bin" / "python").exists() and COMFY_CLI.exists() and (RUNTIME / "ComfyUI" / "main.py").exists(),
              "limits_known": (STUDIO / "limits.json").exists(), "idle_stop_minutes": idle_minutes(), "disk_free_gb": round(free / 1024**3, 1), "hardware": hardware()}
    report["ok"] = report["studio_exists"] and report["runtime_ready"] and all(m["size_ok"] for m in models)
    if not report["ok"]:
        report["next"] = f"Not set up yet. Run: python3 {STUDIO_PY} setup   (plan only), then add --yes after the user agrees."
    return report


def extract_png_dates(path: Path) -> str:
    return dt.date.fromtimestamp(path.stat().st_mtime).isoformat()


def next_counter(folder: Path, stem: str) -> int:
    taken = [int(m.group(1)) for f in folder.glob(f"{stem}_*_.png") if (m := re.search(r"_(\d+)_\.png$", f.name))]
    return max(taken, default=0) + 1


def cmd_adopt(args: argparse.Namespace) -> dict:
    """Move existing PNGs into a project with proper names and sidecars (no copies are left behind)."""
    ensure_layout()
    project = slugify(args.project, 30)
    adopted = []
    for raw in args.files:
        src = Path(raw).expanduser().resolve()
        if not src.is_file():
            raise StudioError(f"image not found: {src}")
        width, height, texts = read_png(src)
        embedded = params_from_prompt(texts.get("prompt"))
        date = extract_png_dates(src)
        slug = slugify(args.slug or embedded.get("prompt") or src.stem)
        prefix = "edit_" if args.parent else ""
        stem = f"{date}_{prefix}{slug}_s{embedded.get('seed', 'x')}" + ("" if args.parent else f"_{width}x{height}")
        folder = PROJECTS / project / "images" / date
        folder.mkdir(parents=True, exist_ok=True)
        dest = folder / f"{stem}_{next_counter(folder, stem):05d}_.png"
        shutil.move(src, dest)
        extra = {"request": args.request, "imported": True, "batch": {"size": 1, "index": 0}}
        if args.parent:
            parent = Path(args.parent).expanduser().resolve()
            if not parent.is_file():
                raise StudioError(f"--parent image not found: {parent}")
            inside = STUDIO.resolve() in parent.parents
            extra["parent"] = {"image": str(parent.relative_to(STUDIO.resolve())) if inside else str(parent), "sha256": sha256_of(parent)}
        kind = "edit" if args.parent else "t2i"
        sidecar = write_sidecar(dest, make_meta(kind, dest, project, None, extra))
        adopted.append({"image": str(dest), "sidecar": str(sidecar)})
    return {"ok": True, "adopted": adopted}


def cmd_benchmark(args: argparse.Namespace) -> dict:
    """Short benchmark: warm-up, growing sizes, batch 2 and 4, one edit. Escalates only while runs stay comfortable."""
    ensure_layout()
    require_server()
    disk_check(False)
    project = "_benchmark"
    base_seed = random.randrange(10**6, 10**9)  # fresh seeds so ComfyUI's result cache cannot fake a 0 s run
    pid = server_pid()
    ram_gb = hardware()["ram_gb"] or 0
    swap_at_start = swap_used_mb()
    runs: list[dict] = []
    edit_source: list[Path] = []

    def measure(width: int, height: int, batch: int) -> dict:
        slots = {"prompt": "A red bicycle leaning against a white brick wall, soft morning light", "seed": base_seed + len(runs),
                 "width": width, "height": height, "batch": batch, "prefix": f"{project}/images/bench_{width}x{height}_b{batch}"}
        swap_before = swap_used_mb()
        workflow = build_workflow("t2i", slots)
        try:
            outcome = await_job(submit(workflow), sample_pid=pid)
        finally:
            workflow.unlink(missing_ok=True)
        actual = read_png(outcome.files[0])[:2] if outcome.ok and outcome.files else None
        if actual == (1024, 1024) and batch == 1 and outcome.files:
            edit_source[:] = [outcome.files[0]]
        row = {"width": width, "height": height, "batch": batch, "ok": outcome.ok, "seconds": outcome.seconds,
               "peak_footprint_gb": outcome.peak_footprint_gb, "swap_used_mb_before": swap_before, "swap_used_mb_after": swap_used_mb(),
               "output_size": list(actual) if actual else None, "error": outcome.error}
        if actual and tuple(actual) != (width, height):
            row["ok"], row["error"] = False, f"requested {width}x{height} but got {actual[0]}x{actual[1]}"
        peak = row["peak_footprint_gb"]
        swap_growth = (row["swap_used_mb_after"] or 0) - (swap_before or 0)
        row["swap_growth_mb"] = round(swap_growth)
        row["comfortable"] = bool(row["ok"] and peak and ram_gb and peak <= COMFORT_RATIO * ram_gb and swap_growth <= COMFORT_SWAP_MB)
        runs.append(row)
        note(f"bench {width}x{height} batch {batch}: {'ok' if row['ok'] else 'FAILED'} {row['seconds']} s, "
             f"peak footprint {peak} GB, comfortable={row['comfortable']}")
        return row

    note("warm-up run (loads the models; not counted)")
    measure(512, 512, 1)
    runs.clear()
    for size in (768, 1024, 1280, 1536):
        if not measure(size, size, 1)["comfortable"]:
            break
    for batch in (2, 4):
        if not measure(1024, 1024, batch)["comfortable"]:
            break

    edit_limit = None
    if edit_source:
        workflow = build_workflow("edit", {"prompt": "Change the bicycle to green. Keep everything else exactly the same.", "seed": base_seed,
                                           "image": stage_input(edit_source[0], project), "prefix": f"{project}/images/bench_edit"})
        try:
            outcome = await_job(submit(workflow), sample_pid=pid)
        finally:
            workflow.unlink(missing_ok=True)
        note(f"bench edit (1 image, ~1 megapixel): {'ok' if outcome.ok else 'FAILED'} {outcome.seconds} s, peak footprint {outcome.peak_footprint_gb} GB")
        if outcome.ok:
            edit_limit = {"seconds": outcome.seconds, "megapixels": 1.0, "peak_footprint_gb": outcome.peak_footprint_gb, "source": "benchmark"}

    bench_dir = PROJECTS / project
    if bench_dir.exists():
        shutil.rmtree(bench_dir)  # only our own benchmark files
    good = [r for r in runs if r["comfortable"] and r["batch"] == 1]
    best = max(good, key=lambda r: r["width"] * r["height"], default=None)
    batches = [r["batch"] for r in runs if r["comfortable"] and r["width"] == 1024]
    limits = {"schema": 1, "measured_at": now_iso(), "hardware": hardware(), "model": "FLUX.2 klein 4B distilled bf16",
              "comfort_rule": f"peak process footprint (incl. GPU memory) <= {COMFORT_RATIO:.0%} of RAM and swap growth <= {COMFORT_SWAP_MB} MB",
              "swap_used_mb_at_start": swap_at_start, "swap_used_mb_at_end": swap_used_mb(), "t2i": runs,
              "edit": edit_limit,
              "policy": {"max_ok_pixels": best["width"] * best["height"] if best else 0,
                         "max_ok_size": f"{best['width']}x{best['height']}" if best else "none",
                         "max_ok_batch": max(batches, default=1)}}
    (STUDIO / "limits.json").write_text(json.dumps(limits, indent=2))
    return {"ok": bool(good), "limits": limits}


# ---------------------------------------------------------------- CLI

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    def common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--project", default="default", help="project folder name (default: default)")
        p.add_argument("--prompt", required=True)
        p.add_argument("--seed", type=int, help="fixed seed (default: random)")
        p.add_argument("--count", type=int, default=1, help="how many separate jobs, seeds seed, seed+1, ...")
        p.add_argument("--slug", help="short descriptive filename part, e.g. mug-man-sunset (default: from the prompt)")
        p.add_argument("--request", help="the user's original words, stored in the sidecar")
        p.add_argument("--force", action="store_true", help="ignore measured limits and the low-disk stop")
        p.add_argument("--again", action="store_true", help="render a new copy even if this exact request already produced an image")

    gen = sub.add_parser("generate", help="text to image")
    common(gen)
    gen.add_argument("--width", type=int, default=1024)
    gen.add_argument("--height", type=int, default=1024)
    gen.add_argument("--batch", type=int, default=1, help="images per pass (variations of one seed)")
    gen.set_defaults(func=cmd_generate)

    edit = sub.add_parser("edit", help="edit one image with a text instruction")
    common(edit)
    edit.add_argument("--image", required=True, help="path to the image to edit")
    edit.set_defaults(func=cmd_edit)

    check = sub.add_parser("check", help="gauge an ask against measured limits and disk, without running")
    check.add_argument("--kind", choices=["t2i", "edit"], default="t2i")
    check.add_argument("--width", type=int, default=1024)
    check.add_argument("--height", type=int, default=1024)
    check.add_argument("--count", type=int, default=1)
    check.add_argument("--batch", type=int, default=1)
    check.set_defaults(func=cmd_check)

    adopt = sub.add_parser("adopt", help="move existing PNGs into a project with proper names and sidecars")
    adopt.add_argument("--project", required=True)
    adopt.add_argument("--request")
    adopt.add_argument("--slug", help="override the filename slug")
    adopt.add_argument("--parent", help="path of the source image when these are edits")
    adopt.add_argument("files", nargs="+")
    adopt.set_defaults(func=cmd_adopt)

    setup = sub.add_parser("setup", help="first-run install of ComfyUI + models (plan only unless --yes)")
    setup.add_argument("--yes", action="store_true", help="perform the install (ask the user first: several GB of downloads)")
    setup.set_defaults(func=cmd_setup)

    sub.add_parser("init", help="create ~/ComfyStudio folders").set_defaults(func=cmd_init)
    sub.add_parser("doctor", help="report layout, models, disk, server").set_defaults(func=cmd_doctor)
    sub.add_parser("benchmark", help="short limits benchmark (several minutes of heavy GPU use)").set_defaults(func=cmd_benchmark)
    return parser


def main() -> int:
    args = build_parser().parse_args()
    try:
        result = args.func(args)
    except StudioError as error:
        print(json.dumps({"ok": False, "error": str(error)}))
        note(f"error: {error}")
        return error.code
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result.get("ok", True) else result.get("exit_code", EXIT_JOB_FAILED)


if __name__ == "__main__":
    sys.exit(main())
