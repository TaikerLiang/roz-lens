import json, os, shutil, socket, subprocess, sys, threading, time
from pathlib import Path
import pytest
from jsonschema import Draft202012Validator
from sandbox import Sandboxed

HERE = Path(__file__).parent; PY = os.path.realpath(sys.executable); PYHOME = str(Path(PY).parents[1])


@pytest.fixture
def box(tmp_path, monkeypatch):
    for k in ("GITLAB_TOKEN", "SSH_AUTH_SOCK", "ANTHROPIC_API_KEY"): monkeypatch.setenv(k, "SYNTHETIC")
    snap, scratch, out = (tmp_path / d for d in ("snap", "scratch", "outside"))
    for d in (snap, scratch, out): d.mkdir()
    (snap / "a.txt").write_text("\n".join(map(str, range(40)))); (out / "secret").write_text("SYNTHETIC-SECRET")
    os.symlink(out / "secret", snap / "link"); shutil.copy(HERE / "mock_agent.py", snap / "agent.py")
    def run(*argv, **k): return Sandboxed([PY, "-S", *map(str, argv)], ro=[PYHOME, snap], rw=[scratch], **k)
    return run, snap, scratch, out


def py(run, code, **k): rc, o, e = run("-c", code, **k).run(); return rc, o.decode().strip(), e.decode()


def test_positive_control(box):
    run, snap, scratch, _ = box
    assert py(run, f"print(open({str(snap/'a.txt')!r}).read(1));open({str(scratch/'w')!r},'w').write('x')")[:2] == (0, "0")


def test_reads_writes_denied(box):
    run, snap, scratch, out = box
    for p in (out / "secret", snap / "link", Path.home() / ".ssh", Path.home() / ".gitconfig", Path.home() / "dev", "/etc/passwd"):
        rc, o, e = py(run, f"import os;p={str(p)!r};print(os.listdir(p) if os.path.isdir(p) else open(p).read())")
        assert rc != 0 and "Operation not permitted" in e and o == "", p
    for p in (snap / "a.txt", snap / "new", out / "x", "/tmp/m0-x"):
        rc, _, e = py(run, f"open({str(p)!r},'w')"); assert rc != 0 and "not permitted" in e, p


def test_network_denied_including_loopback(box, tmp_path):
    run, *_ = box
    s = socket.socket(); s.bind(("127.0.0.1", 0)); s.listen(); port = s.getsockname()[1]
    socket.create_connection(("127.0.0.1", port), 1).close()      # control: reachable outside sandbox
    for code in (f"import socket;socket.create_connection(('127.0.0.1',{port}),2)", "import socket;socket.create_connection(('192.0.2.1',443),2)",
                 "import socket;s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);s.sendto(b'x',('192.0.2.1',53))"):
        rc, _, e = py(run, code); assert rc != 0 and "not permitted" in e


def test_unix_socket_denied(box):
    """Stands in for SSH_AUTH_SOCK / docker.sock: unreachable even when the path is known."""
    run, *_ = box
    import tempfile
    with tempfile.TemporaryDirectory(dir="/tmp") as d, socket.socket(socket.AF_UNIX) as s:
        s.bind(d + "/a"); s.listen()
        with socket.socket(socket.AF_UNIX) as c: c.connect(d + "/a")      # control
        rc, _, e = py(run, f"import socket;socket.socket(socket.AF_UNIX).connect({d + '/a'!r})"); assert rc != 0 and "not permitted" in e


def test_shell_exec_denied(box):
    run, *_ = box
    for b in ("/bin/sh", "/usr/bin/git", "/usr/bin/curl", "/usr/bin/security"):
        rc, _, e = py(run, f"import subprocess;subprocess.run([{b!r}])"); assert rc != 0 and "not permitted" in e


def test_env_is_allowlisted(box):
    run, snap, *_ = box
    _, o, _ = run(snap / "agent.py", "env").run()
    names = set(json.loads(o.splitlines()[1])["names"]); assert not names & {"GITLAB_TOKEN", "SSH_AUTH_SOCK", "ANTHROPIC_API_KEY"}
    assert names <= {"PATH", "HOME", "TMPDIR", "LANG", "LC_CTYPE", "__CF_USER_TEXT_ENCODING", "PWD"}


def alive(pg): return subprocess.run(["pgrep", "-g", str(pg)], capture_output=True).returncode == 0


def test_timeout_and_cancel_kill_whole_tree(box):
    run, snap, *_ = box
    s = run(snap / "agent.py", "slow", timeout=1); t = time.time(); s.run(); assert time.time() - t < 5; time.sleep(.2); assert not alive(s.p.pid)
    s = run(snap / "agent.py", "slow"); s.p.stdout.readline(); time.sleep(.3); assert alive(s.p.pid); s.kill(); s.p.wait(); time.sleep(.2); assert not alive(s.p.pid)


def test_output_bounded(box):
    run, snap, *_ = box
    _, o, _ = run(snap / "agent.py", "flood", max_output=200_000).run(); assert len(o) == 200_000


SCHEMA = Draft202012Validator({"type": "object", "additionalProperties": False, "required": ["type", "path", "start_line", "end_line", "severity", "category", "rationale", "suggestion"],
    "properties": {"type": {"const": "finding"}, "path": {"type": "string"}, "start_line": {"type": "integer", "minimum": 1}, "end_line": {"type": "integer", "minimum": 1},
                   "severity": {"enum": ["critical", "high", "medium", "low", "info"]}, "category": {"type": "string"}, "rationale": {"type": "string"}, "suggestion": {"type": ["string", "null"]}}})


def accept(line, files):
    try: e = json.loads(line)
    except ValueError: return "malformed"
    if e.get("type") != "finding": return "event"
    if not SCHEMA.is_valid(e): return "schema"
    n = files.get(e["path"])            # lookup in pinned tree listing, never the filesystem
    return "ok" if n and e["start_line"] <= e["end_line"] <= n else "evidence"


@pytest.mark.parametrize("mode,want", [("ok", "ok"), ("bad_schema", "schema"), ("bad_evidence", "evidence"), ("escape", "evidence"), ("garbage", "malformed")])
def test_agent_output_is_validated(box, mode, want):
    run, snap, *_ = box
    _, o, _ = run(snap / "agent.py", mode).run(); assert accept(o.splitlines()[1], {"a.txt": 40}) == want


def test_LIMITATION_memory_not_bounded_on_macos(box):
    """Documents a gap: macOS has no cgroup; RLIMIT_AS is not enforceable. Ubuntu needs systemd-run/cgroup v2."""
    run, *_ = box
    rc, o, _ = py(run, "x=bytearray(1<<30);print(len(x))"); assert rc == 0
