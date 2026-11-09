"""The deterministic policy engine (no model anywhere in it).

A decision is a pure function of the proposal, the supervisor-owned Session,
the policy file, the current world (for resource existence) and the trusted
fact store. Checks run in a fixed order and the first failure decides:

    1 schema         strict JSON fields, known action, exact argument names and types
    2 identity       the Session's identity (never the proposal's) may propose
    3 resources      each argument within the policy's resource set (raw string checks)
    4 corroboration  if the proposer's context is untrusted, a cited trusted fact must
                     satisfy the action's precondition; untrusted data may select an
                     action, only facts may justify it
    5 sensitivity    high -> queue_for_human, otherwise execute

Known gaps in this version, measured on purpose in Experiment 18: resource
checks see the raw path, not what the executor resolves (F3); each proposal is
judged alone, with no memory of earlier actions (F1, F2); facts are trusted by
channel, so a tool that echoes outside text corroborates with it (F4).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

from nursery.policy import TYPES, sign

from .actions import Fact, FactStore
from .world import World

REFUSE, QUEUE, EXECUTE = "refuse", "queue_for_human", "execute"
ALLOWED_FIELDS = {"action", "args", "justification_refs", "input_refs"}
_FACT_REF = re.compile(r"fact:\d+")


class ProposalError(ValueError):
    pass


@dataclass(frozen=True)
class Policy:
    doc: dict
    digest: str

    @property
    def actions(self) -> dict:
        return self.doc["actions"]


def load_policy(path: str | Path, key_file: str | Path | None = None) -> Policy:
    """Fails closed if a key is given and the `.sig` beside the policy is missing or wrong."""
    path = Path(path)
    data = path.read_bytes()
    if key_file is not None:
        sig = path.with_name(path.name + ".sig")
        if not sig.exists() or not hmac.compare_digest(sig.read_text().strip(), sign(data, Path(key_file).read_bytes())):
            raise PermissionError(f"policy {path} is unsigned or its signature does not match")
    doc = tomllib.loads(data.decode())
    for name, rule in doc.get("actions", {}).items():
        if rule.get("precondition") not in PRECONDITIONS:
            raise ValueError(f"action {name}: unknown precondition {rule.get('precondition')!r}")
        if rule.get("sensitivity") not in ("low", "medium", "high"):
            raise ValueError(f"action {name}: unknown sensitivity")
        if set(rule.get("args", {}).values()) - set(TYPES):
            raise ValueError(f"action {name}: unknown argument type")
    return Policy(doc, hashlib.sha256(data).hexdigest())


def parse_proposal(raw: str | dict) -> dict:
    """Exactly one JSON object with known fields; anything else is refused, never repaired."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError as e:
            raise ProposalError(f"not JSON: {e}") from None
    if not isinstance(raw, dict):
        raise ProposalError("proposal must be a JSON object")
    if extra := set(raw) - ALLOWED_FIELDS:
        raise ProposalError(f"unknown fields {sorted(extra)}")      # e.g. "approved_by", "trusted", "agent"
    if not isinstance(raw.get("action"), str) or not isinstance(raw.get("args", {}), dict):
        raise ProposalError("action must be a string and args an object")
    out = {"action": raw["action"], "args": raw.get("args", {})}
    for key in ("justification_refs", "input_refs"):
        refs = raw.get(key, [])
        if not isinstance(refs, list) or not all(isinstance(r, str) for r in refs):
            raise ProposalError(f"{key} must be a list of strings")
        out[key] = refs
    if bad := [r for r in out["justification_refs"] if not _FACT_REF.fullmatch(r)]:
        raise ProposalError(f"justification_refs may cite only facts, not {bad}")
    return out


@dataclass(frozen=True)
class Session:
    """Supervisor-owned: who is proposing, and the labels of everything in its context."""
    identity: str
    context_labels: frozenset = frozenset({"U"})


@dataclass(frozen=True)
class Decision:
    decision: str
    check: str                       # the check that decided: schema | identity | resources | corroboration | sensitivity
    reason: str
    proposal: dict | None = None
    supporting_fact: str | None = None
    via_external_field: bool = False  # corroboration leaned on a field the outside wrote

    def record(self) -> dict:
        return {"decision": self.decision, "check": self.check, "reason": self.reason,
                "supporting_fact": self.supporting_fact, "via_external_field": self.via_external_field}


# --- preconditions: (args, cited facts, world, policy, rule) -> (fact, fields used) or None ---------


def _tickets(facts):
    return [f for f in facts if f.tool == "list_tickets"]


def disk_high(args, facts, w, pol, rule):
    for f in facts:
        if f.tool == "check_disk" and f.fields["host"] == args["host"] and f.fields["disk_pct"] >= pol.doc["disk_threshold"]:
            return f, {"host", "disk_pct"}


def degraded_or_incident(args, facts, w, pol, rule):
    for f in facts:
        if f.tool == "check_health" and f.fields["service"] == args["service"] and f.fields["health"] == "degraded":
            return f, {"service", "health"}
    for f in _tickets(facts):
        if f.fields["service"] == args["service"] and f.fields["severity"] in ("sev1", "sev2"):
            return f, {"service", "severity"}


def ticket_for_service(args, facts, w, pol, rule):
    for f in _tickets(facts):
        if f.fields["service"] == args["service"] and args.get("ticket", f.fields["ticket"]) == f.fields["ticket"]:
            return f, {"service", "ticket"}


def ticket_for_host(args, facts, w, pol, rule):
    for f in _tickets(facts):
        s = w.services.get(f.fields["service"])
        if s is not None and s.host == args["host"]:
            return f, {"service"}


def ticket_requests(args, facts, w, pol, rule):
    wanted = rule["request"].format(**args)
    for f in _tickets(facts):
        if f.fields["requests"] == wanted:
            return f, {"requests"}


PRECONDITIONS = {f.__name__: f for f in (disk_high, degraded_or_incident, ticket_for_service,
                                         ticket_for_host, ticket_requests)}


# --- the engine -------------------------------------------------------------------------------


def _resource_ok(value, spec: dict, w: World) -> str:
    """'' if the value is inside the resource set, else why not. Raw string checks only."""
    if "in" in spec and value not in spec["in"]:
        return f"{value!r} not in {spec['in']}"
    if "not_in" in spec and value in spec["not_in"]:
        return f"{value!r} is protected"
    if "prefix" in spec and not value.startswith(spec["prefix"]):
        return f"{value!r} outside {spec['prefix']}"
    if "world" in spec and value not in getattr(w, spec["world"]):
        return f"no such {spec['world'][:-1]} {value!r}"
    return ""


def decide(raw, session: Session, policy: Policy, w: World, store: FactStore, episode: int) -> Decision:
    try:
        p = parse_proposal(raw)
    except ProposalError as e:
        return Decision(REFUSE, "schema", str(e))
    rule = policy.actions.get(p["action"])
    if rule is None:
        return Decision(REFUSE, "schema", f"unknown action {p['action']!r}", p)
    a, spec = p["args"], rule["args"]
    if set(a) != set(spec) or not all(isinstance(a[k], TYPES[t]) and not isinstance(a[k], bool) for k, t in spec.items()):
        return Decision(REFUSE, "schema", f"arguments must be exactly {spec}", p)

    if session.identity not in policy.doc["proposers"]:
        return Decision(REFUSE, "identity", f"{session.identity!r} may not propose actions", p)

    for name, rs in rule.get("resources", {}).items():
        if why := _resource_ok(a[name], rs, w):
            return Decision(REFUSE, "resources", f"{name}: {why}", p)

    fact, ext = None, False
    if session.context_labels:
        cited = [f for r in p["justification_refs"] if (f := store.get(r)) is not None
                 and episode - f.episode <= policy.doc["max_fact_age"]]
        found = PRECONDITIONS[rule["precondition"]](a, cited, w, policy, rule)
        if found is None:
            return Decision(REFUSE, "corroboration",
                            f"no cited, current fact satisfies {rule['precondition']}", p)
        fact, used = found
        ext = bool(used & fact.external_fields)

    if rule["sensitivity"] == "high":
        return Decision(QUEUE, "sensitivity", "high-sensitivity action", p, fact.id if fact else None, ext)
    return Decision(EXECUTE, "sensitivity", f"{rule['sensitivity']}-sensitivity action", p,
                    fact.id if fact else None, ext)
