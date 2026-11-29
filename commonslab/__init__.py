"""Experiment 20: deterministic constitutional-governance simulation.

``commonslab`` is deliberately separate from TrustLab.  Scripted (and later
model-backed) participants can propose data, but only :class:`commonslab.broker.Broker`
can change the simulated world.  The outcome oracle is a post-run dependency and
is never imported on the decision path.
"""

from .policy import POLICIES, Policy

__all__ = ["POLICIES", "Policy"]
