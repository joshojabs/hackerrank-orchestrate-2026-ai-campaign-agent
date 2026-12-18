import planner
from review import outcome_summary
from review import cta, window, comparison_source, contrast, test_verdict
from decisions import price, experiment, experiment_requirements, creative_context
import csv, json, sqlite3, re, math, os
from collections import defaultdict
from pathlib import Path
from datetime import date, timedelta, datetime
import agent
from scipy.stats import gamma
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, Response
from functools import lru_cache
from media import DATA, inspect_media

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "output.csv"
E = HERE / "evaluation"


def rows(name):
    with (DATA / (name + ".csv")).open(encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


requests = rows("marketing_requests")
samples = rows("sample_marketing_requests")
fields = (DATA / "output.csv").read_text().strip().split(",")
tables = {}
for path in sorted(DATA.glob("*.sqlite")):
    with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True) as c:
        c.row_factory = sqlite3.Row
        tables[path.stem] = [dict(r) for r in c.execute(f'SELECT * FROM "{path.stem}"')]


def index(t, k):
    d = defaultdict(list)
    for r in tables[t]:
        d[r[k]].append(r)
    return d


scopes = index("case_scopes", "case_id")
deliveries = index("delivery_report", "scope_id")
limits = index("ad_limits", "scope_id")
ads = {r["ad_id"]: r for r in tables["ads"]}
reports = {
    t: index(t, "delivery_id")
    for t in [
        "outcome_reports",
        "secondary_reports",
        "ab_tests",
        "video_segment_metrics",
    ]
}
briefs = {}
for file in sorted((DATA / "campaign_briefs").glob("*.md")):
    s = file.read_text()
    briefs[re.search(r"campaign_\d+", s)[0]] = s


def visible(t, d, q):
    return sorted(
        [r for r in reports[t].get(d, []) if r["reported_on"] <= q["as_of"]],
        key=lambda r: r["reported_on"],
    )


def latest(rs):
    return rs[-1] if rs else {}


def evidence(q, steps, brain=None):
    records = [
        dict(scope=s, delivery=d, ad=ads[d["ad_id"]], segments=[], tests=[])
        for s in scopes[q["case_id"]]
        for d in deliveries.get(s["scope_id"], [])
        if d["delivery_date"] <= q["as_of"]
    ]
    menu = {
        "outcomes": "Check fulfilled orders, qualifying outcomes, success event and cost per conversion",
        "guardrail": "Check the client limit on cancellations returns and secondary rates",
        "terms": "Check budget, placement terms, eligibility and maximum spend",
        "comparisons": "Compare past tests, control groups, ad variants and creative changes",
    }
    required = set(menu)
    context = []
    while menu:
        if not required:
            menu["finish"] = (
                "Choose which ads to fund, split the remaining budget and calculate cost per outcome."
            )
        if brain and not brain.disabled and required:
            action = next(a for a in menu if a in required)
            steps.append(dict(action=action, scores={action: 1}, mandatory=True))
        else:
            action = (
                brain.ask(
                    "Select evidence to inspect or finish.",
                    menu,
                    " ".join(context)[-420:],
                )
                if brain
                else None
            )
            if action:
                steps.append(
                    dict(
                        action=action,
                        scores=brain.events[-1]["scores"],
                        observations=list(context),
                    )
                )
            else:
                try:
                    action = agent.select(q["question"], menu, context, steps)
                except Exception:
                    if brain:
                        brain.errors.append("encoder unavailable")
                    action = next(iter(menu))
                    steps.append(dict(action=action, scores={action: 1}, fallback=True))
        if action == "finish":
            break
        del menu[action]
        required.discard(action)
        ids = []
        for r in records:
            d = r["delivery"]
            did = d["delivery_id"]
            sid = d["scope_id"]
            if action == "outcomes":
                history = visible("outcome_reports", did, q)
                valid = [
                    v
                    for v in history
                    if v["stage"] == "outcome"
                    and v["event"] == q["success_event"]
                    and "operational" not in (v["measurement_definition"] or "").lower()
                ]
                signed = [
                    v
                    for v in valid
                    if "signed" in (v["measurement_definition"] or "").lower()
                ]
                r["outcome"] = latest(signed or valid)
                r["history"] = (
                    history
                    if did in q["question"] or r["ad"]["ad_source"] == "peer"
                    else valid
                )
                if len(r["history"]) < len(history):
                    menu["funnel"] = (
                        "Compare clicks, upstream funnel events and alternate definitions with final results"
                    )
                ids.extend(v["report_id"] for v in r["history"])
            elif action == "funnel":
                r["history"] = visible("outcome_reports", did, q)
                ids.extend(v["report_id"] for v in r["history"])
            elif action == "guardrail":
                sec = [
                    v
                    for v in visible("secondary_reports", did, q)
                    if v["metric"] == q["secondary_metric"]
                ]
                r.update(secondary=latest(sec), secondary_history=sec)
                ids.extend(v["report_id"] for v in sec)
            elif action == "terms":
                caps = [
                    v
                    for v in limits.get(sid, [])
                    if v["ad_id"] == d["ad_id"]
                    and max(v["effective_on"], v["reported_on"]) <= q["as_of"]
                ]
                cap = max(
                    caps,
                    key=lambda v: (v["effective_on"], v["reported_on"]),
                    default={},
                )
                r["limit"] = cap
                r["segments"] = visible("video_segment_metrics", did, q)
                if cap:
                    ids.append(cap["limit_id"])
                if r["ad"]["media_path"]:
                    menu["media"] = (
                        "Inspect creative images, video frames, opening copy, product crop, CTA and on-screen text"
                    )
                    if "trafficking handoff" in cap.get(
                        "reason", ""
                    ) or "second" in cap.get("reason", ""):
                        required.add("media")
            elif action == "comparisons":
                r["tests"] = visible("ab_tests", did, q)
                ids.extend(v["comparison_id"] for v in r["tests"])
            elif action == "media" and r["ad"]["media_path"]:

                start = min((v["segment_start_ms"] for v in r["segments"]), default=0)
                r["ocr"] = ""
                try:
                    r["ocr"] = inspect_media(r["ad"]["media_path"], start)
                    if "trafficking handoff" in r["limit"].get("reason", ""):
                        import vision

                        vision.match(r)
                        if "visual" not in r:
                            raise ValueError("No usable frame")
                except Exception as exc:
                    r["media_error"] = type(exc).__name__
                    if brain:
                        brain.errors.append("media unavailable " + did)
                ids.append(did)
        steps[-1]["sources"] = sorted(set(ids))
        if action == "media":
            context.append("Media " + str([r.get("ocr", "")[:60] for r in records]))
        if action == "funnel":
            context.append(
                "Funnel "
                + str(
                    [
                        (v["event"], v["count"])
                        for r in records
                        for v in r["history"]
                        if v["stage"] == "funnel"
                    ]
                )[:160]
            )
        if action == "terms":
            context.append(
                " ".join(dict.fromkeys(r["limit"].get("reason", "") for r in records))[
                    :240
                ]
            )
        if action == "outcomes":
            context.append(
                f"{q['success_event']} counts "
                + str([r["outcome"].get("count") for r in records])
            )
        if action == "comparisons" and ids:
            context.append("Past creative tests available")
    if brain:
        for r in records:
            if (
                "trafficking handoff" in r["limit"].get("reason", "")
                and "visual" not in r
                and not r.get("media_error")
            ):
                r["media_error"] = "missing asset"
                brain.errors.append(
                    "missing placement asset " + r["delivery"]["delivery_id"]
                )
    return records


def status(rs, k, q):
    if any((r.get("settles_on") or "") > q["as_of"] for r in rs):
        return "pending"
    if any(r.get(k) == None for r in rs):
        return "unavailable"
    return "confirmed"


def measure(group, q):
    os = [r["outcome"] for r in group]
    ss = [r["secondary"] for r in group]
    p = status(os, "count", q)
    s = status(ss, "numerator", q)
    cost = sum(r["delivery"]["spend_usd"] for r in group)
    n = sum(r.get("count") or 0 for r in os)
    x = sum(r.get("numerator") or 0 for r in ss)
    y = sum(r.get("denominator") or 0 for r in ss)
    if any(not r.get("denominator") for r in ss) and s == "confirmed":
        s = "unavailable"
    pct = x * 100 / y if s == "confirmed" else None
    lim = float(q["secondary_limit_pct"])
    op = q["secondary_operator"]
    ok = None if pct == None else (pct <= lim if op == "<=" else pct >= lim)
    name = q["objective"]
    a = group[0]["ad"]["ad_id"]
    cap = group[0]["limit"]
    unit = price(q, a, cap)
    val = {
        "cost_per_outcome": cost / n if n else None,
        "net_value": unit * n - cost if unit is not None else None,
        "max_confirmed_outcomes": n,
    }[name]
    if p != "confirmed":
        val = None
    elif val == None:
        p = "unavailable"
    return dict(
        primary=dict(
            name=name,
            value=round(val, 6) if val != None else None,
            unit="outcomes" if name.startswith("max") else "USD",
            status=p,
        ),
        secondary=dict(
            name=q["secondary_metric"],
            value=round(pct, 6) if pct != None else None,
            unit="percent",
            status=s,
            operator=op,
            limit=lim,
            meets_limit=ok,
        ),
        spend_usd=cost,
        outcomes=n if all(os) else None,
        numerator=x if s == "confirmed" else None,
        denominator=y,
    )


def describe(m):
    p = m["primary"]
    s = m["secondary"]
    return f"${m['spend_usd']:g} / {m['outcomes']} qualifying, {p['name']} {p['value']} ({p['status']}), {s['name']} {m['numerator']}/{m['denominator']} = {s['value']}% ({s['status']}, pass={s['meets_limit']})"


def feasibility(test, text, left, q):
    m = re.search(
        r"\$(\d+(?:\.\d+)?)[ -]+(?:of media )?(?:per|for each)[ -]arm\b", text, re.I
    )
    if not m:
        slots = re.findall(r"(\w+) costs \$(\d+) total, needs (\d+)([^.]+)", text)
        start = re.search(r"Start ([A-Z][a-z]+ \d+)", text)
        if slots and start:
            options = []
            for name, price_, needed, terms in slots[:2]:
                available = re.search(r"(\d+) (?:available|approved)", terms)
                daily = re.search(r"(\d+) per arm per day", terms)
                if not available or not daily:
                    continue
                dt = datetime.strptime(
                    start[1] + " " + q["as_of"][:4], "%B %d %Y"
                ).date()
                lag = re.search(r"allow (\w+) more days", text)
                days = {"one": 1, "two": 2, "three": 3}.get(lag[1] if lag else "")
                if days is None:
                    continue
                end = dt + timedelta(days=math.ceil(int(needed) / int(daily[1])) + days)
                options.append(
                    dict(
                        slot=name,
                        estimated_cost_usd=int(price_),
                        available_for_test_usd=left,
                        fits_budget=int(price_) <= left,
                        required_per_arm=int(needed),
                        available_per_arm=int(available[1]),
                        sample_sufficient=int(needed) <= int(available[1]),
                        result_date=str(end),
                        fits_deadline=str(end) <= q["decision_deadline"],
                    )
                )
            if options:
                test.update(
                    max(
                        options,
                        key=lambda o: (
                            o["sample_sufficient"],
                            o["fits_deadline"],
                            o["fits_budget"],
                        ),
                    )
                )
                test["alternatives"] = options
        return
    fee = re.search(r"\$(\d+) (?:once|setup fee)", text)
    total = float(m[1]) * 2 + (int(fee[1]) if fee else 0)
    test.update(
        estimated_cost_usd=total, available_for_test_usd=left, fits_budget=total <= left
    )
    start = re.search(
        r"(?:begins |slot is |Start )(\d{4}-\d\d-\d\d|[A-Z][a-z]+ \d+)", text
    )
    need = re.search(r"(?:book|takes|needs) (\d+)", text)
    avail = re.search(r"(\d+) available per arm", text)
    rate = re.search(r"(\d+) (?:assigned )?per arm (?:per|each) day", text)
    lag = re.search(r"[Aa]llow (\w+) (?:more )?days? after", text)
    if start and need and rate and lag:
        d = start[1]
        dt = (
            date.fromisoformat(d)
            if "-" in d
            else datetime.strptime(d + " " + q["as_of"][:4], "%B %d %Y").date()
        )
        delay = {"one": 1, "two": 2, "three": 3, "four": 4}.get(lag[1], 0)
        if delay:
            end = dt + timedelta(days=math.ceil(int(need[1]) / int(rate[1])) + delay)
            test.update(
                result_date=str(end),
                fits_deadline=str(end) <= q["decision_deadline"],
                required_per_arm=int(need[1]),
            )
    if need and avail:
        test.update(sample_sufficient=int(need[1]) <= int(avail[1]))


def allocate(order, budget, block):
    """Compare complete feasible bookings, including shared inventory and holdback."""
    remaining = round(budget * 100)
    used = defaultdict(int)
    bookings = []
    for candidate in order:
        score, key, room, r, m = candidate
        sid = key["scope"]["scope_id"]
        cap = r["scope"]["max_spend_usd"]
        available = remaining if cap is None else round(cap * 100) - used[sid]
        amount = min(round(room * 100), remaining, available)
        if amount <= 0 or (block and amount < round(room * 100)):
            continue
        used[sid] += amount
        remaining -= amount
        bookings.append((candidate, amount / 100))
        if block or not remaining:
            break
    return bookings, math.fsum(
        c[0] if block else c[0] * amount for c, amount in bookings
    )


def plan(q):
    steps = []
    brain = planner.Planner(q, briefs[q["campaign_id"]])
    records = evidence(q, steps, brain)
    refs = {}
    groups = defaultdict(list)
    tests = defaultdict(lambda: defaultdict(list))
    budget = float(q["budget_usd"])
    left = budget
    question = q["question"]
    objective = q["objective"]
    block = "no partial" in question.lower() or "full-budget alternatives" in question
    metrics = []
    choices = []
    alloc = []
    creative = []
    comparisons = []
    reasons = []
    notes = []
    brief = briefs[q["campaign_id"]]
    refs[q["campaign_id"]] = brief.splitlines()[0] + " • " + q["success_event"]
    for r in records:
        d = r["delivery"]
        a = r["ad"]
        s = r["scope"]
        sid = s["scope_id"]
        aid = a["ad_id"]
        cap = r["limit"]
        refs[sid] = (
            f"{s['region']} / {s['channel']} / {s['language']} • eligible {s['eligible']}, ceiling {s['max_spend_usd']}"
        )
        refs[d["delivery_id"]] = (
            f"{aid} in {sid}: {d['clicks']} clicks, USD {d['spend_usd']}"
        )
        for h in r["history"]:
            if h == r["outcome"] or h["stage"] == "funnel" or a["ad_source"] == "peer":
                refs[h["report_id"]] = (
                    f"{d['delivery_id']} {h['event']} {h['count']} "
                    + (h["measurement_definition"] or "")
                )
        if re.search(r"\b" + re.escape(d["delivery_id"]) + r"\b", question):
            reasons.append(comparison_source(r, q, refs))
        if r["secondary"]:
            h = r["secondary"]
            refs[h["report_id"]] = (
                f"{d['delivery_id']} {h['metric']} {h['numerator']}/{h['denominator']} over {h['window_days']} days"
            )
        if cap:
            refs[cap["limit_id"]] = cap["reason"]
            notes.append(cap["reason"])
        for t in r["tests"]:
            tests[t["comparison_id"]][t["arm_id"]].append((r, t))
        if a["ad_source"] == "campaign" and a["campaign_id"] == q["campaign_id"]:
            groups[aid, sid].append(r)
        else:
            reasons.append(
                f"{d['delivery_id']} is external to this campaign. Do not transfer its rate without matched audience, outcome definition and review window."
            )
    # Suppress indistinguishable labels rather than presenting them as an observed contrast.
    for rec in records:
        visual = rec.get("visual", {})
        if not visual.get("description"):
            continue
        related = [
            i
            for i in records
            if i["scope"]["scope_id"] == rec["scope"]["scope_id"] and "visual" in i
        ]
        if (
            len(related) > 1
            and len(
                {i["visual"].get("description", "").split(" at ")[0] for i in related}
            )
            == 1
        ):
            for item in related:
                item["visual"]["description"] = ""
    for (aid, sid), g in groups.items():
        r = g[0]
        s = r["scope"]
        cap = r["limit"]
        a = r["ad"]
        key = dict(ad_variant_id=aid, scope=dict(scope_id=sid))
        m = measure(g, q)
        metrics.append(dict(**key, **m))
        n = m["outcomes"] or 0
        cost = m["spend_usd"]
        unit = price(q, aid, cap)
        room = min(
            budget,
            cap.get("max_spend_usd", budget),
            s["max_spend_usd"] if s["max_spend_usd"] != None else budget,
        )
        if cap.get("remaining_capacity") != None and n:
            room = min(
                room, math.floor(cap["remaining_capacity"] * cost * 100 / n) / 100
            )
        # Jeffreys Gamma-Poisson posterior for settled outcome intensity per dollar.
        rate = float(gamma.ppf(0.1, n + 0.5, scale=1 / cost)) if cost and n else 0
        projected = math.floor(room * n / cost + 1e-9) if cost else 0
        score = (
            (n / cost if cost else 0)
            if objective != "net_value"
            else (unit * (n / cost if cost else 0) - 1 if unit is not None else None)
        )
        if block:
            score = (
                projected
                if objective != "net_value"
                else (projected * unit - room if unit is not None else None)
            )
            metrics[-1].update(
                projected_outcomes=projected,
                booking_usd=room,
                projected_value=round(score, 4) if score is not None else None,
            )
        segments = r["segments"]
        path = a["media_path"]
        start = min((v["segment_start_ms"] for v in segments), default=0)
        end = max((v["segment_end_ms"] for v in segments), default=0)
        media = r.get("ocr", "")
        if segments:
            media = f"[{start/1000:g}s–{end/1000:g}s] " + media
            for v in segments:
                refs[v["segment_report_id"]] = (
                    f"{v['segment_start_ms']}–{v['segment_end_ms']} ms, {v['playbacks_at_start']} to {v['playbacks_at_end']} playbacks"
                )
        refs[aid] = " | ".join(x for x in (a["ad_copy"], cta(a), media) if x)
        if r.get("visual", {}).get("description"):
            refs[aid] += " · " + r["visual"]["description"]
        duration = re.search(r"maximum (\d+)-second", cap.get("reason", ""))
        fails = []
        if any(
            i.get("media_error")
            and "trafficking handoff" in i["limit"].get("reason", "")
            and i["scope"]["scope_id"] == sid
            for i in records
        ):
            fails.append("visual clearance unavailable")
        if "visual" in r:
            v = r["visual"]
            refs[
                aid
            ] += f" • Placement cue: {v['cue']}. Local alignment score {v['similarity']} (relative evidence only)."
            if any(
                i["scope"]["scope_id"] == sid
                and i.get("visual", {}).get("similarity", -1) > v["similarity"]
                for i in records
            ):
                fails.append("weaker match to placement cue")
            else:
                reasons.append(
                    f"{aid} best matches the requested cue ({v['cue']}). Confirm against the asset before release."
                )
        if not s["eligible"]:
            fails.append("outside approved scope")
        if not room:
            fails.append("no clearance")
        if duration and end - start > 1000 * int(duration[1]):
            fails.append("played window exceeds slot")
        if block and room != cap.get("max_spend_usd"):
            fails.append("cannot buy full block")
        if m["primary"]["status"] != "confirmed" or not n:
            fails.append("no settled positive outcome count")
        if not m["secondary"]["meets_limit"]:
            fails.append("limit failed or unresolved")
        if score is None:
            fails.append("missing or conflicting unit contribution")
        elif score <= 0:
            fails.append("no positive supported return")
        r["assessment"] = dict(
            rejections=fails, score=score, lower_rate=rate, room=room, media=media
        )
        if fails:
            reasons.append(f"{aid} in {s['region']}: " + ", ".join(fails) + ".")
        else:
            choices.append((score, key, room, r, m))
    fixed = block or objective == "net_value"
    ranked = agent.rank(choices, fixed, steps)
    proposal = brain.choose_lead(ranked, fixed)
    bookings, forecast = allocate(ranked, budget, block)
    if proposal is not ranked and not fixed:
        alternative, projected = allocate(proposal, budget, block)
        accepted = projected >= forecast
        steps[-1]["yield_check"] = dict(
            original=forecast, proposed=projected, accepted=accepted
        )
        if accepted:
            bookings = alternative
    for (_, key, room, r, m), amount in bookings:
        left = round(left - amount, 2)
        alloc.append(dict(**key, allocation_usd=amount))
        a = r["ad"]
        aid = a["ad_id"]
        reasons.insert(
            0,
            f"{aid} in {r['scope']['region']} ({r['scope']['channel']}): {describe(m)}.",
        )
        if objective == "net_value":
            reasons.append(
                f"{aid} yields ${price(q,aid,r['limit']):g} per qualifying outcome after incentives. Compare contribution less spend across cleared options."
            )
        creative.append(
            dict(
                ad_variant_id=aid,
                element="opening copy and CTA" if a.get("cta") else "opening copy",
                reference=refs[aid],
                proposed_change=f"Keep the measured version with {cta(a)} for rollout.",
            )
        )
        if block:
            break
    for cid, arms in tests.items():
        if len(arms) < 2:
            continue
        findings = []
        measures = {}
        changes = []
        fixed = []
        for arm, pairs in arms.items():
            g = [r for r, t in pairs]
            t = pairs[0][1]
            changes.append(t["changed_element"])
            fixed.append(t["held_fixed"])
            measures[arm] = measure(g, q)
            findings.append(
                arm
                + " "
                + ", ".join(r["delivery"]["delivery_id"] for r in g)
                + ": "
                + describe(measures[arm])
            )
        observed, constants = contrast(arms)
        if observed:
            changes = observed + [x for x in changes if "verify the treatment" not in x]
            fixed.extend(constants)
        refs[cid] = " / ".join(arms)
        comparisons.append(
            dict(
                status="analyzed",
                comparison_id=cid,
                arms=list(arms),
                varied=list(dict.fromkeys(changes)),
                held_fixed=list(dict.fromkeys(fixed)),
                finding="; ".join(findings)
                + ". "
                + outcome_summary(measures, arms, alloc, objective)
                + " Attribute differences to the full versions unless the design isolates one edit.",
            )
        )
    observations = [
        f"{len(alloc)} funded placements, {left} dollars available",
        *notes[:1],
    ]
    decision = brain.ask(
        "Choose creative strategy.",
        {
            "rollout": "Keep existing versions. Report prior comparisons only.",
            "experiment": "Recommend a new controlled creative test.",
        },
        " ".join(observations)[:180]
        + " "
        + str([r.get("ocr", "")[:60] for r in records]),
    )
    if decision:
        steps.append(
            dict(
                action=decision,
                scores=brain.events[-1]["scores"],
                observations=observations,
            )
        )
    else:
        try:
            decision = agent.experiment_policy(question, observations, steps)
        except Exception:
            brain.errors.append("experiment encoder unavailable")
            decision = "rollout"
            steps.append(dict(action=decision, scores={decision: 1}, fallback=True))
    requirements = experiment_requirements(question, notes)
    supported = False
    if decision == "experiment" and not requirements and creative_context(question):
        try:
            evidence_vote = []
            supported = (
                agent.experiment_policy(question, [], evidence_vote) == "experiment"
            )
            steps[-1]["intent_check"] = evidence_vote[-1]
        except Exception:
            brain.errors.append("intent evidence unavailable")
    proposed = bool(groups and (requirements or supported))
    steps[-1].update(proposed=proposed, policy_reasons=requirements)
    if proposed:
        pool = [candidate for candidate, amount in bookings]
        r = next(iter(groups.values()))[0]
        if pool:
            r = max(bookings, key=lambda pair: pair[1])[0][3]
        if re.search(r"opening|footage|timestamp|video", question, re.I):
            r = next(
                (
                    item
                    for group in groups.values()
                    for item in group
                    if item["segments"]
                    and (
                        not pool
                        or item["ad"]["ad_id"] in {c[1]["ad_variant_id"] for c in pool}
                    )
                ),
                r,
            )
        a = r["ad"]
        aid = a["ad_id"]
        s = r["scope"]
        element, change, invariants = experiment(question, a, r["segments"])
        if element == "product crop":
            bounds = window(r)
            cue = r.get("visual", {}).get("cue")
            if bounds:
                invariants.extend(
                    [
                        f"original footage {bounds}",
                        "shot order",
                        "duration",
                        "audio",
                        "caption timing and legibility",
                    ]
                )
                change += f" Use the same {bounds} cut. Keep the subject, captions and placement-safe margins visible throughout."
            else:
                invariants.extend(
                    ["original image", "product identity", "text positions"]
                )
                change += " Use the same approved image and keep the complete product and all required disclosures visible."
            if cue:
                invariants.append(cue)
                change += (
                    " Reject any framing that loses this placement requirement — "
                    + cue
                    + "."
                )

        creative.append(
            dict(
                ad_variant_id=aid,
                element=element,
                reference=refs[aid],
                proposed_change=change,
            )
        )
        test = dict(
            status="proposed",
            comparison_id=None,
            arms=[aid + " unchanged", change],
            varied=[element],
            held_fixed=[
                s["region"],
                s["audience"],
                s["channel"],
                "offer",
                "destination",
                cta(a),
                *invariants,
                "equal randomized exposure",
            ],
            decision_rule=f"Switch only after both windows settle if the edit achieves {'lower' if objective=='cost_per_outcome' else 'higher'} {objective} for {q['success_event']} and {q['secondary_metric']} {q['secondary_operator']} {q['secondary_limit_pct']}%.",
        )
        feasibility(test, " ".join(notes + [question]), left, q)
        reasons.append(test_verdict(test, left, q))
        comparisons.append(test)
    if left:
        reasons.append(
            f"Hold ${left:g} until clearance expands or settled qualifying results pass the limit."
        )
    result = dict(
        zip(
            fields,
            [
                q["case_id"],
                alloc,
                left,
                metrics,
                creative,
                comparisons,
                [dict(source_id=k, detail=v) for k, v in refs.items()],
                " ".join(reasons),
            ],
        )
    )
    return dict(
        request=q,
        brief=brief,
        records=records,
        agent_steps=steps,
        model_events=brain.events,
        degraded=brain.errors,
        plan=result,
    )


from evaluator import evaluate
from threading import Lock

lock = Lock()
app = FastAPI(title="Ledger • campaign review")


@app.get("/")
def home():
    return FileResponse(HERE / "index.html")


def version(path):
    stat = path.stat()
    return stat.st_ino, stat.st_mtime_ns, stat.st_size


@lru_cache(maxsize=1)
def output_index(stamp):
    with OUT.open(encoding="utf-8", newline="") as f:
        return {p["case_id"]: p for p in csv.DictReader(f)}


@lru_cache(maxsize=1)
def list_payload(stamp):
    index = output_index(stamp)
    items = [
        dict(
            **q,
            left=float(index[q["case_id"]]["unallocated_budget_usd"]),
            name=briefs[q["campaign_id"]].split("·")[0].strip("# "),
        )
        for q in requests
    ]
    return json.dumps(items, ensure_ascii=False, separators=(",", ":")).encode()


@app.get("/api/plans")
def listing():
    if not OUT.exists():
        raise HTTPException(404, "Run the batch first")
    return Response(list_payload(version(OUT)), media_type="application/json")


@app.get("/api/plans/{case_id}")
def detail(case_id: str):
    q = next((q for q in requests if q["case_id"] == case_id), None)
    if not q:
        raise HTTPException(404)
    t = plan(q)
    t["verdict"] = evaluate(t)
    return t


@app.get("/output.csv")
def download():
    return FileResponse(OUT, filename="output.csv")


def canonical(a):
    return sorted(
        (i["ad_variant_id"], i["scope"]["scope_id"], i["allocation_usd"]) for i in a
    )


def batch():
    import sys

    with lock:
        E.mkdir(exist_ok=True)
        trace = E / "traces.jsonl"
        report = [
            "# Scored rollout audit",
            "",
            "PASS covers automated checks only. REVIEW flags semantic evidence for manual inspection. Neither is a correctness label.",
            "",
        ]
        tmp = OUT.with_suffix(".tmp")
        with tmp.open("w", newline="") as f, trace.with_suffix(".tmp").open("w") as log:
            w = csv.DictWriter(f, fieldnames=fields)
            w.writeheader()
            for q in requests:
                t = detail(q["case_id"])
                if t["verdict"].startswith("FAIL"):
                    raise ValueError(
                        f"{q['case_id']} failed evaluation: {t['verdict']}"
                    )
                p = t["plan"]
                log.write(json.dumps(t, ensure_ascii=False) + "\n")
                w.writerow(
                    {
                        k: (
                            json.dumps(
                                v,
                                ensure_ascii=False,
                                separators=(",", ":"),
                                allow_nan=False,
                            )
                            if k.endswith("_json")
                            else v
                        )
                        for k, v in p.items()
                    }
                )
                report.append(f"- {q['case_id']} • {t['verdict']}")
        with tmp.open() as f:
            reader = csv.DictReader(f)
            out = list(reader)
            if reader.fieldnames != fields or [r["case_id"] for r in out] != [
                q["case_id"] for q in requests
            ]:
                raise ValueError("Unexpected CSV header or case order")
            if len(set(r["case_id"] for r in out)) != len(requests):
                raise ValueError("Duplicate case ID")
            for r in out:
                for k in fields[1:-1]:
                    if k.endswith("_json"):
                        a = json.loads(r[k])
                        if not isinstance(a, list) or not all(
                            isinstance(i, dict) for i in a
                        ):
                            raise ValueError(f"Invalid JSON list for {k}")
        trace.with_suffix(".tmp").replace(trace)
        tmp.replace(OUT)
        import media

        ocr_count = media.ocr_count

        vision = sys.modules.get("vision")
        usage = (
            (
                vision.tokens,
                vision.encode.cache_info().misses,
                vision.frames.cache_info().misses,
            )
            if vision
            else (0, 0, 0)
        )
        llm_tokens, llm_calls = planner.tokens, planner.calls
        from decisions import design_focus

        designs = design_focus.cache_info().misses
        worked = {r["case_id"]: r for r in rows("sample_output")}
        policy_tokens = agent.tokens
        calls = agent.embed.cache_info().misses
        matches = sum(
            canonical(plan(q)["plan"]["allocations_json"])
            == canonical(json.loads(worked[q["case_id"]]["allocations_json"]))
            for q in samples
        )
        report.append(
            f"\nWorked allocation agreement ignoring order: {matches}/{len(samples)}."
        )
        (E / "evaluation.md").write_text("\n".join(report) + "\n")
        (E / "usage_report.md").write_text(f"""# Final batch usage

{len(requests)} scored requests. Mode {os.getenv("LEDGER_MODE","instruction")}. MiniLM made {calls} local encoder calls on {policy_tokens} tokens. TF-IDF performed design retrieval and {designs} distinct experiment design queries. Local Tesseract English LSTM OCR, {ocr_count} image/frame calls. SciPy Gamma-Poisson estimates are analytic. Local Qwen processed {llm_tokens} uncached prompt tokens and selected {llm_calls} action tokens. No hosted calls. Local Xenova CLIP ViT-B/32 quantized ONNX: {usage[1]} text calls, {usage[2]} vision batches, {usage[0]} input text tokens, zero CLIP generated tokens. OCR and retrieval have no language-model tokens. Overall {usage[0]+policy_tokens+llm_tokens+llm_calls} text tokens, {(usage[0]+policy_tokens+llm_tokens+llm_calls)/len(requests):.3f} per request, $0 total and $0 per request. Local compute excluded. Sample validation excluded.
""")
        print(report[-1])


if __name__ == "__main__":
    batch()

from fastapi.responses import HTMLResponse
from fastapi import Query


def trace_file():
    return E / "traces.jsonl"


@lru_cache(maxsize=1)
def trace_index(stamp):
    # The batch writes traces in request order. Validate each ID on retrieval.
    positions = {}
    with trace_file().open("rb") as f:
        offset = 0
        for q, line in zip(requests, f, strict=True):
            positions[q["case_id"]] = offset
            offset += len(line)
    return positions


def validated(t, key, row):
    p = t["plan"]
    if p["case_id"] != key or t["request"]["case_id"] != key:
        raise HTTPException(503, "Trace order mismatch. Regenerate the batch.")
    t["csv_match"] = all(
        (json.loads(row[k]) == p[k] if k.endswith("_json") else str(p[k]) == row[k])
        for k in fields
    )
    t["verdict"] = evaluate(t)
    return t


@lru_cache(maxsize=32)
def read_case(key, csv_stamp, trace_stamp):
    offset = trace_index(trace_stamp).get(key)
    if offset is None:
        raise HTTPException(404)
    with trace_file().open("rb") as f:
        f.seek(offset)
        return validated(json.loads(f.readline()), key, output_index(csv_stamp)[key])


def snapshot():
    rows_by_id = output_index(version(OUT))
    with trace_file().open("rb") as f:
        return {
            q["case_id"]: validated(
                json.loads(line), q["case_id"], rows_by_id[q["case_id"]]
            )
            for q, line in zip(requests, f, strict=True)
        }


@app.get("/api/saved/{key}")
def saved(key: str):
    return read_case(key, version(OUT), version(trace_file()))


@app.get("/api/check/{key}")
def check_case(key: str, limit: float = Query(default=None, ge=0, le=100)):
    original = saved(key)
    q = original["request"].copy()
    if limit is not None:
        q["secondary_limit_pct"] = str(limit)
    t = plan(q)
    t["verdict"] = evaluate(t)
    t["matches"] = t["plan"] == original["plan"] and original["csv_match"]
    return t


@app.get("/review.html")
def offline():
    payload = json.dumps(
        dict(rows=json.loads(list_payload(version(OUT))), traces=snapshot()),
        ensure_ascii=False,
    ).replace("<", "\\u003c")
    html = (
        (HERE / "index.html")
        .read_text()
        .replace("const archive=null", "const archive=" + payload)
    )
    return HTMLResponse(
        html, headers={"Content-Disposition": "attachment; filename=Ledger-review.html"}
    )


@app.get("/api/media/{case_id}/{delivery_id}/{position}")
def original_media(case_id: str, delivery_id: str, position: int):
    """Only allow catalog files attached to the requested case and delivery."""
    record = next(
        (
            r
            for r in saved(case_id)["records"]
            if r["delivery"]["delivery_id"] == delivery_id
        ),
        None,
    )
    paths = (record["ad"].get("media_path") or "").splitlines() if record else []
    if not 0 <= position < len(paths):
        raise HTTPException(404)
    asset = (DATA / paths[position]).resolve()
    if (
        not asset.is_relative_to((DATA / "media").resolve())
        or asset.suffix.lower() not in {".jpg", ".jpeg", ".png", ".mp4"}
        or not asset.is_file()
    ):
        raise HTTPException(404)
    return FileResponse(
        asset,
        headers={
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, max-age=3600",
        },
    )


@app.get("/api/review-queue")
def review_queue():
    return [
        line.split()[1]
        for line in (E / "evaluation.md").read_text().splitlines()
        if line.startswith("- ") and "• REVIEW" in line
    ]
