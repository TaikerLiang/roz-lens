#!/usr/bin/env python3
"""M0.1 environment preflight. Standard library only; installs nothing and changes nothing.

  python3 preflight.py [--check-packages] [--show-hosts] [--out results/preflight.json]

Default run makes no network request. --check-packages asks the ALREADY CONFIGURED registries whether the pinned
versions exist (metadata only). Registry hosts are redacted unless --show-hosts. Credentials are never printed."""
import argparse, json, os, platform, re, shutil, subprocess, sys
from pathlib import Path
from urllib.parse import urlsplit

HERE, HOME, LINUX = Path(__file__).resolve().parent, Path.home(), sys.platform.startswith("linux")
PUBLIC = {"registry.npmjs.org", "pypi.org", "files.pythonhosted.org", "repo.maven.apache.org", "repo1.maven.org", "registry.yarnpkg.com"}
ROWS, ARGS = [], None


def add(area, item, status, detail="", gate="info"): ROWS.append(dict(area=area, item=item, status=status, detail=str(detail), gate=gate))


def sh(*argv, timeout=20, env=None, stdin=None):
    """(returncode, stdout, stderr); returncode None when missing or timed out."""
    try: p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, input=stdin, env={**os.environ, "LC_ALL": "C", **(env or {})})
    except (OSError, subprocess.TimeoutExpired): return None, "", ""
    return p.returncode, p.stdout.strip(), p.stderr.strip()


def ver(text): m = re.search(r"(\d+)(?:\.(\d+))?(?:\.(\d+))?", text or ""); return tuple(int(x or 0) for x in m.groups()) if m else None


def tool(name, argv, ok, gate, need):
    rc, o, e = sh(*argv); v = ver(o or e) if rc == 0 else None
    add("tools", name, "PASS" if v and ok(v) else "FAIL" if gate == "M1" else "WARN", (".".join(map(str, v)) if v else "not found") + f" (need {need})", gate); return v


def registry(value):
    """Never returns credentials, path or (by default) the host."""
    u = urlsplit(value.strip().strip("\"'"))
    if not u.hostname: return "unparseable"
    kind = "PUBLIC" if u.hostname in PUBLIC else "custom"; return kind + (f" {u.hostname}" if ARGS.show_hosts else "") + (" over http" if u.scheme == "http" else "") + (" (credentials embedded in URL)" if u.username or u.password else "")


def system():
    rel = {}
    if Path("/etc/os-release").exists(): rel = dict(l.split("=", 1) for l in Path("/etc/os-release").read_text().splitlines() if "=" in l)
    name, v = rel.get("ID", sys.platform).strip('"'), rel.get("VERSION_ID", platform.release()).strip('"')
    add("system", "os", "PASS" if name == "ubuntu" else "WARN", f"{name} {v}, {platform.machine()}, kernel {platform.release()}" + ("" if name == "ubuntu" else " (target is Ubuntu)"))
    add("system", "running_as_root", "WARN" if os.geteuid() == 0 else "PASS", "run as your normal user" if os.geteuid() == 0 else "no")


def tools():
    tool("git", ["git", "--version"], lambda v: v >= (2, 34), "M1", ">= 2.34"); tool("node", ["node", "--version"], lambda v: v >= (22, 12) or (20, 19) <= v < (21,), "M1", "20.19+ or 22.12+"); tool("npm", ["npm", "--version"], bool, "M1", "any")
    best = max((v for v in (ver(sh(p, "--version")[1]) for p in ("python3.12", "python3.13", "python3.14", "python3")) if v), default=None)
    add("tools", "python", "PASS" if best and best >= (3, 12) else "FAIL", f"{'.'.join(map(str, best)) if best else 'not found'} (need 3.12+)", "M1")
    rc, *_ = sh("python3", "-c", "import venv, ensurepip"); add("tools", "python venv", "PASS" if rc == 0 or shutil.which("uv") else "FAIL", "uv present" if shutil.which("uv") else "venv module" if rc == 0 else "needs python3-venv or uv", "M1")
    tool("ripgrep", ["rg", "--version"], bool, "optional", "optional; git grep is enough for M1"); tool("ssh", ["ssh", "-V"], bool, "M1", "OpenSSH")
    add("tools", "ssh agent", "PASS" if os.environ.get("SSH_AUTH_SOCK") else "WARN", "available" if os.environ.get("SSH_AUTH_SOCK") else "none in this shell; passphrase-protected keys will fail in batch mode", "M1")
    found = {}
    for j in filter(None, [os.environ.get("M0_JRE25"), os.environ.get("JAVA_HOME"), *map(str, Path("/usr/lib/jvm").glob("*")), *map(str, HOME.glob(".vscode/extensions/redhat.java-*/jre/*"))]):
        rc, o, e = sh(j + "/bin/java", "-version"); v = ver(e or o) if rc == 0 else None
        if v: found[v[0]] = found.get(v[0], 0) + 1
    rc, o, e = sh("java", "-version"); v = ver(e or o) if rc == 0 else None
    if v: found.setdefault(v[0], 1)
    add("tools", "java", "PASS" if any(k >= 25 for k in found) else "WARN", f"major versions found: {sorted(found) or 'none'} (JDT LS itself needs 25+)", "LSP")


def registries():
    rc, o, _ = sh("npm", "config", "list", "--json")
    cfg = json.loads(o) if rc == 0 and o.startswith("{") else {}
    for k in sorted(k for k in cfg if k == "registry" or k.endswith(":registry")): d = registry(str(cfg[k])); add("registries", "npm default" if k == "registry" else "npm scope", "WARN" if "PUBLIC" in d or "http" in d else "PASS", d + ("; confirm this is approved" if "PUBLIC" in d else ""), "M1")
    if cfg and "registry" not in cfg: add("registries", "npm default", "WARN", "configured, but npm hides it because credentials are embedded in the URL; use an _authToken entry instead", "M1")
    if cfg.get("strict-ssl") is False: add("registries", "npm TLS verification", "FAIL", "strict-ssl is disabled", "M1")
    vals = [(k, os.environ[k]) for k in ("PIP_INDEX_URL", "PIP_EXTRA_INDEX_URL", "UV_INDEX_URL", "UV_DEFAULT_INDEX", "UV_EXTRA_INDEX_URL", "UV_INDEX") if os.environ.get(k)]
    for l in sh(sys.executable, "-m", "pip", "config", "list")[1].splitlines():
        k, _, v = l.partition("=")
        if k.endswith(("index-url", ".index_url")): vals.append((k.split(".")[-1], v))
        if k.endswith("trusted-host"): add("registries", "pip TLS verification", "FAIL", "trusted-host disables verification", "M1")
    for f in (HOME / ".config/uv/uv.toml", Path("/etc/uv/uv.toml")):
        if f.exists(): vals += [("uv.toml", u) for u in re.findall(r'^\s*(?:index-url|url)\s*=\s*"([^"]+)"', f.read_text(), re.M)]
    for k, v in vals:
        for one in v.strip().strip("'\"").split(): d = registry(one.split("=", 1)[-1] if re.match(r"^\w+=http", one) else one); extra = "extra" in k.lower(); add("registries", f"python ({k})", "WARN" if "PUBLIC" in d or " over http" in d or extra else "PASS", d + ("; extra indexes allow dependency confusion" if extra else ""), "M1")
    if not any("extra" not in k.lower() for k, _ in vals): add("registries", "python", "WARN", "no index configured: tools would use PUBLIC PyPI; confirm this is approved", "M1")
    m = HOME / ".m2/settings.xml"; add("registries", "maven mirror", "PASS" if m.exists() and "<mirror>" in m.read_text(errors="replace") else "WARN", "mirror configured" if m.exists() and "<mirror>" in m.read_text(errors="replace") else "none configured", "LSP")
    add("registries", "proxy variables", "INFO", ", ".join(sorted(k for k in os.environ if k.lower() in ("http_proxy", "https_proxy", "no_proxy", "all_proxy"))) or "none")
    add("registries", "custom CA variables", "INFO", ", ".join(sorted(k for k in os.environ if k in ("SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE", "NODE_EXTRA_CA_CERTS", "GIT_SSL_CAINFO"))) or "none")
    if os.environ.get("NODE_TLS_REJECT_UNAUTHORIZED") == "0" or os.environ.get("GIT_SSL_NO_VERIFY"): add("registries", "TLS verification", "FAIL", "disabled by an environment variable", "M1")


def packages():
    if not ARGS.check_packages: add("packages", "pinned versions", "UNKNOWN", "run with --check-packages once the registries are approved", "M1"); return
    pins = {}
    for d in (json.loads((HERE / "ui/package.json").read_text()),): pins.update({**d["dependencies"], **d["devDependencies"]})
    for n, v in pins.items(): rc, o, _ = sh("npm", "view", f"{n}@{v}", "version", timeout=60); add("packages", f"npm {n}@{v}", "PASS" if rc == 0 and v in o else "FAIL", "found" if rc == 0 and v in o else "not available", "M1")
    for l in (HERE / "requirements.txt").read_text().split():
        n, v = l.split("==")
        if shutil.which("uv"): rc, o, _ = sh("uv", "pip", "compile", "--no-deps", "--no-header", "--no-cache", "-", stdin=l, timeout=60); ok = rc == 0 and l in o
        else: rc, o, _ = sh(sys.executable, "-m", "pip", "index", "versions", n, timeout=60); ok = rc == 0 and re.search(rf"(?<![\d.]){re.escape(v)}(?![\d.])", o)
        add("packages", f"pypi {l}", "PASS" if ok else "FAIL", "found" if ok else "not available", "LSP" if n == "pyright" else "M1")


def credentials():
    """Only asks whether a store exists. Never lists, reads or writes an item."""
    found = []
    if LINUX:
        o = sh("busctl", "--user", "--no-pager", "--no-legend", "list")[1]; live = any(l.split() and l.split()[0] == "org.freedesktop.secrets" for l in o.splitlines())
        if live: found.append("Secret Service (GNOME Keyring/KWallet)")
        add("credentials", "Secret Service", "PASS" if live else "WARN", "offered on the session bus; may still be locked" if live else "not offered on this session bus (normal over SSH or headless)", "M1-optional")
        add("credentials", "desktop session", "INFO", "graphical" if os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY") else "none detected")
    elif sys.platform == "darwin": found.append("macOS Keychain") if shutil.which("security") else None
    for n in ("pass", "secret-tool", "systemd-creds", "vault"): add("credentials", n, "INFO", "installed" if shutil.which(n) else "absent")
    add("credentials", "token storage for M1", "PASS" if found else "WARN", found[0] if found else "none: the token must be re-entered at each start and is held in memory only. Plaintext storage is never used.", "M1-optional")
    g = HOME / ".git-credentials"; add("credentials", "plaintext git credentials file", "WARN" if g.exists() else "PASS", "exists (not read); not used by this tool" if g.exists() else "absent")


def rd(p):
    try: return Path(p).read_text().strip()
    except OSError: return None


def sandbox():
    if not LINUX: add("sandbox", "Linux isolation", "UNKNOWN", "not Linux: run on the Ubuntu target", "AI+LSP"); return
    v = rd("/proc/sys/kernel/apparmor_restrict_unprivileged_userns"); add("sandbox", "AppArmor userns restriction", "WARN" if v == "1" else "PASS", {"1": "on: bubblewrap needs an administrator-approved AppArmor profile", "0": "off", None: "not present"}.get(v, v), "AI+LSP")
    lim = [rd("/proc/sys/kernel/unprivileged_userns_clone"), rd("/proc/sys/user/max_user_namespaces")]; add("sandbox", "user namespaces", "FAIL" if "0" in lim else "PASS", f"unprivileged_userns_clone={lim[0]} max_user_namespaces={lim[1]}", "AI+LSP")
    bw = shutil.which("bwrap"); base = [bw or "bwrap", "--unshare-all", "--die-with-parent", "--ro-bind", "/usr", "/usr", "--symlink", "usr/bin", "/bin", "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64", "--proc", "/proc", "--dev", "/dev"]
    rc, _, e = sh(*base, "/usr/bin/true") if bw else (None, "", ""); add("sandbox", "bubblewrap runs", "PASS" if rc == 0 else "FAIL", "yes" if rc == 0 else "not installed" if not bw else "installed but blocked: " + (e.splitlines() or ["unknown"])[0][:100], "AI+LSP")
    cg = Path("/sys/fs/cgroup/cgroup.controllers").exists(); add("sandbox", "cgroup v2", "PASS" if cg else "FAIL", "yes" if cg else "no", "AI+LSP")
    # 256 MB allocation under a 64 MB cap must die; the same command without a cap must succeed
    alloc = [sys.executable, "-c", "b=bytearray(256<<20);print(len(b))"]; run = ["systemd-run", "--user", "--scope", "--quiet"]
    free, capped = sh(*run, *alloc)[0], sh(*run, "-p", "MemoryMax=64M", "-p", "MemorySwapMax=0", *alloc)[0]
    add("sandbox", "memory limit enforced", "PASS" if free == 0 and capped not in (0, None) else "FAIL", "over-limit process killed" if free == 0 and capped not in (0, None) else "systemd user scope unavailable" if free != 0 else "limit NOT enforced", "AI+LSP")
    add("sandbox", "kernel security modules", "INFO", rd("/sys/kernel/security/lsm") or "unreadable")
    d = shutil.which("docker"); g = d and os.access("/var/run/docker.sock", os.W_OK); add("sandbox", "docker (fallback)", "INFO", "absent" if not d else "usable by this user; note that access to the Docker socket is equivalent to root" if g else "installed, not usable by this user")


def main():
    global ARGS
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); a.add_argument("--check-packages", action="store_true"); a.add_argument("--show-hosts", action="store_true"); a.add_argument("--out", default=str(HERE / "results/preflight.json")); ARGS = a.parse_args()
    for f in (system, tools, registries, packages, credentials, sandbox): f()
    for r in ROWS: print(f"{r['status']:<8}{r['area'] + '/' + r['item']:<46}{r['detail']}")
    bad = lambda g: [f"{r['area']}/{r['item']}" for r in ROWS if r["gate"] == g and r["status"] in ("FAIL", "UNKNOWN")]
    gates = {"M1 manual review": bad("M1"), "AI": bad("AI+LSP") + ["isolation suite not run"], "Semantic navigation": bad("AI+LSP") + bad("LSP") + ["isolation suite not run"]}
    print()
    for g, b in gates.items(): print(f"{g}: " + ("no blocking item found; WARN items need your confirmation" if not b else "BLOCKED by " + ", ".join(b)))
    Path(ARGS.out).parent.mkdir(parents=True, exist_ok=True)
    with open(os.open(ARGS.out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f: json.dump(dict(rows=ROWS, blockers=gates), f, indent=1)


if __name__ == "__main__": main()
