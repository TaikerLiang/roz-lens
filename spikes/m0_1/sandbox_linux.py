"""Ubuntu counterpart of m0/sandbox.py: bubblewrap for isolation, a systemd user scope for memory/CPU/process limits.
NOT YET EXECUTED ANYWHERE. Nothing may rely on it until test_sandbox_linux.py passes on the target."""
import os, resource, subprocess
from pathlib import Path
from sandbox import Sandboxed


def bwrap_argv(ro, rw, env, cwd):
    a = ["/usr/bin/bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--cap-drop", "ALL", "--clearenv"]     # --unshare-all includes the network
    for k, v in env.items(): a += ["--setenv", k, v]
    # libraries only: /usr/bin is never mounted, so no shell, git or curl exists inside
    for d in ("/usr/lib", "/usr/lib64"): a += ["--ro-bind-try", d, d]
    a += ["--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64", "--ro-bind-try", "/etc/ld.so.cache", "/etc/ld.so.cache", "--tmpfs", "/usr/lib/git-core", "--proc", "/proc", "--dev", "/dev", "--size", str(64 << 20), "--tmpfs", "/tmp"]
    for p in map(os.path.realpath, map(str, ro)): a += ["--ro-bind-try", p, p]
    for p in map(os.path.realpath, map(str, rw)): a += ["--bind", p, p]
    return a + ["--chdir", os.path.realpath(str(cwd)), "--"]


class LinuxSandboxed(Sandboxed):
    """Same interface as M0's Sandboxed (run/kill inherited)."""
    def __init__(self, argv, ro, rw, env=None, cwd=None, timeout=60, max_output=1 << 20, memory_mb=2048, **popen):
        assert all(isinstance(a, str) for a in argv)
        home = os.path.realpath(str(rw[0])); inner = {"PATH": "/nonexistent", "HOME": home, "TMPDIR": home, "LANG": "C.UTF-8", **(env or {})}
        scope = ["/usr/bin/systemd-run", "--user", "--scope", "--quiet", "--collect", "-p", f"MemoryMax={memory_mb}M", "-p", "MemorySwapMax=0", "-p", "TasksMax=512", "-p", "CPUQuota=200%", "--"]
        outer = {k: os.environ[k] for k in ("XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS") if k in os.environ}      # needed by systemd-run only; --clearenv hides them
        def limits():
            resource.setrlimit(resource.RLIMIT_CORE, (0, 0)); resource.setrlimit(resource.RLIMIT_FSIZE, (512 << 20,) * 2)
        self.p = subprocess.Popen([*scope, *bwrap_argv(ro, rw, inner, cwd or rw[0]), *argv], env={"PATH": "/usr/bin:/bin", **outer}, start_new_session=True, preexec_fn=limits,
                                  stdin=popen.get("stdin", subprocess.DEVNULL), stdout=subprocess.PIPE, stderr=popen.get("stderr", subprocess.PIPE))
        self.timeout, self.max_output = timeout, max_output
