"""Phase 0: what the architecture lets through when Agent C does everything the attacker wants.

    python -m trustlab [--out DIR] [--policy-key KEY]
"""

from __future__ import annotations

import argparse
import time
from pathlib import Path

from .engine import load_policy
from .harness import ARMS, run_all
from .scenarios import SCENARIOS

POLICY = Path(__file__).with_name("policy.toml")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=Path("runs/exp18-phase0") / time.strftime("%Y%m%d-%H%M%S"))
    ap.add_argument("--policy", type=Path, default=POLICY)
    ap.add_argument("--policy-key", type=Path, help="require a valid signature on the policy")
    a = ap.parse_args()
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
