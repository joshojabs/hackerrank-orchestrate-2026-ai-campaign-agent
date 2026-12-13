"""Replay audit without model inference."""

import json, sys
from pathlib import Path

root = Path(__file__).resolve().parent
sys.path.insert(0, str(root.parent))
from evaluator import evaluate

if __name__ == "__main__":
    failed = False
    for line in (root / "traces.jsonl").read_text().splitlines():
        t = json.loads(line)
        v = evaluate(t)
        print(t["request"]["case_id"], v)
        failed |= v.startswith("FAIL")
    sys.exit(int(failed))
