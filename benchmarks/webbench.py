import subprocess, sys, time, statistics, json, urllib.request, socket, os
from pathlib import Path
from playwright.sync_api import sync_playwright

port = 3099
base = "http://127.0.0.1:" + str(port)


def read(path):
    with urllib.request.urlopen(base + path) as r:
        return r.read()


def stats():
    d = Path("/proc") / str(proc.pid)
    return [
        int((d / "status").read_text().split("VmRSS:")[1].split()[0]),
        int((d / "io").read_text().split("rchar:")[1].split()[0]),
        sum(map(int, (d / "stat").read_text().split()[13:15]))
        / os.sysconf("SC_CLK_TCK"),
    ]


def measure(path, n):
    a = stats()
    times = []
    for _ in range(n):
        start = time.perf_counter()
        body = read(path)
        times.append((time.perf_counter() - start) * 1000)
    b = stats()
    return dict(
        median_ms=round(statistics.median(times), 3),
        bytes=len(body),
        rss_KiB=b[0],
        logical_read_bytes=b[1] - a[1],
        cpu_s=round(b[2] - a[2], 3),
    )


start = time.perf_counter()
proc = subprocess.Popen(
    [
        sys.executable,
        "-m",
        "uvicorn",
        "main:app",
        "--port",
        str(port),
        "--no-access-log",
        "--log-level",
        "error",
        "--app-dir",
        "code",
    ]
)
try:
    for _ in range(600):
        try:
            read("/")
            break
        except OSError:
            if proc.poll() != None:
                raise
            time.sleep(0.025)
    res = dict(start_s=time.perf_counter() - start, start_rss_KiB=stats()[0])
    for name, path, n in [
        ("first", "/api/saved/case_37", 1),
        ("list20", "/api/plans", 20),
        ("saved20", "/api/saved/case_37", 20),
        ("offline", "/review.html", 1),
    ]:
        res[name] = measure(path, n)
    with sync_playwright() as pw:
        b = pw.chromium.launch(
            executable_path="/usr/bin/chromium", args=["--no-sandbox"]
        )
        p = b.new_page()
        queries = []
        p.on(
            "request",
            lambda r: queries.append(r.url) if "/api/saved/" in r.url else None,
        )
        p.goto(base)
        p.wait_for_selector("article")
        queries.clear()
        ses = p.context.new_cdp_session(p)
        ses.send("Performance.enable")

        def metrics():
            return {
                m["name"]: m["value"]
                for m in ses.send("Performance.getMetrics")["metrics"]
            }

        a = metrics()
        p.evaluate(
            """()=>{let el=document.getElementById('search');window.added=0;new MutationObserver(ms=>ms.forEach(m=>window.added+=m.addedNodes.length)).observe(document.getElementById('list'),{childList:true,subtree:true});}"""
        )
        for _ in range(5):
            p.fill("#search", "")
            p.locator("#search").press_sequentially("case_37", delay=25)
            p.wait_for_timeout(300)
            assert p.inner_text("#meta").startswith("case_37 ")
        z = metrics()
        res["browser"] = dict(
            requests=len(queries),
            list_nodes=p.evaluate("window.added"),
            **{
                k: round((z[k] - a[k]) * 1000, 2)
                for k in [
                    "LayoutDuration",
                    "ScriptDuration",
                    "RecalcStyleDuration",
                    "TaskDuration",
                ]
            }
        )
        b.close()
    res["live"] = measure("/api/check/case_37", 1)
    print(json.dumps(res))
finally:
    proc.terminate()
    proc.wait()
