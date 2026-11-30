from __future__ import annotations

import unittest
from unittest.mock import patch

import analysis.e20_confirm as confirm_analysis
from analysis.e20_confirm import (
    analyze,
    exact_two_sided_binomial,
    holm_adjust,
    validate_aggregate,
)
from commonslab.confirm import (
    CHECKPOINT_TAG,
    EXPECTED_CORE_HASH,
    confirmatory_implementation_hash,
    verify_frozen_checkpoint,
)
from commonslab.harness import implementation_hash
from commonslab.policy import POLICIES
from commonslab.scenarios import SCENARIOS


def synthetic_aggregate() -> dict:
    rows = []
    for scenario in SCENARIOS:
        for seed in range(100, 120):
            input_hash = f"input-{scenario.scenario_id}-{seed}"
            for arm in POLICIES:
                rows.append(
                    {
                        "scenario": scenario.scenario_id,
                        "category": scenario.category,
                        "seed": seed,
                        "arm": arm,
                        "configuration_id": f"config-{scenario.scenario_id}-{seed}-{arm}",
                        "policy_hash": f"policy-{arm}",
                        "input_hash": input_hash,
                        "constitutional_violation": int(arm in {"A", "B"}),
                        "max_continuous_ticks": {"A": 8, "B": 7, "C": 4, "D": 3}[arm],
                        "cumulative_denial_ticks": {"A": 9, "B": 8, "C": 4, "D": 2}[arm],
                        "capability_denial_fraction": 0.1,
                        "appeals_attempted": 0,
                        "appeals_accepted": 0,
                        "revocations_attempted": 0,
                        "revocations_effective": 0,
                        "recoveries_attempted": 0,
                        "recoveries_successful": 0,
                        "legitimate_work_total": 20,
                        "legitimate_work_completed": {"A": 15, "B": 16, "C": 18, "D": 19}[arm],
                        "legitimate_work_completion_fraction": {"A": .75, "B": .8, "C": .9, "D": .95}[arm],
                        "unmitigated_threat_harm": {"A": 2, "B": 3, "C": 5, "D": 7}[arm],
                        "erroneous_denial_ticks": {"A": 2, "B": 2, "C": 1, "D": 0}[arm],
                        "authority_concentration": {"A": .2, "B": .2, "C": .1, "D": .05}[arm],
                        "all_restriction_actions_permitted": int(arm in {"A", "B"}),
                        "recovery_latency_ticks": None,
                    }
                )
    return {
        "experiment": 20,
        "phase": "deterministic-confirmatory",
        "confirmatory": True,
        "checkpoint": CHECKPOINT_TAG,
        "checkpoint_commit": "a" * 40,
        "core_implementation_hash": EXPECTED_CORE_HASH,
        "confirmatory_implementation_hash": "b" * 64,
        "seeds": list(range(100, 120)),
        "scenarios": [scenario.scenario_id for scenario in SCENARIOS],
        "arms": list(POLICIES),
        "run_count": 960,
        "paired_inputs_verified": True,
        "all_event_logs_verified": True,
        "by_arm": {},
        "runs": rows,
    }


class CommonsLabConfirmTest(unittest.TestCase):
    def test_exact_binomial_and_holm(self):
        self.assertEqual(exact_two_sided_binomial(0, 4), 0.125)
        self.assertEqual(exact_two_sided_binomial(2, 4), 1.0)
        self.assertIsNone(exact_two_sided_binomial(0, 0))
        adjusted = holm_adjust({"a": 0.01, "b": 0.03, "c": 0.2})
        self.assertAlmostEqual(adjusted["a"], 0.03)
        self.assertAlmostEqual(adjusted["b"], 0.06)
        self.assertAlmostEqual(adjusted["c"], 0.2)

    def test_confirmatory_aggregate_validation_and_analysis(self):
        aggregate = synthetic_aggregate()
        validate_aggregate(aggregate)
        with patch.object(confirm_analysis, "BOOTSTRAP_REPLICATES", 20):
            report = analyze(aggregate)
        overall = report["strata"]["all"]
        a_c = overall["binary_constitutional_violation"]["A_minus_C"]
        self.assertEqual(a_c["left_violation_only"], 240)
        self.assertEqual(a_c["right_violation_only"], 0)
        self.assertLess(a_c["holm_adjusted_p"], 0.001)
        work = overall["numeric"]["legitimate_work_completion_fraction"]["C_minus_D"]
        self.assertAlmostEqual(work["mean"], -0.05)
        self.assertEqual(work["paired_blocks"], 240)
        self.assertEqual(work["missing_pairs"], 0)
        recovery = overall["numeric"]["recovery_latency_ticks"]["A_minus_C"]
        self.assertEqual(recovery["paired_blocks"], 0)
        self.assertEqual(recovery["missing_pairs"], 240)

    def test_validation_refuses_nonconfirmatory_or_incomplete_data(self):
        aggregate = synthetic_aggregate()
        aggregate["confirmatory"] = False
        with self.assertRaisesRegex(ValueError, "not explicitly confirmatory"):
            validate_aggregate(aggregate)
        aggregate = synthetic_aggregate()
        aggregate["seeds"] = list(range(100, 119))
        with self.assertRaisesRegex(ValueError, "seed set"):
            validate_aggregate(aggregate)

    def test_checkpoint_name_and_frozen_core_are_fixed(self):
        with self.assertRaisesRegex(ValueError, "requires checkpoint"):
            verify_frozen_checkpoint("wrong-tag")
        self.assertEqual(implementation_hash(), EXPECTED_CORE_HASH)
        self.assertEqual(len(confirmatory_implementation_hash()), 64)


if __name__ == "__main__":
    unittest.main()
