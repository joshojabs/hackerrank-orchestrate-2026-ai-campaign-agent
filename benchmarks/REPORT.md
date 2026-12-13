# Ledger performance audit
Historical measurements taken before financial and experiment corrections. The original baseline requires the earlier reference predictions. Do not apply the historical patch to the current planner.

Measured in the same Linux workspace under a two-CPU quota. One sequential baseline and one final run, local loopback, fresh Python processes and normal filesystem caches. List and warm detail times are medians of 20 requests. Other values are individual observations. Small differences may be noise. RSS measures resident memory of the parent process. CPU includes user and system time. I/O counters measure logical reads and subprocess payloads, not physical disk throughput.

| Metric | Before | After | Change |
|---|---:|---:|---:|
| Full batch wall seconds | 49.10 | 38.25 | -22.1% |
| Parent and child CPU seconds | 75.20 | 44.17 | -41.3% |
| Parent peak RSS MiB | 389.46 | 411.98 | +5.8% |
| FFmpeg calls | 100.00 | 86.00 | -14.0% |
| Local image pipe traffic MiB | 27.68 | 102.93 | +271.9% |
| Server ready seconds | 3.20 | 1.66 | -48.2% |
| RSS after first saved case MiB | 394.25 | 146.80 | -62.8% |
| First saved case ms | 513.04 | 49.30 | -90.4% |
| Plan list median ms | 45.17 | 1.32 | -97.1% |
| Warm saved case median ms | 1.95 | 1.92 | -2.0% |
| Offline export ms | 515.16 | 486.15 | -5.6% |
| First live check of case 37 ms | 429.51 | 383.53 | -10.7% |
| Logical MiB read across 20 list calls | 53.03 | 0.00 | -100.0% |
| Detail requests | 39.00 | 1.00 | -97.4% |
| Added list nodes | 14,990.00 | 0.00 | -100.0% |
| Layout ms | 381.82 | 10.15 | -97.3% |
| Browser script ms | 167.97 | 5.24 | -96.9% |
| Style recalculation ms | 147.79 | 7.49 | -94.9% |

## Changes in priority order

1. Batch media work. Baseline subprocess timers recorded 18.68 s in FFmpeg and 16.33 s in OCR, with 20 repeated FFmpeg commands. Both paths now reuse a three-entry opening-frame cache. A 12-still PIL probe spent 0.836 CPU seconds encoding PNG and 0.007 encoding lossless PPM. PPM trades increased pipe traffic for less encoding. The first eight-entry prototype reached 435 MiB parent peak RSS, prompting a smaller cache. A one-second idle probe after text encoding consumed 0.61 CPU seconds before disabling ONNX intra-op worker spinning. Afterward it consumed 0.01 CPU seconds. Measure with idle.py. No output or trace changes are accepted by the batch harness.
2. Dashboard memory and I/O. Load CLIP only when the placement note triggers visual comparison. The first visual request now pays initialization cost. This is excluded from the nonvisual live check. Index trace offsets in request order and verify identities on access. Keep 32 evaluated cases and cache the serialized list by file identity, timestamp and length. The first request still scans the files. Offline export reads and verifies every trace again instead of keeping every parsed record in memory.
3. Rendering. Reuse 500 buttons, delay filtering by 120 ms while typing, and skip fetching the active case again. Browser counters cover five rapid search cycles after initial rendering. Each clears the field and types case_37 with 25 ms per key then waits 300 ms. This measures rapid typing, not arbitrary navigation. The debounce adds latency after an isolated keystroke. Chromium performance counters cover layout and scripting, not GPU paint or network transit.

## Reproduce

Run from the repository root after the README setup and a completed batch. Install Playwright and system Chromium at /usr/bin/chromium in the benchmark environment. The web benchmark launches its own server on port 3099. Use an isolated checkout with no concurrent benchmark or batch jobs.

```sh
export PYTHONPATH="$PWD/code"
python code/benchmarks/batchbench.py
python code/benchmarks/webbench.py
python code/benchmarks/idle.py
(cd code && python -m unittest -q)
```

For the original implementation use a disposable copy, apply `patch -p0 < code/benchmarks/baseline.patch` in the copy, and rerun the three scripts. The patch restores source only. The original and final runs use the same dataset, weights and reference output. Batch timing includes scored requests and sample verification, ending before byte comparison. The subprocess probe counts calls, repeated inputs and bytes. Linux /proc counters, resource.getrusage and Chromium CDP supply the remaining measurements. Raw data is in results.json.
