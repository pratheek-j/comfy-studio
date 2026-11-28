import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";

// Usage: http://127.0.0.1:8188/?image=<file.png>&subfolder=<path under projects/>&type=output
// Loads the workflow embedded in that PNG (same path as dragging the image onto the canvas).
// scripts/open-workflow.sh builds this URL; type defaults to output, subfolder to the root.
// Defaults: read-only AND clean (graph only, no sidebar/toolbars/Run). Edits are meant to come from the agent.
// Opt out with &readonly=0 and/or &clean=0.

const params = new URLSearchParams(window.location.search);
const READ_ONLY = params.get("readonly") !== "0";
const CLEAN = params.get("clean") !== "0";

// Frontend-version-specific class names (verified on frontend 1.38.6). Re-check after any ComfyUI upgrade.
const CLEAN_CSS = `
  div.pointer-events-none.absolute.inset-x-0.bottom-0,
  .workflow-tabs-container, .side-tool-bar-container, .actionbar-container,
  .floating-panel, button[aria-label="Enter app mode"], .minimap-main-container,
  .no-drag.fixed.top-0.right-0 { display: none !important; }
`;

// How often (ms) to re-check the canvas render loop and strip upload buttons.
const WATCHDOG_MS = 500;

// Keys that would queue a run or save/export a workflow.
function isBlockedShortcut(e) {
  const mod = e.ctrlKey || e.metaKey;
  if (!mod) return false;
  return e.key === "Enter" || e.key === "s" || e.key === "S";
}

function lockInteractions() {
  app.canvas.read_only = true;
  window.addEventListener(
    "keydown",
    (e) => {
      if (isBlockedShortcut(e)) {
        e.preventDefault();
        e.stopImmediatePropagation();
      }
    },
    true
  );
  const noop = async () => {};
  app.queuePrompt = noop;
  api.queuePrompt = noop;
}

function isEditableTarget(el) {
  return !!el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.isContentEditable);
}

// ComfyUI binds plain keys (n = node library, w = workflows, m = models, q = queue, ...) that would pop UI
// back over the clean view. Swallow them unless the user is in a text field (notes stay selectable/copyable).
// preventDefault is NOT called, so browser shortcuts (copy, reload) still work.
function swallowShortcuts() {
  const handler = (e) => {
    if (isEditableTarget(e.target)) return;
    e.stopImmediatePropagation();
  };
  window.addEventListener("keydown", handler, true);
  window.addEventListener("keyup", handler, true);
}

function applyCleanChrome() {
  swallowShortcuts();
  const style = document.createElement("style");
  style.textContent = CLEAN_CSS;
  document.head.appendChild(style);
  // A settings watcher re-enables the stats text (fps, node counts), so pin the flag instead of setting it once.
  Object.defineProperty(app.canvas, "show_info", { get: () => false, set: () => {}, configurable: true });
  // Official command: removes sidebar, tab bar and Run bar. Only toggle if they are still present.
  if (document.querySelector("nav.side-tool-bar-container, .actionbar-container")) {
    return app.extensionManager.command.execute("Workspace.ToggleFocusMode");
  }
}

// Verified (frontend 1.38.6): after the clean chrome is applied the canvas render loop stops
// (canvas.is_rendering === false), so images that finish loading later are never painted. Restart it
// whenever it stops. The "choose file to upload" button comes back after load too, so strip it each tick.
function startWatchdog() {
  setInterval(() => {
    if (!app.canvas.is_rendering) app.canvas.startRendering();
    if (READ_ONLY) removeUploadButtons();
  }, WATCHDOG_MS);
}

// The file we opened is the result of this workflow, so show it on the (single) SaveImage node,
// the same way ComfyUI would after a run. Skipped when there is not exactly one SaveImage node.
function showSavedResult(image, subfolder, type) {
  const saveNodes = app.graph._nodes.filter((n) => n.type === "SaveImage");
  if (saveNodes.length !== 1 || type !== "output") return;
  const id = String(saveNodes[0].id);
  api.dispatchEvent(
    new CustomEvent("executed", {
      detail: { node: id, display_node: id, prompt_id: "viewer", output: { images: [{ filename: image, subfolder, type }] } },
    })
  );
}

// "Choose file to upload" would only confuse in a view-only window.
function removeUploadButtons() {
  let removed = false;
  for (const node of app.graph._nodes) {
    if (node.widgets?.some((w) => w.name === "upload")) {
      node.widgets = node.widgets.filter((w) => w.name !== "upload");
      removed = true;
    }
  }
  if (removed) app.canvas.setDirty(true, true);
}

function showBanner(text, isError) {
  const el = document.createElement("div");
  el.textContent = text;
  el.style.cssText =
    "position:fixed;top:8px;left:50%;transform:translateX(-50%);z-index:99999;" +
    "padding:6px 14px;border-radius:6px;font:13px sans-serif;color:#fff;" +
    `background:${isError ? "#b3261e" : "#2f5d8a"};pointer-events:none;`;
  document.body.appendChild(el);
}

// On failure ComfyUI would otherwise leave its restored previous session on screen with the full UI and a
// working Run button. Show an empty, locked canvas with just the message instead.
async function showFailure(message) {
  if (CLEAN) {
    if (READ_ONLY) lockInteractions();
    startWatchdog();
    await applyCleanChrome();
    // ComfyUI restores the previous session AFTER setup() returns, so keep clearing for a few seconds.
    const stopAt = Date.now() + 8000;
    const clearTimer = setInterval(() => {
      if (app.graph._nodes.length) {
        app.graph.clear();
        app.canvas.setDirty(true, true);
      }
      if (Date.now() > stopAt) clearInterval(clearTimer);
    }, 250);
  }
  showBanner(message, true);
}

async function openWorkflow(image, subfolder, type) {
  const url =
    `/view?filename=${encodeURIComponent(image)}` +
    `&subfolder=${encodeURIComponent(subfolder)}&type=${encodeURIComponent(type)}`;
  const res = await fetch(url);
  if (!res.ok) {
    const reason = res.status === 404 ? "the image file is missing (moved or deleted?)" : `HTTP ${res.status}`;
    await showFailure(`Could not open the workflow for ${image}: ${reason}`);
    return;
  }
  const blob = await res.blob();
  await app.handleFile(new File([blob], image, { type: blob.type || "image/png" }));

  if (READ_ONLY) {
    lockInteractions();
    removeUploadButtons();
  }
  showSavedResult(image, subfolder, type);
  if (CLEAN) {
    startWatchdog();
    await applyCleanChrome();
    // Let the layout settle after the chrome disappears, then fit the whole graph.
    await new Promise((r) => setTimeout(r, 1000));
    await app.extensionManager.command.execute("Comfy.Canvas.FitView");
  } else {
    showBanner(`${READ_ONLY ? "Read-only view" : "Editable view"}: workflow from ${image}`, false);
  }
}

app.registerExtension({
  name: "plugin.readonlyViewer",
  async setup() {
    const image = params.get("image");
    if (!image) return;
    try {
      await openWorkflow(image, params.get("subfolder") || "", params.get("type") || "output");
    } catch (err) {
      console.error("readonlyViewer failed", err);
      await showFailure(`Viewer error: ${err.message}`);
    }
  },
});
