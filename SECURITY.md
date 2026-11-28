# Security

## What this plugin does on your machine

Setup runs commands and downloads files, so it is worth knowing exactly what:

- `git clone` of ComfyUI from `github.com/Comfy-Org/ComfyUI` at a pinned release tag; the commit is checked against
  `models.lock.json` and setup stops if the tag has moved.
- Python packages from PyPI: `uv`, `comfy-cli` and PyTorch at pinned versions, plus ComfyUI's own `requirements.txt` (its
  dependency ranges are not pinned by this plugin).
- Three model files from Hugging Face, each verified against a sha256 recorded in `models.lock.json` before use.
- ComfyUI listens on `127.0.0.1` only (a local port, 8188 or the next free one). It has no login, so anything running on
  your Mac can reach it while it runs. It stops itself after 5 minutes without an image job (`COMFY_IDLE_MINUTES`, 0 disables), or stop it yourself with `scripts/comfy-server.sh stop`.
- In Claude Code the plugin registers hooks (`hooks/hooks.json`) that run local scripts automatically: at session start, after a Bash command that calls `studio.py generate` or `edit`, and at session end. They only read the tool's JSON input, show a macOS notification (the text is passed as an argument, never built into a script), and run `scripts/comfy-server.sh stop-if-idle`. They make no network calls. Disable notifications with `COMFY_NOTIFY=0`; disable the hooks by disabling the plugin.
- In Claude Code, a session-start hook runs `claude plugin marketplace update` and `claude plugin update` for this plugin in a detached background process, so new releases of this repository install themselves (applied at the next Claude Code start). That means whoever controls this repository's `main` branch controls the code that runs on your Mac: review releases you care about, and disable the plugin to stop automatic updates. It only acts when the plugin was installed through Claude Code's plugin cache, makes no other network calls, and sends none of your data.
- Prompts and images stay on your Mac. Nothing is sent to a cloud service by this plugin.

Everything the plugin writes is under `~/ComfyStudio` (or `COMFY_STUDIO_HOME`).

## Reporting a vulnerability

Please do not open a public issue with exploit details. Use the repository's **Security** tab and choose
**Report a vulnerability** (GitHub private vulnerability reporting). If that option is not available, open an issue that says
you have a security report without including the details, and the maintainer will arrange a private channel.

This is a personal, best-effort project: there is no guaranteed response time.

## Supported versions

Only the latest release is supported.
