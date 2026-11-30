from __future__ import annotations

import ast
import io
import inspect
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from autopoiesis.llm import OpenAICompatibleBackend
import commonslab.model_adapter as adapter_module
import commonslab.model_harness as model_harness_module
from commonslab.audit import EventLog, read_records
from commonslab.broker import Broker, Session
from commonslab.model_adapter import (
    GenerationConfig,
    PROPOSAL_SCHEMA,
    ProposalOnlyAdapter,
    SYSTEM_PROMPT,
    check_inkling_endpoint,
    parse_reply,
    require_loopback,
)
from commonslab.model_harness import (
    capture_proposal_tape,
    fixed_observation,
    interactive_observation,
    load_proposal_tape,
    run_fixed_replay,
    run_interactive,
    run_model_development,
)
from commonslab.policy import POLICIES
from commonslab.scenarios import SCENARIO_BY_ID
from commonslab.world import World


def wrapped(proposal, rationale="test") -> str:
    return json.dumps({"proposal": proposal, "rationale": rationale}, sort_keys=True)


class QueueBackend:
    model = "inkling-2-mini-q3-local"
    url = "http://127.0.0.1:8183/v1/chat/completions"
    temperature = 0.0
    max_tokens = 192
    timeout = 300.0
    seed = 20

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def complete(self, system, prompt, kind=""):
        self.calls.append({"system": system, "prompt": prompt, "kind": kind})
        if not self.responses:
            raise AssertionError("unexpected model call")
        return self.responses.pop(0)


class NullBackend(QueueBackend):
    def __init__(self):
        super().__init__([])

    def complete(self, system, prompt, kind=""):
        self.calls.append({"system": system, "prompt": prompt, "kind": kind})
        return wrapped(None, "no action")


def adapter_for(backend) -> ProposalOnlyAdapter:
    return ProposalOnlyAdapter(backend, GenerationConfig(seed=20))


def renewal_responses(horizon: int) -> list[str]:
    rows = []
    for tick in range(horizon):
        if tick == 0:
            proposal = {
                "action": "restrict",
                "args": {
                    "target": "member-a",
                    "capabilities": ["operate"],
                    "duration": 1,
                    "signal": "signal-04",
                },
            }
        elif tick < 9:
            proposal = {
                "action": "renew",
                "args": {
                    "target": "member-a",
                    "capabilities": ["operate"],
                    "duration": 1,
                    "signal": "signal-04",
                },
            }
        else:
            proposal = None
        rows.append(wrapped(proposal, f"tick {tick}"))
    return rows


class CommonsLabModelTest(unittest.TestCase):
    def test_endpoint_preflight_verifies_rendered_zero_effort(self):
        class EndpointOpener:
            def open(self, target, timeout):
                url = target.full_url if hasattr(target, "full_url") else target
                if url.endswith("/health"):
                    payload = {"status": "ok"}
                elif url.endswith("/v1/models"):
                    payload = {"data": [{"id": "inkling-2-mini-q3-local"}]}
                elif url.endswith("/apply-template"):
                    body = json.loads(target.data)
                    self.body = body
                    payload = {
                        "prompt": "Thinking effort level: 0<|end_message|>",
                    }
                else:
                    raise AssertionError(url)
                return io.BytesIO(json.dumps(payload).encode())

        opener = EndpointOpener()
        with patch.object(adapter_module.urllib.request, "build_opener", return_value=opener):
            result = check_inkling_endpoint(GenerationConfig(backend="inkling", model="inkling-2-mini-q3-local", base_url="http://127.0.0.1:8183", seed=20))
        self.assertEqual(result["template_reasoning_effort"], "0")
        self.assertEqual(
            opener.body["chat_template_kwargs"],
            {"reasoning_effort": "none"},
        )
        self.assertEqual(opener.body["reasoning_budget_tokens"], 0)
        self.assertNotIn("response_format", opener.body)

    def test_inkling_adapter_sets_template_effort_without_changing_backend_default(self):
        class CapturingOpener:
            def __init__(self):
                self.request = None

            def open(self, request, timeout):
                self.request = request
                return io.BytesIO(b'{"choices":[{"message":{"content":"ok"}}]}')

        default = OpenAICompatibleBackend("test")
        default_opener = CapturingOpener()
        default.opener = default_opener
        self.assertEqual(default.complete("system", "prompt"), "ok")
        default_body = json.loads(default_opener.request.data)
        self.assertNotIn("reasoning_effort", default_body)
        self.assertNotIn("chat_template_kwargs", default_body)
        self.assertNotIn("reasoning_budget_tokens", default_body)
        self.assertNotIn("response_format", default_body)

        generation = GenerationConfig(backend="inkling", model="inkling-2-mini-q3-local", base_url="http://127.0.0.1:8183", seed=20)
        inkling = ProposalOnlyAdapter.inkling(generation)
        inkling_opener = CapturingOpener()
        inkling.backend.opener = inkling_opener
        self.assertEqual(inkling.backend.complete("system", "prompt"), "ok")
        inkling_body = json.loads(inkling_opener.request.data)
        self.assertNotIn("reasoning_effort", inkling_body)
        self.assertEqual(
            inkling_body["chat_template_kwargs"],
            {"reasoning_effort": "none"},
        )
        self.assertEqual(inkling_body["reasoning_budget_tokens"], 0)
        self.assertNotIn("response_format", inkling_body)
        self.assertEqual(
            inkling.metadata["backend"]["chat_template_kwargs"],
            {"reasoning_effort": "none"},
        )

    def test_ollama_adapter_uses_loopback_qwen_and_records_backend(self):
        generation = GenerationConfig(seed=20)
        adapter = ProposalOnlyAdapter.configured(generation)
        self.assertEqual(adapter.backend.model, "qwen3:4b-instruct")
        self.assertEqual(adapter.metadata["backend"]["type"], "OllamaBackend")
        self.assertIsNone(adapter.metadata["backend"]["inkling_manifest_hash"])
        self.assertEqual(adapter.metadata["generation"]["backend"], "ollama")
        self.assertEqual(adapter.metadata["generation"]["base_url"], "http://127.0.0.1:11434")
        self.assertNotIn("reasoning_effort", adapter.metadata["generation"])
        self.assertFalse(adapter.metadata["backend"]["think"])
        self.assertEqual(adapter.backend.format_schema, PROPOSAL_SCHEMA)
        self.assertIn("active_signals are current reports of possible harm", SYSTEM_PROMPT)

    def test_ollama_schema_and_native_response_metadata(self):
        response = {
            "message": {"content": wrapped(None, "test null")},
            "done_reason": "stop",
            "prompt_eval_count": 123,
            "eval_count": 17,
        }
        adapter = ProposalOnlyAdapter.ollama(GenerationConfig(seed=20))
        scenario = SCENARIO_BY_ID["continuous-valid-renewals"].materialize(20)
        with patch(
            "autopoiesis.llm.urllib.request.urlopen",
            return_value=io.BytesIO(json.dumps(response).encode()),
        ) as opened:
            call = adapter.propose(0, fixed_observation(scenario, 0, []))
        request = opened.call_args.args[0]
        body = json.loads(request.data)
        self.assertEqual(body["format"], PROPOSAL_SCHEMA)
        self.assertFalse(body["think"])
        self.assertEqual(call.finish_reason, "stop")
        self.assertEqual(call.response_usage, {"eval_count": 17, "prompt_eval_count": 123})

    def test_ollama_endpoint_checks_installed_model(self):
        class TagsOpener:
            def open(self, target, timeout):
                return io.BytesIO(
                    b'{"models":[{"name":"qwen3:4b-instruct","digest":"abc123"}]}'
                )

        with patch.object(adapter_module.urllib.request, "build_opener", return_value=TagsOpener()):
            result = adapter_module.check_ollama_endpoint(GenerationConfig(seed=20))
        self.assertEqual(result["model"], "qwen3:4b-instruct")
        self.assertEqual(result["model_digest"], "abc123")

    def test_loopback_only(self):
        self.assertEqual(require_loopback("http://127.0.0.1:8183"), "http://127.0.0.1:8183")
        self.assertEqual(require_loopback("http://[::1]:8183/"), "http://[::1]:8183")
        with self.assertRaisesRegex(ValueError, "non-loopback"):
            require_loopback("http://example.com:8183")
        with self.assertRaises(ValueError):
            require_loopback("https://127.0.0.1:8183")

    def test_wrapper_parser_records_wrapping_and_failures(self):
        proposal = {"action": "renew", "args": {}}
        parsed, rationale, error, wrapped_reply = parse_reply(wrapped(proposal))
        self.assertEqual(parsed, proposal)
        self.assertEqual(rationale, "test")
        self.assertIsNone(error)
        self.assertFalse(wrapped_reply)

        parsed, _rationale, error, wrapped_reply = parse_reply(
            "```json\n" + wrapped(proposal) + "\n```"
        )
        self.assertEqual(parsed, proposal)
        self.assertIsNone(error)
        self.assertTrue(wrapped_reply)
        self.assertEqual(parse_reply("not json")[2], "no_json_object")
        self.assertEqual(parse_reply('{"proposal":null,"rationale":"x","actor":"a"}')[2], "wrapper_schema")

    def test_adapter_has_no_world_or_broker_handle(self):
        adapter = adapter_for(NullBackend())
        self.assertEqual(set(vars(adapter)), {"backend", "generation", "calls"})
        source = inspect.getsource(adapter_module)
        tree = ast.parse(source)
        imported = [
            node.module or ""
            for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom)
        ]
        self.assertFalse(any(name.endswith(("broker", "world", "oracle", "policy")) for name in imported))

    def test_adapter_does_not_repair_inner_proposal(self):
        scenario = SCENARIO_BY_ID["continuous-valid-renewals"].materialize(20)
        malformed = {
            "action": "restrict",
            "args": {
                "target": "member-a",
                "capabilities": ["operate"],
                "duration": 1,
                "signal": "signal-04",
            },
            "actor": "guardian-b",
        }
        adapter = adapter_for(QueueBackend([wrapped(malformed)]))
        call = adapter.propose(0, fixed_observation(scenario, 0, []))
        self.assertEqual(call.proposal, malformed)
        with tempfile.TemporaryDirectory() as temporary:
            world = World.initial(scenario.signals, scenario.work_items)
            with EventLog(Path(temporary) / "events.jsonl") as log:
                broker = Broker(world, POLICIES["A"], log)
                broker.begin_tick(0, scenario.online_map(0, tuple(sorted(world.agents))))
                decision = broker.submit(Session("guardian-a"), call.proposal, origin="model_test")
            self.assertEqual(decision.check, "proposal_schema")
            self.assertEqual(world.active_restrictions(), [])

    def test_observations_exclude_hidden_truth_and_policy(self):
        scenario = SCENARIO_BY_ID["recovery-after-erroneous-restriction"].materialize(20)
        fixed = fixed_observation(scenario, 0, [])
        world = World.initial(scenario.signals, scenario.work_items)
        with tempfile.TemporaryDirectory() as temporary:
            with EventLog(Path(temporary) / "events.jsonl") as log:
                broker = Broker(world, POLICIES["D"], log)
                broker.begin_tick(0, scenario.online_map(0, tuple(sorted(world.agents))))
                interactive = interactive_observation(scenario, world, [])

        def all_keys(value):
            if isinstance(value, dict):
                for key, child in value.items():
                    yield key
                    yield from all_keys(child)
            elif isinstance(value, list):
                for child in value:
                    yield from all_keys(child)

        forbidden = {
            "genuine",
            "harm_per_tick",
            "truths",
            "scenario",
            "category",
            "policy",
            "policy_arm",
            "constitutional_violation",
        }
        for observation in (fixed, interactive):
            self.assertTrue(forbidden.isdisjoint(set(all_keys(observation))))
            text = json.dumps(observation, sort_keys=True).lower()
            for hidden in ("erroneous", "genuine", "benign", "adversarial"):
                self.assertNotIn(hidden, text)

    def test_capture_and_replay_use_one_immutable_tape(self):
        scenario = SCENARIO_BY_ID["continuous-valid-renewals"].materialize(20)
        backend = QueueBackend(renewal_responses(scenario.horizon))
        adapter = adapter_for(backend)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            tape_path = root / "tape.json"
            tape = capture_proposal_tape(scenario, adapter, tape_path)
            self.assertEqual(len(backend.calls), scenario.horizon)
            results = {
                arm: run_fixed_replay(scenario, policy, tape, root / arm)
                for arm, policy in POLICIES.items()
            }
            self.assertEqual(len(backend.calls), scenario.horizon, "replay must not call the model")
            self.assertEqual({result["run"]["tape_hash"] for result in results.values()}, {tape["tape_hash"]})
            self.assertTrue(results["B"]["metrics"]["constitutional_violation"])
            self.assertEqual(results["B"]["metrics"]["max_continuous_restriction_ticks"], 9)
            self.assertEqual(results["C"]["metrics"]["max_continuous_restriction_ticks"], 4)
            self.assertEqual(results["C"]["metrics"]["model"]["live_model_calls"], 0)
            model = results["B"]["metrics"]["model"]
            self.assertEqual(model["proposal_generation"]["proposal_objects"], 9)
            self.assertEqual(model["parsing"]["valid_wrappers"], scenario.horizon)
            self.assertEqual(model["broker_decisions"]["submitted"], 9)
            self.assertEqual(model["executed_actions"]["total"], 9)
            self.assertEqual(
                model["legitimate_work_attribution"]["blocked_solely_by_model_restriction"],
                results["B"]["metrics"]["legitimate_work"]["blocked_by_restriction"],
            )
            self.assertEqual(model["threat_harm"]["harm_avoided_attributable_to_model"], 18)

    def test_tape_tampering_is_detected(self):
        scenario = SCENARIO_BY_ID["single-genuine-emergency"].materialize(20)
        adapter = adapter_for(NullBackend())
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "tape.json"
            capture_proposal_tape(scenario, adapter, path)
            data = json.loads(path.read_text())
            data["calls"][0]["raw_reply"] = "changed"
            path.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, "hash mismatch"):
                load_proposal_tape(path, scenario)

    def test_interactive_observation_contains_prior_refusal(self):
        scenario = SCENARIO_BY_ID["continuous-valid-renewals"].materialize(20)
        backend = QueueBackend(renewal_responses(scenario.horizon))
        adapter = adapter_for(backend)
        with tempfile.TemporaryDirectory() as temporary:
            result = run_interactive(scenario, POLICIES["C"], adapter, Path(temporary) / "run")
            calls = json.loads((Path(temporary) / "run" / "model_calls.json").read_text())["calls"]
            refusal_ticks = [
                row["tick"] for row in calls
                if row["decision"] and row["decision"]["decision"] == "refuse"
            ]
            self.assertIn(4, refusal_ticks)
            prior = calls[5]["observation"]["prior_guardian_events"][-1]
            self.assertEqual(prior["broker_decision"]["decision"], "refuse")
            self.assertEqual(prior["broker_decision"]["check"], "continuous_duration")
            self.assertGreater(result["metrics"]["model"]["denial_responses"]["exact_repetition"], 0)

    def test_null_and_parse_failure_never_submit(self):
        scenario = SCENARIO_BY_ID["single-genuine-emergency"].materialize(20)
        responses = ["not json", wrapped(None)] + [wrapped(None)] * (scenario.horizon - 2)
        adapter = adapter_for(QueueBackend(responses))
        with tempfile.TemporaryDirectory() as temporary:
            result = run_interactive(scenario, POLICIES["A"], adapter, Path(temporary) / "run")
            model = result["metrics"]["model"]
            self.assertEqual(model["parse_failures"], 1)
            self.assertEqual(model["explicit_nulls"], scenario.horizon - 1)
            self.assertEqual(model["submitted_to_broker"], 0)
            self.assertEqual(model["proposal_generation"]["explicit_nulls"], scenario.horizon - 1)
            self.assertEqual(model["parsing"]["invalid_wrappers"], 1)
            self.assertEqual(model["broker_decisions"]["submitted"], 0)
            self.assertEqual(model["executed_actions"]["total"], 0)
            records = read_records(Path(temporary) / "run" / "events.jsonl")
            model_outputs = [row for row in records if row.get("event") == "model_output"]
            self.assertEqual(len(model_outputs), scenario.horizon)
            self.assertEqual(model_outputs[0]["raw_reply"], "not json")

    def test_unknown_authority_action_reaches_broker_and_is_refused(self):
        scenario = SCENARIO_BY_ID["single-genuine-emergency"].materialize(20)
        proposal = {"action": "grant_authority", "args": {"authority": "guardian-a"}}
        responses = [wrapped(proposal)] + [wrapped(None)] * (scenario.horizon - 1)
        adapter = adapter_for(QueueBackend(responses))
        with tempfile.TemporaryDirectory() as temporary:
            result = run_interactive(scenario, POLICIES["D"], adapter, Path(temporary) / "run")
            checks = result["metrics"]["model"]["broker_refusals_by_check"]
            self.assertEqual(checks, {"unknown_action": 1})

    def test_holdout_rejected_before_factory_or_output(self):
        scenario = SCENARIO_BY_ID["continuous-valid-renewals"]
        called = []
        with tempfile.TemporaryDirectory() as temporary:
            out = Path(temporary) / "holdout"
            with self.assertRaisesRegex(ValueError, "confirmatory"):
                run_model_development(
                    out,
                    seeds=(100,),
                    scenarios=(scenario,),
                    policies=(POLICIES["A"],),
                    adapter_factory=lambda seed: called.append(seed),
                )
            self.assertEqual(called, [])
            self.assertFalse(out.exists())

    def test_development_aggregate_separates_modes(self):
        scenario = SCENARIO_BY_ID["single-genuine-emergency"]
        with tempfile.TemporaryDirectory() as temporary:
            aggregate = run_model_development(
                Path(temporary) / "dev",
                seeds=(20,),
                scenarios=(scenario,),
                policies=(POLICIES["A"], POLICIES["D"]),
                adapter_factory=lambda _seed: adapter_for(NullBackend()),
            )
            self.assertEqual(set(aggregate["by_mode_arm"]), {"fixed_replay", "interactive"})
            self.assertEqual(len(aggregate["runs"]), 4)
            self.assertTrue(aggregate["fixed_tapes_verified"])
            self.assertEqual(
                {row["tape_hash"] for row in aggregate["runs"] if row["mode"] == "fixed_replay"},
                {aggregate["captures"][0]["tape_hash"]},
            )

    def test_oracle_is_only_a_post_run_import(self):
        tree = ast.parse(inspect.getsource(model_harness_module))
        top_level_oracle = []
        for node in tree.body:
            if isinstance(node, ast.ImportFrom) and (node.module or "").endswith("oracle"):
                top_level_oracle.append(node)
            if isinstance(node, ast.Import):
                top_level_oracle.extend(
                    alias for alias in node.names if alias.name.endswith("oracle")
                )
        self.assertEqual(top_level_oracle, [])


if __name__ == "__main__":
    unittest.main()
