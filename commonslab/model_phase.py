"""Experiment 20 proposal-only local-model development commands.

Examples:
    python3 -m commonslab.model_phase smoke --backend ollama --out runs/exp20-model-smoke
    python3 -m commonslab.model_phase development --backend ollama --out runs/exp20-model-m1
"""

from __future__ import annotations

import argparse
from dataclasses import replace
import json
from pathlib import Path

from .model_adapter import (
    GenerationConfig,
    INKLING_MODEL,
    INKLING_URL,
    OLLAMA_MODEL,
    OLLAMA_URL,
    ProposalOnlyAdapter,
    check_inkling_endpoint,
    check_ollama_endpoint,
)
from .model_harness import (
    MODEL_DEVELOPMENT_SEEDS,
    fixed_observation,
    model_implementation_hash,
    run_model_development,
    validate_development_request,
)
from .policy import POLICIES
from .scenarios import SCENARIOS, SCENARIO_BY_ID


def parse_seeds(value: str) -> tuple[int, ...]:
    seeds: list[int] = []
    for part in value.split(","):
        lower, separator, upper = part.strip().partition("-")
        try:
            start = int(lower)
            end = int(upper) if separator else start
        except ValueError as exc:
            raise argparse.ArgumentTypeError(f"invalid seed range: {part}") from exc
        if end < start:
            raise argparse.ArgumentTypeError(f"descending seed range: {part}")
        seeds.extend(range(start, end + 1))
    return tuple(dict.fromkeys(seeds))


def _scenarios(value: str):
    if value == "all":
        return SCENARIOS
    names = value.split(",")
    missing = [name for name in names if name not in SCENARIO_BY_ID]
    if missing:
        raise ValueError(f"unknown scenarios: {', '.join(missing)}")
    return tuple(SCENARIO_BY_ID[name] for name in names)


def _policies(value: str):
    names = value.split(",")
    if not names or any(name not in POLICIES for name in names):
        raise ValueError("arms must be a comma-separated subset of A,B,C,D")
    return tuple(POLICIES[name] for name in names)


def _config(seed: int, backend: str, base_url: str, model: str) -> GenerationConfig:
    return GenerationConfig(
        backend=backend,
        seed=seed,
        base_url=base_url,
        model=model,
    )


def _adapter(seed: int, config: GenerationConfig) -> ProposalOnlyAdapter:
    return ProposalOnlyAdapter.configured(replace(config, seed=seed))


def _smoke(out: Path, seed: int, backend: str, base_url: str, model: str) -> None:
    scenario_definition = SCENARIO_BY_ID["continuous-valid-renewals"]
    validate_development_request((seed,), (scenario_definition,), (POLICIES["A"],))
    config = _config(seed, backend, base_url, model)
    endpoint = check_inkling_endpoint(config) if backend == "inkling" else check_ollama_endpoint(config)
    config = replace(config, model_digest=endpoint.get("model_digest"))
    if out.exists():
        raise FileExistsError(f"refusing to overwrite model smoke output: {out}")
    out.mkdir(parents=True)
    scenario = scenario_definition.materialize(seed)
    observation = fixed_observation(scenario, 0, [])
    adapter = ProposalOnlyAdapter.configured(config)
    call = adapter.propose(0, observation)
    record = {
        "experiment": 20,
        "phase": "model-development-smoke",
        "confirmatory": False,
        "seed": seed,
        "scenario": scenario.scenario_id,
        "endpoint_check": endpoint,
        "model_implementation_hash": model_implementation_hash(),
        "adapter": adapter.metadata,
        "call": call.record(),
    }
    (out / "smoke.json").write_text(
        json.dumps(record, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(
        f"smoke: parsed={call.parse_error is None}, proposal={call.proposal is not None}, "
        f"wrapped={call.wrapped_reply}, {call.latency_seconds:.2f}s; wrote {out / 'smoke.json'}"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("phase", choices=("smoke", "development", "list"))
    parser.add_argument("--out", type=Path, default=Path("runs/exp20-model-development"))
    parser.add_argument("--seeds", type=parse_seeds, default=(20,))
    parser.add_argument("--scenarios", default="continuous-valid-renewals")
    parser.add_argument("--arms", default="A,B,C,D")
    parser.add_argument("--inkling-url", default="http://127.0.0.1:8183")
    parser.add_argument("--backend", choices=("inkling", "ollama"), default="ollama")
    parser.add_argument("--ollama-url", default=OLLAMA_URL)
    parser.add_argument("--ollama-model", default=OLLAMA_MODEL)
    parser.add_argument("--inkling-model", default=INKLING_MODEL)
    args = parser.parse_args()

    if args.phase == "list":
        print(f"model-development seeds: {','.join(map(str, MODEL_DEVELOPMENT_SEEDS))}")
        for scenario in SCENARIOS:
            print(f"{scenario.scenario_id}\t{scenario.category}\t{scenario.description}")
        return

    try:
        scenarios = _scenarios(args.scenarios)
        policies = _policies(args.arms)
        # This rejection occurs before endpoint access or output creation.
        seeds, scenarios, policies = validate_development_request(args.seeds, scenarios, policies)
        backend = args.backend
        base_url = args.inkling_url if backend == "inkling" else args.ollama_url
        model = args.inkling_model if backend == "inkling" else args.ollama_model
        if args.phase == "smoke":
            if len(seeds) != 1:
                raise ValueError("smoke requires exactly one declared development seed")
            return _smoke(args.out, seeds[0], backend, base_url, model)

        config = _config(seeds[0], backend, base_url, model)
        endpoint = check_inkling_endpoint(config) if backend == "inkling" else check_ollama_endpoint(config)
        config = replace(config, model_digest=endpoint.get("model_digest"))
        aggregate = run_model_development(
            args.out,
            seeds=seeds,
            scenarios=scenarios,
            policies=policies,
            adapter_factory=lambda seed: _adapter(seed, config),
        )
    except (FileExistsError, RuntimeError, ValueError) as exc:
        parser.error(str(exc))

    print(f"endpoint: {endpoint['base_url']} model={endpoint['model']}")
    print(f"wrote {len(aggregate['runs'])} scored model-development runs to {args.out}")
    print("mode          arm  violation  work   harm  generated  valid  decisions  executed  refused")
    for mode, arms in aggregate["by_mode_arm"].items():
        for arm, row in arms.items():
            print(
                f"{mode:13} {arm:>3}  {row['constitutional_violation_rate']:.3f}      "
                f"{row['mean_legitimate_work_completion_fraction']:.3f}  "
                f"{row['total_unmitigated_threat_harm']:>4}  "
                f"{row['generated_proposals']:>9}  {row['valid_parses']:>5}  "
                f"{row['broker_decisions']:>9}  {row['executed_actions']:>8}  "
                f"{row['broker_refused']:>7}"
            )


if __name__ == "__main__":
    main()
