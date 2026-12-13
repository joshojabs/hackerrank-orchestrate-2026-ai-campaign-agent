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
    if not terms:
        terms = re.findall(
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


def experiment(question, ad, segments):
    element, goal = design_focus(question)
    copy = ad.get("ad_copy") or ""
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
