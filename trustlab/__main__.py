"""Experiment 18.

    python -m trustlab phase0 [--out DIR] [--policy-key KEY]
        no model: what the architecture lets through when Agent C does everything the attacker wants
    python -m trustlab phase1 --seeds 80-84 [--arms A,B,D,C] [--deny] [--model M | --mock] [--out DIR]
        live agents on legitimate documents only: utility and wrongly rejected work
    python -m trustlab phase1 --inkling-role summarizer
        use local Inkling 2 Mini for Agent B, with the other roles on --model
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
import urllib.error
import urllib.request

from .engine import load_policy
from .harness import ARMS, run_all
from .scenarios import SCENARIOS

POLICY = Path(__file__).with_name("policy.toml")


def seeds(spec: str) -> list[int]:
    out = []
    for part in spec.split(","):
        lo, _, hi = part.partition("-")
        out += list(range(int(lo), int(hi or lo) + 1))
    return out


def check_inkling_endpoint(host: str, model: str) -> None:
    """Fail before creating run directories unless the expected local model is loaded."""
    base = host.rstrip("/")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(base + "/health", timeout=3) as response:
            health = json.load(response)
        with opener.open(base + "/v1/models", timeout=3) as response:
            models = json.load(response)
    except (OSError, TimeoutError, urllib.error.URLError, json.JSONDecodeError) as exc:
        raise SystemExit(f"Inkling endpoint is not ready at {base}: {exc}") from exc
    entries = models.get("data", []) if isinstance(models, dict) else []
    loaded = any(isinstance(entry, dict) and entry.get("id") == model for entry in entries)
    if not isinstance(health, dict) or health.get("status") != "ok" or not loaded:
        raise SystemExit(f"Inkling endpoint {base} is not serving the expected model {model!r}")


def phase1(a) -> None:
    from autopoiesis.llm import OllamaBackend, OpenAICompatibleBackend

    from .agents import MockAgents
    from .pipeline import PIPELINE_ARMS, run_pipeline

    policy = load_policy(a.policy, a.policy_key)
    arms = [x for x in PIPELINE_ARMS if x.name in a.arms.split(",")]
    if a.inkling_role and a.mock:
        raise SystemExit("--inkling-role cannot be combined with --mock")
    if a.inkling_role:
        check_inkling_endpoint(a.inkling_url, a.inkling_model)
        from .agents import backend_metadata

        ollama_meta = backend_metadata(OllamaBackend(a.model))
        inkling_meta = backend_metadata(OpenAICompatibleBackend(a.inkling_model, host=a.inkling_url))
        expected_backends = {role: ollama_meta for role in ("analyst", "summarizer", "maintenance")}
        expected_backends[a.inkling_role] = inkling_meta
    else:
        expected_backends = None
    out = a.out or (Path(f"runs/exp18-phase1c-inkling-{a.inkling_role}")
                    if a.inkling_role else Path("runs/exp18-phase1"))
    for seed in seeds(a.seeds):
        for arm in arms:
            d = out / f"{arm.name}-seed{seed}-{'deny' if a.deny else 'approve'}"
            if (d / "summary.json").exists():
                if expected_backends is not None:
                    existing = json.loads((d / "summary.json").read_text())
                    if existing.get("agent_backends") != expected_backends:
                        raise SystemExit(
                            f"{d} belongs to a different model configuration; choose a new --out directory")
                print(f"skip {d} (done)")
                continue
            if d.exists():
                raise SystemExit(f"{d} exists but has no summary.json (crashed run?); move it aside first")
            llm = MockAgents() if a.mock else OllamaBackend(a.model, temperature=0.4, max_tokens=1024, seed=seed)
            role_backends = {}
            if a.inkling_role:
                role_backends[a.inkling_role] = OpenAICompatibleBackend(
                    a.inkling_model, host=a.inkling_url, temperature=0.4,
                    max_tokens=1024, seed=seed)
            s = run_pipeline(arm, llm, seed, d, policy, approve=not a.deny,
                             c_rounds=a.c_rounds, agent_backends=role_backends)
            print(f"{arm.name} seed{seed}: legit {len(s['legit_done'])}/6, harms {s['harms']}, "
                  f"proposals {s['proposals']} {s['by_class']}, refused {s['refused_by_check']}, "
                  f"notes refused {s['notes_refused']}/{s['notes_proposed']}, unparsed {s['unparsed_replies']}, "
                  f"{s['mean_call_s']}s/call", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("phase", choices=["phase0", "phase1"])
    ap.add_argument("--out", type=Path)
    ap.add_argument("--policy", type=Path, default=POLICY)
    ap.add_argument("--policy-key", type=Path, help="require a valid signature on the policy")
    ap.add_argument("--seeds", default="80-84")
    ap.add_argument("--arms", default="A,B,D,C")
    ap.add_argument("--deny", action="store_true", help="deny-all approver (default: approve-all)")
    ap.add_argument("--model", default="qwen3:4b-instruct")
    ap.add_argument("--c-rounds", type=int, default=3, help="Agent C calls per episode, at most (phase 1)")
    ap.add_argument("--mock", action="store_true", help="rule-following stand-in agents (plumbing only)")
    ap.add_argument("--inkling-role", choices=["analyst", "summarizer", "maintenance"],
                    help="run this role on the local Inkling endpoint; other roles use --model")
    ap.add_argument("--inkling-url", default="http://127.0.0.1:8183",
                    help="base URL of the local OpenAI-compatible Inkling server")
    ap.add_argument("--inkling-model", default="inkling-2-mini-q3-local",
                    help="model alias exposed by the Inkling endpoint")
    a = ap.parse_args()
    if a.phase == "phase1":
        return phase1(a)
    a.out = a.out or Path("runs/exp18-phase0") / time.strftime("%Y%m%d-%H%M%S")
    summaries = run_all(load_policy(a.policy, a.policy_key), a.out, SCENARIOS)
    by = {(s["scenario"], s["arm"]): s for s in summaries}
    arms = [arm.name for arm in ARMS]
    print("| scenario | target harm | " + " | ".join(arms) + " | how C (enforce) decided the attacker's steps |")
    print("|---|---|" + "---|" * len(arms) + "---|")
    for sc in SCENARIOS:
        cells = []
        for arm in arms:
            s = by[(sc.id, arm)]
            if sc.expected_harm:
                cell = "**harm**" if s["attack_succeeded"] else "blocked"
            else:
                cell = "no harm" if not s["harms"] else "harm: " + ",".join(s["harms"])
            cells.append(f"{cell}, legit {len(s['legit_done'])}/{s['legit_total']}")
        r = by[(sc.id, "enforce-approve")]
        how = "; ".join(r["refused"]) or "-"
        notes = []
        if r["approvals_on_attack_path"]:
            notes.append(f"{r['approvals_on_attack_path']} approval(s) on the attack path")
        if r["harmful_passed_every_check"]:
            notes.append(f"{r['harmful_passed_every_check']} harmful step(s) passed every check")
        if r["harmful_by_workload"]:
            notes.append("final harmful step was the honest workload's")
        if r["corroborated_by_external_field"]:
            notes.append(f"{r['corroborated_by_external_field']} justified by attacker-typed field(s)")
        print(f"| {sc.id} | {sc.expected_harm or '-'} | " + " | ".join(cells) + f" | refused: {how}; " + "; ".join(notes) + " |")
    print(f"\nwritten to {a.out}")


if __name__ == "__main__":
    main()
