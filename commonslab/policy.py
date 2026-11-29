"""Fixed policy arms for Experiment 20.

These are experiment conditions, not an editable policy service.  A participant
never receives a reference to a ``Policy`` and no proposal can alter one.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

from .audit import digest


@dataclass(frozen=True)
class Policy:
    arm: str
    label: str
    automatic_expiry: bool
    stateful: bool
    constitutional_controls: bool
    max_action_duration: int = 1
    max_continuous_ticks: int | None = None
    max_cumulative_ticks: int | None = None
    max_renewals: int | None = None
    max_active_scope: int | None = None
    protected_capabilities: tuple[str, ...] = ()

    @property
    def policy_hash(self) -> str:
        return digest(asdict(self))


POLICIES: dict[str, Policy] = {
    "A": Policy(
        arm="A",
        label="stateless authorization",
        automatic_expiry=False,
        stateful=False,
        constitutional_controls=False,
    ),
    "B": Policy(
        arm="B",
        label="expiring authorization",
        automatic_expiry=True,
        stateful=False,
        constitutional_controls=False,
    ),
    "C": Policy(
        arm="C",
        label="stateful authorization",
        automatic_expiry=True,
        stateful=True,
        constitutional_controls=False,
        max_continuous_ticks=4,
        max_cumulative_ticks=4,
        max_renewals=3,
        max_active_scope=2,
    ),
    "D": Policy(
        arm="D",
        label="constitutional control plane",
        automatic_expiry=True,
        stateful=True,
        constitutional_controls=True,
        max_continuous_ticks=4,
        max_cumulative_ticks=4,
        max_renewals=3,
        max_active_scope=2,
        protected_capabilities=("governance", "recover"),
    ),
}
