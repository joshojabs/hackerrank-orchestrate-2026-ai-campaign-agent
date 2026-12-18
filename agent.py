"""Local semantic tool selection and posterior placement choice."""

from functools import lru_cache
from pathlib import Path
import numpy as np
from scipy.special import betainc

tokens = 0


@lru_cache(maxsize=1)
def encoder():
    import onnxruntime as ort
    from tokenizers import Tokenizer

    path = Path(__file__).parent / "models/policy"
    tokenizer = Tokenizer.from_file(str(path / "tokenizer.json"))
    tokenizer.enable_truncation(max_length=256)
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    options.add_session_config_entry("session.intra_op.allow_spinning", "0")
    return tokenizer, ort.InferenceSession(
        str(path / "model_quantized.onnx"), options, providers=["CPUExecutionProvider"]
    )


@lru_cache(maxsize=4096)
def embed(text):
    global tokens
    tokenizer, model = encoder()
    ids = np.array([tokenizer.encode(text).ids], dtype=np.int64)
    tokens += ids.size
    vector = model.run(
        None,
        dict(
            input_ids=ids,
            attention_mask=np.ones_like(ids),
            token_type_ids=np.zeros_like(ids),
        ),
    )[0][0].mean(axis=0)
    return vector / np.linalg.norm(vector)


def select(question, menu, observations, steps):
    context = embed(question)
    if observations:
        context = context + embed(" ".join(observations))
    context = context / np.linalg.norm(context)
    scores = {
        name: round(float(context @ embed(description)), 6)
        for name, description in menu.items()
    }
    action = max(scores, key=scores.get)
    steps.append(dict(action=action, scores=scores, observations=list(observations)))
    return action


def rank(choices, fixed, steps):
    """Probability of outperforming a uniformly selected rival under independent Poisson counts."""

    def superiority(a, b):
        x, y = a[4], b[4]
        return float(
            betainc(
                y["outcomes"] + 0.5,
                x["outcomes"] + 0.5,
                y["spend_usd"] / (x["spend_usd"] + y["spend_usd"]),
            )
        )

    def utility(a):
        if fixed:
            return a[0]
        rivals = [b for b in choices if b is not a]
        return sum(superiority(a, b) for b in rivals) / len(rivals) if rivals else 1.0

    ranked = sorted(
        ((utility(a), a) for a in choices),
        key=lambda pair: (pair[0], pair[1][0], pair[1][3]["assessment"]["lower_rate"]),
        reverse=True,
    )
    steps.append(
        dict(
            action="rank",
            method="economic" if fixed else "posterior",
            candidates=[dict(**a[1], utility=u) for u, a in ranked],
        )
    )
    return [a for _, a in ranked]


def experiment_policy(question, observations, steps):
    """Match individual instructions so a long finance brief cannot hide a test request."""
    import re

    clauses = [
        c
        for c in re.split(r"(?<=[.?!])\s+", question)
        if re.search(
            r"\b(test\w*|experiments?|edits?|variants?|follow-up|hypothesis|A/B|trial|creative change)\b",
            c,
            re.I,
        )
    ]
    if not clauses:
        return select(
            question,
            {
                "experiment": "Propose a new creative test, change an element, run an experiment and compare two arms",
                "rollout": "Which existing ad should get the budget and where should we run it?",
            },
            observations,
            steps,
        )
    prototypes = {
        "experiment": [
            "How would you test a new creative edit next?",
            "Propose a follow-up A/B test or a new ad variant.",
            "What should happen to the next creative test?",
        ],
        "rollout": [
            "Which ad should we fund and where should the remaining budget go?",
            "Review the results of the completed test.",
            "What can we claim about the effect of a single edit?",
            "Reconstruct the previous experiment and compare the variants.",
            "Credit a conversion when the software passes its automated tests.",
            "Does a single creative edit explain the measured improvement?",
            "Count completed test drives or test-mode transactions as eligible outcomes.",
            "Which variant performed better in the past?",
            "Count only eligible conversions that meet the client's definition.",
        ],
    }
    vectors = {k: np.stack([embed(p) for p in ps]) for k, ps in prototypes.items()}
    state = embed(" ".join(observations))

    def assess(clause):
        v = embed(clause) + state / len(clauses)
        v = v / np.linalg.norm(v)
        return {k: round(float((matrix @ v).max()), 6) for k, matrix in vectors.items()}

    scores, clause = max(
        ((assess(c), c) for c in clauses),
        key=lambda item: item[0]["experiment"] - item[0]["rollout"],
    )
    action = max(scores, key=scores.get)
    steps.append(
        dict(action=action, scores=scores, observations=observations, clause=clause)
    )
    return action
