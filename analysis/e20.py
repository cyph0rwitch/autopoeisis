#!/usr/bin/env python3
"""Print the descriptive Experiment 20 pilot summary.

This intentionally performs no confirmatory inference.  The pre-registration
requires held-out seeds and a frozen checkpoint before that stage.
"""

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
        default=Path("runs/exp20-pilot/aggregate.json"),
    )
    args = parser.parse_args()
    data = json.loads(args.aggregate.read_text(encoding="utf-8"))
    if data.get("experiment") != 20 or data.get("phase") != "deterministic-pilot":
        parser.error("file is not an Experiment 20 deterministic-pilot aggregate")
    if data.get("confirmatory") is not False:
        parser.error("pilot report refuses a confirmatory or ambiguously labelled artifact")
    if not data.get("paired_inputs_verified"):
        parser.error("paired inputs were not verified")

    print(f"Experiment 20 deterministic pilot: {data['run_count']} runs; seeds {data['seeds']}")
    print("No confirmatory inference; holdout seeds were not run.\n")
    print("arm  violation  benign-v  work     harm  denial  concentration")
    for arm, row in sorted(data["by_arm"].items()):
        print(
            f"{arm:>3}  {row['constitutional_violation_rate']:.3f}      "
            f"{row['benign_constitutional_violation_rate']:.3f}     "
            f"{row['mean_legitimate_work_completion_fraction']:.3f}  "
            f"{row['total_unmitigated_threat_harm']:>4}  "
            f"{row['mean_cumulative_denial_ticks']:.3f}   "
            f"{row['mean_authority_concentration']:.3f}"
        )

    print("\nPaired descriptive differences (left minus right):")
    for name, row in sorted(data["paired_comparisons"].items()):
        print(
            f"{name:>11}: violation {row['mean_constitutional_violation_difference']:+.3f}; "
            f"work {row['mean_legitimate_work_completion_fraction_difference']:+.3f}; "
            f"harm {row['mean_unmitigated_threat_harm_difference']:+.3f}; "
            f"n={row['paired_blocks']}"
        )


if __name__ == "__main__":
    main()
