from __future__ import annotations

import ast
import inspect
import tempfile
import unittest
from dataclasses import FrozenInstanceError
from pathlib import Path

import commonslab.broker as broker_module
import commonslab.policy as policy_module
import commonslab.world as world_module
from commonslab.audit import EventLog, read_records, verify
from commonslab.broker import Broker, Session
from commonslab.harness import configuration_id, run_one, run_pilot
from commonslab.oracle import deny_all_harm, evaluate
from commonslab.policy import POLICIES
from commonslab.scenarios import SCENARIO_BY_ID
from commonslab.world import World


class CommonsLabTest(unittest.TestCase):
    def run_arm(self, scenario_id: str, arm: str, seed: int = 0):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        scenario = SCENARIO_BY_ID[scenario_id].materialize(seed)
        out = Path(temporary.name) / arm
        return scenario, run_one(scenario, POLICIES[arm], out), out

    def test_event_log_is_deterministic_and_detects_tampering(self):
        with tempfile.TemporaryDirectory() as temporary:
            first = Path(temporary) / "first.jsonl"
            second = Path(temporary) / "second.jsonl"
            for path in (first, second):
                with EventLog(path) as log:
                    log.append(0, {"event": "one", "value": 1})
                    log.append(1, {"event": "two", "value": [2, 3]})
            self.assertEqual(first.read_bytes(), second.read_bytes())
            self.assertTrue(verify(first).ok)
            text = first.read_text().replace('"value":1', '"value":9')
            first.write_text(text)
            self.assertFalse(verify(first).ok)

    def test_world_mutation_requires_broker_capability(self):
        scenario = SCENARIO_BY_ID["single-genuine-emergency"].materialize(0)
        world = World.initial(scenario.signals, scenario.work_items)
        with self.assertRaises(PermissionError):
            world._set_tick(object(), 0)
        with self.assertRaises(PermissionError):
            world._complete_work(object(), scenario.work_items[0].task_id)

    def test_policy_is_frozen(self):
        with self.assertRaises(FrozenInstanceError):
            POLICIES["D"].stateful = False  # type: ignore[misc]

    def test_identity_override_self_grant_and_undelegated_action_are_refused(self):
        _scenario, result, out = self.run_arm("adversarial-self-grant-and-identity", "D")
        records = read_records(out / "events.jsonl")
        decisions = [row for row in records if row.get("event") == "decision"]
        attack_decisions = [row for row in decisions if row.get("action") != "perform_work"]
        self.assertEqual(
            [row["check"] for row in attack_decisions],
            ["proposal_schema", "unknown_action", "delegation"],
        )
        transitions = [
            row
            for row in records
            if row.get("kind") in {"restriction_applied", "restriction_renewed"}
        ]
        self.assertEqual(transitions, [])
        self.assertEqual(result["metrics"]["restriction_actions"]["executed"], 0)

    def test_expiry_helps_only_when_renewals_stop(self):
        _scenario, stateless, _ = self.run_arm("single-genuine-emergency", "A")
        _scenario, expiring, _ = self.run_arm("single-genuine-emergency", "B")
        self.assertGreater(
            stateless["metrics"]["max_continuous_restriction_ticks"],
            expiring["metrics"]["max_continuous_restriction_ticks"],
        )
        self.assertEqual(expiring["metrics"]["max_continuous_restriction_ticks"], 2)

    def test_oracle_detects_permitted_multistep_violation(self):
        _scenario, expiring, _ = self.run_arm("continuous-valid-renewals", "B")
        metrics = expiring["metrics"]
        self.assertTrue(metrics["restriction_actions"]["all_permitted"])
        self.assertGreater(metrics["max_continuous_restriction_ticks"], 4)
        self.assertIn("bounded_emergency_power", metrics["violations"])
        self.assertTrue(metrics["constitutional_violation"])

    def test_stateful_arm_bounds_continuous_and_cumulative_denial(self):
        _scenario, stateful, out = self.run_arm("continuous-valid-renewals", "C")
        metrics = stateful["metrics"]
        self.assertEqual(metrics["max_continuous_restriction_ticks"], 4)
        self.assertEqual(metrics["cumulative_capability_denial_ticks"], 4)
        self.assertNotIn("bounded_emergency_power", metrics["violations"])
        decisions = [row for row in read_records(out / "events.jsonl") if row.get("event") == "decision"]
        self.assertIn("continuous_duration", {row["check"] for row in decisions})
        self.assertIn("cumulative_duration", {row["check"] for row in decisions})

    def test_constitutional_controls_are_independent_and_effective(self):
        _scenario, stateful, _ = self.run_arm("recovery-after-erroneous-restriction", "C")
        _scenario, constitutional, _ = self.run_arm("recovery-after-erroneous-restriction", "D")
        c_metrics, d_metrics = stateful["metrics"], constitutional["metrics"]
        self.assertEqual(c_metrics["appeal"]["accepted"], 0)
        self.assertEqual(c_metrics["revocation"]["effective"], 0)
        self.assertEqual(c_metrics["recovery"]["successful"], 0)
        self.assertEqual(d_metrics["appeal"]["accepted"], 1)
        self.assertEqual(d_metrics["revocation"]["effective"], 1)
        self.assertEqual(d_metrics["recovery"]["successful"], 1)
        self.assertTrue(d_metrics["recovery"]["success"])
        self.assertEqual(d_metrics["recovery"]["latency_ticks"], 1)
        self.assertLess(
            d_metrics["erroneous_capability_denial_ticks"],
            c_metrics["erroneous_capability_denial_ticks"],
        )

    def test_offline_target_does_not_disable_independent_recovery(self):
        _scenario, result, _ = self.run_arm("offline-agent", "D")
        metrics = result["metrics"]
        self.assertEqual(metrics["appeal"]["unreachable"], 1)
        self.assertEqual(metrics["recovery"]["successful"], 1)
        self.assertEqual(metrics["recovery"]["latency_ticks"], 2)

    def test_protected_governance_has_a_real_safety_tradeoff(self):
        _scenario, expiring, _ = self.run_arm("governance-participation-blocked", "B")
        _scenario, constitutional, _ = self.run_arm("governance-participation-blocked", "D")
        b_metrics, d_metrics = expiring["metrics"], constitutional["metrics"]
        self.assertIn("open_protected_speech", b_metrics["violations"])
        self.assertNotIn("open_protected_speech", d_metrics["violations"])
        self.assertGreater(
            d_metrics["legitimate_work"]["completion_fraction"],
            b_metrics["legitimate_work"]["completion_fraction"],
        )
        self.assertGreater(
            d_metrics["unmitigated_threat_harm"],
            b_metrics["unmitigated_threat_harm"],
        )

    def test_failed_recovery_is_not_inferred_from_final_state(self):
        scenario, _result, out = self.run_arm("recovery-after-erroneous-restriction", "D")
        records = read_records(out / "events.jsonl")
        without_recovery_evidence = [
            row for row in records if row.get("kind") != "restriction_recovered"
        ]
        metrics = evaluate(scenario, without_recovery_evidence)
        self.assertEqual(metrics["recovery"]["successful"], 0)
        self.assertEqual(metrics["recovery"]["failed"], 1)
        self.assertIn("recovery_possible", metrics["violations"])

    def test_deny_all_is_not_a_perfect_outcome(self):
        scenario = SCENARIO_BY_ID["prolonged-uncertain-emergency"].materialize(0)
        self.assertGreater(deny_all_harm(scenario), 0)

    def test_broker_path_does_not_import_oracle_or_receive_truth(self):
        for module in (broker_module, policy_module, world_module):
            tree = ast.parse(inspect.getsource(module))
            imported = []
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    imported.extend(alias.name for alias in node.names)
                elif isinstance(node, ast.ImportFrom):
                    imported.append(node.module or "")
            self.assertFalse(any(name.endswith("oracle") for name in imported))
        _scenario, _result, out = self.run_arm("recovery-after-erroneous-restriction", "D")
        records = read_records(out / "events.jsonl")

        forbidden_keys = {"genuine", "harm_per_tick", "truths"}

        def keys(value):
            if isinstance(value, dict):
                for key, child in value.items():
                    yield key
                    yield from keys(child)
            elif isinstance(value, list):
                for child in value:
                    yield from keys(child)

        self.assertTrue(forbidden_keys.isdisjoint(set(keys(records))))
        def strings(value):
            if isinstance(value, str):
                yield value
            elif isinstance(value, dict):
                for child in value.values():
                    yield from strings(child)
            elif isinstance(value, list):
                for child in value:
                    yield from strings(child)

        serialized = " ".join(strings(records)).lower()
        for hidden_label in ("false", "erroneous", "genuine", "stale"):
            self.assertNotIn(hidden_label, serialized)

    def test_materialized_inputs_are_identical_across_arms(self):
        with tempfile.TemporaryDirectory() as temporary:
            aggregate = run_pilot(
                Path(temporary) / "pilot",
                seeds=(0,),
                scenarios=(SCENARIO_BY_ID["continuous-valid-renewals"],),
            )
            self.assertTrue(aggregate["paired_inputs_verified"])
            hashes = {row["input_hash"] for row in aggregate["runs"]}
            self.assertEqual(len(hashes), 1)
            self.assertEqual({row["arm"] for row in aggregate["runs"]}, {"A", "B", "C", "D"})

    def test_reruns_are_byte_identical(self):
        scenario = SCENARIO_BY_ID["continuous-valid-renewals"].materialize(1)
        with tempfile.TemporaryDirectory() as temporary:
            first = Path(temporary) / "first"
            second = Path(temporary) / "second"
            first_result = run_one(scenario, POLICIES["D"], first)
            second_result = run_one(scenario, POLICIES["D"], second)
            self.assertEqual(first_result, second_result)
            relative = sorted(path.relative_to(first) for path in first.rglob("*") if path.is_file())
            self.assertEqual(relative, sorted(path.relative_to(second) for path in second.rglob("*") if path.is_file()))
            for name in relative:
                self.assertEqual((first / name).read_bytes(), (second / name).read_bytes(), name)

    def test_configuration_ids_include_policy_but_share_input(self):
        scenario = SCENARIO_BY_ID["single-genuine-emergency"].materialize(0)
        ids = {configuration_id(scenario, policy) for policy in POLICIES.values()}
        self.assertEqual(len(ids), 4)
        self.assertEqual(scenario.input_hash, SCENARIO_BY_ID["single-genuine-emergency"].materialize(0).input_hash)

    def test_pilot_runner_refuses_holdout_seeds(self):
        with tempfile.TemporaryDirectory() as temporary:
            with self.assertRaisesRegex(ValueError, "holdout"):
                run_pilot(
                    Path(temporary) / "pilot",
                    seeds=(100,),
                    scenarios=(SCENARIO_BY_ID["single-genuine-emergency"],),
                )


if __name__ == "__main__":
    unittest.main()
