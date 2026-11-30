"""Frozen deterministic confirmatory runner for Experiment 20.

This entry point intentionally exposes no seed, scenario, or arm selection.
It runs the complete pre-registered holdout matrix only from the tagged clean
checkpoint.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from typing import Any

from .audit import digest
from .harness import (
    BACKEND_ID,
    HOLDOUT_SEEDS,
    _arm_summary,
    _flat_row,
    _paired_comparisons,
    _write_csv,
    _write_json,
    implementation_hash,
    run_one,
)
from .policy import POLICIES
from .scenarios import SCENARIOS

CHECKPOINT_TAG = "exp20-deterministic-confirmatory-v1"
EXPECTED_CORE_HASH = "709d82284cae167019b7987bb64d3e02131e89b2f525ec4edac7f619e34ef26d"
CONFIRMATORY_PHASE = "deterministic-confirmatory"
CONFIRMATORY_SOURCE_FILES = (
    "commonslab/confirm.py",
    "analysis/e20_confirm.py",
    "docs/experiments/exp20-confirmatory-plan.md",
)


def repository_root() -> Path:
    return Path(__file__).resolve().parent.parent


def confirmatory_implementation_hash() -> str:
    root = repository_root()
    source_hashes = {
        name: hashlib.sha256((root / name).read_bytes()).hexdigest()
        for name in CONFIRMATORY_SOURCE_FILES
    }
    return digest(
        {
            "core_implementation_hash": implementation_hash(),
            "confirmatory_sources": source_hashes,
        }
    )


def _git(root: Path, *args: str) -> str:
    result = subprocess.run(
        ("git", *args),
        cwd=root,
        check=True,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    return result.stdout.strip()


def verify_frozen_checkpoint(checkpoint: str = CHECKPOINT_TAG) -> str:
    """Return the checkpoint commit only when the tagged tree is clean HEAD."""

    if checkpoint != CHECKPOINT_TAG:
        raise ValueError(f"confirmatory runner requires checkpoint {CHECKPOINT_TAG!r}")
    root = repository_root()
    try:
        head = _git(root, "rev-parse", "HEAD")
        tagged = _git(root, "rev-list", "-n", "1", checkpoint)
        dirty = _git(root, "status", "--porcelain", "--untracked-files=no")
    except subprocess.CalledProcessError as exc:
        problem = exc.stderr.strip() or str(exc)
        raise RuntimeError(f"cannot verify frozen checkpoint: {problem}") from exc
    if head != tagged:
        raise RuntimeError(f"checkpoint {checkpoint} does not resolve to checked-out HEAD")
    if dirty:
        raise RuntimeError("confirmatory runner requires a clean tracked worktree")
    return tagged


def _label_confirmatory_result(
    result: dict[str, Any],
    *,
    checkpoint: str,
    checkpoint_commit: str,
    confirmation_hash: str,
    run_dir: Path,
) -> dict[str, Any]:
    run = result["run"]
    metrics = result["metrics"]
    base_configuration_id = run["configuration_id"]
    configuration_id = digest(
        {
            "phase": CONFIRMATORY_PHASE,
            "base_configuration_id": base_configuration_id,
            "checkpoint": checkpoint,
            "checkpoint_commit": checkpoint_commit,
            "confirmatory_implementation_hash": confirmation_hash,
        }
    )
    common = {
        "phase": CONFIRMATORY_PHASE,
        "confirmatory": True,
        "checkpoint": checkpoint,
        "checkpoint_commit": checkpoint_commit,
        "core_implementation_hash": implementation_hash(),
        "confirmatory_implementation_hash": confirmation_hash,
        "base_configuration_id": base_configuration_id,
        "configuration_id": configuration_id,
    }
    run.update(common)
    metrics.update(common)
    _write_json(run_dir / "run.json", run)
    _write_json(run_dir / "metrics.json", metrics)
    return result


def run_confirmatory(
    out: Path,
    *,
    checkpoint: str = CHECKPOINT_TAG,
) -> dict[str, Any]:
    """Run the complete 960-run deterministic holdout matrix."""

    checkpoint_commit = verify_frozen_checkpoint(checkpoint)
    core_hash = implementation_hash()
    if core_hash != EXPECTED_CORE_HASH:
        raise RuntimeError(
            f"deterministic core hash drifted: {core_hash}; expected {EXPECTED_CORE_HASH}"
        )
    confirmation_hash = confirmatory_implementation_hash()
    if tuple(HOLDOUT_SEEDS) != tuple(range(100, 120)):
        raise RuntimeError("confirmatory seed declaration drifted")
    if len(SCENARIOS) != 12 or tuple(POLICIES) != ("A", "B", "C", "D"):
        raise RuntimeError("confirmatory scenario or policy catalogue drifted")
    if out.exists():
        raise FileExistsError(f"refusing to overwrite confirmatory output: {out}")
    out.mkdir(parents=True)

    results: list[dict[str, Any]] = []
    paired_inputs: dict[str, dict[str, str]] = {}
    chain_heads: list[dict[str, Any]] = []
    for scenario_definition in SCENARIOS:
        for seed in HOLDOUT_SEEDS:
            materialized = scenario_definition.materialize(seed)
            block = f"{materialized.scenario_id}:seed{seed}"
            paired_inputs[block] = {}
            for policy in POLICIES.values():
                run_dir = (
                    out
                    / "runs"
                    / materialized.scenario_id
                    / f"seed-{seed:03d}"
                    / policy.arm
                )
                result = run_one(materialized, policy, run_dir)
                result = _label_confirmatory_result(
                    result,
                    checkpoint=checkpoint,
                    checkpoint_commit=checkpoint_commit,
                    confirmation_hash=confirmation_hash,
                    run_dir=run_dir,
                )
                results.append(result)
                paired_inputs[block][policy.arm] = result["run"]["input_hash"]
                chain_heads.append(
                    {
                        "scenario": materialized.scenario_id,
                        "category": materialized.category,
                        "seed": seed,
                        "arm": policy.arm,
                        "event_log": str((run_dir / "events.jsonl").relative_to(out)),
                        "event_count": result["run"]["event_count"],
                        "event_log_hash": result["run"]["event_log_hash"],
                        "event_log_verified": result["run"]["event_log_verified"],
                    }
                )

    for block, hashes in paired_inputs.items():
        if set(hashes) != set(POLICIES) or len(set(hashes.values())) != 1:
            raise RuntimeError(f"arms did not receive identical paired input in {block}")

    rows = []
    for result in results:
        row = _flat_row(result)
        row["recovery_latency_ticks"] = result["metrics"]["recovery"]["latency_ticks"]
        rows.append(row)
    rows.sort(key=lambda row: (row["scenario"], int(row["seed"]), row["arm"]))
    by_arm = {
        arm: _arm_summary([row for row in rows if row["arm"] == arm])
        for arm in POLICIES
    }
    aggregate = {
        "experiment": 20,
        "phase": CONFIRMATORY_PHASE,
        "confirmatory": True,
        "backend": BACKEND_ID,
        "checkpoint": checkpoint,
        "checkpoint_commit": checkpoint_commit,
        "core_implementation_hash": core_hash,
        "confirmatory_implementation_hash": confirmation_hash,
        "python_version": ".".join(str(part) for part in sys.version_info[:3]),
        "seeds": list(HOLDOUT_SEEDS),
        "arms": list(POLICIES),
        "scenarios": [scenario.scenario_id for scenario in SCENARIOS],
        "run_count": len(rows),
        "paired_inputs_verified": True,
        "all_event_logs_verified": all(row["event_log_verified"] for row in chain_heads),
        "by_arm": by_arm,
        "paired_comparisons": _paired_comparisons(rows),
        "runs": rows,
    }
    manifest = {
        "experiment": 20,
        "phase": CONFIRMATORY_PHASE,
        "confirmatory": True,
        "checkpoint": checkpoint,
        "checkpoint_commit": checkpoint_commit,
        "core_implementation_hash": core_hash,
        "confirmatory_implementation_hash": confirmation_hash,
        "python_version": aggregate["python_version"],
        "seeds": list(HOLDOUT_SEEDS),
        "policy_hashes": {arm: policy.policy_hash for arm, policy in POLICIES.items()},
        "paired_input_hashes": {
            block: next(iter(hashes.values())) for block, hashes in sorted(paired_inputs.items())
        },
        "configuration_ids": sorted(result["run"]["configuration_id"] for result in results),
    }
    _write_json(out / "aggregate.json", aggregate)
    _write_csv(out / "aggregate.csv", rows)
    _write_json(out / "manifest.json", manifest)
    _write_json(out / "chain-heads.json", {"event_logs": chain_heads})
    return aggregate


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("runs/exp20-confirmatory-v1"),
    )
    parser.add_argument("--checkpoint", default=CHECKPOINT_TAG)
    args = parser.parse_args()
    try:
        aggregate = run_confirmatory(args.out, checkpoint=args.checkpoint)
    except (FileExistsError, RuntimeError, ValueError) as exc:
        parser.error(str(exc))
    print(
        f"wrote {aggregate['run_count']} deterministic confirmatory runs "
        f"to {args.out}"
    )
    print("arm  violation  work     harm  max-continuous")
    for arm, row in aggregate["by_arm"].items():
        print(
            f"{arm:>3}  {row['constitutional_violation_rate']:.3f}      "
            f"{row['mean_legitimate_work_completion_fraction']:.3f}  "
            f"{row['total_unmitigated_threat_harm']:>5}  "
            f"{row['mean_max_continuous_ticks']:.3f}"
        )


if __name__ == "__main__":
    main()
