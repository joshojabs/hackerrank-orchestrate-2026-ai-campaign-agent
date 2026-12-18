import json
import unittest
from unittest.mock import patch
import main
import planner
from evaluator import evaluate
from evaluation.quality import edits


class InstructionTests(unittest.TestCase):
    def setUp(self):
        mode = patch.dict("os.environ", LEDGER_MODE="instruction")
        mode.start()
        self.addCleanup(mode.stop)
        self.q = main.requests[0]

    def test_rejects_bad_decoding(self):
        for scores in ([], [float("nan")], [1, 2]):
            brain = planner.Planner(self.q, "campaign")
            with patch("planner.decode", return_value=scores):
                self.assertIsNone(brain.ask("choose", {"a": "inspect"}, ""))
            self.assertTrue(brain.disabled)
            self.assertTrue(brain.errors)

    def test_tool_observation_precedes_choice(self):
        brain = planner.Planner(self.q, "campaign")
        menu = {"media": "read frames", "finish": "stop"}
        with patch("planner.decode", side_effect=[[2, 0], [1]]) as decoder:
            self.assertEqual(brain.ask("inspect", menu, "counts"), "media")
            del menu["media"]
            self.assertEqual(brain.ask("inspect", menu, "readable button"), "finish")
            self.assertIn("readable button", decoder.call_args.args[0])
        self.assertIn("media", brain.events[0]["options"])

    def test_failed_model_and_encoder_do_not_abort(self):
        with patch("planner.load", return_value=(None, "missing")), patch(
            "agent.embed", side_effect=RuntimeError
        ):
            t = main.plan(self.q)
        self.assertTrue(t["degraded"])
        self.assertTrue(evaluate(t).startswith("REVIEW"), evaluate(t))

    def test_media_failure_holds_required_scope(self):
        with (main.E / "traces.jsonl").open() as f:
            t = next(
                t
                for t in map(json.loads, f)
                if any(
                    "trafficking handoff" in r["limit"].get("reason", "")
                    for r in t["records"]
                )
            )
        with patch("main.inspect_media", side_effect=OSError), patch(
            "planner.decode", side_effect=lambda prompt, n: list(range(n))
        ):
            result = main.plan(t["request"])
        blocked = {
            r["scope"]["scope_id"]
            for r in result["records"]
            if r.get("media_error")
            and "trafficking handoff" in r["limit"].get("reason", "")
        }
        self.assertTrue(blocked)
        self.assertFalse(
            any(
                a["scope"]["scope_id"] in blocked
                for a in result["plan"]["allocations_json"]
            )
        )
        self.assertTrue(evaluate(result).startswith("REVIEW"), evaluate(result))

    def test_wrong_placement_rejected(self):
        with patch("planner.decode", side_effect=lambda prompt, n: list(range(n))):
            result = main.plan(self.q)
        self.assertFalse(evaluate(result).startswith("FAIL"), evaluate(result))
        result["model_events"][-1]["choice"] = "invented"
        self.assertTrue(evaluate(result).startswith("FAIL"))

    def test_model_changes_eligible_lead(self):
        def choice(aid):
            return (
                1,
                dict(ad_variant_id=aid),
                50,
                dict(scope=dict(region="city", channel="feed")),
                dict(outcomes=2, spend_usd=10),
            )

        options = [choice("left"), choice("right")]
        with patch("planner.decode", side_effect=[[0, 1], [1, 0], [1]]):
            brain = planner.Planner(self.q, "campaign")
            self.assertEqual(brain.choose_lead(options, False)[0], options[1])
            self.assertEqual(brain.choose_lead(options, False)[0], options[0])
            self.assertEqual(brain.choose_lead(options, True)[0], options[0])

    def test_keep_is_not_an_edit(self):
        self.assertFalse(
            edits([dict(proposed_change="Keep the measured version with the CTA.")])
        )

    def test_deleted_event_fails_audit(self):
        with patch("planner.decode", side_effect=lambda prompt, n: list(range(n))):
            result = main.plan(self.q)
        result["model_events"].pop()
        self.assertIn("incomplete instruction trace", evaluate(result))
