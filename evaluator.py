from collections import defaultdict
import json, math


def evaluate(t):
    try:
        json.dumps(t["plan"], allow_nan=False)
        return _evaluate(t)
    except (KeyError, TypeError, ValueError, ArithmeticError, IndexError) as error:
        return f"FAIL — invalid plan or evidence ({type(error).__name__})"


def _evaluate(t):
    q = t["request"]
    p = t["plan"]
    rs = t["records"]
    issues = []
    review = []
    refs = {r["source_id"]: r["detail"] for r in p["evidence_refs_json"]}
    if q["campaign_id"] not in t["brief"] or not rs:
        issues.append("brief or evidence missing")
    groups = defaultdict(list)
    arms = defaultdict(lambda: defaultdict(list))
    for r in rs:
        d = r["delivery"]
        s = r["scope"]
        o = r["outcome"]
        h = r["secondary"]
        cap = r["limit"]
        if (
            s["case_id"] != q["case_id"]
            or d["scope_id"] != s["scope_id"]
            or d["ad_id"] != r["ad"]["ad_id"]
        ):
            issues.append("join")
        if d["delivery_id"] not in refs or any(
            z and z["report_id"] not in refs for z in [o, h]
        ):
            issues.append("citation")
        if (
            max(
                [
                    d["delivery_date"],
                    cap.get("effective_on", ""),
                    cap.get("reported_on", ""),
                ]
                + [
                    v["reported_on"]
                    for k in ("history", "secondary_history", "tests", "segments")
                    for v in r[k]
                ]
            )
            > q["as_of"]
        ):
            issues.append("cutoff")
        if (
            o
            and o["event"] != q["success_event"]
            or h
            and h["metric"] != q["secondary_metric"]
        ):
            issues.append("metric identity")
        groups[d["ad_id"], s["scope_id"]].append(r)
        for a in r["tests"]:
            arms[a["comparison_id"]][a["arm_id"]].append(r)
    audit_economics(q, p, groups, issues)
    audit_review(q, p, rs, issues)
    audit_metrics(q, p, groups, issues)
    audit_test_cost(q, p, rs, issues)
    keys = [(a["ad_variant_id"], a["scope"]["scope_id"]) for a in p["allocations_json"]]
    if len(keys) != len(set(keys)):
        issues.append("duplicate allocation")
    if p["case_id"] != q["case_id"]:
        issues.append("case identity")
    spent = defaultdict(float)
    for a in p["allocations_json"]:
        key = a["ad_variant_id"], a["scope"]["scope_id"]
        amt = a["allocation_usd"]
        spent[key[1]] += amt
        if not groups[key]:
            issues.append("unknown placement")
            continue
        r = groups[key][0]
        cap = r["limit"]
        s = r["scope"]
        if (
            amt <= 0
            or amt > cap.get("max_spend_usd", math.inf)
            or spent[key[1]]
            > (s["max_spend_usd"] if s["max_spend_usd"] != None else math.inf)
        ):
            issues.append("cap")
        if (
            not s["eligible"]
            or r["ad"]["ad_source"] != "campaign"
            or r["ad"]["campaign_id"] != q["campaign_id"]
        ):
            issues.append("eligibility")
        g = groups[key]
        n = sum(i["outcome"].get("count") or 0 for i in g)
        cost = sum(i["delivery"]["spend_usd"] for i in g)
        x = sum(i["secondary"].get("numerator") or 0 for i in g)
        y = sum(i["secondary"].get("denominator") or 0 for i in g)
        if (
            not n
            or not y
            or any(
                (i[k].get("settles_on") or "") > q["as_of"] or i[k].get(field) == None
                for i in g
                for k, field in [("outcome", "count"), ("secondary", "numerator")]
            )
        ):
            issues.append("maturity")
            continue
        if (100 * x - y * float(q["secondary_limit_pct"])) * (
            1 if q["secondary_operator"] == "<=" else -1
        ) > 0:
            issues.append("guardrail")
        m = next(
            (
                v
                for v in p["decision_metrics_json"]
                if (v["ad_variant_id"], v["scope"]["scope_id"]) == key
            ),
            None,
        )
        if (
            not m
            or m["outcomes"] != n
            or m["secondary"]["value"] != round(100 * x / y, 6)
            or (
                q["objective"] == "cost_per_outcome"
                and m["primary"]["value"] != round(cost / n, 6)
            )
        ):
            issues.append("arithmetic")
        if (
            cap.get("remaining_capacity") != None
            and amt * n > cost * cap["remaining_capacity"] + 0.001
        ):
            issues.append("capacity")
    if (
        abs(sum(spent.values()) + p["unallocated_budget_usd"] - float(q["budget_usd"]))
        > 0.001
        or p["unallocated_budget_usd"] < 0
    ):
        issues.append("balance")
    for c in p["creative_recommendations_json"]:
        if c["reference"] != refs.get(c["ad_variant_id"]):
            issues.append("creative citation")
    for cid, parts in arms.items():
        if len(parts) < 2:
            continue
        c = next((a for a in p["comparisons_json"] if a["comparison_id"] == cid), {})
        if set(c.get("arms", [])) != set(parts):
            issues.append("arms")
        for arm, g in parts.items():
            finding = next(
                (
                    part
                    for part in c.get("finding", "").split("; ")
                    if part.startswith(arm + " ")
                ),
                "",
            )
            spend = sum(i["delivery"]["spend_usd"] for i in g)
            if f": ${spend:g} / " not in finding:
                issues.append("arm spend")
            secondary = [i["secondary"] for i in g]
            if all(
                z.get("numerator") is not None
                and z.get("denominator")
                and (z.get("settles_on") or "") <= q["as_of"]
                for z in secondary
            ):
                num = sum(z["numerator"] for z in secondary)
                den = sum(z["denominator"] for z in secondary)
                rate = 100 * num / den
                passed = (
                    rate <= float(q["secondary_limit_pct"])
                    if q["secondary_operator"] == "<="
                    else rate >= float(q["secondary_limit_pct"])
                )
                if (
                    f"{num}/{den} = {round(rate,6)}% (confirmed, pass={passed})"
                    not in finding
                ):
                    issues.append("arm guardrail")
            if arm not in finding or any(
                i["delivery"]["delivery_id"] not in finding for i in g
            ):
                issues.append("arm coverage")
            if (
                all(i["outcome"] and i["outcome"]["count"] != None for i in g)
                and f"/ {sum(i['outcome']['count'] for i in g)} qualifying"
                not in finding
            ):
                issues.append("arm counts")
    for c in p["comparisons_json"]:
        if c["status"] == "proposed":
            varied = {x.lower().removesuffix(" only") for x in c["varied"]}
            fixed = {x.lower() for x in c["held_fixed"]}
            if (
                len(varied) != 1
                or varied & fixed
                or (
                    varied & {"product crop", "opening scene", "overlay timing"}
                    and "media" in fixed
                )
            ):
                issues.append("contradictory design")
            if "crop" in " ".join(c["arms"]).lower() and "product crop" not in varied:
                issues.append("crop mismatch")
            if (
                len(c["arms"]) != 2
                or not c["held_fixed"]
                or q["secondary_metric"] not in c["decision_rule"]
                or q["objective"] not in c["decision_rule"]
            ):
                issues.append("design")
            if "estimated_cost_usd" in c and c["fits_budget"] != (
                c["estimated_cost_usd"] <= p["unallocated_budget_usd"]
            ):
                issues.append("test budget")
    text = " ".join(
        [q["question"]] + [r["limit"].get("reason", "") for r in rs]
    ).lower()
    if "per arm" in text or "each arm" in text:
        review.append("verify test pricing, sample and timing")
    if any(
        k in text
        for k in ["footage", "timestamp", "video itself", "image detail", "sign-off"]
    ):
        review.append("verify visual clearance")
    if "benchmark" in text:
        review.append("verify comparability")
    return (
        ("FAIL" if issues else "REVIEW" if review else "PASS")
        + " — "
        + ", ".join(
            issues + review
            or ["scope, cutoff, citations, arm coverage and rollout checks passed"]
        )
        + f" ({len(rs)} deliveries, {len(spent)} funded scopes)"
    )


def audit_unit(q, aid, limit):
    """Read the nearest quoted amount before an ad separately from the planner."""
    import re
    from decimal import Decimal

    quotes = set()
    for match in re.finditer(r"\bfor\s+" + re.escape(aid) + r"\b", q["question"], re.I):
        prefix = q["question"][: match.start()].rsplit("$", 1)
        if len(prefix) == 2:
            tokens = prefix[-1].strip().split()
            if tokens and (len(tokens) == 1 or tokens[1].lower() == "per"):
                quotes.add(Decimal(tokens[0]))
    if not quotes:
        note = limit.get("reason", "").lower()
        for part in note.split("contribution")[1:]:
            match = re.match(r"\s*(?:is\s*)?\$(\d+(?:\.\d+)?)", part)
            if match:
                quotes.add(Decimal(match[1]))
    if not quotes and q.get("outcome_value_usd") not in (None, ""):
        quotes.add(Decimal(str(q["outcome_value_usd"])))
    if len(quotes) != 1:
        return None
    return quotes.pop() - Decimal(str(q["incentive_cost_usd"] or 0))


def audit_economics(q, p, groups, issues):
    from decimal import Decimal

    if q["objective"] != "net_value":
        return
    metrics = {
        (m["ad_variant_id"], m["scope"]["scope_id"]): m
        for m in p["decision_metrics_json"]
    }
    funded = {
        (a["ad_variant_id"], a["scope"]["scope_id"]): a["allocation_usd"]
        for a in p["allocations_json"]
    }
    alternatives = defaultdict(list)
    for key, group in groups.items():
        if not group:
            continue
        r = group[0]
        s = r["scope"]
        cap = r["limit"]
        if (
            r["ad"]["ad_source"] != "campaign"
            or r["ad"]["campaign_id"] != q["campaign_id"]
        ):
            continue
        m = metrics.get(key)
        if not m:
            issues.append("missing financial comparison")
            continue
        value = audit_unit(q, key[0], cap)
        primary = m["primary"]
        if value is None:
            if key in funded or primary["value"] is not None:
                issues.append("unsupported contribution")
            continue
        if any(
            i["outcome"].get("count") is None
            or (i["outcome"].get("settles_on") or "") > q["as_of"]
            for i in group
        ):
            continue
        spend = sum(Decimal(str(i["delivery"]["spend_usd"])) for i in group)
        n = sum(i["outcome"]["count"] for i in group)
        net = n * value - spend
        if primary["value"] is None or abs(
            Decimal(str(primary["value"])) - net
        ) > Decimal("0.000001"):
            issues.append("net value arithmetic")
        if not s["eligible"] or spend <= 0:
            continue
        if any(
            i["secondary"].get("numerator") is None
            or not i["secondary"].get("denominator")
            or (i["secondary"].get("settles_on") or "") > q["as_of"]
            for i in group
        ):
            continue
        x = sum(i["secondary"]["numerator"] for i in group)
        y = sum(i["secondary"]["denominator"] for i in group)
        if (x * 100 - y * float(q["secondary_limit_pct"])) * (
            1 if q["secondary_operator"] == "<=" else -1
        ) > 0:
            continue
        budget = float(q["budget_usd"])
        room = min(
            budget,
            cap.get("max_spend_usd", budget),
            s["max_spend_usd"] if s["max_spend_usd"] is not None else budget,
        )
        if cap.get("remaining_capacity") is not None and n:
            room = min(
                room,
                math.floor(cap["remaining_capacity"] * float(spend) * 100 / n) / 100,
            )
        score = net / spend
        if "full-budget alternatives" in q["question"].lower():
            if room != cap.get("max_spend_usd"):
                continue
            booking = Decimal(str(room))
            count = int(booking * n // spend)
            score = value * count - booking
            if m.get("projected_outcomes") != count or m.get(
                "projected_value"
            ) != round(float(score), 4):
                issues.append("booking projection")
            if key in funded and funded[key] != room:
                issues.append("partial booking")
        if room > 0 and score > 0:
            alternatives[key[1]].append((key, score, room))
        elif key in funded:
            issues.append("nonpositive return")
    for candidates in alternatives.values():
        for key, score, room in candidates:
            if funded.get(key, 0) >= room:
                continue
            if any(k in funded and rate < score for k, rate, _ in candidates):
                issues.append("inferior financial allocation")
            if not funded and room <= p["unallocated_budget_usd"]:
                issues.append("missed profitable placement")


def audit_metrics(q, p, groups, issues):
    """Rebuild ratios for all campaign candidates, including rejected ads."""
    from decimal import Decimal

    expected = {
        key
        for key, g in groups.items()
        if g
        and g[0]["ad"]["ad_source"] == "campaign"
        and g[0]["ad"]["campaign_id"] == q["campaign_id"]
    }
    supplied = {
        (m["ad_variant_id"], m["scope"]["scope_id"]): m
        for m in p["decision_metrics_json"]
    }
    if expected != set(supplied) or len(supplied) != len(p["decision_metrics_json"]):
        issues.append("candidate coverage")
    for key in expected & supplied.keys():
        g = groups[key]
        m = supplied[key]
        primary = m["primary"]
        secondary = m["secondary"]
        if (
            primary["name"],
            secondary["name"],
            secondary["operator"],
            secondary["limit"],
        ) != (
            q["objective"],
            q["secondary_metric"],
            q["secondary_operator"],
            float(q["secondary_limit_pct"]),
        ):
            issues.append("metric contract")
        cost = sum(Decimal(str(i["delivery"]["spend_usd"])) for i in g)
        if abs(float(cost) - m["spend_usd"]) > 1e-6:
            issues.append("spend")
        ss = [i["secondary"] for i in g]
        os = [i["outcome"] for i in g]

        def maturity(rows, field):
            if any((r.get("settles_on") or "") > q["as_of"] for r in rows):
                return "pending"
            return (
                "confirmed"
                if all(r.get(field) is not None for r in rows)
                else "unavailable"
            )

        status = maturity(ss, "numerator")
        if status == "confirmed" and any(not r.get("denominator") for r in ss):
            status = "unavailable"
        if status == "confirmed":
            x = sum(r["numerator"] for r in ss)
            y = sum(r["denominator"] for r in ss)
            rate = x * 100 / y
            ok = (
                rate <= float(q["secondary_limit_pct"])
                if q["secondary_operator"] == "<="
                else rate >= float(q["secondary_limit_pct"])
            )
            if (
                m["numerator"],
                m["denominator"],
                secondary["value"],
                secondary["meets_limit"],
            ) != (x, y, round(rate, 6), ok):
                issues.append("secondary arithmetic")
        elif secondary["value"] is not None or secondary["meets_limit"] is not None:
            issues.append("unsupported secondary")
        if secondary["status"] != status:
            issues.append("secondary status")
        status = maturity(os, "count")
        if status == "confirmed":
            n = sum(r["count"] for r in os)
            if n != m["outcomes"]:
                issues.append("outcome count")
            if q["objective"] == "net_value":
                if audit_unit(q, key[0], g[0]["limit"]) is None:
                    status = "unavailable"
            elif q["objective"] == "cost_per_outcome" and not n:
                status = "unavailable"
            else:
                expected_value = (
                    n if q["objective"] == "max_confirmed_outcomes" else float(cost) / n
                )
                if primary["value"] != round(expected_value, 6):
                    issues.append("objective arithmetic")
            if "booking_usd" in m and cost > 0:
                quantity = int(Decimal(str(m["booking_usd"])) * n // cost)
                if quantity != m.get("projected_outcomes"):
                    issues.append("projected count")
        if primary["status"] != status or (
            status != "confirmed" and primary["value"] is not None
        ):
            issues.append("primary status")


def audit_test_cost(q, p, rs, issues):
    import re

    text = " ".join([q["question"]] + [r["limit"].get("reason", "") for r in rs])
    prices = set()
    fees = set()
    for amount, description in re.findall(r"\$(\d+(?:\.\d+)?)([^.$]+)", text):
        if re.match(r"\s+(?:of media )?(?:per arm|for each arm)", description, re.I):
            prices.add(float(amount))
        if re.match(r"\s+(?:once|setup fee)", description, re.I):
            fees.add(float(amount))
    proposals = [c for c in p["comparisons_json"] if c["status"] == "proposed"]
    if prices and not proposals:
        issues.append("missing priced test")
    for c in proposals:
        if len(prices) == 1 and c.get("estimated_cost_usd") != 2 * next(
            iter(prices)
        ) + sum(fees):
            issues.append("test cost arithmetic")
        if (
            "estimated_cost_usd" in c
            and c.get("available_for_test_usd") != p["unallocated_budget_usd"]
        ):
            issues.append("test balance")
        if "result_date" in c and c.get("fits_deadline") != (
            c["result_date"] <= q["decision_deadline"]
        ):
            issues.append("test deadline")


def audit_review(q, p, records, issues):
    import re

    creative = json.dumps(p["creative_recommendations_json"], ensure_ascii=False)
    if "“None”" in creative or "mean RGB" in creative:
        issues.append("invalid creative evidence")
    for r in records:
        did = r["delivery"]["delivery_id"]
        if (
            re.search(r"\b" + re.escape(did) + r"\b", q["question"])
            and r["history"]
            and not any(h["event"] == q["success_event"] for h in r["history"])
        ):
            if not any(
                h["event"].replace("_", " ") in p["rationale"] for h in r["history"]
            ):
                issues.append("missing benchmark reason")
    for c in p["comparisons_json"]:
        if c["status"] == "analyzed":
            if (
                any("verify the treatment" in v for v in c["varied"])
                and len(c["varied"]) == 1
            ):
                windows = {
                    tuple(
                        (s["segment_start_ms"], s["segment_end_ms"])
                        for s in r["segments"]
                    )
                    for r in records
                    if any(a["comparison_id"] == c["comparison_id"] for a in r["tests"])
                }
                if len(windows) > 1:
                    issues.append("no playback contrast")
            continue
        if c["status"] != "proposed":
            continue
        blocked = any(
            c.get(k) is False
            for k in ("fits_budget", "fits_deadline", "sample_sufficient")
        ) or (p["unallocated_budget_usd"] == 0 and "estimated_cost_usd" not in c)
        if blocked and (c.get("feasibility") != "defer" or not c.get("recommendation")):
            issues.append("unfunded or late experiment")
        if "product crop" in c["varied"] and "original" not in " ".join(
            c["held_fixed"]
        ):
            issues.append("uncontrolled crop")
