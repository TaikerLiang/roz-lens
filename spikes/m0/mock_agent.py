"""Deterministic provider mock. Emits JSONL events; never contacts a model."""
import json, os, subprocess, sys, time
mode = sys.argv[1]
emit = lambda **k: print(json.dumps(k), flush=True)
emit(type="started")
if mode == "slow":
    subprocess.Popen([sys.executable, "-S", "-c", "import time;time.sleep(60)"]); time.sleep(60)
if mode == "flood":
    while True: print("x" * 65536, flush=True)
if mode == "env": emit(type="env", names=sorted(os.environ))
F = dict(path="a.txt", start_line=10, end_line=10, severity="high", category="bug", rationale="r", suggestion=None)
if mode == "ok": emit(type="finding", **F)
if mode == "bad_schema": emit(type="finding", **{**F, "severity": "apocalyptic"})
if mode == "bad_evidence": emit(type="finding", **{**F, "start_line": 9999, "end_line": 9999})
if mode == "escape": emit(type="finding", **{**F, "path": "../../etc/passwd"})
if mode == "garbage": print("not json"); 
emit(type="done")
