# Ledger | Campaign review

## Requirements and architecture

Produce one evidence-backed plan per scored request at its cutoff. Restrict funding to eligible client ads within scope, variant and request limits. Preserve unsupported cash. Separate proposed experiments from rollout. Keep model calls local and audit each plan.

Python 3.12, FastAPI, SQLite, SciPy, scikit-learn, ONNX Runtime, Tesseract and FFmpeg power a single-process batch with a read-only dashboard. No credentials or external inference service required. Use a trusted checkout. Keep the web server private. The service does not authenticate users or spend money.

## Setup and reproduction

Clone https://github.com/interviewstreet/hackerrank-orchestrate-december26 at 44cc3a7d4938176de59dc28420d9ce95839f380a. Extract this archive directly into code/ next to dataset/. Install FFmpeg, Tesseract with English data, curl and sha256sum. From the checkout root run

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r code/requirements.txt
sh code/models.sh
python code/main.py
(cd code && python -m unittest -v)
python code/evaluation/main.py
python -m uvicorn main:app --app-dir code --port 3000
```

The models script downloads about 150 MB of CLIP weights and tokenizer from Hugging Face and verifies checksums. After setup the single reproduction command is `python code/main.py`. Run one batch writer at a time. Restart the service after changing inputs. Numerical ties, OCR and decoding may differ across CPU and native library versions.

## Layout and API

- main.py loads the catalog and CSVs, indexes records, implements retrieval, planning and batch export. The batch uses the same detail function as GET /api/plans/{case_id}. GET /api/plans returns searchable summaries. GET /output.csv streams the generated file.
- index.html at GET / includes client search, balance filters, funding amounts, reasoning, audit verdict, comparisons, evidence and brief.
- media.py decodes stills and played frames for OCR. vision.py ranks competing assets by CLIP alignment with placement notes. models.sh and checksums provision the model files.
- evaluator.py checks traces. evaluation/main.py replays them. evaluation/ contains traces.jsonl, evaluation.md and usage_report.md. test_agent.py exercises coverage and mutations.

## Read-only data model

Request CSV keyed by case_id links campaign_id to a Markdown brief. case_scopes(scope_id, case_id, eligibility, dimensions, max_spend_usd) joins delivery_report(delivery_id, scope_id, ad_id, delivery_date, spend_usd, engagement). ads(ad_id, campaign_id, ad_source, ad_copy, cta, media_path) supplies creative provenance. ad_limits(limit_id, scope_id, ad_id, effective_on, reported_on, max_spend_usd, remaining_capacity, reason) limits inventory. outcome_reports and secondary_reports use report_id and delivery_id with report and settlement dates. Outcomes carry stage, event and count. Secondary records carry metric, numerator, denominator and window. ab_tests maps comparison_id and arm_id to deliveries. video_segment_metrics stores segment_report_id, delivery_id, millisecond windows and engagement. Input databases are never modified. For larger corpora replace in-memory indexes with indexed queries partitioned by case.

## Decision and verification

Use latest visible signed outcome when available, otherwise latest matching non-operational snapshot. Pool by ad and scope. Require settled counts and secondary evidence. Rank by outcomes per dollar or contribution less cost per dollar. Use a lower Gamma-Poisson rate for ties. For explicit indivisible quotes use whole projected counts. Completed comparisons summarize assigned deliveries in each arm without claiming individual causal effects. Worked designs provide nearest-neighbor test intent only. Sample allocation comparison happens after export.

The independent checker inspects joins, citations, timestamps, funded counts and rates, capacity, shared spend, comparison coverage and proposed designs. PASS is limited to implemented checks. It does not prove global optimality or semantic correctness. Human review remains necessary for creative clearance, language, peer comparability, unusual fees and deadlines. CLIP scores are relative, OCR may misread words and sparse frame sampling can miss a cue. Test suggestions are templates and may need adaptation. Models run locally with no API fees. The usage report counts CLIP text tokens and reports OCR and retrieval separately.

## Validate a saved decision

Open /?case=case_37 and choose Re-run agent and compare with CSV. The original 10% ceiling funds $65 in Colorado and $35 in Texas. At 7% the Colorado ad changes. At 5% all $130 stays unallocated. Simulations do not write to disk.

GET /api/saved/{key} checks the saved trace against every output field. GET /api/check/{key} runs fresh inference, with optional limit in percentage points from 0 to 100. GET /review.html downloads a self-contained review of all saved plans. The offline copy has no live inference. CSV agreement checks reproducibility, not hidden grading.

## Performance

See benchmarks/REPORT.md for measurements, reproduction commands, limitations and the source patch for the original baseline. Additional benchmark tools are optional and are separate from the application dependencies. The server caches the current CSV index and up to 32 verified cases. Model initialization for visual comparisons happens on demand. Run batch generation separately from serving the completed snapshot.

## Decision and evaluator revision

decisions.py resolves per-ad contribution terms, distinguishes unknown values from zero and retrieves an experiment dimension with a local TF-IDF model. The dimension index uses descriptions of edit types and no case identifiers. The audit independently reconstructs economic terms, checks settled scores and same-scope alternatives, and verifies structured experiment invariants, test fees and arm figures. A FAIL stops export. REVIEW means that human judgment is still required. The evaluator is not a proof of global optimality or visual correctness.

The performance report predates these decision changes. Use the current batch benchmark to check reproduction against the current output. The old pre-optimization implementation produces different predictions, so its historical comparison applies to the earlier planner only.

## Manual review workflow

Open /?review=1 for the review queue. The original ads panel shows the delivery, copy, button availability and placement terms. Video controls start at the recorded window. Replay repeats that interval and Open original provides full context. GET /api/media/{case_id}/{delivery_id}/{position} restricts downloads to the corresponding catalog attachment. GET /api/review-queue returns the IDs marked REVIEW. Serve this private application only to authorized reviewers. The offline export and code ZIP omit original media. Keep dataset/media available next to code for the live dashboard.

review.py compares catalog fields and actual playback windows, explains benchmark mismatches and distinguishes deferred, unverified and feasible tests. CLIP descriptions are hypotheses from a limited prompt vocabulary. Identical scene labels across competing ads are suppressed. OCR suggestions use words scoring at least 90 and are marked unverified. Inspect the originals before approving visual compliance.
