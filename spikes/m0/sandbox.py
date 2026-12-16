"""Spike T0.5/T0.6/T0.8: subprocess isolation on THIS macOS host (sandbox-exec, deprecated by Apple).
The target is Ubuntu; a bubblewrap equivalent must be verified there before enabling any provider."""
import os, resource, shutil, signal, subprocess, tempfile, threading, time
from pathlib import Path


def profile(ro, rw):
    q = lambda p: '"%s"' % os.path.realpath(p)
    parents = sorted({str(a) for p in [*ro, *rw] for a in Path(os.path.realpath(p)).parents})
    return "\n".join([
        "(version 1)", "(deny default)", "(allow process-fork)", "(allow sysctl-read)", "(allow signal (target same-sandbox))",
        '(allow file-read* (literal "/") (subpath "/usr/lib") (subpath "/usr/share") (subpath "/System/Library") (subpath "/System/Volumes/Preboot/Cryptexes") (subpath "/private/var/db/dyld") (literal "/dev/null") (literal "/dev/urandom") (literal "/dev/random") (subpath "/private/var/db/timezone") (literal "/private/etc/localtime"))',
        '(allow file-read-metadata (literal "/tmp") (literal "/var") (literal "/etc") %s)' % " ".join('(literal "%s")' % p for p in parents),
        '(allow file-write-data (literal "/dev/null"))',
        "(allow file-read* process-exec %s)" % " ".join(f"(subpath {q(p)})" for p in ro),
        "(allow file-read* file-write* %s)" % " ".join(f"(subpath {q(p)})" for p in rw),
        '(allow mach-lookup (global-name "com.apple.system.opendirectoryd.libinfo") (global-name "com.apple.system.logger"))',
        "(allow ipc-posix-shm*)", "(deny network*)"])


class Sandboxed:
    def __init__(self, argv, ro, rw, env=None, cwd=None, timeout=60, max_output=1 << 20, **popen):
        assert all(isinstance(a, str) for a in argv)
        clean = {"PATH": "/usr/bin:/bin", "HOME": str(rw[0]), "TMPDIR": str(rw[0]), "LANG": "C.UTF-8", **(env or {})}
        def limits():
            resource.setrlimit(resource.RLIMIT_CORE, (0, 0)); resource.setrlimit(resource.RLIMIT_FSIZE, (512 << 20,) * 2)
            resource.setrlimit(resource.RLIMIT_CPU, (timeout * 4,) * 2)
        self.p = subprocess.Popen(["/usr/bin/sandbox-exec", "-p", profile(ro, rw), *argv], env=clean, cwd=cwd or rw[0],
                                  start_new_session=True, preexec_fn=limits, stdin=popen.get("stdin", subprocess.DEVNULL),
                                  stdout=subprocess.PIPE, stderr=popen.get("stderr", subprocess.PIPE))
        self.timeout, self.max_output = timeout, max_output

    def kill(self):
        try: os.killpg(self.p.pid, signal.SIGKILL)
        except ProcessLookupError: pass

    def run(self):
        t = threading.Timer(self.timeout, self.kill); t.start(); out = b""
        try:
            while chunk := self.p.stdout.read1(65536):
                out += chunk
                if len(out) > self.max_output: self.kill(); break
            err = self.p.stderr.read(65536) if self.p.stderr else b""
            return self.p.wait(), out[: self.max_output], err
        finally: t.cancel(); self.kill()
