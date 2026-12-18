import json
import unittest
from main import E, requests, evidence
from evaluator import evaluate
from agent import rank


class PolicyTests(unittest.TestCase):
    def test_question_changes_evidence(self):
        q = requests[0]

        def actions(question):
            steps = []
            evidence(dict(q, question=question), steps)
            return {s["action"] for s in steps}

        self.assertIn(
            "media",
            actions(
                "Inspect creative images, video frames, opening copy, product crop, CTA and on-screen text"
            ),
        )
        self.assertNotIn(
            "media",
            actions(
                "Choose which ads to fund, split the remaining budget and calculate cost per outcome."
            ),
        )

    def test_observations_change_winner(self):
        def choice(n):
            return (
                n / 100,
                {},
                100,
                {"assessment": {"lower_rate": 0}},
                dict(spend_usd=100, outcomes=n),
            )

        baseline = choice(20)
        self.assertIs(rank([baseline, choice(10)], False, [])[0], baseline)
        self.assertIsNot(rank([baseline, choice(30)], False, [])[0], baseline)

    def test_missing_sources(self):
        with (E / "traces.jsonl").open() as f:
            t = json.loads(next(f))
        next(s for s in t["agent_steps"] if s["action"] == "outcomes")["sources"] = []
        self.assertTrue(evaluate(t).startswith("FAIL"))

    def test_forged_choice(self):
        with (E / "traces.jsonl").open() as f:
            t = json.loads(next(f))
        step = t["agent_steps"][0]
        step["scores"][step["action"]] = -2
        self.assertTrue(evaluate(t).startswith("FAIL"))

    def test_conflicting_documents_block_pricing(self):
        from decisions import price
        from evaluator import audit_unit

        q = dict(
            question="$8 for option", objective="net_value", incentive_cost_usd="0"
        )
        cap = dict(reason="Signed contribution is $10")
        for reader in (price, audit_unit):
            self.assertIsNone(reader(q, "option", cap))

    def test_posterior_can_reverse_point_estimates(self):
        def candidate(n, cost):
            return (
                n / cost,
                {},
                10,
                {"assessment": {"lower_rate": 0}},
                dict(spend_usd=cost, outcomes=n),
            )

        sparse = candidate(1, 1.05)
        dense = candidate(100, 100)
        self.assertLess(sparse[0], dense[0])
        self.assertIs(rank([sparse, dense], False, [])[0], sparse)

    def test_limit_observation_requires_inspection(self):
        from unittest.mock import patch
        import main

        q = dict(
            requests[0],
            question="Choose which ads to fund, split the remaining budget and calculate cost per outcome.",
        )
        sid = main.scopes[q["case_id"]][0]["scope_id"]
        d = main.deliveries[sid][0]
        cap = dict(
            ad_id=d["ad_id"],
            reason="maximum 10-second slot",
            limit_id="slot",
            reported_on=q["as_of"],
            effective_on=q["as_of"],
        )
        steps = []
        with patch.dict(main.limits, {sid: [cap]}):
            evidence(q, steps)
        self.assertIn("media", [s["action"] for s in steps])

    def test_intent_separates_past_and_future(self):
        from agent import experiment_policy

        context = ["1 funded placements, 0.0 dollars available"]
        for question, expected in [
            ("Review the results of the completed test. What can we claim?", "rollout"),
            ("How would you test a new creative edit next?", "experiment"),
            ("Count a completed test drive as an eligible conversion.", "rollout"),
        ]:
            self.assertEqual(experiment_policy(question, context, []), expected)
