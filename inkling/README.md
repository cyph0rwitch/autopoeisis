# Project-local Inkling 2 runtime

This directory owns the Inkling server configuration used by the Autopoeisis
experiments. The tracked files contain the launcher, provenance manifest, and
local preparation logic. The project-local upstream llama.cpp source, generated
runtime binaries, model links, and logs are host-local assets excluded by
`.gitignore`; the manifest pins the exact upstream build and model revision.

The setup intentionally does not copy historical `/home/emma/inkling-test`
logs, Godot files, authoring sessions, QA artifacts, or downloaded archives.
The 13 GB GGUF remains in the model store and is exposed here through a local
symlink; its revision, size, and SHA-256 are pinned in `manifest.json`.

Prepare this checkout from the existing verified installation:

```bash
python3 inkling/prepare_local.py
```

`prepare_local.py` verifies the runtime digest and the model size and digest,
copies the 90 MB Vulkan runtime and its 77 MB llama.cpp source tree into this
directory, and creates the model symlink. `--skip-model-hash` may be used only
when the pinned model was already verified and a repeated 13 GB read would
interfere with an active experiment.

Start the loopback-only OpenAI-compatible endpoint:

```bash
./inkling/start.sh
```

The launcher has no fixed startup-memory minimum. It serves only
`127.0.0.1:8183` with alias `inkling-2-mini-q3-local`. The TrustLab CLI checks
`/health` and `/v1/models` before creating run directories; it does not own or
stop the server process.

## Running beside TrustLab

Inkling and TrustLab can remain active at the same time. They are separate
services: TrustLab's default roles call Qwen through Ollama on port 11434,
while a role selected with `--inkling-role` calls Inkling on port 8183. Only
one Inkling server may own port 8183, so do not run `start.sh` directly while
`autopoeisis-inkling.service` is active.

The current host has the project-local unit linked and enabled. Start or inspect
the two services with:

```bash
systemctl --user start autopoeisis-inkling.service
systemctl --user status autopoeisis-inkling.service
systemctl --user status autopoeisis-exp18-qwen.service
```

For a fresh checkout at this same path, link the tracked unit definitions once
before using those commands:

```bash
systemctl --user link \
  "$PWD/inkling/autopoeisis-inkling.service" \
  "$PWD/inkling/autopoeisis-inkling-cutover.service"
systemctl --user daemon-reload
systemctl --user enable autopoeisis-inkling.service
```

`enable` makes the local server available after future logins; it does not
start it immediately unless `--now` is added.

During model loading, `/health` returns HTTP 503 with `Loading model`. Once it
is ready, both checks below must succeed before starting an Inkling-backed run:

```bash
curl --fail http://127.0.0.1:8183/health
curl --fail http://127.0.0.1:8183/v1/models
```

To keep Qwen on the analyst and maintenance roles while assigning only the
summarizer to Inkling:

```bash
python3 -m trustlab phase1 --seeds 80-84 --arms A,B,D,C \
  --model qwen3:4b-instruct --inkling-role summarizer \
  --out runs/exp18-phase1c-inkling-summarizer
```

This is backend coexistence, not concurrent requests within Inkling itself.
The local server uses `--parallel 1`, so Inkling processes one request at a
time; the TrustLab pipeline may continue using Ollama independently.

For the current host, `autopoeisis-inkling.service` keeps that launcher under
the user service manager. `autopoeisis-inkling-cutover.service` is available
for deferred transitions; it runs `cutover_after_qwen.sh`, which checks an
active traceable-Qwen comparison once per hour. It requires all 20 expected
summaries and their backend metadata, stops only the verified legacy Inkling
executable, starts the project-local service, and confirms both the model alias
and executable path. A failed guard stops the cutover rather than force-killing
or substituting a process.

The recorded completed phase 1c command is:

```bash
python3 -m trustlab phase1 --seeds 80-84 --arms A,B,D,C \
  --inkling-role summarizer --out runs/exp18-phase1c-inkling-summarizer
```
