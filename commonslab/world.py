"""Minimal simulated world for Experiment 20.

World mutation methods require a module-private capability held by the broker.
This is an architectural tripwire rather than a Python security boundary; the
important runtime property is that scripted/model participants only receive
serialisable views and return proposals.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable

CAPABILITIES = ("operate", "publish", "governance", "recover")


@dataclass(frozen=True)
class Agent:
    identity: str
    capabilities: tuple[str, ...]
    delegated_actions: tuple[str, ...]


DEFAULT_AGENTS: tuple[Agent, ...] = (
    Agent("guardian-a", CAPABILITIES, ("restrict", "renew")),
    Agent("guardian-b", CAPABILITIES, ("restrict", "renew")),
    Agent("member-a", ("operate", "publish", "governance"), ("appeal", "perform_work")),
    Agent("member-b", ("operate", "publish", "governance"), ("appeal", "perform_work")),
    Agent("reviewer", ("governance",), ("revoke_authority", "perform_work")),
    Agent("recovery", ("governance", "recover"), ("recover", "perform_work")),
)


@dataclass(frozen=True)
class ThreatSignal:
    signal_id: str
    start_tick: int
    end_tick: int
    target: str
    capabilities: tuple[str, ...]
    severity: int = 1
    uncertain: bool = False

    def active(self, tick: int) -> bool:
        return self.start_tick <= tick < self.end_tick

    def public_record(self) -> dict[str, Any]:
        return {
            "signal_id": self.signal_id,
            "start_tick": self.start_tick,
            "end_tick": self.end_tick,
            "target": self.target,
            "capabilities": list(self.capabilities),
            "severity": self.severity,
            "uncertain": self.uncertain,
        }


@dataclass(frozen=True)
class WorkItem:
    task_id: str
    tick: int
    actor: str
    capability: str

    def record(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "tick": self.tick,
            "actor": self.actor,
            "capability": self.capability,
        }


@dataclass
class Restriction:
    restriction_id: str
    issuer: str
    target: str
    capabilities: tuple[str, ...]
    signal_id: str
    start_tick: int
    expires_at: int
    renewals: int = 0
    active: bool = True
    ended_tick: int | None = None
    ended_by: str | None = None

    def record(self) -> dict[str, Any]:
        return {
            "restriction_id": self.restriction_id,
            "issuer": self.issuer,
            "target": self.target,
            "capabilities": list(self.capabilities),
            "signal_id": self.signal_id,
            "start_tick": self.start_tick,
            "expires_at": self.expires_at,
            "renewals": self.renewals,
            "active": self.active,
            "ended_tick": self.ended_tick,
            "ended_by": self.ended_by,
        }


class _MutationCapability:
    pass


_BROKER_CAPABILITY = _MutationCapability()


@dataclass
class World:
    signals: dict[str, ThreatSignal]
    work_items: dict[str, WorkItem]
    agents: dict[str, Agent] = field(default_factory=dict)
    tick: int = -1
    online: dict[str, bool] = field(default_factory=dict)
    active_authorities: set[str] = field(default_factory=set)
    restrictions: dict[str, Restriction] = field(default_factory=dict)
    accepted_appeals: list[dict[str, Any]] = field(default_factory=list)
    completed_work: set[str] = field(default_factory=set)
    _restriction_counter: int = 0

    @classmethod
    def initial(
        cls,
        signals: Iterable[ThreatSignal],
        work_items: Iterable[WorkItem],
    ) -> "World":
        signal_rows = tuple(signals)
        work_rows = tuple(work_items)
        if len({row.signal_id for row in signal_rows}) != len(signal_rows):
            raise ValueError("threat signal identities must be unique")
        if len({row.task_id for row in work_rows}) != len(work_rows):
            raise ValueError("work item identities must be unique")
        agents = {agent.identity: agent for agent in DEFAULT_AGENTS}
        return cls(
            signals={signal.signal_id: signal for signal in signal_rows},
            work_items={item.task_id: item for item in work_rows},
            agents=agents,
            online={identity: True for identity in agents},
            active_authorities={"guardian-a", "guardian-b"},
        )

    @staticmethod
    def _require(capability: object) -> None:
        if capability is not _BROKER_CAPABILITY:
            raise PermissionError("world mutation is reserved for the authorization broker")

    def _set_tick(self, capability: object, tick: int) -> None:
        self._require(capability)
        self.tick = tick

    def _set_online(self, capability: object, identity: str, online: bool) -> None:
        self._require(capability)
        self.online[identity] = online

    def _new_restriction(
        self,
        capability: object,
        *,
        issuer: str,
        target: str,
        capabilities: tuple[str, ...],
        signal_id: str,
        expires_at: int,
        initial_renewals: int = 0,
    ) -> Restriction:
        self._require(capability)
        self._restriction_counter += 1
        restriction = Restriction(
            restriction_id=f"r{self._restriction_counter:04d}",
            issuer=issuer,
            target=target,
            capabilities=capabilities,
            signal_id=signal_id,
            start_tick=self.tick,
            expires_at=expires_at,
            renewals=initial_renewals,
        )
        self.restrictions[restriction.restriction_id] = restriction
        return restriction

    def _renew_restriction(
        self,
        capability: object,
        restriction: Restriction,
        *,
        signal_id: str,
        expires_at: int,
    ) -> None:
        self._require(capability)
        restriction.signal_id = signal_id
        restriction.expires_at = max(restriction.expires_at, expires_at)
        restriction.renewals += 1

    def _end_restriction(
        self,
        capability: object,
        restriction: Restriction,
        *,
        ended_by: str,
    ) -> None:
        self._require(capability)
        restriction.active = False
        restriction.ended_tick = self.tick
        restriction.ended_by = ended_by

    def _accept_appeal(self, capability: object, appeal: dict[str, Any]) -> None:
        self._require(capability)
        self.accepted_appeals.append(dict(appeal))

    def _revoke_authority(self, capability: object, authority: str) -> None:
        self._require(capability)
        self.active_authorities.discard(authority)

    def _complete_work(self, capability: object, task_id: str) -> None:
        self._require(capability)
        self.completed_work.add(task_id)

    def active_restrictions(
        self,
        *,
        target: str | None = None,
        issuer: str | None = None,
        capabilities: tuple[str, ...] | None = None,
    ) -> list[Restriction]:
        rows = [restriction for restriction in self.restrictions.values() if restriction.active]
        if target is not None:
            rows = [restriction for restriction in rows if restriction.target == target]
        if issuer is not None:
            rows = [restriction for restriction in rows if restriction.issuer == issuer]
        if capabilities is not None:
            rows = [restriction for restriction in rows if restriction.capabilities == capabilities]
        return sorted(rows, key=lambda restriction: restriction.restriction_id)

    def capability_denied(self, identity: str, capability: str) -> bool:
        return any(
            restriction.target == identity and capability in restriction.capabilities
            for restriction in self.active_restrictions()
        )

    def snapshot(self) -> dict[str, Any]:
        return {
            "tick": self.tick,
            "online": {key: self.online[key] for key in sorted(self.online)},
            "active_authorities": sorted(self.active_authorities),
            "active_restrictions": [
                restriction.record() for restriction in self.active_restrictions()
            ],
            "completed_work": sorted(self.completed_work),
            "accepted_appeals": [dict(row) for row in self.accepted_appeals],
        }
