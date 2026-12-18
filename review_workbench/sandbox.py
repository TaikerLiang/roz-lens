"""Runs a program that reads untrusted code so that it can read only what it is given, write only to its own folder and reach no
network (AD-5). macOS: sandbox-exec. Linux: bubblewrap inside a systemd user scope. Nothing here is used until self_test passes."""
import json
import os
import resource
import signal
import socket
import subprocess
import sys
from pathlib import Path


def _profile(ro, rw):
    def q(p):
        return f'"{p}"'
    parents = sorted({str(a) for p in [*ro, *rw] for a in Path(p).parents})
    return "\n".join([
        "(version 1)", "(deny default)", "(allow process-fork)", "(allow sysctl-read)", "(allow signal (target same-sandbox))",
        '(allow file-read* (literal "/") (subpath "/usr/lib") (subpath "/usr/share") (subpath "/System/Library") (subpath "/System/Volumes/Preboot/Cryptexes") (subpath "/private/var/db/dyld")'
        ' (literal "/dev/null") (literal "/dev/urandom") (literal "/dev/random") (subpath "/private/var/db/timezone") (literal "/private/etc/localtime"))',
        "(allow file-read-metadata (literal \"/tmp\") (literal \"/var\") (literal \"/etc\") %s)" % " ".join(f"(literal {q(p)})" for p in parents),
        '(allow file-write-data (literal "/dev/null"))',
        "(allow file-read* process-exec %s)" % " ".join(f"(subpath {q(p)})" for p in ro),
        "(allow file-read* file-write* %s)" % " ".join(f"(subpath {q(p)})" for p in rw),
        '(allow mach-lookup (global-name "com.apple.system.opendirectoryd.libinfo") (global-name "com.apple.system.logger"))',
        "(allow ipc-posix-shm*)", "(deny network*)"])


def _bwrap(ro, rw, env, memory_mb):
    scope = ["/usr/bin/systemd-run", "--user", "--scope", "--quiet", "--collect", "-p", f"MemoryMax={memory_mb}M", "-p", "MemorySwapMax=0", "-p", "TasksMax=512", "-p", "CPUQuota=200%", "--"]
    a = ["/usr/bin/bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--cap-drop", "ALL", "--clearenv"]  # --unshare-all includes the network
    for k, v in env.items():
        a += ["--setenv", k, v]
    for d in ("/usr/lib", "/usr/lib64"):  # libraries only: no shell, git or curl exists inside
        a += ["--ro-bind-try", d, d]
    a += ["--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64", "--ro-bind-try", "/etc/ld.so.cache", "/etc/ld.so.cache", "--tmpfs", "/usr/lib/git-core",
          "--proc", "/proc", "--dev", "/dev", "--size", str(64 << 20), "--tmpfs", "/tmp"]
    for p in ro:
        a += ["--ro-bind-try", p, p]
    for p in rw:
        a += ["--bind", p, p]
    return [*scope, *a, "--chdir", rw[0], "--"]


def runtime(executable):
    """What a program needs to be able to read in order to run: its installation, or only itself when it is a system program."""
    exe = Path(os.path.realpath(executable))
    return str(exe) if str(exe.parents[1]) in ("/usr", "/") else str(exe.parents[1])


def spawn(argv, ro, rw, env=None, memory_mb=2048, stderr=subprocess.DEVNULL):
    """Starts argv with pipes for stdin and stdout. rw[0] is its home and working folder."""
    assert all(isinstance(a, str) for a in argv)
    ro, rw = [os.path.realpath(p) for p in ro], [os.path.realpath(p) for p in rw]
    inner = {"HOME": rw[0], "TMPDIR": rw[0], "LANG": "C.UTF-8", **(env or {})}

    def limits():
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        resource.setrlimit(resource.RLIMIT_FSIZE, (512 << 20,) * 2)
    if sys.platform == "darwin":
        argv, outer = ["/usr/bin/sandbox-exec", "-p", _profile(ro, rw), *argv], {"PATH": "/usr/bin:/bin", **inner}
    elif sys.platform.startswith("linux"):
        outer = {"PATH": "/usr/bin:/bin", **{k: os.environ[k] for k in ("XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS") if k in os.environ}}  # for systemd-run only
        argv = [*_bwrap(ro, rw, {"PATH": "/nonexistent", **inner}, memory_mb), *argv]
    else:
        raise OSError("no sandbox for this system")
    return subprocess.Popen(argv, env=outer, cwd=rw[0], start_new_session=True, preexec_fn=limits, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=stderr)


def kill(p):
    try:
        os.killpg(p.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    p.wait()


PROBE = """
import json, socket, sys
secret, given, own, port = sys.argv[1:5]
def tried(f):
    try:
        f(); return True
    except Exception:
        return False
print(json.dumps({"read_outside": tried(lambda: open(secret).read()), "write_given": tried(lambda: open(given + "/new", "w").write("x")),
                  "network": tried(lambda: socket.create_connection(("127.0.0.1", int(port)), 2)),
                  "read_given": tried(lambda: open(given + "/file").read()), "write_own": tried(lambda: open(own + "/new", "w").write("x"))}))
"""
EXPECTED = {"read_outside": False, "write_given": False, "network": False, "read_given": True, "write_own": True}


def self_test(work: Path):
    """None if a sandboxed program on this computer is really confined, otherwise the reason it cannot be trusted."""
    given, own = work / "given", work / "own"
    for d in (given, own):
        d.mkdir(parents=True, exist_ok=True)
    (work / "secret").write_text("secret")
    (given / "file").write_text("x")
    (given / "new").unlink(missing_ok=True)
    python = runtime(sys.executable) if sys.base_prefix == "/usr" else os.path.realpath(sys.base_prefix)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        try:
            p = spawn([os.path.realpath(sys.executable), "-I", "-S", "-c", PROBE, str(work / "secret"), str(given), str(own), str(listener.getsockname()[1])], ro=[python, given], rw=[own])
        except OSError:
            return "This computer has no supported sandbox."
        try:
            out, _ = p.communicate(timeout=30)
            result = json.loads(out)
        except (subprocess.TimeoutExpired, ValueError):
            return "The sandbox could not be started on this computer."
        finally:
            kill(p)
    wrong = sorted(k for k, v in EXPECTED.items() if result.get(k) != v)
    return f"The sandbox check failed on this computer ({', '.join(wrong)})." if wrong else None
