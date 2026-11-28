#!/usr/bin/env bash
# Start/stop/status for the PLUGIN-OWNED ComfyUI (~/ComfyStudio/runtime/ComfyUI). Never touches ComfyUI Desktop.
#
# Usage: comfy-server.sh start|stop|stop-if-idle|status
#        stop-if-idle stops the server only when no job is running or queued (used when an agent session ends)
# Env:   COMFY_HOST, COMFY_PORT (default 127.0.0.1:8188), COMFY_STUDIO_HOME (default ~/ComfyStudio),
#        COMFY_IDLE_MINUTES (default 5; 0 = never stop by itself; or "idle_minutes" in ~/ComfyStudio/config.json),
#        COMFY_EXTRA_ARGS (extra flags passed to ComfyUI's main.py, e.g. "--reserve-vram 6")
# Exit:  status -> 0 running, 3 stopped, 1 another program answers on the port
#
# ComfyUI reads models from ~/ComfyStudio/models and uses ~/ComfyStudio/projects as BOTH its input
# and output directory, so generated images and reference images live in the same project folders.
# If port 8188 is busy (for example ComfyUI Desktop is open) and COMFY_PORT was not set, the next free port
# is used. The port in use is recorded in ~/ComfyStudio/runtime/port so studio.py finds it; `stop` forgets it.
#
# `start` also starts scripts/idle_watchdog.py, which stops the server after COMFY_IDLE_MINUTES without an image
# job (the model weights otherwise stay in the Mac's shared memory). Start the server again when you need it.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/_common.sh"

PY="${RUNTIME}/venv/bin/python"
MAIN="${RUNTIME}/ComfyUI/main.py"
PIDFILE="${RUNTIME}/comfyui.pid"
PORTFILE="${RUNTIME}/port"
WATCHDOG="${ROOT}/scripts/idle_watchdog.py"
WATCHDOG_PIDFILE="${RUNTIME}/watchdog.pid"
YAML="${RUNTIME}/extra_model_paths.yaml"
VIEWER_SRC="${ROOT}/extensions/readonly_viewer"
VIEWER_LINK="${RUNTIME}/ComfyUI/custom_nodes/readonly_viewer"

[[ -x "$PY" && -f "$MAIN" ]] || die "the ComfyUI runtime is not installed in ${RUNTIME}. Run: python3 ${STUDIO_PY} setup"

# URL of the running server: the port recorded at start wins over any COMFY_PORT in the caller's environment.
running_url() {
  echo "http://${COMFY_HOST}:$(cat "$PORTFILE" 2>/dev/null || echo "$COMFY_PORT")"
}

# True when the pid in PIDFILE is alive AND is our main.py (guards against pid reuse and foreign processes).
our_pid() {
  [[ -f "$PIDFILE" ]] || return 1
  local pid
  pid="$(cat "$PIDFILE")"
  [[ -n "$pid" ]] && ps -p "$pid" -o command= 2>/dev/null | grep -qF "$MAIN"
}

# True when the pid in WATCHDOG_PIDFILE is alive AND is our watchdog.
watchdog_alive() {
  [[ -f "$WATCHDOG_PIDFILE" ]] || return 1
  local pid
  pid="$(cat "$WATCHDOG_PIDFILE")"
  [[ -n "$pid" ]] && ps -p "$pid" -o command= 2>/dev/null | grep -qF "idle_watchdog.py"
}

# Starts the idle watchdog for the running server unless one is already watching. Quietly does nothing when
# the watchdog is disabled (it exits at once and says so in the log).
start_watchdog() {
  watchdog_alive && return 0
  rm -f "$WATCHDOG_PIDFILE"
  [[ -f "$WATCHDOG" ]] || return 0
  # The launcher writes the pidfile, so it exists the moment this function returns (no race with stop/status).
  "$PY" - "$PY" "$WATCHDOG" "$(cat "$PIDFILE")" "${ROOT}/scripts/comfy-server.sh" "${STUDIO_HOME}/logs/watchdog.log" "$WATCHDOG_PIDFILE" <<'PYEOF'
import subprocess
import sys

py, watchdog, server_pid, stop_script, log, pidfile = sys.argv[1:7]
with open(log, "a") as out:
    proc = subprocess.Popen([py, watchdog, server_pid, stop_script], stdout=out, stderr=subprocess.STDOUT, start_new_session=True)
with open(pidfile, "w") as handle:
    handle.write(str(proc.pid))
PYEOF
}

# Ends the watchdog, except when the watchdog itself is the caller (it is stopping the server and exits by itself).
stop_watchdog() {
  [[ -z "${COMFY_WATCHDOG_CALLER:-}" ]] || return 0
  if watchdog_alive; then
    kill "$(cat "$WATCHDOG_PIDFILE")" 2>/dev/null || true
  fi
  rm -f "$WATCHDOG_PIDFILE"
}

# Fails with an actionable message when a model file is missing (e.g. ~/ComfyStudio was moved or deleted).
require_models() {
  local missing=() f
  for f in diffusion_models/flux-2-klein-4b.safetensors text_encoders/qwen_3_4b.safetensors vae/flux2-vae.safetensors; do
    [[ -f "${MODELS_DIR}/${f}" ]] || missing+=("$f")
  done
  if (( ${#missing[@]} > 0 )); then
    die "model files missing in ${MODELS_DIR}: ${missing[*]}. If you moved ~/ComfyStudio, set COMFY_STUDIO_HOME to its new location. Otherwise ask the user before downloading (~16 GB): python3 ${STUDIO_PY} setup --yes"
  fi
}

# Point ComfyUI's custom_nodes at THIS copy of the viewer extension. The plugin folder moves when the plugin
# is updated, so the link is refreshed on every start (ln -n replaces a link that points at an old location).
link_viewer() {
  [[ -d "$VIEWER_SRC" ]] || return 0
  mkdir -p "$(dirname "$VIEWER_LINK")"
  ln -sfn "$VIEWER_SRC" "$VIEWER_LINK"
}

# Chooses the port: an explicit COMFY_PORT is final; otherwise 8188, or the next free port above it.
choose_port() {
  if [[ -n "$COMFY_PORT_EXPLICIT" ]]; then
    if port_in_use "$COMFY_PORT"; then
      die "port ${COMFY_PORT} is already in use by another program. Pick another port: COMFY_PORT=<free port> $0 start"
    fi
    echo "$COMFY_PORT" >"$PORTFILE"
    return 0
  fi
  local p
  for p in $(seq 8188 8208); do
    if ! port_in_use "$p"; then
      COMFY_PORT="$p"
      COMFY_URL="http://${COMFY_HOST}:${COMFY_PORT}"
      [[ "$p" == "8188" ]] || echo "note: port 8188 is busy (maybe ComfyUI Desktop is open); using ${p} instead" >&2
      echo "$p" >"$PORTFILE"
      return 0
    fi
  done
  die "no free port between 8188 and 8208"
}

start() {
  if our_pid; then
    start_watchdog
    echo "already running (pid $(cat "$PIDFILE")) at $(running_url)"
    return 0
  fi
  require_models
  mkdir -p "$RUNTIME" "$PROJECTS_DIR" "${STUDIO_HOME}/logs" "${RUNTIME}/user"
  choose_port
  link_viewer
  local log="${STUDIO_HOME}/logs/comfyui_${COMFY_PORT}.log"

  cat >"$YAML" <<EOF
plugin_models:
  base_path: ${MODELS_DIR}
  diffusion_models: diffusion_models
  text_encoders: text_encoders
  vae: vae
EOF

  # New session so the server outlives this shell. Absolute paths so `stop` can recognise the process.
  "$PY" - "$PY" "$MAIN" "$RUNTIME" "$COMFY_HOST" "$COMFY_PORT" "$log" "$PIDFILE" "$YAML" "$PROJECTS_DIR" <<'EOF'
import os
import subprocess
import sys

py, main, runtime, host, port, log, pidfile, yaml, projects = sys.argv[1:10]
cmd = [
    py, main,
    "--port", port, "--listen", host,
    "--extra-model-paths-config", yaml,
    "--output-directory", projects,
    "--input-directory", projects,
    "--user-directory", f"{runtime}/user",
]
cmd += os.environ.get("COMFY_EXTRA_ARGS", "").split()  # extra ComfyUI flags, e.g. COMFY_EXTRA_ARGS="--reserve-vram 6"
with open(log, "w") as out:
    proc = subprocess.Popen(cmd, cwd=f"{runtime}/ComfyUI", stdout=out, stderr=subprocess.STDOUT, start_new_session=True)
with open(pidfile, "w") as f:
    f.write(str(proc.pid))
EOF

  local i
  for i in $(seq 1 90); do
    if comfy_responding; then
      start_watchdog
      echo "started (pid $(cat "$PIDFILE")) at ${COMFY_URL}; log: ${log}"
      return 0
    fi
    our_pid || { tail -n 15 "$log" >&2; rm -f "$PIDFILE" "$PORTFILE"; die "ComfyUI exited during startup (log above)"; }
    sleep 2
  done
  die "ComfyUI did not answer within 180 s; see ${log}"
}

stop() {
  stop_watchdog
  if ! our_pid; then
    rm -f "$PIDFILE"
    echo "not running (nothing of this plugin's to stop)"
    return 0
  fi
  local pid i
  pid="$(cat "$PIDFILE")"
  kill "$pid"
  for i in $(seq 1 20); do
    kill -0 "$pid" 2>/dev/null || { rm -f "$PIDFILE" "$PORTFILE"; echo "stopped (pid ${pid})"; return 0; }
    sleep 1
  done
  die "pid ${pid} did not exit after 20 s; not force-killing. Check manually."
}

# Stops the server only when ComfyUI reports an empty queue. Never interrupts a job.
stop_if_idle() {
  if ! our_pid; then
    echo "not running (nothing of this plugin's to stop)"
    return 0
  fi
  local queue
  if ! queue="$(curl -fsS -m 3 "$(running_url)/queue" 2>/dev/null)"; then
    echo "could not ask ComfyUI whether a job is running; leaving it running"
    return 0
  fi
  if grep -q '"queue_running": \[\]' <<<"$queue" && grep -q '"queue_pending": \[\]' <<<"$queue"; then
    stop
  else
    echo "a job is running or queued; leaving the server running (the idle watchdog stops it later)"
  fi
}

status() {
  if our_pid; then
    echo "running (pid $(cat "$PIDFILE")) at $(running_url)"
    if watchdog_alive; then
      echo "idle watchdog: active (pid $(cat "$WATCHDOG_PIDFILE")); stops the server after COMFY_IDLE_MINUTES without an image job (default 5)"
    else
      echo "idle watchdog: not running (disabled, or run: $0 start to restart it)"
    fi
  elif comfy_responding; then
    echo "NOT ours: something else answers at ${COMFY_URL}"
    return 1
  else
    echo "stopped"
    return 3
  fi
}

case "${1:-}" in
  start) start ;;
  stop) stop ;;
  stop-if-idle) stop_if_idle ;;
  status) status ;;
  *) die "usage: $0 start|stop|stop-if-idle|status" ;;
esac
