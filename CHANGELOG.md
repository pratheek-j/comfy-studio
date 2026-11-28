# Changelog

All notable changes are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and
versions follow [Semantic Versioning](https://semver.org/).

## [0.1.3] - 2026-11-28

### Added

- Automatic update check (Claude Code): at each new or resumed session a background worker refreshes the marketplace and runs `claude plugin update` for this plugin, then the next session tells the user once that it updated. Offline or any failure is silent (logged to `~/ComfyStudio/logs/hooks.log`); applies on the next restart.

### Changed

- The skill now says explicitly that the assistant never copies, moves or uploads the user's input photo: it passes the original path to `studio.py edit --image`, and `studio.py` makes the link (hardlink, no extra disk) ComfyUI needs.

## [0.1.2] - 2026-11-28

### Added

- Claude Code hooks (`hooks/hooks.json`): a first-run nudge when setup is incomplete, a reminder after each `studio.py generate|edit` to look at the image and offer the workflow view, a macOS notification when a new image is ready (opt out with `COMFY_NOTIFY=0` or `"notifications": false`), and a guarded stop of the engine when a session ends.
- `comfy-server.sh stop-if-idle`: stops the engine only when no job is running or queued.

## [0.1.1] - 2026-11-28

### Added

- Idle watchdog: the engine stops itself after 5 minutes without an image job to give its memory back (configurable, never interrupts a running or queued job).
- `COMFY_EXTRA_ARGS` environment variable to pass extra flags to ComfyUI when starting the server.

### Changed

- `studio.py` exits with a clear message (code 3) that mentions the idle stop when the engine is not running.

## [0.1.0] - 2026-11-28

First release.

### Added

- Text to image with FLUX.2 klein 4B (distilled, bf16) on a private, pinned ComfyUI (v0.46.4) on Apple Silicon Macs with
  24 GB or more.
- Edit one photo from a text instruction, including adding text to an image and changing text already in one.
- First-run `setup`: hardware and disk checks, a plan shown before anything is installed, resumable model downloads with
  sha256 verification, automatic fallback to the next free port if 8188 is busy.
- Limits-first behaviour: requests are checked against a short measured benchmark of the Mac (`limits.json`) before running.
- Project folders under `~/ComfyStudio` with a metadata file next to every image, a catalog of all images, reuse of
  identical requests, and `--count` for several seeds in one request.
- Read-only, buttons-free viewer that shows the exact workflow embedded in any generated image.
- Agent skill (`skills/comfy-studio`) describing all of the above, and manifests for Claude Code and Cursor.

### Known limits

- Supported and tested on one machine only (Apple M4 Pro, 24 GB). Timings are single runs.
- Installing the plugin from a GitHub marketplace in Claude Code or Cursor has not been tested end to end.
- Not supported: video, masks or inpainting, combining two photos, other models, upscaling.
