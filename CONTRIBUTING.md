# Contributing

Thanks for helping. Bug reports, ideas and pull requests are welcome.

## Reporting a problem

Open an issue and use the bug template. The most useful details are your Mac (chip and memory), macOS version, which agent
you use (Claude Code or Cursor), what you asked for, and the output of:

```
python3 <plugin folder>/scripts/studio.py doctor
```

`doctor` prints your home folder path. Replace your user name before posting if you prefer not to share it. The ComfyUI
log (`~/ComfyStudio/logs/`) is also helpful; check it for private prompts first.

## Scope

Comfy Studio is deliberately small: one model (FLUX.2 klein 4B distilled, bf16) on Apple Silicon Macs with 24 GB or more,
two workflows (text to image, edit one image), driven by an agent through a skill. Ideas outside that (other models, video,
masks, combining photos, Windows or Linux) are fine to propose as issues, but expect "not yet".

## Ground rules for changes

- **The skill is the product.** `skills/comfy-studio/SKILL.md` is everything the agent knows about this plugin. If you change
  behaviour (a command, a limit, a message), change the skill in the same pull request.
- **Scripts run on the stock macOS `python3` (3.9) and bash 3.2.** `studio.py`, `studio_env.py` and `setup_runtime.py` use only
  the standard library and `from __future__ import annotations`; shell scripts avoid bash 4 features and tools a bare Mac
  lacks (use `grep`, not `rg`).
- **Pinned on purpose.** ComfyUI, torch and comfy-cli versions and the three model hashes live in `models.lock.json`. Do not
  bump them without re-checking that output is unchanged and that the viewer extension still works (it patches ComfyUI
  internals and was verified on ComfyUI v0.46.4 with frontend 1.38.6 only).
- **Workflow files are hashed.** After editing a file in `workflows/`, update its `sha256` in `models.lock.json`
  (`shasum -a 256 workflows/<file>`). Stored image metadata refers to those hashes.
- **Never touch ComfyUI Desktop.** The scripts manage only the ComfyUI inside `~/ComfyStudio/runtime`.
- **No user data in the plugin folder.** Everything a user keeps belongs under `~/ComfyStudio`; the plugin folder is replaced
  on update.
- **No secrets, no personal paths** in committed files.

## Testing your change

There is no automated test suite. Describe in the pull request what you ran and what you saw, for example a generated image,
an edit, or the output of `studio.py doctor`. Say clearly which parts you did not try.

## Licensing

By contributing you agree that your contribution is licensed under the MIT License of this repository. Third-party
components keep their own licenses; see `THIRD_PARTY_NOTICES.md`.
