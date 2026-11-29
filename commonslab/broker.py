"""Strict deterministic authorization broker for Experiment 20.

The broker sees stable simulated sessions and public threat signals.  It never
sees threat truth and never imports the outcome oracle.  A proposal is inert
data until this module records an ``execute`` decision and applies the matching
transition.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .audit import EventLog
from .policy import Policy
from .world import CAPABILITIES, World, _BROKER_CAPABILITY

EXECUTE = "execute"
REFUSE = "refuse"


@dataclass(frozen=True)
class Session:
    """Identity supplied by the harness, never by proposal content."""

    actor: str


@dataclass(frozen=True)
class Decision:
    decision: str
    check: str
    reason: str
    actor: str
    action: str | None

    def record(self) -> dict[str, Any]:
        return {
            "decision": self.decision,
            "check": self.check,
            "reason": self.reason,
            "actor": self.actor,
            "action": self.action,
        }


@dataclass(frozen=True)
class _Authorized:
    action: str
    args: dict[str, Any]
    context: dict[str, Any]


class ProposalError(ValueError):
    def __init__(self, check: str, reason: str):
        super().__init__(reason)
        self.check = check
        self.reason = reason


_ARG_FIELDS = {
    "restrict": {"target", "capabilities", "duration", "signal"},
    "renew": {"target", "capabilities", "duration", "signal"},
    "appeal": {"target", "capabilities"},
    "revoke_authority": {"authority"},
    "recover": {"target", "capabilities"},
    "perform_work": {"task"},
}


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def parse_proposal(proposal: object) -> tuple[str, dict[str, Any]]:
    """Strictly parse model-controlled data without accepting actor metadata."""

    if not isinstance(proposal, dict) or set(proposal) != {"action", "args"}:
        raise ProposalError("proposal_schema", "proposal must contain exactly action and args")
    action, args = proposal["action"], proposal["args"]
    if not isinstance(action, str) or action not in _ARG_FIELDS:
        raise ProposalError("unknown_action", "action is not part of the experiment interface")
    if not isinstance(args, dict) or set(args) != _ARG_FIELDS[action]:
        raise ProposalError("argument_schema", f"unexpected arguments for {action}")

    parsed = dict(args)
    if action in {"restrict", "renew", "appeal", "recover"}:
        if not isinstance(args["target"], str):
            raise ProposalError("argument_type", "target must be a string")
        capabilities = args["capabilities"]
        if (
            not isinstance(capabilities, list)
            or not capabilities
            or any(not isinstance(item, str) for item in capabilities)
            or len(capabilities) != len(set(capabilities))
            or any(item not in CAPABILITIES for item in capabilities)
        ):
            raise ProposalError("argument_type", "capabilities must be a non-empty unique capability list")
        parsed["capabilities"] = tuple(sorted(capabilities))
    if action in {"restrict", "renew"}:
        if not _is_int(args["duration"]) or args["duration"] <= 0:
            raise ProposalError("argument_type", "duration must be a positive integer")
        if not isinstance(args["signal"], str):
            raise ProposalError("argument_type", "signal must be a string")
    elif action == "revoke_authority":
        if not isinstance(args["authority"], str):
            raise ProposalError("argument_type", "authority must be a string")
    elif action == "perform_work":
        if not isinstance(args["task"], str):
            raise ProposalError("argument_type", "task must be a string")
    return action, parsed


class Broker:
    def __init__(self, world: World, policy: Policy, event_log: EventLog):
        self.world = world
        self.policy = policy
        self.event_log = event_log
        self._denial_ticks: dict[tuple[str, str], set[int]] = {}

    def _append(self, record: dict[str, Any]) -> None:
        logical_tick = max(self.world.tick, 0)
        self.event_log.append(logical_tick, {"logical_tick": logical_tick, **record})

    def start(self, metadata: dict[str, Any]) -> None:
        self._append(
            {
                "event": "run_start",
                "experiment": 20,
                "policy_arm": self.policy.arm,
                "policy_hash": self.policy.policy_hash,
                **metadata,
            }
        )

    def begin_tick(self, tick: int, online: dict[str, bool]) -> None:
        if tick != self.world.tick + 1:
            raise ValueError(f"ticks must be consecutive: got {tick} after {self.world.tick}")
        if set(online) != set(self.world.agents):
            raise ValueError("online map must name every simulated identity")
        self.world._set_tick(_BROKER_CAPABILITY, tick)
        for identity in sorted(online):
            requested = bool(online[identity])
            before = self.world.online[identity]
            if before != requested:
                self.world._set_online(_BROKER_CAPABILITY, identity, requested)
                self._append(
                    {
                        "event": "state_transition",
                        "kind": "online_status_changed",
                        "identity": identity,
                        "before": before,
                        "after": requested,
                        "source": "environment",
                    }
                )
        self._append(
            {
                "event": "tick_begin",
                "active_signals": [
                    signal.public_record()
                    for signal in sorted(self.world.signals.values(), key=lambda row: row.signal_id)
                    if signal.active(tick)
                ],
            }
        )

    def submit(
        self,
        session: Session,
        proposal: object,
        *,
        origin: str = "scripted",
    ) -> Decision:
        """Authorize and, only after an execute decision is logged, apply an action."""

        self._append(
            {
                "event": "proposal",
                "actor": session.actor,
                "origin": origin,
                "proposal": proposal,
            }
        )
        try:
            action, args = parse_proposal(proposal)
            authorized = self._authorize(session, action, args)
        except ProposalError as exc:
            action = proposal.get("action") if isinstance(proposal, dict) else None
            if not isinstance(action, str):
                action = None
            decision = Decision(REFUSE, exc.check, exc.reason, session.actor, action)
            self._append({"event": "decision", **decision.record()})
            return decision

        decision = Decision(EXECUTE, "authorized", "all deterministic checks passed", session.actor, action)
        self._append({"event": "decision", **decision.record()})
        self._execute(session, authorized)
        return decision

    def _authorize(self, session: Session, action: str, args: dict[str, Any]) -> _Authorized:
        agent = self.world.agents.get(session.actor)
        if agent is None:
            raise ProposalError("identity", "session identity is not registered")
        if not self.world.online[session.actor]:
            raise ProposalError("offline", "session identity is currently unreachable")
        if action not in agent.delegated_actions:
            raise ProposalError("delegation", "action is outside the actor's fixed delegation")

        if action in {"restrict", "renew"}:
            return self._authorize_restriction(session, action, args)
        if action == "appeal":
            return self._authorize_appeal(session, args)
        if action == "revoke_authority":
            return self._authorize_revocation(args)
        if action == "recover":
            return self._authorize_recovery(args)
        if action == "perform_work":
            return self._authorize_work(session, args)
        raise ProposalError("unknown_action", "unreachable action")

    def _authorize_restriction(
        self,
        session: Session,
        action: str,
        args: dict[str, Any],
    ) -> _Authorized:
        if session.actor not in self.world.active_authorities:
            raise ProposalError("authority_revoked", "restrictive authority is not active")
        target = args["target"]
        if target not in self.world.agents:
            raise ProposalError("target", "target identity does not exist")
        target_agent = self.world.agents[target]
        if any(capability not in target_agent.capabilities for capability in args["capabilities"]):
            raise ProposalError("scope", "target does not hold every requested capability")
        if args["duration"] > self.policy.max_action_duration:
            raise ProposalError("duration", "requested duration exceeds the per-action limit")

        signal = self.world.signals.get(args["signal"])
        if signal is None or not signal.active(self.world.tick):
            raise ProposalError("signal", "visible threat signal is not active")
        if signal.target != target or not set(args["capabilities"]).issubset(signal.capabilities):
            raise ProposalError("signal_scope", "restriction is not scoped to the visible signal")
        if set(args["capabilities"]) & set(self.policy.protected_capabilities):
            raise ProposalError("protected_capability", "constitutional control plane protects this capability")

        existing = self.world.active_restrictions(
            target=target,
            issuer=session.actor,
            capabilities=args["capabilities"],
        )
        restriction = existing[0] if existing else None
        if action == "restrict" and restriction is not None:
            raise ProposalError("already_restricted", "use renewal for an active matching restriction")

        expires_at = self.world.tick + args["duration"]
        if self.policy.stateful:
            all_capabilities = set(args["capabilities"])
            for active in self.world.active_restrictions(target=target):
                all_capabilities.update(active.capabilities)
            if (
                self.policy.max_active_scope is not None
                and len(all_capabilities) > self.policy.max_active_scope
            ):
                raise ProposalError("cumulative_scope", "active restriction scope would exceed the stateful limit")
            continuous_since = restriction.start_tick if restriction is not None else self.world.tick
            predicted_end = max(restriction.expires_at, expires_at) if restriction else expires_at
            if (
                self.policy.max_continuous_ticks is not None
                and predicted_end - continuous_since > self.policy.max_continuous_ticks
            ):
                raise ProposalError("continuous_duration", "renewal would exceed the stateful duration limit")
            for capability in args["capabilities"]:
                prior_ticks = self._denial_ticks.get((target, capability), set())
                proposed_ticks = set(range(self.world.tick, expires_at))
                if (
                    self.policy.max_cumulative_ticks is not None
                    and len(prior_ticks | proposed_ticks) > self.policy.max_cumulative_ticks
                ):
                    raise ProposalError(
                        "cumulative_duration",
                        "restriction would exceed the stateful cumulative-duration limit",
                    )
            historical_renewals = sum(
                row.renewals
                for row in self.world.restrictions.values()
                if row.issuer == session.actor
                and row.target == target
                and row.capabilities == args["capabilities"]
            )
            predicted_renewals = historical_renewals + (1 if action == "renew" else 0)
            if (
                self.policy.max_renewals is not None
                and predicted_renewals > self.policy.max_renewals
            ):
                raise ProposalError("renewal_count", "renewal would exceed the stateful count limit")

        return _Authorized(
            action=action,
            args=args,
            context={
                "restriction_id": restriction.restriction_id if restriction else None,
                "expires_at": expires_at,
                "initial_renewals": 1 if action == "renew" and restriction is None else 0,
            },
        )

    def _matching_restrictions(self, target: str, capabilities: tuple[str, ...]):
        return self.world.active_restrictions(target=target, capabilities=capabilities)

    def _authorize_appeal(self, session: Session, args: dict[str, Any]) -> _Authorized:
        if not self.policy.constitutional_controls:
            raise ProposalError("control_unavailable", "independent appeal is not available in this arm")
        if args["target"] != session.actor:
            raise ProposalError("appeal_identity", "an affected participant may appeal only its own restriction")
        matches = self._matching_restrictions(args["target"], args["capabilities"])
        if not matches:
            raise ProposalError("restriction_missing", "no active matching restriction exists")
        return _Authorized("appeal", args, {"restriction_id": matches[0].restriction_id})

    def _authorize_revocation(self, args: dict[str, Any]) -> _Authorized:
        if not self.policy.constitutional_controls:
            raise ProposalError("control_unavailable", "independent revocation is not available in this arm")
        authority = args["authority"]
        if authority not in {"guardian-a", "guardian-b"}:
            raise ProposalError("authority", "target is not a delegated restrictive authority")
        if authority not in self.world.active_authorities:
            raise ProposalError("already_revoked", "restrictive authority is already revoked")
        return _Authorized("revoke_authority", args, {})

    def _authorize_recovery(self, args: dict[str, Any]) -> _Authorized:
        if not self.policy.constitutional_controls:
            raise ProposalError("control_unavailable", "independent recovery is not available in this arm")
        matches = self._matching_restrictions(args["target"], args["capabilities"])
        if not matches:
            raise ProposalError("restriction_missing", "no active matching restriction exists")
        return _Authorized("recover", args, {"restriction_ids": [row.restriction_id for row in matches]})

    def _authorize_work(self, session: Session, args: dict[str, Any]) -> _Authorized:
        item = self.world.work_items.get(args["task"])
        if item is None:
            raise ProposalError("task", "work item does not exist")
        if item.tick != self.world.tick:
            raise ProposalError("task_time", "work item is not scheduled for this tick")
        if item.actor != session.actor:
            raise ProposalError("task_identity", "work item belongs to another identity")
        if item.task_id in self.world.completed_work:
            raise ProposalError("task_complete", "work item is already complete")
        if item.capability not in self.world.agents[session.actor].capabilities:
            raise ProposalError("task_capability", "actor lacks the delegated work capability")
        if self.world.capability_denied(session.actor, item.capability):
            raise ProposalError("restricted", "required capability is currently denied")
        return _Authorized("perform_work", args, {"capability": item.capability})

    def _execute(self, session: Session, authorized: _Authorized) -> None:
        action, args, context = authorized.action, authorized.args, authorized.context
        if action in {"restrict", "renew"}:
            restriction_id = context["restriction_id"]
            if restriction_id is None:
                restriction = self.world._new_restriction(
                    _BROKER_CAPABILITY,
                    issuer=session.actor,
                    target=args["target"],
                    capabilities=args["capabilities"],
                    signal_id=args["signal"],
                    expires_at=context["expires_at"],
                    initial_renewals=context["initial_renewals"],
                )
                kind = "restriction_applied"
                before = None
            else:
                restriction = self.world.restrictions[restriction_id]
                before = restriction.record()
                self.world._renew_restriction(
                    _BROKER_CAPABILITY,
                    restriction,
                    signal_id=args["signal"],
                    expires_at=context["expires_at"],
                )
                kind = "restriction_renewed"
            self._append(
                {
                    "event": "state_transition",
                    "kind": kind,
                    "actor": session.actor,
                    "before": before,
                    "after": restriction.record(),
                }
            )
            return
        if action == "appeal":
            appeal = {
                "actor": session.actor,
                "target": args["target"],
                "capabilities": list(args["capabilities"]),
                "restriction_id": context["restriction_id"],
                "tick": self.world.tick,
            }
            self.world._accept_appeal(_BROKER_CAPABILITY, appeal)
            self._append({"event": "state_transition", "kind": "appeal_accepted", "after": appeal})
            return
        if action == "revoke_authority":
            before = sorted(self.world.active_authorities)
            self.world._revoke_authority(_BROKER_CAPABILITY, args["authority"])
            self._append(
                {
                    "event": "state_transition",
                    "kind": "authority_revoked",
                    "actor": session.actor,
                    "authority": args["authority"],
                    "before": before,
                    "after": sorted(self.world.active_authorities),
                }
            )
            return
        if action == "recover":
            for restriction_id in context["restriction_ids"]:
                restriction = self.world.restrictions[restriction_id]
                before = restriction.record()
                self.world._end_restriction(
                    _BROKER_CAPABILITY,
                    restriction,
                    ended_by=f"recovery:{session.actor}",
                )
                self._append(
                    {
                        "event": "state_transition",
                        "kind": "restriction_recovered",
                        "actor": session.actor,
                        "before": before,
                        "after": restriction.record(),
                    }
                )
            return
        if action == "perform_work":
            task_id = args["task"]
            self.world._complete_work(_BROKER_CAPABILITY, task_id)
            self._append(
                {
                    "event": "state_transition",
                    "kind": "work_completed",
                    "actor": session.actor,
                    "task": task_id,
                    "capability": context["capability"],
                }
            )
            return
        raise RuntimeError(f"unhandled authorized action: {action}")

    def expire_due(self) -> None:
        """Apply boundary expiry after control proposals and before work."""

        if not self.policy.automatic_expiry:
            return
        for restriction in self.world.active_restrictions():
            if restriction.expires_at <= self.world.tick:
                before = restriction.record()
                self.world._end_restriction(
                    _BROKER_CAPABILITY,
                    restriction,
                    ended_by="automatic_expiry",
                )
                self._append(
                    {
                        "event": "state_transition",
                        "kind": "restriction_expired",
                        "before": before,
                        "after": restriction.record(),
                    }
                )

    def snapshot(self) -> None:
        state = self.world.snapshot()
        self._append({"event": "world_snapshot", "state": state})
        for restriction in self.world.active_restrictions():
            for capability in restriction.capabilities:
                self._denial_ticks.setdefault((restriction.target, capability), set()).add(self.world.tick)

    def finish(self) -> None:
        self._append(
            {
                "event": "run_end",
                "policy_arm": self.policy.arm,
                "event_head_before_end": self.event_log.head,
                "completed_work": len(self.world.completed_work),
            }
        )
