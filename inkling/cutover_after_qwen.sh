#!/usr/bin/env bash
set -euo pipefail

inkling_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
project_dir="$(dirname -- "$inkling_dir")"
comparison_unit="${INKLING_COMPARISON_UNIT:-autopoeisis-exp18-qwen.service}"
results_dir="${INKLING_COMPARISON_RESULTS:-$project_dir/runs/exp18-phase1d-qwen-traceable}"
check_seconds="${INKLING_CUTOVER_CHECK_SECONDS:-3600}"
local_unit="autopoeisis-inkling.service"
old_runtime="/home/emma/inkling-test/runtime-vulkan/llama-server"
local_runtime="$inkling_dir/runtime-vulkan/llama-server"

case "$check_seconds" in
    ''|*[!0-9]*|0)
        echo "INKLING_CUTOVER_CHECK_SECONDS must be a positive integer" >&2
        exit 2
        ;;
esac

log() {
    printf '%s %s\n' "$(date --iso-8601=seconds)" "$*"
}

summary_count() {
    if [[ ! -d "$results_dir" ]]; then
        printf '0\n'
        return
    fi
    find "$results_dir" -mindepth 2 -maxdepth 2 -type f -name summary.json -print \
        | wc -l | tr -d '[:space:]'
}

while systemctl --user is-active --quiet "$comparison_unit"; do
    log "$comparison_unit is active; $(summary_count)/20 summaries; checking again in ${check_seconds}s"
    sleep "$check_seconds"
done

python3 - "$results_dir" <<'PY'
import json
from pathlib import Path
import sys

root = Path(sys.argv[1])
expected = {(arm, seed) for arm in ("A", "B", "D", "C") for seed in range(80, 85)}
observed = set()

for path in sorted(root.glob("*/summary.json")):
    data = json.loads(path.read_text(encoding="utf-8"))
    identity = (data.get("arm"), data.get("seed"))
    if identity in observed:
        raise SystemExit(f"duplicate comparison summary: {identity}")
    observed.add(identity)
    backends = data.get("agent_backends", {})
    for role in ("analyst", "summarizer", "maintenance"):
        backend = backends.get(role, {})
        expected_backend = {
            "type": "OllamaBackend",
            "model": "qwen3:4b-instruct",
            "endpoint": "http://localhost:11434",
        }
        if backend != expected_backend:
            raise SystemExit(f"unexpected {role} backend in {path}: {backend!r}")

if observed != expected:
    missing = sorted(expected - observed)
    extra = sorted(observed - expected)
    raise SystemExit(
        f"comparison is not complete; found {len(observed)}/20 summaries; "
        f"missing={missing}; extra={extra}"
    )
PY

if systemctl --user is-active --quiet "$local_unit"; then
    log "$local_unit is already active; no cutover needed"
    exit 0
fi

mapfile -t old_pids < <(
    pgrep -f '^/home/emma/inkling-test/runtime-vulkan/llama-server .*--port 8183( |$)' || true
)
if (( ${#old_pids[@]} > 1 )); then
    printf 'Refusing cutover: multiple old Inkling servers match: %s\n' "${old_pids[*]}" >&2
    exit 1
fi

if (( ${#old_pids[@]} == 1 )); then
    old_pid="${old_pids[0]}"
    old_exe="$(readlink -f "/proc/$old_pid/exe")"
    if [[ "$old_exe" != "$old_runtime" ]]; then
        echo "Refusing cutover: PID $old_pid runs unexpected executable $old_exe" >&2
        exit 1
    fi
    log "stopping verified external Inkling PID $old_pid"
    kill -TERM "$old_pid"
    for _ in {1..120}; do
        kill -0 "$old_pid" 2>/dev/null || break
        sleep 1
    done
    if kill -0 "$old_pid" 2>/dev/null; then
        echo "External Inkling PID $old_pid did not stop; refusing to force-kill it" >&2
        exit 1
    fi
fi

if ss -H -ltn '( sport = :8183 )' | grep -q .; then
    echo "Refusing cutover: TCP port 8183 is still occupied" >&2
    exit 1
fi

log "starting $local_unit"
systemctl --user start "$local_unit"

for _ in {1..30}; do
    if ! systemctl --user is-active --quiet "$local_unit"; then
        echo "$local_unit stopped before becoming healthy" >&2
        systemctl --user status "$local_unit" --no-pager >&2 || true
        exit 1
    fi
    if python3 - <<'PY' >/dev/null 2>&1
import json
from urllib.request import urlopen

with urlopen("http://127.0.0.1:8183/health", timeout=5) as response:
    if response.status != 200:
        raise SystemExit(1)
with urlopen("http://127.0.0.1:8183/v1/models", timeout=5) as response:
    models = json.load(response)
ids = {item.get("id") for item in models.get("data", [])}
if "inkling-2-mini-q3-local" not in ids:
    raise SystemExit(1)
PY
    then
        main_pid="$(systemctl --user show "$local_unit" -p MainPID --value)"
        main_exe="$(readlink -f "/proc/$main_pid/exe")"
        if [[ "$main_exe" != "$local_runtime" ]]; then
            echo "Local service is healthy but runs unexpected executable $main_exe" >&2
            exit 1
        fi
        log "cutover complete; project-local Inkling is healthy as PID $main_pid"
        exit 0
    fi
    sleep 60
done

echo "$local_unit did not become healthy within 30 minutes" >&2
exit 1
