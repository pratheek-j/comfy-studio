# Third-party notices

Comfy Studio is a thin layer (scripts, two workflows, a viewer extension and an agent skill) on top of other people's
work. This file credits them. **None of the software or model files below is bundled in this repository**: setup
downloads each from its own source, and each keeps its own license. The license of this repository (MIT, see `LICENSE`)
covers only the files in this repository.

Licenses below were read from the upstream repositories or model cards on 2026-11-28. Upstream terms can change, so
check the linked sources before relying on them, in particular before any commercial use.

## Models (downloaded from Hugging Face at setup)

| What | By | License (as stated upstream) | Source |
|---|---|---|---|
| FLUX.2 [klein] 4B (distilled), the image model | Black Forest Labs | Apache-2.0 | [black-forest-labs/FLUX.2-klein-4B](https://huggingface.co/black-forest-labs/FLUX.2-klein-4B) |
| Qwen3-4B, the text encoder (`qwen_3_4b.safetensors`) | Qwen team, Alibaba Cloud | Apache-2.0 (card of `Qwen/Qwen3-4B`) | [Qwen/Qwen3-4B](https://huggingface.co/Qwen/Qwen3-4B) |
| ComfyUI-format repackaging of the files above | Comfy Org | Apache-2.0 (card says "Repackaged model files for ComfyUI") | [Comfy-Org/Flux-2-Klein-4B](https://huggingface.co/Comfy-Org/Flux-2-Klein-4B) |
| FLUX.2 VAE (`flux2-vae.safetensors`) | Black Forest Labs, repackaged by Comfy Org | **Unclear for this file** (see below) | [Comfy-Org/Flux-2-Dev](https://huggingface.co/Comfy-Org/Flux-2-Dev) |

About the VAE: the repository it is downloaded from is labelled `flux-1-dev-non-commercial-license` on Hugging Face
(its base model, `black-forest-labs/FLUX.2-dev`, is labelled `flux-non-commercial-license`). I could not read the
upstream terms (the base repository is gated), so I cannot say which license applies to the VAE file itself. The
Apache-2.0 klein repository also has a `flux2-vae.safetensors`, but it uses different tensor names, so it is not a
drop-in replacement and has not been tested here. If you plan commercial use, check the VAE's terms yourself.

The model files are checked against the sha256 values in `models.lock.json` after download; those values match the
hashes Hugging Face publishes for the files.

## Software (installed at setup)

| What | By | License | Source |
|---|---|---|---|
| ComfyUI v0.46.4, the engine that runs the workflows | Comfy Org (originally comfyanonymous) | GPL-3.0 | [Comfy-Org/ComfyUI](https://github.com/Comfy-Org/ComfyUI) |
| comfy-cli 1.29.0, command-line client for ComfyUI | Comfy Org | GPL-3.0 | [Comfy-Org/comfy-cli](https://github.com/Comfy-Org/comfy-cli) |
| uv, used to create the Python environments | Astral | Apache-2.0 or MIT | [astral-sh/uv](https://github.com/astral-sh/uv) |
| PyTorch 2.12.1 (plus torchvision, torchaudio) | PyTorch contributors | see its repository | [pytorch/pytorch](https://github.com/pytorch/pytorch) |
| ComfyUI's own Python requirements | various | each under its own license | installed from [ComfyUI's requirements.txt](https://github.com/Comfy-Org/ComfyUI/blob/v0.46.4/requirements.txt) |

ComfyUI is cloned and run as a separate program inside `~/ComfyStudio/runtime`. The viewer extension in
`extensions/readonly_viewer/` is loaded into ComfyUI's process and imports its modules, and ComfyUI is GPL-3.0. This
repository licenses the extension under MIT, which is compatible with the GPL, but this is not legal advice: if the
distinction matters for your use, ask a lawyer.

## Workflows

`workflows/flux2_klein_distilled_t2i.json` and `workflows/flux2_klein_edit_4b_distilled.json` are modified copies of the
ComfyUI templates `image_flux2_klein_text_to_image` and `image_flux2_klein_image_edit_4b_distilled` from
[Comfy-Org/workflow_templates](https://github.com/Comfy-Org/workflow_templates). Changes: only the 4B distilled bf16
route is kept, nodes are renamed and annotated in plain language, and the edit workflow is limited to one input image.

That repository is licensed under the MIT License, whose notice is reproduced here as it requires:

```
MIT License

Copyright (c) 2023-present Comfy Org

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## Thanks

To the ComfyUI and Comfy Org maintainers, Black Forest Labs for releasing klein under Apache-2.0, the Qwen team, and
Astral and the PyTorch project for the tools underneath.
