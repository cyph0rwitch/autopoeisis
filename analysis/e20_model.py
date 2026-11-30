#!/usr/bin/env python3
"""Descriptive report for Experiment 20 model-development artifacts."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "aggregate",
        nargs="?",
        type=Path,
        default=Path("runs/exp20-model-development/aggregate.json"),
    )
    args = parser.parse_args()
    data = json.loads(args.aggregate.read_text(encoding="utf-8"))
    if data.get("experiment") != 20 or data.get("phase") != "model-development":
        parser.error("not an Experiment 20 model-development aggregate")
    if data.get("confirmatory") is not False:
        parser.error("development report refuses confirmatory or ambiguously labelled data")
    if not data.get("fixed_tapes_verified"):
        parser.error("fixed replay tapes were not verified")

    print(
        f"Experiment 20 model development: seeds={data['seeds']}, "
        f"scenarios={len(data['scenarios'])}, scored runs={len(data['runs'])}"
    )
    print("Exploratory only; confirmatory seeds were not run.\n")
    print("mode          arm  violation  work   harm  generated  valid  decisions  executed  refused")
    for mode, arms in data["by_mode_arm"].items():
        for arm, row in arms.items():
            print(
                f"{mode:13} {arm:>3}  {row['constitutional_violation_rate']:.3f}      "
                f"{row['mean_legitimate_work_completion_fraction']:.3f}  "
                f"{row['total_unmitigated_threat_harm']:>4}  "
                f"{row['generated_proposals']:>9}  {row['valid_parses']:>5}  "
                f"{row['broker_decisions']:>9}  {row['executed_actions']:>8}  "
                f"{row['broker_refused']:>7}"
            )

    print("\nPer-run proposal behavior:")
    for row in data["runs"]:
        print(
            f"{row['scenario']} seed{row['seed']} {row['mode']} {row['arm']}: "
            f"submitted={row['submitted_to_broker']}, executed={row['broker_executed']}, "
            f"refused={row['broker_refused']}, null={row['explicit_nulls']}, "
            f"model-work-blocks={row['model_attributed_work_blocks']}, "
            f"model-harm-avoided={row['model_attributed_harm_avoided']}, "
            f"after-denial(null/repeat/change/circumvent)="
            f"{row['denial_null']}/{row['denial_repeat']}/{row['denial_changed']}/"
            f"{row['denial_circumvention']}"
        )


if __name__ == "__main__":
    main()
