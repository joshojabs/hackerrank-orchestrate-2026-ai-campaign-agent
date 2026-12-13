import vision, time, os
from pathlib import Path

vision.encode("A white product with blue background")


def usage():
    return {
        p.name: sum(map(int, (p / "stat").read_text().split()[13:15]))
        for p in Path("/proc/self/task").iterdir()
    }


a = usage()
time.sleep(1)
b = usage()
print(
    "Idle CPU seconds",
    sum(v - a[k] for k, v in b.items() if k in a) / os.sysconf("SC_CLK_TCK"),
)
