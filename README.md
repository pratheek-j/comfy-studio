# Comfy Studio

Generate and edit images on your own Mac, from your coding agent's chat. Comfy Studio runs
[FLUX.2 klein 4B](https://huggingface.co/black-forest-labs/FLUX.2-klein-4B) (distilled, bf16) through a private,
local [ComfyUI](https://github.com/Comfy-Org/ComfyUI). It is free, private, and works offline after the one-time setup.

Works as a plugin for **Claude Code** and **Cursor**.

## What you can do

- **Create an image** from a description ("a golden retriever puppy in a rain jacket, soft window light").
- **Edit one of your photos** with an instruction ("change the sweater to navy blue").
- **Add text to an image**, or **change the text** that is already in one.
- **Make several variations** (each with its own seed, so any one can be redone later).
- **See how an image was made**: a read-only, buttons-free view of the exact workflow behind any result.

Every image is saved in an organised project folder with a metadata file next to it (your request, the prompt,
seed, model files and their checksums, timing, hardware), so results are reproducible.

## Requirements

| | |
|---|---|
| Mac | Apple Silicon (M1 or newer) with **24 GB or more** memory. Intel Macs and smaller Macs are refused. |
| Disk | about 25 GB free (about 16 GB of model files, a few GB for the software, headroom) |
| Tools | `git` (macOS prompts for Apple's command line tools: `xcode-select --install`) and the `python3` that comes with them |
| Internet | only for setup (GitHub, PyPI and Hugging Face) |

## Install

**Claude Code**

```
/plugin marketplace add <github-user>/<this-repo>
/plugin install comfy-studio@comfy-studio
```

**Cursor**

Install **Comfy Studio** from the Cursor Marketplace once the listing is approved.

## First use

Just ask for an image, or say **"get started with Comfy Studio"**. The agent checks your Mac and, if the software
is not installed yet, tells you exactly what it will install and download and asks for your OK first. After setup it asks
what you would like to make.

Setup is a one-time step: it installs a private copy of ComfyUI (pinned to a tested version) and downloads the three model
files. The download dominates the time (roughly 10 to 40 minutes depending on your connection). It resumes if interrupted.

## Where your files go

Everything you keep is in `~/ComfyStudio` (set `COMFY_STUDIO_HOME` to use another place). Nothing is stored in the plugin folder, so plugin updates never touch your images.

```
~/ComfyStudio/
  models/                                  the model files, one copy
  projects/<project>/images/<date>/        your results, each with a .json metadata file
  projects/<project>/inputs/               photos you edited (linked in, not duplicated)
  catalog.jsonl                            one line per image across all projects
  limits.json                              what your Mac can comfortably do (from the optional benchmark)
  runtime/                                 the private ComfyUI install
  logs/
```

## What to expect on a 24 GB Mac

Measured on one Apple M4 Pro with 24 GB (single runs, so treat as rough):

| Task | Time |
|---|---|
| 768 x 768 image | about 19 s |
| 1024 x 1024 image | about 34 s |
| 1280 x 1280 image | about 58 s (largest size that stayed comfortable) |
| 1536 x 1536 image | about 112 s, with heavy memory swapping (the plugin refuses unless forced) |
| Edit one photo | about 80 to 90 s, close to the memory limit: close heavy apps first |

The first image after starting the engine takes about 40 s longer while the models load. The agent checks every request
against your Mac's limits before running it and tells you when it has to deliver something smaller than you asked for.
Asking for several images runs them one after another.

## Good to know

- Short text in pictures worked well in tests (capital letters, English). Longer, lowercase or non-English text was not tested; AI-rendered text is not always exact.
- Not supported: video, masks or inpainting, combining two photos, other models, upscaling.
- The viewer page is tuned to ComfyUI v0.46.4 (pinned). Do not upgrade ComfyUI inside the runtime folder.
- The engine stops itself after 5 minutes without an image job, so it does not keep about 15 GB of your Mac's memory while you do something else. The next image starts it again (about 40 s extra while the models load). Change the time with `COMFY_IDLE_MINUTES` or `"idle_minutes"` in `~/ComfyStudio/config.json`; 0 turns it off.
- In Claude Code the plugin also registers hooks: a macOS notification when an image is ready (turn off with `COMFY_NOTIFY=0` or `"notifications": false` in `~/ComfyStudio/config.json`), a nudge to get set up if you have not yet, a reminder for the assistant to check each image before reporting back, stopping the engine when you end a session (never while an image is being made), and an automatic update check at each new session (see below). Problems in hooks are logged to `~/ComfyStudio/logs/hooks.log` and never interrupt your session.
- If port 8188 is taken (for example ComfyUI Desktop is open), Comfy Studio uses the next free port by itself. It never touches ComfyUI Desktop.

## Troubleshooting

| Problem | What to do |
|---|---|
| "git is missing" | Run `xcode-select --install`, wait for it to finish, then ask again. |
| Not enough disk space | Free the amount it names, then ask again. Your files are never deleted automatically. |
| A download stops | Ask again: setup resumes where it stopped. A corrupted file is detected by checksum and re-downloaded. |
| Images stop appearing or the engine quits | Usually out of memory: ask for a smaller size and close heavy apps. The log is in `~/ComfyStudio/logs`. |
| "not set up yet" | Say "get started with Comfy Studio". |

## Uninstall

Remove the plugin in your agent. To also remove the engine and models, delete `~/ComfyStudio/runtime` and `~/ComfyStudio/models`
(about 18 GB). Delete the rest of `~/ComfyStudio` only if you no longer want your generated images.

## Privacy and network use

Images and prompts never leave your Mac. Setup downloads from GitHub (ComfyUI source), PyPI (Python packages) and
Hugging Face (model files). Nothing is sent to any paid cloud service.

In Claude Code, each new session also asks GitHub whether a newer version of this plugin exists (through `claude plugin marketplace update` and `claude plugin update`, in the background, nothing of yours is sent) and installs it if so; it takes effect the next time Claude Code starts, and the assistant mentions it once. When you are offline it quietly tries again next time.

## Credits

Comfy Studio is a thin layer on top of other people's work. Thank you to:

- **[ComfyUI](https://github.com/Comfy-Org/ComfyUI)** by Comfy Org (originally comfyanonymous), the engine that runs everything, and
  **[comfy-cli](https://github.com/Comfy-Org/comfy-cli)**, the command-line client. Both are GPL-3.0.
- **[FLUX.2 [klein] 4B](https://huggingface.co/black-forest-labs/FLUX.2-klein-4B)** by Black Forest Labs, the image model (Apache-2.0).
- **[Qwen3-4B](https://huggingface.co/Qwen/Qwen3-4B)** by the Qwen team at Alibaba Cloud, the text encoder (Apache-2.0).
- **[Comfy-Org/Flux-2-Klein-4B](https://huggingface.co/Comfy-Org/Flux-2-Klein-4B)** on Hugging Face, which repackages the
  model files for ComfyUI, and the ComfyUI [workflow templates](https://github.com/Comfy-Org/workflow_templates) (MIT) our two
  workflows are adapted from.
- **[uv](https://github.com/astral-sh/uv)** by Astral and **[PyTorch](https://github.com/pytorch/pytorch)**, used to build the
  private Python environments.

None of these is bundled here: setup downloads each from its own source, and each keeps its own license. Details, license texts
and caveats (notably the VAE file) are in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). Please check upstream terms
yourself before any commercial use.

## License

The files in this repository are released under the [MIT License](LICENSE). Third-party software and models keep their own
licenses (see above).

## Contributing and security

See [CONTRIBUTING.md](CONTRIBUTING.md) for how to report problems and propose changes, and [SECURITY.md](SECURITY.md) for what
setup installs and how to report a vulnerability. Changes are listed in [CHANGELOG.md](CHANGELOG.md).

## What is in this repository

```
.claude-plugin/        Claude Code manifest and marketplace entry
.cursor-plugin/        Cursor manifest
.github/               issue and pull request templates
skills/comfy-studio/   the instructions the agent follows (all features, commands, limits, failure handling)
scripts/               studio.py (setup, generate, edit, check, doctor, benchmark), comfy-server.sh, open-workflow.sh
workflows/             the two shipped ComfyUI workflows (text to image, edit)
extensions/            the read-only viewer extension loaded into ComfyUI
models.lock.json       pinned ComfyUI/torch versions, model sizes, sha256 checksums, workflow hashes
LICENSE, THIRD_PARTY_NOTICES.md, CONTRIBUTING.md, SECURITY.md, CHANGELOG.md
```
