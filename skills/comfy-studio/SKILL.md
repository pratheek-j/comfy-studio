---
name: comfy-studio
description: Generate and edit images on the user's own Mac with FLUX.2 klein 4B through a private local ComfyUI (free, offline after setup). Handles first-run setup, "what would you like to make?", text-to-image, editing one photo from a text instruction, adding or changing text in a picture, batches, hardware limits, project folders with metadata, and a read-only "show how this was made" view. Use when the user wants to create, edit, vary, batch, organise or inspect images, says get started or set up Comfy Studio, mentions ComfyUI or FLUX.2 klein, or asks about model downloads or the scripts folder.
---

# Comfy Studio: local image generation and editing

Everything runs on the user's Mac (Apple Silicon, 24 GB or more memory). It is free and private; nothing is sent to a cloud service. Never route to paid cloud or partner models unless the user explicitly asks.

## 0. Find the plugin folder and how to run things

`PLUGIN` below means the folder that contains `scripts/studio.py` and `models.lock.json`. It is the parent of the `skills/` folder this file lives in. If you cannot tell, search for `scripts/studio.py`. `PLUGIN` is notation: substitute the real absolute path (it is not an environment variable).

- Run everything with the system `python3`: `python3 "$PLUGIN/scripts/studio.py" <command> ...`
- Server control: `"$PLUGIN/scripts/comfy-server.sh" start|stop|status`. **The server stops itself after 5 minutes without an image job** (an idle watchdog started by `start`), because ComfyUI otherwise keeps about 15 GB of model weights in the Mac's shared memory. Change it with env `COMFY_IDLE_MINUTES` or `"idle_minutes"` in `~/ComfyStudio/config.json` (0 = never stop by itself); `doctor` shows `idle_stop_minutes`; the watchdog log is `~/ComfyStudio/logs/watchdog.log`. It never stops a running or queued job. After an idle stop, just `start` again: the first image then takes about 40 s longer while the models load.
- Viewer URL: `"$PLUGIN/scripts/open-workflow.sh" --print-url <png>`
- `studio.py` prints JSON on stdout and notes on stderr. Exit codes: 0 ok, 1 refused (limits, disk, hardware, usage), 3 ComfyUI not running, 4 the job failed.
- User data lives in `~/ComfyStudio` (override: env `COMFY_STUDIO_HOME`), never in the plugin folder, which is replaced on plugin updates.

## 1. First run (do this before the first image task, and whenever the user says "get started" or "set up")

1. Run `studio.py doctor`. If `ok` is true, skip to step 5.
2. If it says it is not set up, run `studio.py setup` (no flags): it only reports a plan and changes nothing. It refuses Intel Macs and Macs under 24 GB (say so plainly and stop, do not try anyway), says if `git` is missing (tell the user to run `xcode-select --install`, wait for it to finish, then retry), and refuses when there is not enough disk (it reports how many GB are needed and free).
3. Tell the user in plain words, then ask for a yes: "To make images I need to install a private copy of the image software and download the AI model files (about 16 GB; `plan.download_gb` says how much is still missing). It needs about `plan.disk_needed_gb` GB of free space, takes roughly 10 to 40 minutes depending on the connection, runs entirely on your Mac, and costs nothing. OK to go ahead?" Do not install or download without the yes.
4. After the yes: `studio.py setup --yes`. It takes many minutes, so run it in the background and poll its output; it prints progress on stderr and is safe to re-run if interrupted (downloads resume, finished steps are skipped). Never start it twice at once. Afterwards run `studio.py doctor` and confirm `ok` is true.
5. Start the server: `comfy-server.sh start` (a few seconds; the first image after a start adds about 40 s while the models load). It stops itself after 5 idle minutes (see section 0), so you may need to start it again later in the conversation. If port 8188 is busy (for example ComfyUI Desktop is open) it picks the next free port by itself and says so; never touch ComfyUI Desktop.
6. Ask the user what they would like to make, as a short choice:
   - Create an image from a description
   - Edit one of their photos with an instruction ("make the sweater navy blue")
   - Add text to an image
   - Change existing text in an image
   If they pick an edit and have not named a file, ask which image (a path, or drag it into the chat). Gather what the task needs (see section 5), say what you will do, then run it.

## 2. Rule 0: limits first (before EVERY task)

Gauge the ask against **this machine**, **the locked model**, and **what is installed**, then deliver the best outcome that fits. Never run first and discover limits by crashing.

1. **Machine.** `studio.py doctor` prints hardware, free disk, whether models and runtime are present, whether ComfyUI runs, whether `limits.json` exists. Supported: Apple Silicon with 24 GB or more.
2. **Measured limits.** `limits.json` (in `~/ComfyStudio`) holds what this Mac actually did in a benchmark. `studio.py check --kind t2i --width W --height H --count N --batch B` turns an ask into a verdict plus a time estimate without running anything (exit 1 = refused, with the reason). If `limits.json` is missing, sizes above about 1 megapixel are unmeasured: say so, and offer `studio.py benchmark` (several minutes of heavy GPU use; ask first). The author's M4 Pro 24 GB measured (one run each, rough): 768x768 about 19 s, 1024x1024 about 34 s, 1280x1280 about 58 s (comfortable); 1536x1536 about 112 s with heavy swap; batch 2 at 1024 slower per image than one at a time; one edit about 80 to 90 s at about 97% of RAM (memory-tight: ask the user to close heavy apps). Comfortable = peak memory at most 92% of RAM and swap growth at most 2 GB. Non-square sizes are judged by pixel count (their memory use is unmeasured).
3. **Model.** FLUX.2 klein 4B distilled, bf16. It does: text to image; edit ONE image from a text instruction (the input is rescaled to about 1 megapixel); add or change short text in a picture (recipes in section 6). It does NOT do: video, negative prompts (distilled, cfg 1), masks or inpainting, combining two images, LoRAs, other models, upscaling. fp8 model files do not run on Apple GPUs (verified), so never swap them in.
4. **Decide, then say what you decided.** In one or two plain sentences tell the user what you will do and what you changed from their ask and why. Examples:
   - Asked for 4K: generate the largest size `check` allows and say honestly it is smaller; do not pretend to upscale.
   - Asked for 20 variations: queue separate jobs (`--count 20`), give the estimated total time, report as they finish.
   - Unsupported (video, mask edit, merge two photos): say so, offer the nearest thing that is supported.
5. **Never use `--force`** unless the user heard the specific risk (heavy swap, possible ComfyUI crash) and said yes.

## 3. Where things live (all under `~/ComfyStudio`)

```
models/                                   the 3 model files (~16 GB, one copy)
projects/<project>/images/<YYYY-MM-DD>/   results + a .json sidecar per image
projects/<project>/inputs/                links to the photos you edited, made by studio.py (no extra disk, never by hand)
catalog.jsonl                             one line per image across all projects
limits.json  config.json  logs/  workflows/custom/ (reserved)
runtime/                                  the private ComfyUI install (do not edit)
```

- **Always go through `studio.py`** for generating, editing and importing: it picks folder and name, counts, writes the sidecar and the catalog line. Do not hand-write paths or call `comfy` directly for user work.
- **Names:** `<date>_<slug>_s<seed>_<WxH>_<NNNNN>_.png` for new images, `<date>_edit_<slug>_s<seed>_<NNNNN>_.png` for edits. ComfyUI adds the counter, so a name is never overwritten. Pass `--slug` with 2 to 4 short descriptive words (`mug-man-sunset`); otherwise it comes from the prompt. The full prompt is kept in the sidecar.
- **Projects:** pick a short project name from the user's topic (`--project mug-man`) and keep using it. Default project: `default`.
- **Sidecar** (`<image>.json`): the user's original words (pass `--request "<their words>"`), prompt, seed, steps, cfg, sampler, size, model files with sha256, workflow file and sha256, ComfyUI version, duration, hardware, and for edits the parent image and its sha256.
- **Input images: never copy or move them yourself.** For an edit, pass the photo's ORIGINAL path to `--image` and leave it where it is; `studio.py` makes the link ComfyUI needs (a hardlink in `inputs/`, no extra disk; only across disks a single copy). Do not copy, move or upload the user's photo into `~/ComfyStudio` or anywhere else, and do not delete the `inputs/` entries afterwards (the workflow view needs them). The user's own folders are only ever read.
- **No duplicates:** an identical file already in `inputs/` is reused; images already under `projects/` are used in place. Do not copy results elsewhere. Only if the user explicitly asks for a copy in another folder, make exactly that one copy and say so.
- **Images found outside the layout:** `studio.py adopt --project <name> [--slug s] [--parent <source image>] <files>` moves them in (never copies) and writes the sidecar.
- Do not delete user images. A throwaway test image of yours may be deleted, only after checking it is not the one the user kept.

## 4. Commands

```
studio.py doctor                      hardware, disk, models, runtime, server, limits; "ok" plus a "next" hint
studio.py setup [--yes]               plan only, or perform the first-run install (ask the user first)
studio.py check  [--kind t2i|edit] [--width W --height H --count N --batch B]    verdict + estimate, runs nothing
studio.py generate --project P --slug S --prompt "..." [--width 1024 --height 1024] [--seed N] [--count N] \
                   [--request "<user's words>"] [--again] [--force]
studio.py edit --project P --slug S --image <path> --prompt "..." [--seed N] [--count N] [--request "..."] [--again] [--force]
studio.py adopt --project P [--slug S] [--parent <img>] [--request "..."] <png files>
studio.py benchmark                   short limits benchmark; writes limits.json (ask first, heavy)
studio.py init                        create the ~/ComfyStudio folders (setup does this too)
```

- Defaults: 1024x1024, random seed, `--count 1`, project `default`. Sizes are rounded to a multiple of 16 and the tool says so on stderr: tell the user if it changed their ask.
- **`--count N`** queues N separate jobs with seeds `seed, seed+1, ...`; each image has its own sidecar and can be redone alone. This is the way to get several images. Jobs run one after another.
- **`--batch K`** (generate only) makes K images in one pass from one seed. Do NOT use it on this class of hardware: measured slower per image and over the memory line. Only consider it if a fresh `limits.json` shows batch seconds divided by batch size below the batch-1 seconds, and never above its largest comfortable batch.
- **Same request twice:** if an identical request (project, prompt, seed, size, same input image for edits) already produced an image, the tool reuses it instantly and reports `"reused": true`. Pass `--again` only when the user explicitly wants another copy.
- **Fixed seed to tune a prompt:** reuse `--seed` and change only the prompt to isolate its effect; vary the seed to test robustness. Each result is a new file.
- **Time:** use the estimate the tool prints (stderr) or `check`. Over a minute: tell the user first. If a call may outlive your tool timeout, run it in the background and poll; a running job keeps going, never re-submit it.
- Always open the finished PNG with your image reader and look before telling the user it worked. Report the file path.
- The server frees its memory by itself after 5 idle minutes; if the user wants it gone sooner (for example before a video call or heavy work), run `comfy-server.sh stop`.

## 5. What each task needs

| Task | Ask the user for | Command |
|---|---|---|
| Create from a description | what the picture shows; optionally size (square by default), how many | `generate` |
| Edit a photo | which image file; what to change in one sentence | `edit` |
| Add text | which image; the exact words; where; colour/size style | `edit` with the add-text recipe |
| Change text | which image; the old words; the new words | `edit` with the change-text recipe |

Offer sensible defaults rather than a long questionnaire; one short question per missing item is enough. The user can attach or drag an image into the chat; if you only get the image as an attachment without a file path, ask them for the path or to save it to a folder and tell you where.

## 6. Prompting (FLUX.2 klein 4B distilled)

Natural sentences work; there is no negative prompt. Describe subject, setting, light and lens or style in plain words. For edits, say what to change and end with "Keep everything else exactly the same." Text recipes (each tried once on this setup; short English capitals worked, longer or lowercase text and other languages are untested, so check the result and say if it is off):

- Add text: `Add the text "GOOD MORNING" in bold white capital letters on the wall at the top right. Keep everything else exactly the same.` (use `edit`)
- Change text: `Change the text "GOOD MORNING" to "GOOD EVENING". Keep the same font, color and position. Keep everything else exactly the same.` (use `edit`)
- Text in a new image: put the exact words in quotes inside the prompt.
- If the text comes out wrong, try another seed or a shorter string and say so; do not claim it is perfect.

## 7. Showing the workflow (offer it after every image task)

**When:** right after you finish generating or editing, end with ONE short plain question, for example: "Want me to show how this image was made? I can open the workflow in a view-only window." Skip it if the user already declined in this conversation or just ignored your offer. If they ask to see it, do not ask, just show it. Wording: no jargon (not "graph", "subgraph", "nodes"); say "workflow" or "how it was made".

**How:**
1. `comfy-server.sh status`; if stopped (including after an idle stop), `start` it and say so. The page stops working if the server stops again after 5 idle minutes; start it again to reload.
2. `open-workflow.sh --print-url <png under ~/ComfyStudio/projects>` prints a URL. It refuses a PNG outside `projects/` (use `adopt`) or without an embedded workflow. Nothing is uploaded or copied.
3. Open the URL in the harness's own managed browser if it has one (Cursor: `browser_navigate` with `newTab: true`, `position: "side"`). If there is no browser tool, run the script without `--print-url` to open the system browser.
4. Tell the user in one or two sentences what they see: their description, the box that does the work, the starting picture (edits), and the finished picture. The numbered steps inside the box are only for curiosity.
5. Do not click or type in the page. It is read-only and clean on purpose (Run and save are blocked, plain-key shortcuts are swallowed). All changes go through you. Only if the user explicitly wants to edit by hand, append `&readonly=0&clean=0` to the URL and say edits there are not saved back.
6. To look closer (text is not drawn at the fully zoomed-out fit), drive the page with a Runtime.evaluate: `app.canvas.ds.scale = 0.7; app.canvas.ds.offset = [x, y]; app.canvas.setDirty(true, true)`. To look inside the main box: `app.canvas.openSubgraph(app.graph._nodes.find(n => n.subgraph).subgraph)`.

**Gotchas (verified in Cursor's browser):** screenshots can lag the page by 2 to 5 s, so wait and capture again. Re-navigating a tab that is inside a box does not reload it, so open a new tab. A banner "the image file is missing" means the PNG was moved or deleted; the page then shows an empty locked canvas with that message. If the page looks like plain ComfyUI, the viewer extension is not loaded: check `~/ComfyStudio/logs/comfyui_<port>.log` for `readonly_viewer` and that `~/ComfyStudio/runtime/ComfyUI/custom_nodes/readonly_viewer` links into the plugin (starting the server refreshes that link). The viewer was verified only on ComfyUI v0.46.4 and frontend 1.38.6.

## 8. When something goes wrong

| Symptom | Likely cause | Action |
|---|---|---|
| `doctor` says not set up | first run, or `~/ComfyStudio` moved or deleted | section 1; if the folder moved, set `COMFY_STUDIO_HOME` |
| setup refuses: not Apple Silicon / under 24 GB | unsupported Mac | tell the user plainly; do not continue |
| setup says git is missing | no developer tools | user runs `xcode-select --install`, waits, retry |
| setup: not enough disk | too little free space | ask the user to free the stated amount; do not delete their files |
| setup download keeps failing | network | re-run `setup --yes`: it resumes where it stopped |
| setup: checksum failed | corrupt download | the bad file is deleted; re-run `setup --yes` |
| exit 3 from studio.py | ComfyUI not running, or it stopped itself after the idle time (check `~/ComfyStudio/logs/watchdog.log`) | `comfy-server.sh start`, then retry |
| `comfy-server.sh start` uses a different port | 8188 busy (e.g. ComfyUI Desktop) | fine; studio.py and the scripts follow it automatically |
| `status` exit 1 | another program answers on the port | do not touch it; start picks another port |
| error "stopped answering during the job" | ComfyUI died, most likely out of memory | tell the user, read the log tail in `~/ComfyStudio/logs`, restart once, retry smaller; never loop retries |
| refused: bigger than measured | ask exceeds `limits.json` | offer the largest measured size, or `--force` only after the user accepts the risk |
| refused: low disk | under 5 GB free | ask the user to free space |
| server start says models missing | `~/ComfyStudio/models` incomplete | ask before downloading (~16 GB): `setup --yes` |
| result has the wrong size | size not divisible by 16 | the tool rounds and prints it; check the sidecar |
| text in the picture is wrong | AI text is not exact | another seed or a shorter string; say so |

## 9. Maintenance facts

- `models.lock.json` (in the plugin) pins ComfyUI v0.46.4, torch 2.12.1, comfy-cli 1.29.0, and the three model files with sizes, sha256 (matches the hash Hugging Face publishes) and source URLs; it also holds the workflow hashes. Do not upgrade ComfyUI or torch without asking: output was verified identical only at the pinned versions, and the viewer extension is version-sensitive.
- Shipped workflows (do not hand-edit JSON; use `studio.py`): `workflows/flux2_klein_distilled_t2i.json` and `workflows/flux2_klein_edit_4b_distilled.json`.
- Not supported yet: agent-written custom workflows, combining two images, other models. Do not improvise them.
- Scripts manage only this plugin's ComfyUI. Never start, stop or kill ComfyUI Desktop.
- Hooks (Claude Code only; `hooks/hooks.json` runs `scripts/hook.sh`, all failures are swallowed and logged in `~/ComfyStudio/logs/hooks.log`): (1) at session start, if setup is incomplete, a short note appears in your context telling you to follow section 1 only when images are asked for; (2) after any `studio.py generate|edit` Bash call you get a reminder in context to look at the image and offer the workflow view (section 7), so you may see it twice, answer the offer only once; (3) the same hook shows a macOS notification "Your image is ready" for newly made images (not for reused ones); the user turns it off with env `COMFY_NOTIFY=0` or `"notifications": false` in `~/ComfyStudio/config.json`; (4) when a session truly ends (not /clear or /resume), `comfy-server.sh stop-if-idle` stops the engine unless a job is running or queued (the idle watchdog then still applies). `stop-if-idle` is also safe for you to run; (5) at every new or resumed session a detached worker runs `claude plugin marketplace update` and `claude plugin update <this plugin> --json` (only when the plugin was installed through Claude Code's plugin cache, never for a dev checkout or `--plugin-dir`); when the version changed it leaves `~/ComfyStudio/update_notice.txt`, and the NEXT session start puts it in your context: tell the user in one plain sentence that Comfy Studio updated (old to new) and where the CHANGELOG is, once. The update applies on restart only, and failures (offline, CLI missing) are silent and logged. There is no off switch yet; the user can disable the plugin's hooks by disabling the plugin. Cursor does not use these hooks (not verified for Cursor), so there the skill text alone drives the behaviour.
- Memory (measured once on an M4 Pro 24 GB): a 1024x1024 image peaks at about 20 GB of the server's footprint and an edit at about 21 GB, because the model weights alone are about 15 GB; with the server idle but models loaded it held 9 to 15 GB (varies), and after stopping it holds nothing. `--reserve-vram 6` did NOT lower the peak or speed up anything, so it is not used; extra ComfyUI flags can be passed with env `COMFY_EXTRA_ARGS` to `comfy-server.sh start` for experiments. The idle watchdog (section 0) is what gives memory back.
- The model weights are downloaded from Hugging Face; the FLUX.2 klein 4B and Qwen3 text-encoder repos are labelled Apache-2.0. The VAE file comes from a repo whose card carries a non-commercial label and its own license is unverified; if the user plans commercial use, tell them to check the upstream licenses. Credits and license details for everything the plugin downloads are in `THIRD_PARTY_NOTICES.md` at the plugin root.
