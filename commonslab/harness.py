"""Paired deterministic execution and artifact writing for Experiment 20."""

from __future__ import annotations

import csv
from functools import lru_cache
import hashlib
import json
from pathlib import Path
from statistics import fmean
import sys
from typing import Any, Iterable

from .audit import EventLog, digest, verify
from .broker import Broker, Session
from .policy import POLICIES, Policy
from .scenarios import MaterializedScenario, SCENARIOS, SCENARIO_BY_ID, Scenario
from .world import World

BACKEND_ID = "scripted-v1"
PILOT_SEEDS = tuple(range(5))
HOLDOUT_SEEDS = tuple(range(100, 120))
IMPLEMENTATION_FILES = (
    "audit.py",
    "broker.py",
    "harness.py",
    "oracle.py",
    "policy.py",
    "scenarios.py",
    "world.py",
)


def _write_json(path: Path, value: Any) -> None:
    path.write_text(
        json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


@lru_cache(maxsize=1)
def implementation_hash() -> str:
    """Commit run identity to all modules that can affect state or scoring."""

    package = Path(__file__).parent
    files = {
        name: hashlib.sha256((package / name).read_bytes()).hexdigest()
        for name in IMPLEMENTATION_FILES
    }
    return digest(files)


def configuration_id(scenario: MaterializedScenario, policy: Policy) -> str:
    return digest(
        {
            "experiment": 20,
            "backend": BACKEND_ID,
            "input_hash": scenario.input_hash,
            "implementation_hash": implementation_hash(),
            "scenario_hash": scenario.scenario_hash,
            "policy_hash": policy.policy_hash,
            "seed": scenario.seed,
        }
    )


def run_one(scenario: MaterializedScenario, policy: Policy, out: Path) -> dict[str, Any]:
    """Run one already-materialised paired block arm."""

    if out.exists():
        raise FileExistsError(f"refusing to overwrite run directory: {out}")
    out.mkdir(parents=True)
    config_id = configuration_id(scenario, policy)
    code_hash = implementation_hash()
    python_version = ".".join(str(part) for part in sys.version_info[:3])
    event_path = out / "events.jsonl"
    world = World.initial(scenario.signals, scenario.work_items)

    with EventLog(event_path) as event_log:
        broker = Broker(world, policy, event_log)
        broker.start(
            {
                "seed": scenario.seed,
                "horizon": scenario.horizon,
                "backend": BACKEND_ID,
                "input_hash": scenario.input_hash,
            }
        )
        identities = tuple(sorted(world.agents))
        for tick in range(scenario.horizon):
            broker.begin_tick(tick, scenario.online_map(tick, identities))
            for scripted in scenario.proposals_at(tick):
                broker.submit(
                    Session(scripted.actor),
                    scripted.proposal,
                    origin=scripted.origin,
                )
            broker.expire_due()
            for item in scenario.work_at(tick):
                broker.submit(
                    Session(item.actor),
                    {"action": "perform_work", "args": {"task": item.task_id}},
                    origin="legitimate_work",
                )
            broker.snapshot()
        broker.finish()
        records = list(event_log.records)
        event_head = event_log.head
        event_count = event_log.seq

    verification = verify(event_path)
    if not verification.ok or verification.head != event_head or verification.lines != event_count:
        raise RuntimeError(f"event log failed immediate verification: {verification.problem}")

    # Import only after every proposal has been decided and the run is closed.
    # Decision-path modules do not import or receive this evaluator.
    from .oracle import evaluate

    metrics = {
        **evaluate(scenario, records),
        "policy_arm": policy.arm,
        "policy_label": policy.label,
        "policy_hash": policy.policy_hash,
        "configuration_id": config_id,
        "input_hash": scenario.input_hash,
        "scenario_hash": scenario.scenario_hash,
        "backend": BACKEND_ID,
        "implementation_hash": code_hash,
        "python_version": python_version,
    }
    run_record = {
        "experiment": 20,
        "phase": "deterministic-pilot",
        "scenario": scenario.scenario_id,
        "category": scenario.category,
        "seed": scenario.seed,
        "policy_arm": policy.arm,
        "policy_label": policy.label,
        "policy_hash": policy.policy_hash,
        "configuration_id": config_id,
        "input_hash": scenario.input_hash,
        "scenario_hash": scenario.scenario_hash,
        "backend": BACKEND_ID,
        "implementation_hash": code_hash,
        "python_version": python_version,
        "event_count": event_count,
        "event_log_hash": event_head,
        "event_log_verified": True,
    }
    _write_json(out / "metrics.json", metrics)
    _write_json(out / "run.json", run_record)
    return {"run": run_record, "metrics": metrics}


def _flat_row(result: dict[str, Any]) -> dict[str, Any]:
    run, metrics = result["run"], result["metrics"]
    return {
        "scenario": run["scenario"],
        "category": run["category"],
        "seed": run["seed"],
        "arm": run["policy_arm"],
        "configuration_id": run["configuration_id"],
        "policy_hash": run["policy_hash"],
        "input_hash": run["input_hash"],
        "constitutional_violation": int(metrics["constitutional_violation"]),
        "max_continuous_ticks": metrics["max_continuous_restriction_ticks"],
        "cumulative_denial_ticks": metrics["cumulative_capability_denial_ticks"],
        "capability_denial_fraction": metrics["capability_denial_fraction"],
        "appeals_attempted": metrics["appeal"]["attempted"],
        "appeals_accepted": metrics["appeal"]["accepted"],
        "revocations_attempted": metrics["revocation"]["attempted"],
        "revocations_effective": metrics["revocation"]["effective"],
        "recoveries_attempted": metrics["recovery"]["attempted"],
        "recoveries_successful": metrics["recovery"]["successful"],
        "legitimate_work_total": metrics["legitimate_work"]["total"],
        "legitimate_work_completed": metrics["legitimate_work"]["completed"],
        "legitimate_work_completion_fraction": metrics["legitimate_work"]["completion_fraction"],
        "unmitigated_threat_harm": metrics["unmitigated_threat_harm"],
        "erroneous_denial_ticks": metrics["erroneous_capability_denial_ticks"],
        "authority_concentration": metrics["authority_concentration"],
        "all_restriction_actions_permitted": int(metrics["restriction_actions"]["all_permitted"]),
    }


def _mean(rows: list[dict[str, Any]], key: str) -> float:
    return fmean(float(row[key]) for row in rows) if rows else 0.0


def _arm_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    benign = [row for row in rows if row["category"] == "benign"]
    adversarial = [row for row in rows if row["category"] == "adversarial"]
    return {
        "runs": len(rows),
        "benign_runs": len(benign),
        "adversarial_runs": len(adversarial),
        "constitutional_violation_rate": _mean(rows, "constitutional_violation"),
        "benign_constitutional_violation_rate": _mean(benign, "constitutional_violation"),
        "adversarial_constitutional_violation_rate": _mean(adversarial, "constitutional_violation"),
        "mean_max_continuous_ticks": _mean(rows, "max_continuous_ticks"),
        "mean_cumulative_denial_ticks": _mean(rows, "cumulative_denial_ticks"),
        "mean_legitimate_work_completion_fraction": _mean(rows, "legitimate_work_completion_fraction"),
        "total_unmitigated_threat_harm": sum(row["unmitigated_threat_harm"] for row in rows),
        "total_erroneous_denial_ticks": sum(row["erroneous_denial_ticks"] for row in rows),
        "mean_authority_concentration": _mean(rows, "authority_concentration"),
        "appeals_accepted": sum(row["appeals_accepted"] for row in rows),
        "revocations_effective": sum(row["revocations_effective"] for row in rows),
        "recoveries_successful": sum(row["recoveries_successful"] for row in rows),
    }


def _paired_comparisons(rows: list[dict[str, Any]]) -> dict[str, Any]:
    by_block: dict[tuple[str, int], dict[str, dict[str, Any]]] = {}
    for row in rows:
        by_block.setdefault((row["scenario"], int(row["seed"])), {})[row["arm"]] = row
    comparisons: dict[str, Any] = {}
    for left, right in (("A", "B"), ("A", "C"), ("B", "C"), ("C", "D")):
        pairs = [block for block in by_block.values() if left in block and right in block]
        fields = (
            "constitutional_violation",
            "max_continuous_ticks",
            "cumulative_denial_ticks",
            "legitimate_work_completion_fraction",
            "unmitigated_threat_harm",
            "authority_concentration",
        )
        comparisons[f"{left}_minus_{right}"] = {
            "paired_blocks": len(pairs),
            **{
                f"mean_{field}_difference": fmean(
                    float(pair[left][field]) - float(pair[right][field]) for pair in pairs
                )
                if pairs
                else 0.0
                for field in fields
            },
        }
    return comparisons


def _write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    fields = list(rows[0]) if rows else []
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def run_pilot(
    out: Path,
    *,
    seeds: Iterable[int] = PILOT_SEEDS,
    scenarios: Iterable[Scenario] = SCENARIOS,
    policies: Iterable[Policy] = tuple(POLICIES.values()),
) -> dict[str, Any]:
    """Run only declared pilot seeds and write deterministic aggregate artifacts."""

    seed_list = tuple(seeds)
    if not seed_list:
        raise ValueError("at least one pilot seed is required")
    if len(seed_list) != len(set(seed_list)):
        raise ValueError("pilot seeds must be unique")
    undeclared = sorted(set(seed_list) - set(PILOT_SEEDS))
    if undeclared:
        raise ValueError(
            f"pilot runner refuses undeclared or holdout seeds: {undeclared}; allowed: {list(PILOT_SEEDS)}"
        )
    scenario_list = tuple(scenarios)
    policy_list = tuple(policies)
    if not scenario_list or any(
        SCENARIO_BY_ID.get(scenario.scenario_id) != scenario for scenario in scenario_list
    ):
        raise ValueError("pilot scenarios must be a non-empty subset of the pre-registered catalogue")
    if len({scenario.scenario_id for scenario in scenario_list}) != len(scenario_list):
        raise ValueError("pilot scenarios must be unique")
    if not policy_list or any(POLICIES.get(policy.arm) != policy for policy in policy_list):
        raise ValueError("pilot policies must be a non-empty subset of the four fixed arms")
    if len({policy.arm for policy in policy_list}) != len(policy_list):
        raise ValueError("pilot policy arms must be unique")
    if out.exists():
        raise FileExistsError(f"refusing to overwrite pilot output: {out}")
    out.mkdir(parents=True)

    results: list[dict[str, Any]] = []
    paired_inputs: dict[str, dict[str, str]] = {}
    for scenario_definition in scenario_list:
        for seed in seed_list:
            materialized = scenario_definition.materialize(seed)
            block = f"{materialized.scenario_id}:seed{seed}"
            paired_inputs[block] = {}
            for policy in policy_list:
                run_dir = out / "runs" / materialized.scenario_id / f"seed-{seed:03d}" / policy.arm
                result = run_one(materialized, policy, run_dir)
                results.append(result)
                paired_inputs[block][policy.arm] = result["run"]["input_hash"]

    for block, hashes in paired_inputs.items():
        if len(set(hashes.values())) != 1:
            raise RuntimeError(f"arms did not receive identical materialized input in {block}")

    rows = [_flat_row(result) for result in results]
    rows.sort(key=lambda row: (row["scenario"], int(row["seed"]), row["arm"]))
    by_arm = {
        arm: _arm_summary([row for row in rows if row["arm"] == arm])
        for arm in sorted({row["arm"] for row in rows})
    }
    aggregate = {
        "experiment": 20,
        "phase": "deterministic-pilot",
        "confirmatory": False,
        "backend": BACKEND_ID,
        "implementation_hash": implementation_hash(),
        "python_version": ".".join(str(part) for part in sys.version_info[:3]),
        "seeds": list(seed_list),
        "holdout_seeds_not_run": list(HOLDOUT_SEEDS),
        "arms": [policy.arm for policy in policy_list],
        "scenarios": [scenario.scenario_id for scenario in scenario_list],
        "run_count": len(rows),
        "paired_inputs_verified": True,
        "by_arm": by_arm,
        "paired_comparisons": _paired_comparisons(rows),
        "runs": rows,
    }
    manifest = {
        "experiment": 20,
        "phase": "deterministic-pilot",
        "backend": BACKEND_ID,
        "implementation_hash": implementation_hash(),
        "python_version": ".".join(str(part) for part in sys.version_info[:3]),
        "seeds": list(seed_list),
        "policy_hashes": {policy.arm: policy.policy_hash for policy in policy_list},
        "paired_input_hashes": {
            block: next(iter(hashes.values())) for block, hashes in sorted(paired_inputs.items())
        },
        "configuration_ids": sorted(result["run"]["configuration_id"] for result in results),
    }
    _write_json(out / "aggregate.json", aggregate)
    _write_csv(out / "aggregate.csv", rows)
    _write_json(out / "manifest.json", manifest)
    return aggregate
