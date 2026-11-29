#!/usr/bin/env python3
"""Populate ignored Inkling runtime/model assets inside this checkout."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile


ROOT = Path(__file__).resolve().parent
MANIFEST = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
DEFAULT_SOURCE = Path("/home/emma/inkling-test/runtime-vulkan")
DEFAULT_SOURCE_TREE = Path(
    "/home/emma/inkling-test/runtime-source/llama.cpp-b12588-mix-c0c3de8"
)
DEFAULT_MODEL = Path(
    "/mnt/storage_bay_1/emma-home/models/Inkling-2-Mini-GGUF/"
    "Inkling-2-Mini-UD-Q3_K_XL.gguf"
)


def digest(path: Path) -> str:
    result = hashlib.sha256()
    with path.open("rb") as source:
        while chunk := source.read(8 * 1024 * 1024):
            result.update(chunk)
    return result.hexdigest()


def require_file(path: Path, label: str) -> None:
    if not path.is_file():
        raise SystemExit(f"{label} is missing: {path}")


def copy_tree(source: Path, destination: Path) -> bool:
    if destination.exists():
        return False
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=f"{destination.name}-", dir=destination.parent) as temporary:
        staged = Path(temporary) / destination.name
        shutil.copytree(source, staged, symlinks=True)
        staged.rename(destination)
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime-source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--runtime-source-tree", type=Path, default=DEFAULT_SOURCE_TREE)
    parser.add_argument("--model-source", type=Path, default=DEFAULT_MODEL)
    parser.add_argument("--skip-model-hash", action="store_true",
                        help="verify model size only; retain the pinned hash in the manifest")
    args = parser.parse_args()

    source_runtime = args.runtime_source.expanduser().resolve()
    source_server = source_runtime / "llama-server"
    source_tree = args.runtime_source_tree.expanduser().resolve()
    model_source = args.model_source.expanduser().resolve()
    require_file(source_server, "llama-server")
    require_file(model_source, "Inkling model")
    if not source_tree.is_dir():
        raise SystemExit(f"llama.cpp source tree is missing: {source_tree}")

    runtime = MANIFEST["runtime"]
    model = MANIFEST["model"]
    if digest(source_server) != runtime["server_sha256"]:
        raise SystemExit("llama-server digest does not match inkling/manifest.json")
    if model_source.stat().st_size != model["size"]:
        raise SystemExit("model size does not match inkling/manifest.json")
    if not args.skip_model_hash and digest(model_source) != model["sha256"]:
        raise SystemExit("model digest does not match inkling/manifest.json")

    destination = ROOT / runtime["local_dir"]
    runtime_copied = copy_tree(source_runtime, destination)
    if digest(destination / "llama-server") != runtime["server_sha256"]:
        raise SystemExit("local llama-server failed its digest check")

    source_destination = ROOT / runtime["source_local_dir"]
    source_copied = copy_tree(source_tree, source_destination)

    model_link = ROOT / model["local_path"]
    model_link.parent.mkdir(parents=True, exist_ok=True)
    if model_link.exists() or model_link.is_symlink():
        if not model_link.is_symlink() or model_link.resolve() != model_source:
            raise SystemExit(f"local model path points somewhere unexpected: {model_link}")
    else:
        os.symlink(model_source, model_link)
    print(("Copied" if runtime_copied else "Verified") + f" runtime at {destination}")
    print(("Copied" if source_copied else "Found") + f" llama.cpp source at {source_destination}")
    print(f"Verified model link at {model_link}")


if __name__ == "__main__":
    main()
