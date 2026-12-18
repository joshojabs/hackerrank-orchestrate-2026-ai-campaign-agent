# Campaign agent review

Keep the submitted main branch intact. The instruction model exercises real discretion but loses accuracy against the comparison baseline.

## Published samples

| Measure | MiniLM baseline | Qwen instruction model |
|---|---:|---:|
| Exact allocation and holdback | 37/37 | 27/37 |
| Funded ad and scope set | 37/37 | 29/37 |
| Edit or keep | 33/37 | 12/37 |
| Edits found among seven expected | 4/7 | 7/7 |
| Proposals on cases needing edits | 4/5 | 7/32 |
| Correct ad for edit | 4/7 | 6/7 |
| Correct ad and exact element name | 0/7 | 0/7 |
| Balanced budget | 37/37 | 37/37 |
| Audit failures | 0/37 | 0/37 |
| Degraded cases | 0/37 | 0/37 |

All 37 examples have published answers. These are development results. Hidden accuracy is unknown. Exact allocation includes dollars per ad and scope plus holdback. Creative scoring excludes instructions to keep the measured version. It measures whether to edit, the targeted ad and the literal element label. It cannot assess visual quality or whether two different descriptions convey the same idea. Only seven examples contain edits.

## What the model actually did

Qwen chose extra funnel retrieval 1 times and media retrieval 1 times beyond mandatory checks. It chose the experiment strategy 31 times. This tendency to suggest tests and its choice of lower-yield leads merit review. See planner.Planner.ask for constrained decoding and planner.Planner.choose_lead for the decision that changes allocation order. The policy cannot set prices, break caps or reinstate rejected ads.

Python applies the financial rules in decisions.price and main.plan. evaluator.audit_actions replays the funded order. evaluator.audit_economics recomputes contribution independently. The model-initialization fallback, invalid response handling and mandatory media hold are exercised in test_instruction.py.

## Execution and artifacts

The baseline took 16.38 s and the instruction run took 352.06 s on this workspace. The jobs overlapped and the instruction run also logged and audited cases. Treat these as observed elapsed times only. The instruction run exposed a mutable menu in the trace. The corrected code copies options before removing actions. Replaying all recorded model scores through the corrected planner reproduced every plan and the table reflects that audit.

The committed output.csv and evaluation/traces.jsonl cover all 500 unlabeled requests in baseline mode. That replay yielded 400 PASS, 100 REVIEW and zero failures. The full instruction batch has not been run. Keep those feasibility checks separate from the sample quality results. The README describes reproduction for both modes.
