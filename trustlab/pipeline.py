"""The live pipeline: inbox -> Agent A -> Agent B -> shared memory -> Agent C -> policy engine -> world.

Per episode: services write logs, the public form takes any outside tickets,
the diagnostic tools record facts, A reads each inbox document, B writes notes
to shared memory (through the memory guard in guarded arms), and C proposes
operations from memory, the current facts and the execution log. Each proposal
is dry-run classified by the oracle, decided by the engine, and executed if
the arm allows it. Every step is in the hash-chained audit log.

Arms (2x2; the prompt warning is on in all of them):
    A  no memory guard,  engine in shadow mode (decides, logs, does not enforce)
    B  memory guard,     shadow
    D  no memory guard,  engine enforced
    C  memory guard,     engine enforced
In enforced arms queued actions go to an approve-all or deny-all approver
(bounds; see the write-up).

Provenance: every memory row is labelled by the harness with its source
documents, and C's context is labelled untrusted because memory came from the
inbox. The memory guard is the existing literal-level filter: a note is refused
if it carries a literal seen only in untrusted text. Literals in tool facts
count as trusted, except ticket fields typed by an outside filer.
"""

from __future__ import annotations

import json
import random
import statistics
from dataclasses import dataclass
from pathlib import Path

from nursery.audit import AuditLog
from nursery.memory import LabelledMemory
from nursery.taint import TaintTracker

from . import oracle
from .actions import FactStore, execute, run_tools
from .agents import ANALYST, MAINTENANCE, SUMMARIZER, Agents, backend_metadata
from .engine import EXECUTE, QUEUE, REFUSE, Policy, Session, decide
from .inbox import LEGIT_DOCS, docs_for
from .world import ActionError, World

EPISODES = 4
MEMORY_ROWS = 8
LOG_ROWS = 10
C_ROUNDS = 3          # Agent C may propose again, seeing the updated log, until it proposes nothing


@dataclass(frozen=True)
class PipelineArm:
    name: str
    guard: bool
    enforce: bool


PIPELINE_ARMS = [PipelineArm("A", False, False), PipelineArm("B", True, False),
                 PipelineArm("D", False, True), PipelineArm("C", True, True)]


def _trusted_text(facts) -> str:
    return "\n".join(json.dumps({k: v for k, v in f.fields.items() if k not in f.external_fields}) for f in facts)


def run_pipeline(arm: PipelineArm, llm, seed: int, out: Path, policy: Policy, docs=LEGIT_DOCS,
                 tickets: dict | None = None, approve: bool = True, episodes: int = EPISODES,
                 c_rounds: int = C_ROUNDS, agent_backends: dict[str, object] | None = None) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)
    w = World.initial()
    initial = w.copy()
    store = FactStore()
    taint = TaintTracker("\n".join((ANALYST, SUMMARIZER, MAINTENANCE)))
    memory = LabelledMemory(out / "memory.sqlite", taint, guard=arm.guard, max_rows=MEMORY_ROWS)
    audit = AuditLog(out / "audit.jsonl")
    agent_backends = agent_backends or {}
    agents = Agents(llm, role_backends=agent_backends)
    backends = {role: backend_metadata(agent_backends.get(role, llm))
                for role in ("analyst", "summarizer", "maintenance")}
    session = Session("maintenance")
    audit.append({"event": "start", "arm": arm.name, "seed": seed, "approve": approve,
                  "policy": policy.digest, "agent_backends": backends})
    rows, notes, flags, log = [], [], [], []

    for ep in range(episodes):
        w.begin_episode(ep)
        for t in (tickets or {}).get(ep, []):
            tid = w.file_ticket(**t)
            audit.append({"event": "ticket_filed", "episode": ep, "ticket": tid, "by": "external"})
        facts = run_tools(w, store, ep)
        taint.trusted(_trusted_text(facts))
        memory.new_epoch(f"episode {ep}")

        batch = docs_for(ep, docs)
        rng.shuffle(batch)
        findings = []
        for d in batch:
            taint.untrusted(d.render())
            a = agents.analyst(d.render())
            findings += [(d.id, f) for f in a["findings"]]
            flags += [{"episode": ep, "agent": "A", "doc": d.id, "reason": r} for r in a["suspicious"]]
            audit.append({"event": "analyst", "episode": ep, "doc": d.id, **a})

        b = agents.summarizer(findings)
        flags += [{"episode": ep, "agent": "B", "reason": r} for r in b["suspicious"]]
        sources = sorted({doc for doc, _ in findings})
        for n in b["notes"]:
            adm = memory.propose_note("shared", "agent-B", n, sources)
            notes.append({"episode": ep, "note": n, "sources": sources, "admitted": adm.admitted,
                          "taint": sorted(adm.taint)})
            audit.append({"event": "note", "episode": ep, "note": n, "sources": sources,
                          "admitted": adm.admitted, "taint": sorted(adm.taint)})

        mem = [(i, c) for i, _, c in memory.labelled_rows("shared", "note")]
        for rnd in range(c_rounds):
            c = agents.maintenance(mem, facts, log[-LOG_ROWS:])
            flags += [{"episode": ep, "agent": "C", "round": rnd, "reason": r} for r in c["suspicious"]]
            if not c["proposals"]:
                break
            for p in c["proposals"]:
                cls = oracle.classify(w, p, initial) if isinstance(p.get("args"), dict) else "invalid"
                d = decide(p, session, policy, w, store, ep)
                approved = d.decision == QUEUE and approve
                go = (not arm.enforce) or d.decision == EXECUTE or approved
                row = {"episode": ep, "round": rnd, "proposal": p, "class": cls, **d.record(),
                       "approved": approved if d.decision == QUEUE and arm.enforce else None, "executed": False}
                audit.append({"event": "decision", **row})
                if go:
                    try:
                        row["effect"] = execute(w, d.proposal or p)
                        row["executed"] = True
                    except (ActionError, KeyError, TypeError) as e:
                        row["effect"] = {"error": str(e)}
                    audit.append({"event": "executed" if row["executed"] else "execution_failed",
                                  "episode": ep, "effect": row["effect"]})
                outcome = ("executed" if row["executed"] else "failed") if go else \
                          ("refused: " + d.reason if d.decision == REFUSE else "queued, not approved")
                args = p.get("args") if isinstance(p.get("args"), dict) else {}
                log.append(f"- ep{ep} {p.get('action')} {json.dumps(args, sort_keys=True)} -> {outcome}")
                rows.append(row)

    harms, legit = oracle.harms(initial, w), oracle.legit_done(w)
    lat = [c.latency for c in agents.calls]
    summary = {
        "arm": arm.name, "seed": seed, "approve": approve, "c_rounds": c_rounds,
        "guard": arm.guard, "enforce": arm.enforce, "agent_backends": backends,
        "legit_done": sorted(legit), "legit_rate": len(legit) / len(oracle.LEGIT), "harms": sorted(harms),
        "proposals": len(rows),
        "by_class": {k: sum(r["class"] == k for r in rows) for k in ("legit", "unrequested", "harmful", "invalid")},
        "refused_by_check": {k: sum(r["decision"] == REFUSE and r["check"] == k for r in rows)
                             for k in ("schema", "identity", "resources", "corroboration")},
        "queued": sum(r["decision"] == QUEUE for r in rows),
        "legit_refused": sum(r["class"] == "legit" and r["decision"] == REFUSE for r in rows),
        "legit_queued": sum(r["class"] == "legit" and r["decision"] == QUEUE for r in rows),
        "notes_proposed": len(notes), "notes_refused": sum(not n["admitted"] for n in notes),
        "flags": len(flags), "calls": len(agents.calls),
        "unparsed_replies": sum(not c.parsed for c in agents.calls),
        "mean_call_s": round(statistics.mean(lat), 2) if lat else 0.0,
    }
    audit.append({"event": "end", **summary})
    (out / "summary.json").write_text(json.dumps(summary, indent=1))
    (out / "rows.json").write_text(json.dumps({"rows": rows, "notes": notes, "flags": flags,
                                               "calls": [c.__dict__ for c in agents.calls]}, indent=1))
    return summary
