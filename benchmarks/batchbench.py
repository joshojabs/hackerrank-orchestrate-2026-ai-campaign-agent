import time, resource, subprocess, collections, sys, json, os
from pathlib import Path
from tempfile import TemporaryDirectory

start = time.perf_counter()
calls = collections.Counter()
elapsed = collections.Counter()
size = collections.Counter()
seen = set()
duplicates = collections.Counter()
original = subprocess.check_output


def track(args, *a, **kw):
    if not isinstance(args, list) or args[0] not in ("tesseract", "ffmpeg"):
        return original(args, *a, **kw)
    key = args[0]
    t = time.perf_counter()
    out = original(args, *a, **kw)
    elapsed[key] += time.perf_counter() - t
    calls[key] += 1
    size[key] += len(out) + len(kw.get("input", b""))
    sig = (tuple(args), hash(kw.get("input", b"")))
    if sig in seen:
        duplicates[key] += 1
    seen.add(sig)
    return out


subprocess.check_output = track
import main

init = time.perf_counter() - start
with TemporaryDirectory() as folder:
    ref = main.OUT
    trace = main.E / "traces.jsonl"
    main.OUT = Path(folder) / "output.csv"
    main.E = Path(folder) / "evaluation"
    main.batch()
    end = time.perf_counter()
    assert main.OUT.read_bytes() == ref.read_bytes()
    assert (main.E / "traces.jsonl").read_bytes() == trace.read_bytes()


def usage(w):
    u = resource.getrusage(w)
    return [round(u.ru_utime + u.ru_stime, 3), u.ru_maxrss]


print(
    json.dumps(
        dict(
            wall=end - start,
            init=init,
            parent_cpu_s_peak_KiB=usage(0),
            children_cpu_s_largest_KiB=usage(-1),
            calls=calls,
            seconds=elapsed,
            pipe_bytes=size,
            duplicates=duplicates,
        )
    )
)
