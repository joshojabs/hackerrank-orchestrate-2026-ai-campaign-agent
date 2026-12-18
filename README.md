# Ledger | Campaign review

## Requirements and architecture

Produce one evidence-backed plan per scored request at its cutoff. Restrict funding to eligible client ads within scope, variant and request limits. Preserve unsupported cash. Separate proposed experiments from rollout. Keep model calls local and audit each plan.

Python 3.12, FastAPI, SQLite, SciPy, scikit-learn, ONNX Runtime, Tesseract and FFmpeg power a single-process batch with a read-only dashboard. No credentials or external inference service required. Use a trusted checkout. Keep the web server private. The service does not authenticate users or spend money.

## Setup and reproduction

Clone this repository as the code directory. The organizer's dataset must sit beside it. The GitHub snapshot keeps a copy of output.csv in the repository. The challenge runner reads and writes the parent copy. Install FFmpeg, English Tesseract, curl and sha256sum. From a fresh parent directory on Linux run

```sh
git clone --branch feature/instruction-campaign-agent https://github.com/joshojabs/hackerrank-orchestrate-2026-ai-campaign-agent.git code
git clone https://github.com/interviewstreet/hackerrank-orchestrate-december26.git challenge
git -C challenge checkout 44cc3a7d4938176de59dc28420d9ce95839f380a
ln -s challenge/dataset dataset
cp code/output.csv output.csv
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install --only-binary=:all: --no-deps --index-url https://abetlen.github.io/llama-cpp-python/whl/cpu llama-cpp-python==0.3.38
python -m pip install -r code/requirements.txt
sh code/models.sh
(cd code && python -m unittest -v)
python code/evaluation/main.py
python code/evaluation/quality.py
LEDGER_MODE=baseline python code/evaluation/quality.py
python -m uvicorn main:app --app-dir code --port 3000
```

The default mode uses Qwen2.5-0.5B-Instruct Q4_K_M through llama.cpp. Run `python code/main.py` to regenerate all predictions with that model. The checked-in 500-case export is the comparison baseline. Reproduce it using `LEDGER_MODE=baseline python code/main.py`. A batch replaces the CSV and trace files. Run a single writer, then restart the dashboard. Read CHANGE_REPORT.md for measured results and limitations.

## Model contract

1. Python loads the campaign brief, request, delivery metadata and mandatory evidence for prices, eligibility, outcomes, guardrails and completed tests. Required visual clearance is always inspected.
2. Each campaign gets a fresh prompt with its name, objective, event, protected metric, threshold, cutoff and request. The model sees observed counts and terms, then chooses whether to inspect funnel definitions, inspect local media or finish. Selected tools disappear from the menu. Each result feeds the next choice.
3. The allocation engine filters disallowed options. Qwen chooses an eligible lead using scoped outcomes, spend, calculated yield and capacity. For net value or indivisible bookings only the economically preferred option is offered. Python prices the full feasible split twice, once in statistical order and once in the proposed order. A reorder can be accepted only when projected outcomes are at least as high, including after shared limits and holdback. The evaluator independently reconstructs the yield from source counts and spend.
4. Explicit design requests and priced arms trigger a feasibility assessment. For discretionary tests the model needs a creative subject and corroborating MiniLM intent evidence. The planner selects a funded target based on allocation size and searches for matching video evidence for shot edits. It uses segment rates, original ad sentences and the requested change to propose one variable.
5. The decoder permits one letter from the current menu. Each letter maps to a typed action in Python. The model cannot emit dollar amounts, arbitrary paths or commands. Scores are token logits, not calibrated confidence. The dashboard shows the instruction events, choices and dependency warnings.

If Qwen fails to initialize or decode, the current case switches to the baseline and receives REVIEW. If MiniLM also fails, the runner uses bounded evidence retrieval and the explicit requirements. Unreadable mandatory visual assets suspend funding for that scope. Unexpected input or audit failures still stop export. The API has no authentication. Keep it private.

## Layout and API

- planner.py runs the instruction policy. The baseline in agent.py uses local MiniLM cosine similarity to select actions from the request and observations. The dashboard exposes scores, sources, ranked candidates and mandatory test reasons under Agent actions.
- main.py loads the catalog and CSVs, indexes records, implements retrieval, planning and batch export. The batch uses the same detail function as GET /api/plans/{case_id}. GET /api/plans returns searchable summaries. GET /output.csv streams the generated file.
- index.html at GET / includes client search, balance filters, funding amounts, reasoning, audit verdict, comparisons, evidence and brief.
- media.py decodes stills and played frames for OCR. vision.py ranks competing assets by CLIP alignment with placement notes. models.sh and checksums provision the model files.
- evaluator.py checks traces. evaluation/main.py replays them. evaluation/ contains traces.jsonl, evaluation.md and usage_report.md. test_agent.py exercises coverage and mutations.

## Read-only data model

Request CSV keyed by case_id links campaign_id to a Markdown brief. case_scopes(scope_id, case_id, eligibility, dimensions, max_spend_usd) joins delivery_report(delivery_id, scope_id, ad_id, delivery_date, spend_usd, engagement). ads(ad_id, campaign_id, ad_source, ad_copy, cta, media_path) supplies creative provenance. ad_limits(limit_id, scope_id, ad_id, effective_on, reported_on, max_spend_usd, remaining_capacity, reason) limits inventory. outcome_reports and secondary_reports use report_id and delivery_id with report and settlement dates. Outcomes carry stage, event and count. Secondary records carry metric, numerator, denominator and window. ab_tests maps comparison_id and arm_id to deliveries. video_segment_metrics stores segment_report_id, delivery_id, millisecond windows and engagement. Input databases are never modified. For larger corpora replace in-memory indexes with indexed queries partitioned by case.

## Decision and verification

Use latest visible signed outcome when available, otherwise latest matching non-operational snapshot. Pool by ad and scope. Require settled counts and secondary evidence. For divisible outcome objectives rank by average posterior probability of beating a competitor. The independent Poisson model uses a Jeffreys prior and spend as exposure. For financial decisions use verified contribution less spend per dollar. For explicit indivisible quotes use whole projected counts. Completed comparisons summarize assigned deliveries in each arm without claiming individual causal effects. In baseline mode MiniLM chooses experiment or rollout by relative similarity. Explicit requests for a follow-up or new creative and per-arm terms independently trigger a test assessment. The trace records the model choice and any policy override. Sample allocation comparison happens after export.

The independent checker inspects joins, citations, timestamps, funded counts and rates, capacity, shared spend, comparison coverage and proposed designs. PASS is limited to implemented checks. It does not prove global optimality or semantic correctness. Human review remains necessary for creative clearance, language, peer comparability, unusual fees and deadlines. CLIP scores are relative, OCR may misread words and sparse frame sampling can miss a cue. Test suggestions are templates and may need adaptation. Models run locally with no API fees. The usage report counts Qwen, MiniLM and CLIP text tokens and reports OCR and retrieval separately.

## Validate a saved decision

Open /?case=case_37 and choose Re-run agent and compare with CSV. The original 10% ceiling funds $65 in Colorado and $35 in Texas. At 7% the Colorado ad changes. At 5% all $130 stays unallocated. Simulations do not write to disk.

GET /api/saved/{key} checks the saved trace against every output field. GET /api/check/{key} runs fresh inference, with optional limit in percentage points from 0 to 100. GET /review.html downloads a self-contained review of all saved plans. The offline copy has no live inference. CSV agreement checks reproducibility, not hidden grading.

## Performance

The server caches the current CSV index and up to 32 verified cases. Model initialization for visual comparisons happens on demand. Run batch generation separately from serving the completed snapshot.

## Decision and evaluator revision

decisions.py resolves per-ad contribution terms, distinguishes unknown values from zero and retrieves an experiment dimension with a local TF-IDF model. The dimension index uses descriptions of edit types and no case identifiers. The audit independently reconstructs economic terms, checks settled scores and same-scope alternatives, and verifies structured experiment invariants, test fees and arm figures. A FAIL stops export. REVIEW means that human judgment is still required. The evaluator is not a proof of global optimality or visual correctness.


## Manual review workflow

Open /?review=1 for the review queue. The original ads panel shows the delivery, copy, button availability and placement terms. Video controls start at the recorded window. Replay repeats that interval and Open original provides full context. GET /api/media/{case_id}/{delivery_id}/{position} restricts downloads to the corresponding catalog attachment. GET /api/review-queue returns the IDs marked REVIEW. Serve this private application only to authorized reviewers. The offline export and code ZIP omit original media. Keep dataset/media available next to code for the live dashboard.

review.py compares catalog fields and actual playback windows, explains benchmark mismatches and distinguishes deferred, unverified and feasible tests. CLIP descriptions are hypotheses from a limited prompt vocabulary. Identical scene labels across competing ads are suppressed. OCR suggestions use words scoring at least 90 and are marked unverified. Inspect the originals before approving visual compliance.
