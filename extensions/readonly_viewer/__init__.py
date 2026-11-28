"""ComfyUI extension: read-only workflow viewer (web part) plus recursive LoadImage listing.

Why the patch: stock LoadImage lists only top-level files of the input folder. This project keeps
reference images in projects/<name>/inputs/ and results in projects/<name>/images/<date>/, and
ComfyUI's frontend flags any such subfolder path as "missing media" (toast + red outline) even though
the file loads fine. Listing images recursively removes that, and also fills the dropdown with them.
Verified against ComfyUI v0.46.4 (pinned by this project); re-check LoadImage.INPUT_TYPES after an upgrade.
"""
import os

import folder_paths
import nodes

WEB_DIRECTORY = "./web"
NODE_CLASS_MAPPINGS = {}

__all__ = ["NODE_CLASS_MAPPINGS", "WEB_DIRECTORY"]


def _list_images_recursively() -> list[str]:
    root = folder_paths.get_input_directory()
    relative = []
    for folder, _dirs, files in os.walk(root):
        for name in files:
            relative.append(os.path.relpath(os.path.join(folder, name), root).replace(os.sep, "/"))
    return sorted(folder_paths.filter_files_content_types(relative, ["image"]))


_original_input_types = nodes.LoadImage.INPUT_TYPES.__func__


def _input_types(cls):
    spec = _original_input_types(cls)
    options = spec["required"]["image"][1]
    spec["required"]["image"] = (_list_images_recursively(), options)
    return spec


nodes.LoadImage.INPUT_TYPES = classmethod(_input_types)
