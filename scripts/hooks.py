#!/usr/bin/env python3
"""Claude Code hook events for the plugin (wired in hooks/hooks.json through scripts/hook.sh).

  post-generate  PostToolUse after a Bash call: when it ran `studio.py generate|edit`, remind the agent to look at the
                 image and offer the workflow view, and show a macOS notification for newly made images.
  session-end    SessionEnd: stop the engine if no job is running or queued (never on /clear or /resume).

Hooks must never disturb a session: every failure is swallowed (and noted in ~/ComfyStudio/logs/hooks.log) and the
exit code is always 0. Stdlib only, run with the plugin's own python.
Notifications: on by default; off with env COMFY_NOTIFY=0 or "notifications": false in ~/ComfyStudio/config.json.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import platform
import re
import subprocess
import sys
from pathlib import Path

from studio_env import ROOT, STUDIO, load_json

SERVER_SH = ROOT / "scripts" / "comfy-server.sh"
LOG_FILE = STUDIO / "logs" / "hooks.log"
GENERATE_RE = re.compile(r"studio\.py[\"']?\s+(generate|edit)\b")
SKIP_END_REASONS = {"clear", "resume"}
MAX_LISTED = 4
STOP_TIMEOUT_S = 12


def log(message: str) -> None:
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    with open(LOG_FILE, "a") as handle:
        handle.write(f"{stamp} {message}\n")


def notifications_enabled() -> bool:
    env = os.environ.get("COMFY_NOTIFY")
    if env is not None:
        return env.strip().lower() not in ("0", "false", "no", "off")
    return (load_json(STUDIO / "config.json") or {}).get("notifications", True) is not False


def notify(text: str) -> None:
    """macOS notification. The text goes in as an argument, never into the script, so it cannot inject code."""
    if platform.system() != "Darwin":
        return
    script = ["on run argv", 'display notification (item 1 of argv) with title "Comfy Studio"', "end run"]
    args = ["osascript"] + [part for line in script for part in ("-e", line)] + [text]
    subprocess.run(args, capture_output=True, timeout=5)


def studio_result(response: object) -> dict | None:
    """The JSON document studio.py printed, taken from a Bash tool_response."""
    stdout = response.get("stdout") if isinstance(response, dict) else response
    if not isinstance(stdout, str) or "{" not in stdout:
        return None
    try:
        document, _ = json.JSONDecoder().raw_decode(stdout[stdout.index("{"):])
    except json.JSONDecodeError:
        return None
    return document if isinstance(document, dict) else None


def post_generate(data: dict) -> dict | None:
    command = (data.get("tool_input") or {}).get("command", "")
    if not isinstance(command, str) or not GENERATE_RE.search(command):
        return None
    result = studio_result(data.get("tool_response"))
    images = [item for item in (result or {}).get("images", []) if isinstance(item, dict) and item.get("image")]
    if not images:
        return None
    fresh = [item for item in images if not item.get("reused")]
    if fresh and notifications_enabled():
        names = [Path(item["image"]).name for item in fresh]
        notify(f"Your image is ready: {names[0]}" if len(names) == 1 else f"{len(names)} images are ready")
    paths = [item["image"] for item in images]
    listed = ", ".join(paths[:MAX_LISTED]) + (f" and {len(paths) - MAX_LISTED} more" if len(paths) > MAX_LISTED else "")
    context = (f"Comfy Studio reminder: open the saved image(s) ({listed}) with your image reader and look at them before telling "
               "the user it worked. Then end with ONE short, plain-language question offering to show how the image was made "
               "(skip it if the user already declined in this conversation).")
    return {"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": context}}


def session_end(data: dict) -> None:
    if data.get("reason") in SKIP_END_REASONS:
        return
    result = subprocess.run(["bash", str(SERVER_SH), "stop-if-idle"], capture_output=True, text=True, timeout=STOP_TIMEOUT_S)
    log(f"session end ({data.get('reason')}): {(result.stdout + result.stderr).strip()}")


def main() -> int:
    event = sys.argv[1] if len(sys.argv) > 1 else ""
    try:
        data = json.load(sys.stdin)
        if not isinstance(data, dict):
            return 0
        if event == "post-generate":
            output = post_generate(data)
            if output:
                print(json.dumps(output))
        elif event == "session-end":
            session_end(data)
    except Exception as error:  # hooks must never break a session
        try:
            log(f"{event} hook error: {error!r}")
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
