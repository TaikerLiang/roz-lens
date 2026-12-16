"""Isolation gate for AI and semantic navigation on Ubuntu. Every denial has a positive control."""
import json, os, shutil, socket, subprocess, sys, tempfile, time, uuid
from pathlib import Path
import pytest
from sandbox_linux import LinuxSandboxed, bwrap_argv

linux = pytest.mark.skipif(not (sys.platform.startswith("linux") and shutil.which("bwrap") and shutil.which("systemd-run")), reason="needs Ubuntu with bubblewrap and systemd")
M0 = Path(__file__).resolve().parent.parent / "m0"; PY = os.path.realpath(sys.executable)
PYRO = [PY, str(Path(PY).parents[1] / "lib")] if not PY.startswith("/usr/bin/") else [PY]


def test_argv_shape(tmp_path):
    """Runs anywhere: static properties of the command line, not proof of isolation."""
    a = bwrap_argv([tmp_path], [tmp_path], {"A": "b"}, tmp_path); src = [a[i + 1] for i, x in enumerate(a) if x in ("--ro-bind", "--ro-bind-try", "--bind")]
    assert {"--unshare-all", "--clearenv", "--die-with-parent", "--new-session"} <= set(a) and "--share-net" not in a
    assert not {"/", "/usr", "/usr/bin", "/bin", "/etc", "/home", "/run", "/var", str(Path.home())} & set(src)


@pytest.fixture
def box(tmp_path, monkeypatch):
    for k in ("GITLAB_TOKEN", "SSH_AUTH_SOCK", "ANTHROPIC_API_KEY"): monkeypatch.setenv(k, "SYNTHETIC")
    snap, scratch, out = (tmp_path / d for d in ("snap", "scratch", "outside")); [d.mkdir() for d in (snap, scratch, out)]
    (snap / "a.txt").write_text("0123"); (out / "secret").write_text("SYNTHETIC-SECRET"); os.symlink(out / "secret", snap / "link"); shutil.copy(M0 / "mock_agent.py", snap / "agent.py")
    return (lambda *argv, **k: LinuxSandboxed([PY, *map(str, argv)], ro=[*PYRO, snap], rw=[scratch], **k)), snap, scratch, out


def py(run, code, **k): rc, o, e = run("-c", code, **k).run(); return rc, o.decode().strip(), e.decode()


@linux
def test_positive_control(box):
    run, snap, scratch, _ = box; assert py(run, f"print(open({str(snap / 'a.txt')!r}).read(1));open({str(scratch / 'w')!r},'w').write('x')")[:2] == (0, "0") and (scratch / "w").exists()


@linux
def test_reads_and_writes_denied(box):
    run, snap, _, out = box
    for p in (out / "secret", snap / "link", Path.home() / ".ssh", Path.home() / ".config", Path.home(), "/etc/passwd", "/run/user", "/var"):
        rc, o, e = py(run, f"import os;p={str(p)!r};print(os.listdir(p) if os.path.isdir(p) else open(p).read())"); assert "SYNTHETIC-SECRET" not in o and (rc != 0 and ("FileNotFoundError" in e or "PermissionError" in e) or p == Path.home() and ".ssh" not in o), p
    for p in (snap / "a.txt", snap / "new", "/usr/lib/x"): rc, _, e = py(run, f"open({str(p)!r},'w')"); assert rc != 0 and ("Read-only" in e or "Permission" in e), p
    py(run, f"import os;os.makedirs({str(out)!r},exist_ok=True);open({str(out / 'x')!r},'w')"); assert not (out / "x").exists()


@linux
def test_network_and_unix_sockets_denied(box):
    run, *_ = box
    with socket.socket() as s, tempfile.TemporaryDirectory() as d, socket.socket(socket.AF_UNIX) as u:
        s.bind(("127.0.0.1", 0)); s.listen(); port = s.getsockname()[1]; socket.create_connection(("127.0.0.1", port), 1).close()
        u.bind(d + "/a"); u.listen(); c = socket.socket(socket.AF_UNIX); c.connect(d + "/a"); c.close()
        for code in (f"socket.create_connection(('127.0.0.1',{port}),2)", "socket.create_connection(('192.0.2.1',443),2)", "socket.socket(socket.AF_INET,socket.SOCK_DGRAM).sendto(b'x',('192.0.2.1',53))", f"socket.socket(socket.AF_UNIX).connect({d + '/a'!r})"):
            rc, _, e = py(run, "import socket;" + code); assert rc != 0 and "Error" in e, code


@linux
def test_no_shell_or_tools(box):
    run, *_ = box
    for b in ("/bin/sh", "/usr/bin/git", "/usr/bin/curl", "/usr/lib/git-core/git", "/usr/bin/bwrap"): rc, _, e = py(run, f"import subprocess;subprocess.run([{b!r}])"); assert rc != 0 and "FileNotFoundError" in e, b


@linux
def test_environment_and_processes_hidden(box):
    run, snap, *_ = box; _, o, _ = run(snap / "agent.py", "env").run(); names = set(json.loads(o.splitlines()[1])["names"]); assert names <= {"PATH", "HOME", "TMPDIR", "LANG", "PWD", "LC_CTYPE"}
    rc, o, _ = py(run, "import os;print(max(int(p) for p in os.listdir('/proc') if p.isdigit()))"); assert rc == 0 and int(o) < 20


@linux
def test_memory_limit(box):
    run, *_ = box; code = "b=bytearray(512<<20);print(len(b))"; assert py(run, code, memory_mb=1024)[0] == 0 and py(run, code, memory_mb=128)[0] != 0


@linux
def test_process_limit(box):
    run, *_ = box; rc, o, _ = py(run, "import threading,time\nn=0\ntry:\n  for _ in range(2000): threading.Thread(target=time.sleep,args=(5,),daemon=True).start(); n+=1\nexcept RuntimeError: pass\nprint(n,flush=True)\nimport os;os._exit(0)", timeout=30); assert 0 < int(o) < 600


@linux
def test_timeout_cancel_and_output_cap(box):
    run, snap, *_ = box; tag = uuid.uuid4().hex; gone = lambda: subprocess.run(["pgrep", "-f", tag], capture_output=True).returncode == 1
    code = f"import subprocess,sys,time\nsubprocess.Popen([sys.executable,'-c','import time;time.sleep(60) #{tag}'])\nprint('up',flush=True);time.sleep(60) #{tag}"
    t = time.time(); run("-c", code, timeout=2).run(); assert time.time() - t < 10; time.sleep(.5); assert gone()
    s = run("-c", code); s.p.stdout.readline(); assert not gone(); s.kill(); s.p.wait(); time.sleep(.5); assert gone()
    assert len(run(snap / "agent.py", "flood", max_output=200_000).run()[1]) == 200_000
