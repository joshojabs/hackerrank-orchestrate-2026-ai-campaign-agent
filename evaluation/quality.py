"""Measure reference agreement independently from feasibility and latency."""

from decimal import Decimal
import json
import sys
import time
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from main import samples, plan, canonical, rows
from evaluator import evaluate


def edits(recs):
    return {
        (c["ad_variant_id"], c["element"].casefold().strip())
        for c in recs
        if not c["proposed_change"].startswith("Keep the measured version with ")
    }


def compare(trace, gold):
    p = trace["plan"]
    predicted = edits(p["creative_recommendations_json"])
    expected = edits(json.loads(gold["creative_recommendations_json"]))
    funded = canonical(p["allocations_json"])
    reference = canonical(json.loads(gold["allocations_json"]))
    amounts = [Decimal(str(amount)) for _, _, amount in funded] + [
        Decimal(str(p["unallocated_budget_usd"]))
    ]
    return dict(
        balanced=all(amount >= 0 for amount in amounts)
        and sum(amounts) == Decimal(trace["request"]["budget_usd"]),
        case=gold["case_id"],
        allocation=funded == reference
        and float(gold["unallocated_budget_usd"]) == p["unallocated_budget_usd"],
        placements=[x[:2] for x in funded] == [x[:2] for x in reference],
        expected_edit=bool(expected),
        suggested_edit=bool(predicted),
        edit_target={x[0] for x in predicted} == {x[0] for x in expected},
        edit_element=predicted == expected,
        verdict=evaluate(trace).split()[0],
        degraded=bool(trace.get("degraded")),
        model_calls=len(trace.get("model_events", [])),
    )


def summarize(traces):
    gold = {g["case_id"]: g for g in rows("sample_output")}
    result = [compare(t, gold[t["request"]["case_id"]]) for t in traces]
    if len(result) != len(gold) or set(gold) != {r["case"] for r in result}:
        raise ValueError("Incomplete or duplicate reference coverage")
    positives = [r for r in result if r["expected_edit"]]

    def ratio(test, items=result):
        return f"{sum(test(r) for r in items)}/{len(items)}"

    return dict(
        budget_balanced=ratio(lambda r: r["balanced"]),
        allocation=ratio(lambda r: r["allocation"]),
        placements=ratio(lambda r: r["placements"]),
        creative_intent=ratio(lambda r: r["expected_edit"] == r["suggested_edit"]),
        creative_recall=ratio(lambda r: r["suggested_edit"], positives),
        creative_precision=ratio(
            lambda r: r["expected_edit"], [r for r in result if r["suggested_edit"]]
        ),
        correct_target=ratio(lambda r: r["edit_target"], positives),
        exact_target_and_element=ratio(lambda r: r["edit_element"], positives),
        audit_failures=ratio(lambda r: r["verdict"] == "FAIL"),
        degraded=ratio(lambda r: r["degraded"]),
        cases=result,
    )


if __name__ == "__main__":
    start = time.monotonic()
    traces = [plan(q) for q in samples]
    elapsed = time.monotonic() - start
    print(
        json.dumps(
            dict(elapsed_seconds=round(elapsed, 2), **summarize(traces)), indent=2
        )
    )
