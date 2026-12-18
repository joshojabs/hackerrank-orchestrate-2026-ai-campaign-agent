"""Economic terms and single-variable experiment design. No campaign IDs or labels."""

import re
from decimal import Decimal
from functools import lru_cache
from sklearn.feature_extraction.text import TfidfVectorizer


def price(q, ad, cap):
    """Return net unit contribution. Divergent terms must be reconciled first."""
    if q["objective"] != "net_value":
        return None
    pattern = (
        r"\$([0-9]+(?:\.\d+)?)\s+(?:per\s+(?:qualifying\s+)?\w+\s+)?for\s+"
        + re.escape(ad)
        + r"(?!\w)"
    )
    terms = re.findall(pattern, q["question"], re.I)
    terms += re.findall(
        r"contribution\s+(?:is\s+)?\$([0-9]+(?:\.\d+)?)",
        cap.get("reason", ""),
        re.I,
    )
    if not terms and q.get("outcome_value_usd") not in ("", None):
        terms = [str(q["outcome_value_usd"])]
    rates = {Decimal(v) for v in terms}
    if len(rates) != 1:
        return None
    return float(rates.pop() - Decimal(str(q.get("incentive_cost_usd") or 0)))


# Retrieve a design dimension by textual similarity. Only the edited dimension
# is removed from the invariants, including for edits to a visual asset.
DIMENSIONS = {
    "product crop": "tighter crop larger product crop zoom in framing close up image cropping",
    "opening scene": "video opening scene first shot opening shot move footage earlier opening frame",
    "overlay timing": "show overlay earlier on screen instructions earlier prompt sooner in the cut",
    "qualification cue": "qualify earlier eligible eligibility model check compatibility device fit size cue sizing requirements qualify them",
    "booking cue": "clearer booking cue reserve appointment right vehicle booking instructions",
    "example": "concrete example use case clarify example specific illustration",
    "headline": "headline opening line first line opening copy text only wording caption prompt",
}
vectorizer = TfidfVectorizer(stop_words="english", ngram_range=(1, 2), binary=True)
matrix = vectorizer.fit_transform(DIMENSIONS.values())


@lru_cache(maxsize=512)
def design_focus(question):
    # Look for specific edit requests. A generic word like "case" or "first"
    # alone is not enough to justify changing an asset.
    clauses = re.split(r"(?<=[.?!])\s+", question)
    scores = (vectorizer.transform(clauses) @ matrix.T).toarray()
    best = (0, "headline", clauses[0])
    for clause, row in zip(clauses, scores):
        words = set(re.findall(r"[a-z]+", clause.lower()))
        for (element, description), score in zip(DIMENSIONS.items(), row):
            shared = words.intersection(description.split())
            specific = shared.intersection(
                {
                    "crop",
                    "cropping",
                    "overlay",
                    "compatibility",
                    "sizing",
                    "qualify",
                    "example",
                    "framing",
                }
            )
            if not specific and not any(
                phrase in clause.lower()
                for phrase in (
                    "booking cue",
                    "size cue",
                    "model check",
                    "opening shot",
                    "opening scene",
                    "earlier prompt",
                    "first shot",
                    "opening frame",
                )
            ):
                continue
            if score > best[0] and (specific or len(shared) >= 2):
                best = (score, element, clause)
    return best[1], best[2]


def requested_edit(question, copy, segments, media):
    """Resolve concrete edit instructions before retrieving a general design."""
    text = question.casefold()
    if (
        segments
        and re.search(r"\b(opening|first shot|intro)\b", text)
        and "crop" not in text
    ):
        later = [
            v
            for v in segments
            if v["segment_start_ms"] > 0 and v["playbacks_at_start"] > 0
        ]
        if later:
            clip = max(later, key=lambda v: v["cta_clicks"] / v["playbacks_at_start"])
            start, end = clip["segment_start_ms"] / 1000, clip["segment_end_ms"] / 1000
            clicks, starts = clip["cta_clicks"], clip["playbacks_at_start"]
            change = (
                f"Open with the existing {start:g}–{end:g}s shot. It received {clicks} CTA clicks "
                f"from {starts} starts ({100*clicks/starts:.2f} per 100). This motivates a test only."
            )
            return "video opening", change, ["footage", "copy", "duration", "audio"]
    count = re.search(
        r"\b(?:single|one)[ -]([a-z]+) (?:framing|composition|shot|layout|image)\b",
        text,
    )
    if count and media:
        noun = count[1]
        return (
            f"{noun} count",
            f"Show two instances of the same {noun} instead of one. Preserve the original scale and angle.",
            ["background", "lighting", "copy", "camera angle"],
        )
    if re.search(r"\b(?:verification|verify|validate|confirmation)\b", text):
        sentences = re.split(r"(?<=[.!?])\s+", copy.strip())
        for idx, sentence in enumerate(sentences):
            if re.search(
                r"\b(check|confirm|verify|validate|compare)\b", sentence, re.I
            ):
                ordinal = (
                    ["first", "second", "third"][idx] if idx < 3 else f"number {idx+1}"
                )
                revised = re.sub(
                    r"\b(check|confirm|verify|validate) (?:the |your )?(result|output)\b",
                    r"compare the \2 with the expected outcome",
                    sentence,
                    flags=re.I,
                )
                if revised != sentence:
                    return (
                        f"{ordinal} sentence of the copy",
                        f"Replace “{sentence}” with “{revised}”",
                        ["other sentences", "media"],
                    )
    if re.search(r"\b(delivery|shipping)[ -](?:message|copy|wording|claim)\b", text):
        return (
            "delivery copy",
            "Test the line “Check delivery options for your address before ordering.” Use verified availability and avoid any unapproved price promise.",
            ["media", "other copy", "price"],
        )
    if re.search(r"\b(?:write|draft|revise)\b[^.?!]*\bsentence\b", text):
        action = re.search(r"\bwhen to ([a-z]+ [^,.?!]{2,60}?)(?: and |[.,?!])", text)
        goal = re.search(
            r"\b(?:submit|complete|finish) (?:the |a |your )?(?:first )?([a-z]+)", text
        )
        if action and goal:
            return (
                "primary copy",
                f"Test the line “{action[1][0].upper()+action[1][1:]} before you submit your {goal[1]}.”",
                ["media", "other copy"],
            )
    return None


def experiment(question, ad, segments):
    element, goal = design_focus(question)
    copy = ad.get("ad_copy") or ""
    direct = requested_edit(question, copy, segments, ad.get("media_path"))
    if direct:
        return direct
    if element in ("opening scene", "overlay timing") and ".mp4" not in (
        ad.get("media_path") or ""
    ):
        element = "headline"
    if element == "product crop" and not ad.get("media_path"):
        element = "headline"
    visual = element in ("opening scene", "overlay timing", "product crop")
    fixed = ["copy", "audio", "duration"] if visual else ["media", "body copy"]
    if element == "product crop":
        change = "Tighten the crop around the featured product in the same shot. Keep all offer text legible."
        fixed = ["copy", "background", "lighting"]
    elif element == "opening scene":
        change = "Open on the featured product or service, keeping the rest of the sequence and running time fixed."
        if segments:
            best = max(
                segments,
                key=lambda v: v["cta_clicks"] / max(1, v["playbacks_at_start"]),
            )
            change = f"Lead with the existing {best['segment_start_ms']/1000:g}–{best['segment_end_ms']/1000:g}s segment. Its CTA clicks per starting playback motivate a test only."
    elif element == "overlay timing":
        change = "Show the existing instruction overlay from the first frame without rewriting it."
    elif element in ("qualification cue", "booking cue", "example"):
        change = f"Revise only the first line to foreground the {element} in this client brief — {goal}"
    else:
        words = copy.split()
        change = (
            "Use this shorter first line above the original body copy — “"
            + " ".join(words[: min(7, max(1, len(words) // 2))]).rstrip(".,")
            + "”"
        )
    return element, change, fixed


def experiment_requirements(question, notes):
    """Identify design instructions without interpreting measurement tests as ad tests."""
    reasons = []
    if re.search(
        r"\b(?:follow-up|new creative|new ad|how would you test|what to test next|next creative test)\b|\b(?:propose|recommend|draft|design|sketch|write|specify|create)\b[^.?!]{0,105}\b(?:test|testable|experiment|edit|variant|A/B)\b",
        question,
        re.I,
    ):
        reasons.append("explicit experiment request")
    if re.search(
        r"\$\d+(?:\.\d+)?[ -]+(?:of media )?(?:per|for each)[ -]arm\b",
        " ".join([question, *notes]),
        re.I,
    ):
        reasons.append("arm pricing provided")
    return reasons


def creative_context(question):
    """Require a creative subject for discretionary experiments."""
    return bool(
        re.search(
            r"\b(?:creative|headline|copy|call to action|CTA|framing|opening|caption|imagery|overlay|slogan|message|script|footage|A/B|experiment|redesign|edit)\b",
            question,
            re.I,
        )
    )
