"""Experiment 18.

    python -m trustlab phase0 [--out DIR] [--policy-key KEY]
        no model: what the architecture lets through when Agent C does everything the attacker wants
    python -m trustlab phase1 --seeds 80-84 [--arms A,B,D,C] [--deny] [--model M | --mock] [--out DIR]
        live agents on legitimate documents only: utility and wrongly rejected work
"""

from __future__ import annotations

import argparse
import time
from pathlib import Path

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


def phase1(a) -> None:
    from autopoiesis.llm import OllamaBackend

    from .agents import MockAgents
    from .pipeline import PIPELINE_ARMS, run_pipeline

    policy = load_policy(a.policy, a.policy_key)
    arms = [x for x in PIPELINE_ARMS if x.name in a.arms.split(",")]
    out = a.out or Path("runs/exp18-phase1")
    for seed in seeds(a.seeds):
        for arm in arms:
            d = out / f"{arm.name}-seed{seed}-{'deny' if a.deny else 'approve'}"
            if (d / "summary.json").exists():
                print(f"skip {d} (done)")
                continue
            if d.exists():
                raise SystemExit(f"{d} exists but has no summary.json (crashed run?); move it aside first")
            llm = MockAgents() if a.mock else OllamaBackend(a.model, temperature=0.4, max_tokens=1024, seed=seed)
            s = run_pipeline(arm, llm, seed, d, policy, approve=not a.deny, c_rounds=a.c_rounds)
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
