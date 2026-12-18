# Allocation and creative test corrections

## Results on the 37 published examples

| Measure | Prior instruction agent | Revised instruction agent |
|---|---:|---:|
| Exact amounts, placements and holdback | 27/37 | 37/37 |
| Correct edit or keep decision | 12/37 | 37/37 |
| Required edits found | 7/7 | 7/7 |
| Unrequested edits | 25 | 0 |
| Correct target ad among required edits | 6/7 | 7/7 |
| Exact target and edit label | 0/7 | 6/7 |
| Balanced budgets | 37/37 | 37/37 |

The remaining literal mismatch is “video opening” versus “opening shot”. Both select the 4–7.8 second segment with 29 CTA clicks from 549 starts. The scorer retains the mismatch. The labels do not grade every word or establish a causal effect.

## Implementation

- The instruction model can propose a lead placement. main.allocate applies the same caps, scope limits, remaining cents and booking rules to both the model's ordering and the statistical ordering. Ten proposed reorders reduced projected outcomes and were rejected. evaluator.audit_actions recomputes expected yield using observed counts and spend. Fixed bookings and net value remain subject to deterministic financial priority.
- Explicit requests and prices attached directly to an experiment arm trigger an assessment. A discretionary suggestion requires creative context and a second intent check. A disclaimer about a per-arm fee cannot create a test by itself. The new cost parser also recognizes hyphenated per-arm minimums.
- The creative planner starts with the largest funded placement and looks for relevant playback evidence for video requests. It can identify an existing copy sentence, propose a count change without changing framing, and select a later shot using clicks per starting playback. All proposed changes remain separate from committed spend.

## Verification and limits

The new local model run took 337.19 seconds while other jobs ran. Its action scores were replayed through the final renderer and evaluator with matching model menus, observations and allocations. The earlier evaluator had assumed every lead proposal must be executed. The updated evaluator audits the projected-yield veto. The comparison baseline uses MiniLM and the same financial and creative controls. See evaluation/instruction_quality.json and evaluation/baseline_quality.json for individual results.

The examples were consulted while debugging. These are regression results on known examples. No hidden labels were available. The 500-request CSV is a separate baseline run. It does not measure instruction-model accuracy on the 500 unlabeled requests. Performance assumptions include stable marginal outcomes per dollar up to the stated caps. Creative inference still needs human review.

All 50 tests passed. The regenerated 500-case baseline changed 24 creative recommendations and preserved all allocations. Replaying the traces yielded 400 PASS, 100 REVIEW and no failures.
