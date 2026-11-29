#!/usr/bin/env bash
set -euo pipefail

inkling_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
runtime="${INKLING_RUNTIME:-$inkling_dir/runtime-vulkan/llama-server}"
model="${INKLING_MODEL:-$inkling_dir/models/Inkling-2-Mini-UD-Q3_K_XL.gguf}"
context="${INKLING_CONTEXT:-2048}"

[[ -x "$runtime" ]] || {
    echo "Inkling runtime is missing; run: python3 inkling/prepare_local.py" >&2
    exit 1
}
[[ -f "$model" ]] || {
    echo "Inkling model is missing; run: python3 inkling/prepare_local.py" >&2
    exit 1
}

export LD_LIBRARY_PATH="$(dirname -- "$runtime")${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
exec "$runtime" \
    --model "$model" --alias inkling-2-mini-q3-local \
    --host 127.0.0.1 --port 8183 \
    --ctx-size "$context" --parallel 1 --batch-size 128 --ubatch-size 64 \
    --threads 4 --threads-batch 4 --fit on --fit-target 768 --fit-ctx "$context" \
    --load-mode mmap --log-verbosity 4 \
    --jinja --reasoning-effort low \
    --temp 1.0 --top-p 1.0 --top-k 0 --min-p 0.0
