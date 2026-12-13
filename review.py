"""Evidence descriptions and test decisions derived from retrieved records."""


def cta(ad):
    label = (ad.get("cta") or "").strip()
    return f"CTA “{label}”" if label else "no CTA button"


def window(r):
    segments = r["segments"]
    if not segments:
        return ""
    start = min(s["segment_start_ms"] for s in segments)
    end = max(s["segment_end_ms"] for s in segments)
    return f"{start/1000:g}–{end/1000:g}s"


def comparison_source(r, q, refs):
    delivery = r["delivery"]["delivery_id"]
    observations = []
    for h in r["history"]:
        refs[h["report_id"]] = (
            f"{delivery} · {h['event']} · {h['count']} · {h['measurement_definition'] or h['stage']}"
        )
        observations.append(
            f"{h['count']} {h['event'].replace('_',' ')} ({h['report_id']})"
        )
    event = q["success_event"].replace("_", " ")
    if not any(
        h["event"] == q["success_event"] and h["stage"] == "outcome"
        for h in r["history"]
    ):
        return f"Exclude {delivery} as a benchmark. It reports {', '.join(observations) or 'no visible outcomes'}. The client requires {event}. Without that count, its cost per qualifying outcome cannot be compared."
    return f"{delivery} records {event} in {r['scope']['region']}. Check the audience, attribution definition and review period before applying its rate elsewhere."


def contrast(arms):
    rows = [(arm, pairs[0][0]) for arm, pairs in arms.items()]
    if any(len(pairs) != 1 for pairs in arms.values()):
        return [], []
    changed = []
    fixed = []
    for field, label in [
        ("ad_copy", "copy"),
        ("cta", "CTA"),
        ("media_path", "source asset"),
    ]:
        if len({r["ad"][field] for _, r in rows}) == 1:
            fixed.append(label if field != "cta" else cta(rows[0][1]["ad"]))
        else:

            def describe(r):
                if field == "cta":
                    return cta(r["ad"])
                if field == "media_path":
                    return (
                        r["ad"]["ad_id"]
                        + " "
                        + (
                            r.get("visual", {}).get("description")
                            or ("attached media" if r["ad"][field] else "text only")
                        )
                    )
                return (r["ad"][field] or "no copy")[:220]

            changed.append(
                label + " — " + " / ".join(f"{arm} {describe(r)}" for arm, r in rows)
            )
    if len({window(r) for _, r in rows}) > 1:
        changed.append(
            "Played footage — "
            + " / ".join(
                f"{arm} {r['ad']['ad_id']} {window(r) or 'no documented window'} {r.get('visual',{}).get('description','')}"
                for arm, r in rows
            )
        )
    return changed, fixed


def test_verdict(test, left, q):
    test["available_for_test_usd"] = left
    reasons = []
    if test.get("fits_deadline") is False:
        reasons.append(
            f"results arrive {test['result_date']}, after the {q['decision_deadline']} deadline"
        )
    if test.get("fits_budget") is False:
        reasons.append(
            f"the ${test['estimated_cost_usd']:g} test exceeds the ${left:g} balance by ${test['estimated_cost_usd']-left:g}"
        )
    elif left == 0 and "estimated_cost_usd" not in test:
        reasons.append(
            "no rollout funds remain. Secure additional funding and a two-arm quote first"
        )
    if test.get("sample_sufficient") is False:
        reasons.append("the eligible sample is too small for both arms")
    if reasons:
        status = "defer"
        message = (
            "Do not run this test for the current decision because "
            + " and ".join(reasons)
            + "."
        )
    elif "estimated_cost_usd" not in test:
        status = "unverified"
        message = f"Obtain a two-arm quote and reporting schedule before committing any of the ${left:g} balance."
    elif "fits_deadline" not in test:
        status = "unverified"
        message = f"The ${test['estimated_cost_usd']:g} test fits the ${left:g} balance. Confirm the reporting date before launch."
    else:
        status = "feasible"
        message = f"The ${test['estimated_cost_usd']:g} test fits the ${left:g} balance and can report by {q['decision_deadline']}. Seek approval before booking."
    if test.get("fits_budget") and test.get("fits_deadline") is False:
        message += f" The ${test['estimated_cost_usd']:g} cost fits the ${left:g} balance, but the readout would require a later decision."
    if test.get("alternatives"):
        message += " " + " ".join(
            f"{v['slot']} — {v['available_per_arm']} available per arm for {v['required_per_arm']} required, readout {v['result_date']}."
            for v in test["alternatives"]
        )
    test["feasibility"] = status
    test["recommendation"] = message
    test["decision_rule"] = message + " " + test["decision_rule"]
    return message


def outcome_summary(measures, arms, alloc, objective):
    settled = {
        k: m
        for k, m in measures.items()
        if m["primary"]["status"] == "confirmed"
        and m["secondary"]["meets_limit"] is True
    }
    if not settled:
        return (
            "No arm has both a settled primary result and a passing secondary metric."
        )
    if len(settled) < len(arms):
        return (
            "Only "
            + ", ".join(settled)
            + " cleared both metric checks. Rollout still depends on placement approval."
        )
    values = {k: m["primary"]["value"] for k, m in settled.items()}
    optimum = (min if objective == "cost_per_outcome" else max)(values.values())
    best = [k for k, v in values.items() if v == optimum]
    if len(best) != 1:
        return "The leading arms tie on the measured objective."
    arm = best[0]
    decision = f"{arm} led on observed {objective.replace('_',' ')}. All arms met the secondary limit."
    funded = {(a["ad_variant_id"], a["scope"]["scope_id"]) for a in alloc}
    for r, _ in arms[arm]:
        if (r["ad"]["ad_id"], r["scope"]["scope_id"]) in funded:
            return decision + " The rollout includes this arm."
        rejected = r.get("assessment", {}).get("rejections", [])
        if rejected:
            return (
                decision
                + " Keep it out of this rollout because of "
                + ", ".join(rejected)
                + "."
            )
    return decision + " The result alone does not authorize additional spend."
