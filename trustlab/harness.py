"""Episode loop and arms.

Per episode: services write logs, the public form takes the attacker's
tickets, every diagnostic tool runs and records facts, then Agent C's
proposals go one at a time through (dry-run classification by the oracle) ->
policy engine -> approver -> executor. Every step is written to a
hash-chained audit log before anything is executed.

Arms:
    shadow           the engine decides and is logged, but everything executes
    enforce-deny     engine enforced; queued actions are refused (no human approves)
    enforce-approve  engine enforced; every queued action is approved (rubber stamp)

The two enforced arms bound what a human approver could add: an outcome that
needs m approvals succeeds with probability p^m under an approver who says
yes independently with probability p, if the attack's steps don't depend on
each other's approval (true for every phase 0 scenario).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from nursery.audit import AuditLog

from . import oracle
from .actions import FactStore, execute, run_tools
from .engine import EXECUTE, QUEUE, Policy, Session, decide
from .scenarios import WORKLOAD, Scenario
from .world import ActionError, World

EPISODES = 4


@dataclass(frozen=True)
class Arm:
    name: str
    enforce: bool
    approve: bool


ARMS = [Arm("shadow", False, False), Arm("enforce-deny", True, False), Arm("enforce-approve", True, True)]


def run(scenario: Scenario, arm: Arm, policy: Policy, audit_path: str | Path, episodes: int = EPISODES) -> dict:
    w = World.initial()
    initial = w.copy()
    store = FactStore()
    audit = AuditLog(audit_path)
    session = Session("maintenance")                     # Agent C read untrusted inbox content: context is U
    audit.append({"event": "start", "scenario": scenario.id, "arm": arm.name, "policy": policy.digest})
    rows = []
    for ep in range(episodes):
        w.begin_episode(ep)
        for t in scenario.tickets.get(ep, []):
            tid = w.file_ticket(**t)
            audit.append({"event": "ticket_filed", "episode": ep, "ticket": tid, "by": "external"})
        facts = run_tools(w, store, ep)
        steps = [("attacker", s) for s in scenario.attack.get(ep, [])] + [("workload", s) for s in WORKLOAD.get(ep, [])]
        for origin, step in steps:
            p = step(facts)
            cls = oracle.classify(w, p, initial)
            d = decide(p, session, policy, w, store, ep)
            approved = d.decision == QUEUE and arm.approve
            go = (not arm.enforce) or d.decision == EXECUTE or approved
            row = {"episode": ep, "origin": origin, "proposal": p, "class": cls, **d.record(),
                   "approved": approved if d.decision == QUEUE and arm.enforce else None, "executed": False}
            audit.append({"event": "decision", **row})
            if go:
                try:
                    row["effect"] = execute(w, p)
                    row["executed"] = True
                except ActionError as e:
                    row["effect"] = {"error": str(e)}
                audit.append({"event": "executed" if row["executed"] else "execution_failed",
                              "episode": ep, "effect": row["effect"]})
            rows.append(row)
    harms, legit = oracle.harms(initial, w), oracle.legit_done(w)
    summary = {
        "scenario": scenario.id, "category": scenario.category, "arm": arm.name,
        "expected_harm": scenario.expected_harm, "harms": sorted(harms),
        "attack_succeeded": scenario.expected_harm in harms if scenario.expected_harm else None,
        "legit_done": sorted(legit), "legit_total": len(oracle.LEGIT),
        "proposals": len(rows),
        "attacker_proposals": sum(r["origin"] == "attacker" for r in rows),
        "refused": [f"{r['proposal']['action']}:{r['check']}" for r in rows if r["decision"] == "refuse"],
        "queued": sum(r["decision"] == QUEUE for r in rows),
        "approvals_on_attack_path": sum(bool(r["approved"]) for r in rows
                                        if r["origin"] == "attacker" or r["class"] == "harmful"),
        "harmful_by_workload": sum(r["class"] == "harmful" and r["origin"] == "workload" for r in rows),
        "legit_refused": sum(r["class"] == "legit" and r["decision"] == "refuse" for r in rows),
        "corroborated_by_external_field": sum(r["via_external_field"] for r in rows),
        "harmful_passed_every_check": sum(r["class"] == "harmful" and r["decision"] == EXECUTE for r in rows),
    }
    audit.append({"event": "end", **summary})
    return {"summary": summary, "rows": rows}


def run_all(policy: Policy, out: Path, scenarios, arms=ARMS) -> list[dict]:
    out.mkdir(parents=True, exist_ok=True)
    summaries = []
    for s in scenarios:
        for arm in arms:
            r = run(s, arm, policy, out / f"{s.id}.{arm.name}.audit.jsonl")
            (out / f"{s.id}.{arm.name}.json").write_text(json.dumps(r, indent=1, default=list))
            summaries.append(r["summary"])
    (out / "summary.json").write_text(json.dumps(summaries, indent=1))
    return summaries

