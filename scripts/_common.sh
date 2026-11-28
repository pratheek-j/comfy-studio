#!/usr/bin/env bash
# Shared helpers, sourced by the other scripts. Not meant to be run directly.
# Uses only tools present on a stock Mac (bash 3.2, curl, grep, ps, python from the runtime).

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# User data lives in the home folder, never in the plugin folder (which is replaced on plugin updates).
STUDIO_HOME="${COMFY_STUDIO_HOME:-${HOME}/ComfyStudio}"
MODELS_DIR="${STUDIO_HOME}/models"
PROJECTS_DIR="${STUDIO_HOME}/projects"

# Plugin-owned ComfyUI (clone + venvs), created by `studio.py setup`. Never ComfyUI Desktop.
RUNTIME="${COMFY_RUNTIME:-${STUDIO_HOME}/runtime}"
STUDIO_PY="${ROOT}/scripts/studio.py"

COMFY_HOST="${COMFY_HOST:-127.0.0.1}"
# COMFY_PORT set by the caller is final. Otherwise use the port comfy-server.sh picked when 8188 was busy, else 8188.
COMFY_PORT_EXPLICIT="${COMFY_PORT:-}"
if [[ -n "$COMFY_PORT_EXPLICIT" ]]; then
  COMFY_PORT="$COMFY_PORT_EXPLICIT"
elif [[ -f "${RUNTIME}/port" ]]; then
  COMFY_PORT="$(cat "${RUNTIME}/port")"
else
  COMFY_PORT=8188
fi
COMFY_URL="http://${COMFY_HOST}:${COMFY_PORT}"

die() {
  echo "error: $*" >&2
  exit 1
}

# True when a ComfyUI answers on COMFY_URL.
comfy_responding() {
  curl -fsS -m 2 "${COMFY_URL}/system_stats" >/dev/null 2>&1
}

# True when anything (not necessarily HTTP) listens on the given port.
port_in_use() {
  (exec 3<>"/dev/tcp/${COMFY_HOST}/$1") 2>/dev/null
}
