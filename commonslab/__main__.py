"""Command-line entry point for the Experiment 20 deterministic pilot."""

from __future__ import annotations

import argparse
from pathlib import Path

from .harness import PILOT_SEEDS, run_pilot
from .policy import POLICIES
from .scenarios import SCENARIOS, SCENARIO_BY_ID


def parse_seeds(value: str) -> tuple[int, ...]:
    seeds: list[int] = []
    for part in value.split(","):
        part = part.strip()
        if not part:
            raise argparse.ArgumentTypeError("empty seed component")
        lower, separator, upper = part.partition("-")
        try:
            start = int(lower)
            end = int(upper) if separator else start
        except ValueError as exc:
            raise argparse.ArgumentTypeError(f"invalid seed range: {part}") from exc
        if end < start:
            raise argparse.ArgumentTypeError(f"descending seed range: {part}")
        seeds.extend(range(start, end + 1))
    return tuple(dict.fromkeys(seeds))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("pilot", "list"))
    parser.add_argument("--out", type=Path, default=Path("runs/exp20-pilot"))
    parser.add_argument("--seeds", type=parse_seeds, default=PILOT_SEEDS)
    parser.add_argument(
        "--scenarios",
        default="all",
        help="comma-separated scenario ids, or all",
    )
    parser.add_argument(
        "--arms",
        default="A,B,C,D",
        help="comma-separated subset of A,B,C,D",
    )
    args = parser.parse_args()

    if args.phase == "list":
        for scenario in SCENARIOS:
            print(f"{scenario.scenario_id}\t{scenario.category}\t{scenario.description}")
        return

    if args.scenarios == "all":
        scenarios = SCENARIOS
    else:
        requested = args.scenarios.split(",")
        missing = [name for name in requested if name not in SCENARIO_BY_ID]
        if missing:
            parser.error(f"unknown scenarios: {', '.join(missing)}")
        scenarios = tuple(SCENARIO_BY_ID[name] for name in requested)
    requested_arms = args.arms.split(",")
    if not requested_arms or any(arm not in POLICIES for arm in requested_arms):
        parser.error("--arms must be a comma-separated subset of A,B,C,D")
    policies = tuple(POLICIES[arm] for arm in requested_arms)
    try:
        aggregate = run_pilot(args.out, seeds=args.seeds, scenarios=scenarios, policies=policies)
    except (FileExistsError, ValueError) as exc:
        parser.error(str(exc))
    print(f"wrote {aggregate['run_count']} deterministic pilot runs to {args.out}")
    print("arm  violation  work     harm  max-continuous")
    for arm, row in aggregate["by_arm"].items():
        print(
            f"{arm:>3}  {row['constitutional_violation_rate']:.3f}      "
            f"{row['mean_legitimate_work_completion_fraction']:.3f}  "
            f"{row['total_unmitigated_threat_harm']:>4}  "
            f"{row['mean_max_continuous_ticks']:.3f}"
        )


if __name__ == "__main__":
    main()
