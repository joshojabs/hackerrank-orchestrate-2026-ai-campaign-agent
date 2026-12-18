"""Counterfactual tests for budget priorities and requested edits."""

import unittest
from unittest.mock import patch
from decisions import experiment, experiment_requirements, creative_context
from main import allocate, feasibility, plan, samples
from evaluator import evaluate


def candidate(rate, scope, room, limit):
    return (
        rate,
        {"scope": {"scope_id": scope}},
        room,
        {"scope": {"max_spend_usd": limit}},
        {},
    )


class DecisionRegression(unittest.TestCase):
    def test_compare_entire_split(self):
        low = candidate(0.1, "a", 60, 60)
        high = candidate(0.2, "a", 40, 60)
        other = candidate(0.15, "b", 80, 80)
        self.assertEqual(allocate([high, other, low], 100, False)[1], 17)
        self.assertEqual(allocate([low, high, other], 100, False)[1], 12)
        self.assertEqual(allocate([high, low], 100, False)[1], 10)
        self.assertEqual(
            allocate([high, other], 120, False)[1],
            allocate([other, high], 120, False)[1],
        )

    def test_full_booking_cannot_be_split(self):
        self.assertEqual(allocate([candidate(0.1, "a", 70, 70)], 55, True), ([], 0))

    def test_bad_reorder_and_tampering(self):
        with patch.dict("os.environ", LEDGER_MODE="instruction"), patch(
            "planner.decode", side_effect=lambda prompt, n: list(range(n))
        ):
            for q in samples:
                t = plan(q)
                check = t["agent_steps"][-2].get("yield_check")
                if check and not check["accepted"]:
                    self.assertLess(check["proposed"], check["original"])
                    self.assertFalse(evaluate(t).startswith("FAIL"), evaluate(t))
                    check["accepted"] = True
                    self.assertIn("invalid allocation yield check", evaluate(t))
                    return
        self.fail("No adverse proposal exercised")

    def test_noncreative_tests(self):
        for s in [
            "Count test-mode payments.",
            "Stress-test the cancellation rate.",
            "Test whether one more claim exceeds the limit.",
        ]:
            self.assertFalse(experiment_requirements(s, []))
            self.assertFalse(creative_context(s))

    def test_explicit_experiment(self):
        self.assertTrue(experiment_requirements("Design a packaging experiment.", []))

    def test_arm_price_variants(self):
        for s in ["$17-per-arm minimum", "$17 of media for each arm", "$17 per arm"]:
            c = {}
            feasibility(c, s, 33, {})
            self.assertEqual(c["estimated_cost_usd"], 34)
            self.assertFalse(c["fits_budget"])

    def test_timestamp_from_playback(self):
        def segment(ms, clicks, views):
            return dict(
                segment_start_ms=ms,
                segment_end_ms=ms + 500,
                cta_clicks=clicks,
                playbacks_at_start=views,
            )

        kind, change, fixed = experiment(
            "Propose an opening edit.",
            {"media_path": "asset.mp4"},
            [
                segment(0, 5, 5),
                segment(1000, 10, 200),
                segment(2500, 3, 10),
                segment(3000, 0, 0),
            ],
        )
        self.assertIn("2.5–3s", change)
        self.assertNotIn("media", fixed)

    def test_change_matches_source_sentence(self):
        kind, change, fixed = experiment(
            "Draft a verification experiment.",
            {"ad_copy": "Start here. Choose an action. Then verify the output."},
            [],
        )
        self.assertIn("third", kind)
        self.assertIn("Then verify the output.", change)
        self.assertIn("media", fixed)

    def test_count_is_not_crop(self):
        kind, change, fixed = experiment(
            "Isolate single-bottle framing in a follow-up.",
            {"media_path": "image.jpg"},
            [],
        )
        self.assertEqual(kind, "bottle count")
        self.assertIn("two", change)
        self.assertIn("copy", fixed)

    def test_booking_disclaimer_is_not_test_pricing(self):
        notes = ["$120 total. This is a booking price, not a per-arm test fee."]
        self.assertFalse(experiment_requirements("Choose the best placement.", notes))
        self.assertTrue(
            experiment_requirements("Assess the $12-per-arm minimum.", notes)
        )
