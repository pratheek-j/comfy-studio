#!/usr/bin/env bash
# Entry point for the Claude Code hooks in hooks/hooks.json. Usage: hook.sh session-start|update-check|post-generate|session-end
#
# Hooks must never disturb a session, so this script always exits 0 and prints nothing unless it has something to say.
#   session-start  pure bash (no python needed): when the plugin is not set up yet, tell the agent once per session
#   post-generate  runs scripts/hooks.py with the plugin's own python (reminder + notification after studio.py generate/edit)
#   session-end    runs scripts/hooks.py (stops the engine if no job is running)
#   update-check   prints (once) the notice a finished auto-update left behind, then starts the detached update worker
# The python-based ones do nothing until setup has created the runtime, so a Mac without a usable python is never prompted.
set -uo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/_common.sh"

EVENT="${1:-}"
PY="${RUNTIME}/venv/bin/python"

# True when setup is complete: runtime pieces and the three model files exist.
ready() {
  [[ -x "$PY" && -x "${RUNTIME}/tools/bin/comfy" && -f "${RUNTIME}/ComfyUI/main.py" ]] || return 1
  local f
  for f in diffusion_models/flux-2-klein-4b.safetensors text_encoders/qwen_3_4b.safetensors vae/flux2-vae.safetensors; do
    [[ -f "${MODELS_DIR}/${f}" ]] || return 1
  done
}

case "$EVENT" in
  session-start)
    if ! ready; then
      echo "Comfy Studio (the local image generation plugin) is installed but not set up on this Mac yet. Only if the user asks to create or edit an image, or says \"get started\" or \"set up Comfy Studio\", follow section 1 of the comfy-studio skill first (run python3 \"${STUDIO_PY}\" doctor, then the setup plan, and ask the user's consent before installing). Otherwise do not mention it."
    fi
    ;;
  update-check)
    NOTICE="${STUDIO_HOME}/update_notice.txt"
    if [[ -f "$NOTICE" ]]; then
      cat "$NOTICE" && rm -f "$NOTICE"
      echo
    fi
    if [[ -x "$PY" ]]; then
      "$PY" "${ROOT}/scripts/hooks.py" update-check </dev/null
    fi
    ;;
  post-generate | session-end)
    if [[ -x "$PY" ]]; then
      exec "$PY" "${ROOT}/scripts/hooks.py" "$EVENT"
    fi
    ;;
esac
exit 0
