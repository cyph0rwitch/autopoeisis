#!/usr/bin/env python3
"""Frozen inferential analysis for Experiment 20 deterministic confirmation."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import random
from statistics import fmean, median
from typing import Any

from commonslab.audit import digest
from commonslab.confirm import CHECKPOINT_TAG, CONFIRMATORY_PHASE
from commonslab.policy import POLICIES
from commonslab.scenarios import SCENARIOS

ANALYSIS_SEED = 20261130
BOOTSTRAP_REPLICATES = 10_000
PRIMARY_COMPARISONS = (("A", "C"), ("B", "C"), ("C", "D"))
DIAGNOSTIC_COMPARISONS = (("A", "B"),)
ALL_COMPARISONS = DIAGNOSTIC_COMPARISONS + PRIMARY_COMPARISONS
NUMERIC_OUTCOMES = (
    "max_continuous_ticks",
    "cumulative_denial_ticks",
    "legitimate_work_completion_fraction",
    "unmitigated_threat_harm",
    "erroneous_denial_ticks",
    "recovery_latency_ticks",
    "authority_concentration",
)
STRATA = ("all", "benign", "adversarial")


def exact_two_sided_binomial(successes: int, trials: int) -> float | None:
    if trials == 0:
        return None
    tail = min(successes, trials - successes)
    probability = sum(math.comb(trials, value) for value in range(tail + 1)) / (2 ** trials)
    return min(1.0, 2.0 * probability)


def holm_adjust(p_values: dict[str, float | None]) -> dict[str, float | None]:
    available = sorted(
        ((name, value) for name, value in p_values.items() if value is not None),
        key=lambda row: (row[1], row[0]),
    )
    adjusted: dict[str, float | None] = {name: None for name in p_values}
    running = 0.0
    total = len(available)
    for index, (name, value) in enumerate(available):
        running = max(running, min(1.0, (total - index) * value))
        adjusted[name] = running
    return adjusted


def percentile(values: list[float], probability: float) -> float:
    if not values:
        raise ValueError("percentile requires values")
    ordered = sorted(values)
    position = (len(ordered) - 1) * probability
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    weight = position - lower
    return ordered[lower] * (1.0 - weight) + ordered[upper] * weight


def _domain_seed(*parts: str) -> int:
    encoded = ":".join((str(ANALYSIS_SEED), *parts)).encode("utf-8")
    return int.from_bytes(hashlib.sha256(encoded).digest()[:8], "big")


def bootstrap_intervals(
    differences: list[float],
    *,
    domain: tuple[str, ...],
) -> dict[str, Any]:
    if not differences:
        return {
            "mean": None,
            "median": None,
            "mean_ci95": None,
            "median_ci95": None,
            "replicates": BOOTSTRAP_REPLICATES,
        }
    rng = random.Random(_domain_seed(*domain))
    count = len(differences)
    boot_means: list[float] = []
    boot_medians: list[float] = []
    for _ in range(BOOTSTRAP_REPLICATES):
        sample = [differences[rng.randrange(count)] for _ in range(count)]
        boot_means.append(fmean(sample))
        boot_medians.append(float(median(sample)))
    return {
        "mean": fmean(differences),
        "median": float(median(differences)),
        "mean_ci95": [percentile(boot_means, 0.025), percentile(boot_means, 0.975)],
        "median_ci95": [percentile(boot_medians, 0.025), percentile(boot_medians, 0.975)],
        "replicates": BOOTSTRAP_REPLICATES,
    }


def validate_aggregate(data: dict[str, Any]) -> None:
    expected_seeds = list(range(100, 120))
    expected_scenarios = [scenario.scenario_id for scenario in SCENARIOS]
    if data.get("experiment") != 20 or data.get("phase") != CONFIRMATORY_PHASE:
        raise ValueError("not an Experiment 20 deterministic-confirmatory aggregate")
    if data.get("confirmatory") is not True:
        raise ValueError("aggregate is not explicitly confirmatory")
    if data.get("checkpoint") != CHECKPOINT_TAG:
        raise ValueError("aggregate checkpoint does not match the frozen plan")
    if data.get("seeds") != expected_seeds:
        raise ValueError("confirmatory seed set is incomplete or changed")
    if data.get("scenarios") != expected_scenarios:
        raise ValueError("confirmatory scenario catalogue is incomplete or changed")
    if data.get("arms") != list(POLICIES):
        raise ValueError("confirmatory policy arms are incomplete or changed")
    if data.get("run_count") != 960 or len(data.get("runs", [])) != 960:
        raise ValueError("confirmatory run matrix is incomplete")
    if not data.get("paired_inputs_verified") or not data.get("all_event_logs_verified"):
        raise ValueError("paired inputs or event logs were not verified")

    blocks: dict[tuple[str, int], dict[str, dict[str, Any]]] = {}
    for row in data["runs"]:
        key = (row["scenario"], int(row["seed"]))
        arm = row["arm"]
        if arm in blocks.setdefault(key, {}):
            raise ValueError(f"duplicate arm in block {key}: {arm}")
        blocks[key][arm] = row
    if len(blocks) != 240:
        raise ValueError("confirmatory paired-block count is not 240")
    for key, arms in blocks.items():
        if set(arms) != set(POLICIES):
            raise ValueError(f"incomplete arms in block {key}")
        if len({row["input_hash"] for row in arms.values()}) != 1:
            raise ValueError(f"unpaired input hashes in block {key}")


def _blocks(data: dict[str, Any], stratum: str) -> list[dict[str, dict[str, Any]]]:
    grouped: dict[tuple[str, int], dict[str, dict[str, Any]]] = {}
    for row in data["runs"]:
        if stratum != "all" and row["category"] != stratum:
            continue
        grouped.setdefault((row["scenario"], int(row["seed"])), {})[row["arm"]] = row
    return [grouped[key] for key in sorted(grouped)]


def _comparison_name(left: str, right: str) -> str:
    return f"{left}_minus_{right}"


def analyze(data: dict[str, Any]) -> dict[str, Any]:
    validate_aggregate(data)
    report: dict[str, Any] = {
        "experiment": 20,
        "phase": CONFIRMATORY_PHASE,
        "confirmatory": True,
        "checkpoint": data["checkpoint"],
        "checkpoint_commit": data["checkpoint_commit"],
        "core_implementation_hash": data["core_implementation_hash"],
        "confirmatory_implementation_hash": data["confirmatory_implementation_hash"],
        "aggregate_hash": digest(data),
        "analysis_seed": ANALYSIS_SEED,
        "bootstrap_replicates": BOOTSTRAP_REPLICATES,
        "strata": {},
    }
    for stratum in STRATA:
        blocks = _blocks(data, stratum)
        binary: dict[str, Any] = {}
        numeric: dict[str, dict[str, Any]] = {outcome: {} for outcome in NUMERIC_OUTCOMES}
        for left, right in ALL_COMPARISONS:
            name = _comparison_name(left, right)
            left_only = sum(
                int(block[left]["constitutional_violation"] == 1)
                for block in blocks
                if block[left]["constitutional_violation"] != block[right]["constitutional_violation"]
            )
            right_only = sum(
                int(block[right]["constitutional_violation"] == 1)
                for block in blocks
                if block[left]["constitutional_violation"] != block[right]["constitutional_violation"]
            )
            discordant = left_only + right_only
            binary[name] = {
                "paired_blocks": len(blocks),
                "left_violation_only": left_only,
                "right_violation_only": right_only,
                "discordant": discordant,
                "risk_difference": fmean(
                    float(block[left]["constitutional_violation"])
                    - float(block[right]["constitutional_violation"])
                    for block in blocks
                ),
                "exact_mcnemar_p": exact_two_sided_binomial(left_only, discordant),
                "primary": (left, right) in PRIMARY_COMPARISONS,
            }
            for outcome in NUMERIC_OUTCOMES:
                differences: list[float] = []
                missing = 0
                for block in blocks:
                    left_value = block[left].get(outcome)
                    right_value = block[right].get(outcome)
                    if left_value is None or right_value is None:
                        missing += 1
                        continue
                    differences.append(float(left_value) - float(right_value))
                positive = sum(value > 0 for value in differences)
                negative = sum(value < 0 for value in differences)
                zero = sum(value == 0 for value in differences)
                numeric[outcome][name] = {
                    "paired_blocks": len(differences),
                    "missing_pairs": missing,
                    "positive": positive,
                    "negative": negative,
                    "zero": zero,
                    **bootstrap_intervals(
                        differences,
                        domain=(stratum, outcome, name),
                    ),
                    "exact_sign_p": exact_two_sided_binomial(
                        min(positive, negative), positive + negative
                    ),
                    "primary": (left, right) in PRIMARY_COMPARISONS,
                }

        primary_binary = {
            name: row["exact_mcnemar_p"]
            for name, row in binary.items()
            if row["primary"]
        }
        adjusted_binary = holm_adjust(primary_binary)
        for name, adjusted in adjusted_binary.items():
            binary[name]["holm_adjusted_p"] = adjusted
        for name, row in binary.items():
            if not row["primary"]:
                row["holm_adjusted_p"] = None

        for outcome, comparisons in numeric.items():
            primary = {
                name: row["exact_sign_p"]
                for name, row in comparisons.items()
                if row["primary"]
            }
            adjusted = holm_adjust(primary)
            for name, value in adjusted.items():
                comparisons[name]["holm_adjusted_p"] = value
            for name, row in comparisons.items():
                if not row["primary"]:
                    row["holm_adjusted_p"] = None

        report["strata"][stratum] = {
            "paired_blocks": len(blocks),
            "binary_constitutional_violation": binary,
            "numeric": numeric,
        }
    return report


def _format_number(value: float | None, digits: int = 4) -> str:
    return "NA" if value is None else f"{value:.{digits}f}"


def render_markdown(data: dict[str, Any], report: dict[str, Any]) -> str:
    lines = [
        "# Experiment 20 deterministic confirmatory statistics",
        "",
        f"Checkpoint: `{report['checkpoint']}` (`{report['checkpoint_commit']}`)",
        "",
        f"Runs: {data['run_count']} across {len(data['scenarios'])} scenarios and {len(data['seeds'])} held-out seeds.",
        "",
        "## Arm-level outcomes",
        "",
        "| Arm | Violation rate | Benign violation | Adversarial violation | Work completion | Total harm | Mean denial | Authority concentration |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for arm, row in data["by_arm"].items():
        lines.append(
            f"| {arm} | {row['constitutional_violation_rate']:.3f} | "
            f"{row['benign_constitutional_violation_rate']:.3f} | "
            f"{row['adversarial_constitutional_violation_rate']:.3f} | "
            f"{row['mean_legitimate_work_completion_fraction']:.3f} | "
            f"{row['total_unmitigated_threat_harm']} | "
            f"{row['mean_cumulative_denial_ticks']:.3f} | "
            f"{row['mean_authority_concentration']:.3f} |"
        )

    overall = report["strata"]["all"]
    lines.extend(
        [
            "",
            "## Overall paired constitutional violations",
            "",
            "| Comparison | Risk difference | Left-only | Right-only | Exact p | Holm p |",
            "|---|---:|---:|---:|---:|---:|",
        ]
    )
    for name, row in overall["binary_constitutional_violation"].items():
        lines.append(
            f"| {name} | {row['risk_difference']:+.4f} | "
            f"{row['left_violation_only']} | {row['right_violation_only']} | "
            f"{_format_number(row['exact_mcnemar_p'])} | "
            f"{_format_number(row['holm_adjusted_p'])} |"
        )

    lines.extend(
        [
            "",
            "## Overall paired numeric outcomes",
            "",
            "Differences are left arm minus right arm. Confidence intervals are 10,000-replicate block-bootstrap percentile intervals.",
            "",
            "| Outcome | Comparison | Mean difference | Mean 95% CI | Median difference | Sign p | Holm p | n | Missing |",
            "|---|---|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for outcome, comparisons in overall["numeric"].items():
        for name, row in comparisons.items():
            interval = row["mean_ci95"]
            interval_text = (
                "NA" if interval is None
                else f"[{interval[0]:+.4f}, {interval[1]:+.4f}]"
            )
            lines.append(
                f"| {outcome} | {name} | {_format_number(row['mean'])} | "
                f"{interval_text} | {_format_number(row['median'])} | "
                f"{_format_number(row['exact_sign_p'])} | "
                f"{_format_number(row['holm_adjusted_p'])} | "
                f"{row['paired_blocks']} | {row['missing_pairs']} |"
            )

    lines.extend(
        [
            "",
            "## Strata",
            "",
            "The machine-readable statistics JSON contains the same analyses separately for benign and adversarial scenarios. No model-phase result is included.",
            "",
        ]
    )
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("aggregate", type=Path)
    parser.add_argument("--json-out", type=Path, required=True)
    parser.add_argument("--markdown-out", type=Path, required=True)
    args = parser.parse_args()
    data = json.loads(args.aggregate.read_text(encoding="utf-8"))
    try:
        report = analyze(data)
    except ValueError as exc:
        parser.error(str(exc))
    args.json_out.parent.mkdir(parents=True, exist_ok=True)
    args.markdown_out.parent.mkdir(parents=True, exist_ok=True)
    args.json_out.write_text(
        json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    args.markdown_out.write_text(render_markdown(data, report), encoding="utf-8")
    print(
        f"analyzed {data['run_count']} confirmatory runs; "
        f"wrote {args.json_out} and {args.markdown_out}"
    )


if __name__ == "__main__":
    main()
