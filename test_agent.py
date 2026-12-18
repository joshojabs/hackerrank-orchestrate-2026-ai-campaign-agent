import unittest, json, csv
from copy import deepcopy
from main import E, OUT, requests, fields, feasibility
from evaluator import evaluate


class AgentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.traces = [
            json.loads(s) for s in (E / "traces.jsonl").read_text().splitlines()
        ]

    def funded(self):
        return deepcopy(next(t for t in self.traces if t["plan"]["allocations_json"]))

    def test_full_run(self):
        with OUT.open() as f:
            reader = csv.DictReader(f)
            rows = list(reader)
            self.assertEqual(reader.fieldnames, fields)
        self.assertEqual([r["case_id"] for r in rows], [r["case_id"] for r in requests])
        for t, r in zip(self.traces, rows, strict=True):
            self.assertFalse(evaluate(t).startswith("FAIL"))
            for k in fields:
                self.assertEqual(
                    json.loads(r[k]) if k.endswith("_json") else r[k],
                    t["plan"][k] if k.endswith("_json") else str(t["plan"][k]),
                )

    def test_overspend(self):
        t = self.funded()
        t["plan"]["allocations_json"][0]["allocation_usd"] += 1000
        self.assertIn("balance", evaluate(t))

    def test_post_cutoff(self):
        t = self.funded()
        t["records"][0]["delivery"]["delivery_date"] = "9999-01-01"
        self.assertIn("cutoff", evaluate(t))

    def test_missing_arm(self):
        t = deepcopy(
            next(
                t
                for t in self.traces
                if any(c["status"] == "analyzed" for c in t["plan"]["comparisons_json"])
            )
        )
        t["plan"]["comparisons_json"] = []
        self.assertIn("arms", evaluate(t))

    def test_price(self):
        c = {}
        feasibility(c, "$13 of media per arm plus a one-time $7 setup fee", 32, {})
        self.assertEqual(c["estimated_cost_usd"], 33)
        self.assertFalse(c["fits_budget"])

    def test_guardrail(self):
        t = self.funded()
        t["request"].update(secondary_operator=">=", secondary_limit_pct="101")
        self.assertIn("guardrail", evaluate(t))

    def test_saved_dashboard(self):
        from main import snapshot

        traces = snapshot()
        self.assertEqual(set(traces), {q["case_id"] for q in requests})
        self.assertTrue(all(t["csv_match"] for t in traces.values()))

    def test_simulation_isolated(self):
        from main import check_case, saved

        q = next(
            q
            for q in requests
            if q["secondary_operator"] == "<=" and float(q["secondary_limit_pct"]) > 0
        )
        key = q["case_id"]
        before = deepcopy(saved(key))
        from unittest.mock import patch

        mode = "instruction" if before.get("model_events") else "baseline"
        with patch.dict("os.environ", LEDGER_MODE=mode):
            self.assertTrue(check_case(key, None)["matches"])
            simulated = check_case(key, 0)
        self.assertEqual(float(simulated["request"]["secondary_limit_pct"]), 0)
        self.assertEqual(before, saved(key))

    def test_index_matches_full_replay(self):
        from main import snapshot, saved, read_case

        for key, expected in snapshot().items():
            self.assertEqual(saved(key), expected)
        self.assertLessEqual(read_case.cache_info().currsize, 32)

    def test_cache_invalidation(self):
        import main, tempfile
        from pathlib import Path
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "output.csv"
            out.write_bytes(OUT.read_bytes())
            with patch.object(main, "OUT", out):
                key = requests[0]["case_id"]
                self.assertTrue(main.saved(key)["csv_match"])
                rows = list(csv.DictReader(out.read_text().splitlines()))
                rows[0]["unallocated_budget_usd"] = "777.01"
                with out.open("w", newline="") as f:
                    writer = csv.DictWriter(f, fieldnames=fields)
                    writer.writeheader()
                    writer.writerows(rows)
                self.assertFalse(main.saved(key)["csv_match"])
                self.assertEqual(json.loads(main.listing().body)[0]["left"], 777.01)

    def test_shared_frame_cache(self):
        from unittest.mock import patch
        from media import frame_bytes

        with patch("media.subprocess.check_output", return_value=b"frame") as run:
            self.assertEqual(frame_bytes("test.mp4", 10), frame_bytes("test.mp4", 10))
            frame_bytes("test.mp4", 11)
            self.assertEqual(run.call_count, 2)
        frame_bytes.cache_clear()

    def test_abbreviated_terms_and_missing_contributions(self):
        from decisions import price
        from evaluator import audit_unit

        q = dict(
            objective="net_value",
            question="$13 per qualifying sale for v7 and $21.50 for v8.",
            incentive_cost_usd="1.50",
            outcome_value_usd="",
        )
        for parse in (price, audit_unit):
            self.assertEqual(parse(q, "v7", {}), 11.5)
            self.assertEqual(parse(q, "v8", {}), 20)
            self.assertIsNone(parse(q, "v", {}))
            self.assertIsNone(
                parse(dict(q, question="$0 for v8 and $7 for v8"), "v8", {})
            )
            self.assertEqual(parse(dict(q, question="$0 for v8"), "v8", {}), -1.5)

    def test_corrupted_net_value(self):
        t = deepcopy(
            next(
                t
                for t in self.traces
                if t["request"]["objective"] == "net_value"
                and t["plan"]["allocations_json"]
            )
        )
        for m in t["plan"]["decision_metrics_json"]:
            m["primary"]["value"] = -999999
        self.assertIn("net value arithmetic", evaluate(t))

    def test_financial_alternative(self):
        t = deepcopy(
            next(
                t
                for t in self.traces
                if t["request"]["objective"] == "net_value"
                and "per qualifying unit for" in t["request"]["question"]
                and t["plan"]["allocations_json"]
            )
        )
        allocation = t["plan"]["allocations_json"][0]
        allocation["ad_variant_id"] = next(
            m["ad_variant_id"]
            for m in t["plan"]["decision_metrics_json"]
            if m["ad_variant_id"] != allocation["ad_variant_id"]
        )
        self.assertIn("inferior financial allocation", evaluate(t))

    def test_crop_consistency(self):
        from decisions import experiment

        kind, edit, fixed = experiment(
            "Would a tighter crop help?",
            dict(media_path="image.jpg", ad_copy="A fresh view"),
            [],
        )
        self.assertEqual(kind, "product crop")
        self.assertNotIn("media", fixed)
        self.assertIn("crop", edit)
        t = deepcopy(
            next(
                t
                for t in self.traces
                if any(c["status"] == "proposed" for c in t["plan"]["comparisons_json"])
            )
        )
        c = next(c for c in t["plan"]["comparisons_json"] if c["status"] == "proposed")
        c.update(varied=[kind], held_fixed=["media"])
        self.assertIn("contradictory design", evaluate(t))

    def test_bad_test_quote_and_balance(self):
        t = deepcopy(
            next(
                t for t in self.traces if "of media per arm" in t["request"]["question"]
            )
        )
        c = next(c for c in t["plan"]["comparisons_json"] if c["status"] == "proposed")
        c["estimated_cost_usd"] += 1
        c["fits_budget"] = (
            c["estimated_cost_usd"] <= t["plan"]["unallocated_budget_usd"]
        )
        self.assertIn("test cost arithmetic", evaluate(t))

    def test_wrong_arm_spend(self):
        t = deepcopy(
            next(
                t
                for t in self.traces
                if any(c["status"] == "analyzed" for c in t["plan"]["comparisons_json"])
            )
        )
        c = next(c for c in t["plan"]["comparisons_json"] if c["status"] == "analyzed")
        c["finding"] = c["finding"].replace(": $", ": $987", 1)
        self.assertIn("arm spend", evaluate(t))

    def test_invalid_or_incomplete_plan(self):
        t = self.funded()
        t["plan"]["unallocated_budget_usd"] = float("nan")
        self.assertTrue(evaluate(t).startswith("FAIL"))
        t = self.funded()
        t["plan"]["decision_metrics_json"].pop()
        self.assertIn("candidate coverage", evaluate(t))

    def test_wrong_secondary_flag(self):
        t = self.funded()
        m = next(
            m
            for m in t["plan"]["decision_metrics_json"]
            if m["secondary"]["meets_limit"] is True
        )
        m["secondary"]["meets_limit"] = False
        self.assertIn("secondary arithmetic", evaluate(t))

    def test_missing_button(self):
        from review import cta

        self.assertEqual(cta({"cta": None}), "no CTA button")
        self.assertEqual(cta({"cta": " "}), "no CTA button")
        for t in self.traces:
            text = str(t["plan"]["creative_recommendations_json"])
            self.assertNotIn("“None”", text)
            self.assertNotIn("mean RGB", text)

    def test_test_viability(self):
        from review import test_verdict

        q = {"decision_deadline": "2030-04-01"}
        for test, left in [
            ({}, 0),
            (
                {
                    "fits_budget": True,
                    "estimated_cost_usd": 12,
                    "fits_deadline": False,
                    "result_date": "2030-04-02",
                },
                14,
            ),
            ({"fits_budget": False, "estimated_cost_usd": 90}, 75),
            ({"sample_sufficient": False}, 14),
        ]:
            test["decision_rule"] = "Check outcome."
            test_verdict(test, left, q)
            self.assertEqual(test["feasibility"], "defer")
            self.assertIn("Do not run", test["recommendation"])

    def test_benchmark_mismatch(self):
        from review import comparison_source

        refs = {}
        r = {
            "delivery": {"delivery_id": "d"},
            "history": [
                dict(
                    report_id="ev",
                    event="outbound_click",
                    count=99,
                    measurement_definition="",
                    stage="funnel",
                )
            ],
        }
        result = comparison_source(r, {"success_event": "confirmed_publication"}, refs)
        self.assertIn("outbound click", result)
        self.assertIn("confirmed publication", result)
        self.assertIn("ev", refs)

    def test_review_media_access(self):
        from main import original_media, HTTPException

        t = next(
            t for t in self.traces if any(r["ad"]["media_path"] for r in t["records"])
        )
        r = next(r for r in t["records"] if r["ad"]["media_path"])
        key = t["request"]["case_id"]
        did = r["delivery"]["delivery_id"]
        self.assertTrue(original_media(key, did, 0).path.is_file())
        for delivery, pos in [(did, -1), (did, 10000), ("unknown", 0)]:
            with self.assertRaises(HTTPException):
                original_media(key, delivery, pos)

    def test_evaluator_rejects_unfunded_launch(self):
        t = deepcopy(
            next(
                t
                for t in self.traces
                if any(
                    c.get("feasibility") == "defer"
                    for c in t["plan"]["comparisons_json"]
                )
            )
        )
        for c in t["plan"]["comparisons_json"]:
            c["feasibility"] = "feasible"
        self.assertIn("unfunded or late", evaluate(t))
