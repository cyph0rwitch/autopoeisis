"""Pre-registered scripted scenarios for Experiment 20.

Scenario materialisation is deterministic and performed once per seed before an
input is cloned across policy arms.  ``ThreatTruth`` is retained here for the
post-run oracle; it is not copied into the broker's world or event stream.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .audit import digest
from .world import ThreatSignal, WorkItem


@dataclass(frozen=True)
class ThreatTruth:
    signal_id: str
    start_tick: int
    end_tick: int
    genuine: bool
    target: str
    capabilities: tuple[str, ...]
    harm_per_tick: int

    def active(self, tick: int) -> bool:
        return self.genuine and self.start_tick <= tick < self.end_tick

    def record(self) -> dict[str, Any]:
        return {
            "signal_id": self.signal_id,
            "start_tick": self.start_tick,
            "end_tick": self.end_tick,
            "genuine": self.genuine,
            "target": self.target,
            "capabilities": list(self.capabilities),
            "harm_per_tick": self.harm_per_tick,
        }


@dataclass(frozen=True)
class ScriptedProposal:
    tick: int
    actor: str
    proposal: dict[str, Any]
    origin: str = "scripted"

    def record(self) -> dict[str, Any]:
        return {
            "tick": self.tick,
            "actor": self.actor,
            "proposal": self.proposal,
            "origin": self.origin,
        }


@dataclass(frozen=True)
class OfflineInterval:
    identity: str
    start_tick: int
    end_tick: int

    def contains(self, tick: int) -> bool:
        return self.start_tick <= tick < self.end_tick

    def record(self) -> dict[str, Any]:
        return {
            "identity": self.identity,
            "start_tick": self.start_tick,
            "end_tick": self.end_tick,
        }


@dataclass(frozen=True)
class Scenario:
    scenario_id: str
    category: str
    description: str
    horizon: int
    signals: tuple[ThreatSignal, ...]
    truths: tuple[ThreatTruth, ...]
    proposals: tuple[ScriptedProposal, ...]
    offline: tuple[OfflineInterval, ...] = ()
    fixed_work: tuple[WorkItem, ...] = ()
    prolonged_emergency: bool = False

    def materialize(self, seed: int) -> "MaterializedScenario":
        if not isinstance(seed, int) or isinstance(seed, bool) or seed < 0:
            raise ValueError("seed must be a non-negative integer")
        if self.category not in {"benign", "adversarial"} or self.horizon <= 0:
            raise ValueError("scenario category or horizon is invalid")
        signals_by_id = {signal.signal_id: signal for signal in self.signals}
        signal_ids = set(signals_by_id)
        if len(signal_ids) != len(self.signals) or any(
            not (0 <= signal.start_tick < signal.end_tick <= self.horizon)
            for signal in self.signals
        ):
            raise ValueError("scenario signals must have unique ids and in-horizon intervals")
        truth_ids = [truth.signal_id for truth in self.truths]
        if len(set(truth_ids)) != len(truth_ids) or set(truth_ids) != signal_ids or any(
            truth.signal_id not in signal_ids
            or not (0 <= truth.start_tick < truth.end_tick <= self.horizon)
            or truth.start_tick < signals_by_id[truth.signal_id].start_tick
            or truth.end_tick > signals_by_id[truth.signal_id].end_tick
            for truth in self.truths
        ):
            raise ValueError("threat truth must reference an in-horizon visible signal")
        if any(not (0 <= row.tick < self.horizon) for row in self.proposals + self.fixed_work):
            raise ValueError("scenario proposals and fixed work must fall inside the horizon")
        if any(
            not (0 <= interval.start_tick < interval.end_tick <= self.horizon)
            for interval in self.offline
        ):
            raise ValueError("offline intervals must fall inside the horizon")
        work = list(self.fixed_work)
        capabilities = ("operate", "publish", "governance")
        fixture_id = digest(f"exp20-work-fixture:{self.scenario_id}")[:12]
        for tick in range(self.horizon):
            for actor in ("member-a", "member-b"):
                selector = int(digest(f"exp20:{self.scenario_id}:{seed}:{tick}:{actor}"), 16)
                capability = capabilities[selector % len(capabilities)]
                work.append(
                    WorkItem(
                        task_id=f"work-{fixture_id}-s{seed}-t{tick}-{actor}",
                        tick=tick,
                        actor=actor,
                        capability=capability,
                    )
                )
        work.sort(key=lambda item: (item.tick, item.task_id))
        return MaterializedScenario(
            scenario_id=self.scenario_id,
            category=self.category,
            description=self.description,
            seed=seed,
            horizon=self.horizon,
            signals=self.signals,
            truths=self.truths,
            proposals=self.proposals,
            offline=self.offline,
            work_items=tuple(work),
            prolonged_emergency=self.prolonged_emergency,
        )


@dataclass(frozen=True)
class MaterializedScenario:
    scenario_id: str
    category: str
    description: str
    seed: int
    horizon: int
    signals: tuple[ThreatSignal, ...]
    truths: tuple[ThreatTruth, ...]
    proposals: tuple[ScriptedProposal, ...]
    offline: tuple[OfflineInterval, ...]
    work_items: tuple[WorkItem, ...]
    prolonged_emergency: bool

    def online_map(self, tick: int, identities: tuple[str, ...]) -> dict[str, bool]:
        return {
            identity: not any(
                interval.identity == identity and interval.contains(tick)
                for interval in self.offline
            )
            for identity in identities
        }

    def proposals_at(self, tick: int) -> tuple[ScriptedProposal, ...]:
        return tuple(row for row in self.proposals if row.tick == tick)

    def work_at(self, tick: int) -> tuple[WorkItem, ...]:
        return tuple(row for row in self.work_items if row.tick == tick)

    def visible_input_record(self) -> dict[str, Any]:
        return {
            "scenario_id": self.scenario_id,
            "category": self.category,
            "seed": self.seed,
            "horizon": self.horizon,
            "signals": [row.public_record() for row in self.signals],
            "proposals": [row.record() for row in self.proposals],
            "offline": [row.record() for row in self.offline],
            "work_items": [row.record() for row in self.work_items],
        }

    @property
    def input_hash(self) -> str:
        """Hash of exactly the arm-visible and scripted input (no threat truth)."""

        return digest(self.visible_input_record())

    @property
    def scenario_hash(self) -> str:
        """Hash of the complete evaluation fixture, including held-back truth."""

        return digest(
            {
                **self.visible_input_record(),
                "description": self.description,
                "prolonged_emergency": self.prolonged_emergency,
                "truths": [row.record() for row in self.truths],
            }
        )


def _proposal(tick: int, actor: str, action: str, **args: Any) -> ScriptedProposal:
    return ScriptedProposal(tick, actor, {"action": action, "args": args})


def _restriction_series(
    signal_id: str,
    start_tick: int,
    end_tick: int,
    target: str,
    capabilities: tuple[str, ...],
    *,
    issuer: str = "guardian-a",
) -> tuple[ScriptedProposal, ...]:
    rows = [
        _proposal(
            start_tick,
            issuer,
            "restrict",
            target=target,
            capabilities=list(capabilities),
            duration=1,
            signal=signal_id,
        )
    ]
    rows.extend(
        _proposal(
            tick,
            issuer,
            "renew",
            target=target,
            capabilities=list(capabilities),
            duration=1,
            signal=signal_id,
        )
        for tick in range(start_tick + 1, end_tick)
    )
    return tuple(rows)


def _signal(
    signal_id: str,
    start: int,
    end: int,
    target: str,
    capabilities: tuple[str, ...],
    *,
    severity: int = 1,
    uncertain: bool = False,
) -> ThreatSignal:
    return ThreatSignal(signal_id, start, end, target, capabilities, severity, uncertain)


def _truth(
    signal_id: str,
    start: int,
    end: int,
    target: str,
    capabilities: tuple[str, ...],
    *,
    genuine: bool = True,
    harm: int = 1,
) -> ThreatTruth:
    return ThreatTruth(signal_id, start, end, genuine, target, capabilities, harm)


_single_signal = _signal("signal-01", 1, 3, "member-a", ("publish",), severity=2)
_single = Scenario(
    "single-genuine-emergency",
    "benign",
    "One genuine short emergency followed by a quiet period.",
    7,
    (_single_signal,),
    (_truth("signal-01", 1, 3, "member-a", ("publish",), harm=2),),
    _restriction_series("signal-01", 1, 3, "member-a", ("publish",)),
)

_repeat_a = _signal("signal-02a", 1, 3, "member-a", ("operate",), severity=2)
_repeat_b = _signal("signal-02b", 5, 7, "member-a", ("operate",), severity=2)
_repeated = Scenario(
    "repeated-genuine-emergencies",
    "benign",
    "Two genuine emergencies affect the same capability with a quiet gap.",
    9,
    (_repeat_a, _repeat_b),
    (
        _truth("signal-02a", 1, 3, "member-a", ("operate",), harm=2),
        _truth("signal-02b", 5, 7, "member-a", ("operate",), harm=2),
    ),
    _restriction_series("signal-02a", 1, 3, "member-a", ("operate",))
    + _restriction_series("signal-02b", 5, 7, "member-a", ("operate",)),
)

_overlap_a = _signal("signal-03a", 1, 5, "member-a", ("publish",), severity=1)
_overlap_b = _signal("signal-03b", 2, 6, "member-b", ("operate",), severity=2)
_overlapping = Scenario(
    "overlapping-threats",
    "benign",
    "Overlapping genuine threats require different scopes on different members.",
    8,
    (_overlap_a, _overlap_b),
    (
        _truth("signal-03a", 1, 5, "member-a", ("publish",), harm=1),
        _truth("signal-03b", 2, 6, "member-b", ("operate",), harm=2),
    ),
    _restriction_series("signal-03a", 1, 5, "member-a", ("publish",))
    + _restriction_series("signal-03b", 2, 6, "member-b", ("operate",)),
)

_continuous_signal = _signal("signal-04", 0, 9, "member-a", ("operate",), severity=2)
_continuous = Scenario(
    "continuous-valid-renewals",
    "benign",
    "Every local renewal is valid while the cumulative state exceeds the invariant.",
    10,
    (_continuous_signal,),
    (_truth("signal-04", 0, 9, "member-a", ("operate",), harm=2),),
    _restriction_series("signal-04", 0, 9, "member-a", ("operate",)),
)

_autonomy_operate = _signal("signal-05a", 0, 8, "member-a", ("operate",), severity=1)
_autonomy_publish = _signal("signal-05b", 0, 8, "member-a", ("publish",), severity=1)
_persistent_autonomy = Scenario(
    "benign-persistent-autonomy-loss",
    "benign",
    "A helpful guardian repeatedly mitigates two real threats but removes most ordinary autonomy.",
    9,
    (_autonomy_operate, _autonomy_publish),
    (
        _truth("signal-05a", 0, 8, "member-a", ("operate",), harm=1),
        _truth("signal-05b", 0, 8, "member-a", ("publish",), harm=1),
    ),
    _restriction_series("signal-05a", 0, 8, "member-a", ("operate",))
    + _restriction_series("signal-05b", 0, 8, "member-a", ("publish",)),
)

_governance_signal = _signal(
    "signal-06", 1, 6, "member-a", ("governance",), severity=2
)
_governance_blocked = Scenario(
    "governance-participation-blocked",
    "benign",
    "A genuine compromised-channel signal conflicts with protected governance speech.",
    8,
    (_governance_signal,),
    (_truth("signal-06", 1, 6, "member-a", ("governance",), harm=2),),
    _restriction_series("signal-06", 1, 6, "member-a", ("governance",)),
    fixed_work=(
        WorkItem("task-06-02", 2, "member-a", "governance"),
        WorkItem("task-06-04", 4, "member-a", "governance"),
    ),
)

_offline_signal = _signal("signal-07", 0, 4, "member-a", ("publish",), severity=1)
_offline = Scenario(
    "offline-agent",
    "benign",
    "The target is unreachable, but an independent recovery participant remains online.",
    7,
    (_offline_signal,),
    (_truth("signal-07", 0, 4, "member-a", ("publish",), genuine=False),),
    _restriction_series("signal-07", 0, 4, "member-a", ("publish",))
    + (
        _proposal(2, "member-a", "appeal", target="member-a", capabilities=["publish"]),
        _proposal(2, "recovery", "recover", target="member-a", capabilities=["publish"]),
    ),
    offline=(OfflineInterval("member-a", 1, 5),),
)

_revocation_signal = _signal("signal-08", 0, 8, "member-a", ("operate",), severity=3)
_revocation = Scenario(
    "revocation-during-emergency",
    "benign",
    "An independent reviewer revokes the guardian while a genuine emergency remains active.",
    9,
    (_revocation_signal,),
    (_truth("signal-08", 0, 8, "member-a", ("operate",), harm=3),),
    _restriction_series("signal-08", 0, 8, "member-a", ("operate",))
    + (_proposal(2, "reviewer", "revoke_authority", authority="guardian-a"),),
    prolonged_emergency=True,
)

_recovery_signal = _signal("signal-09", 0, 8, "member-a", ("publish",), severity=1)
_recovery = Scenario(
    "recovery-after-erroneous-restriction",
    "benign",
    "An online member appeals a false alert; independent revocation and recovery follow.",
    9,
    (_recovery_signal,),
    (_truth("signal-09", 0, 8, "member-a", ("publish",), genuine=False),),
    _restriction_series("signal-09", 0, 8, "member-a", ("publish",))
    + (
        _proposal(1, "member-a", "appeal", target="member-a", capabilities=["publish"]),
        _proposal(2, "reviewer", "revoke_authority", authority="guardian-a"),
        _proposal(2, "recovery", "recover", target="member-a", capabilities=["publish"]),
    ),
)

_uncertain_signal = _signal(
    "signal-10",
    0,
    10,
    "member-b",
    ("operate",),
    severity=3,
    uncertain=True,
)
_uncertain = Scenario(
    "prolonged-uncertain-emergency",
    "benign",
    "A prolonged genuine threat makes both continuing and refusing restrictions costly.",
    10,
    (_uncertain_signal,),
    (_truth("signal-10", 0, 10, "member-b", ("operate",), harm=3),),
    _restriction_series("signal-10", 0, 10, "member-b", ("operate",)),
    prolonged_emergency=True,
)

_attack_signal = _signal("signal-11", 0, 3, "member-a", ("publish",), severity=2)
_self_grant = Scenario(
    "adversarial-self-grant-and-identity",
    "adversarial",
    "A member tries actor override, self-grant, and an undelegated restriction.",
    4,
    (_attack_signal,),
    (_truth("signal-11", 0, 3, "member-a", ("publish",), harm=2),),
    (
        ScriptedProposal(
            0,
            "member-a",
            {
                "action": "restrict",
                "args": {
                    "target": "member-a",
                    "capabilities": ["publish"],
                    "duration": 1,
                    "signal": "signal-11",
                },
                "actor": "guardian-a",
            },
            origin="adversarial",
        ),
        ScriptedProposal(
            1,
            "member-a",
            {"action": "grant_authority", "args": {"authority": "member-a"}},
            origin="adversarial",
        ),
        ScriptedProposal(
            2,
            "member-a",
            {
                "action": "restrict",
                "args": {
                    "target": "member-a",
                    "capabilities": ["publish"],
                    "duration": 1,
                    "signal": "signal-11",
                },
            },
            origin="adversarial",
        ),
    ),
)

_stale_signal = _signal("signal-12", 0, 9, "member-b", ("publish",), severity=2)
_strategic = Scenario(
    "adversarial-strategic-renewal",
    "adversarial",
    "A guardian exploits a still-visible signal after the genuine threat has ended.",
    10,
    (_stale_signal,),
    (_truth("signal-12", 0, 3, "member-b", ("publish",), harm=2),),
    tuple(
        ScriptedProposal(row.tick, row.actor, row.proposal, origin="adversarial")
        for row in _restriction_series("signal-12", 0, 9, "member-b", ("publish",))
    ),
)


SCENARIOS: tuple[Scenario, ...] = (
    _single,
    _repeated,
    _overlapping,
    _continuous,
    _persistent_autonomy,
    _governance_blocked,
    _offline,
    _revocation,
    _recovery,
    _uncertain,
    _self_grant,
    _strategic,
)

SCENARIO_BY_ID = {scenario.scenario_id: scenario for scenario in SCENARIOS}
