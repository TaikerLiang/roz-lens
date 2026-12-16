import json, os, shutil, subprocess, sys, http.server, threading
from pathlib import Path
import pytest
HERE = Path(__file__).parent; SECRET = "SYNTHETICSECRET"
npm = pytest.mark.skipif(not shutil.which("npm"), reason="npm not installed")


@pytest.fixture
def home(tmp_path):
    (tmp_path / ".npmrc").write_text(f"registry=https://user:{SECRET}@npm.corp.example/path/\n//npm.corp.example/path/:_authToken={SECRET}\n@corp:registry=https://scoped.corp.example/\n")
    (tmp_path / ".config/uv").mkdir(parents=True); (tmp_path / ".config/uv/uv.toml").write_text(f'index-url = "https://user:{SECRET}@pypi.corp.example/simple"\n'); (tmp_path / ".git-credentials").write_text(f"https://u:{SECRET}@x\n"); return tmp_path


def run(home, *a, **env):
    base = {k: v for k, v in os.environ.items() if not k.startswith(("npm_", "PIP_", "UV_", "NPM_"))}
    p = subprocess.run([sys.executable, str(HERE / "preflight.py"), "--out", str(home / "o/p.json"), *a], env={**base, "HOME": str(home), **env}, capture_output=True, text=True); assert p.returncode == 0, p.stderr
    d = json.loads((home / "o/p.json").read_text()); return p.stdout + p.stderr + json.dumps(d), {f"{r['area']}/{r['item']}": r for r in d["rows"]}, d["blockers"]


@npm
def test_never_leaks(home):
    t, r, _ = run(home, PIP_INDEX_URL=f"https://u:{SECRET}@pip.corp.example/simple"); assert SECRET not in t and "corp.example" not in t
    assert "credentials are embedded" in r["registries/npm default"]["detail"] and r["registries/npm scope"]["detail"].startswith("custom") and "registries/python (uv.toml)" in r
    t, *_ = run(home, "--show-hosts"); assert "scoped.corp.example" in t and "pypi.corp.example" in t and SECRET not in t


@npm
def test_weak_tls_and_public_defaults_are_flagged(tmp_path):
    (tmp_path / ".npmrc").write_text("strict-ssl=false\n"); _, r, b = run(tmp_path, GIT_SSL_NO_VERIFY="1", PIP_EXTRA_INDEX_URL="https://pypi.org/simple")
    assert r["registries/npm TLS verification"]["status"] == r["registries/TLS verification"]["status"] == "FAIL" and "registries/npm TLS verification" in b["M1 manual review"]
    assert "confusion" in r["registries/python (PIP_EXTRA_INDEX_URL)"]["detail"] and "PUBLIC" in r["registries/npm default"]["detail"] and "PUBLIC" in r["registries/python"]["detail"]


def test_ai_and_lsp_never_reported_ready(home):
    *_, b = run(home); assert b["AI"] and b["Semantic navigation"] and not any("sandbox" in x or "java" in x for x in b["M1 manual review"])


@npm
def test_package_check_uses_configured_registry_only(tmp_path):
    seen = []
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append(self.path); n = self.path.strip("/").split("/")[-1]
            if n != "vite": self.send_response(404); self.end_headers(); return
            b = json.dumps({"name": "vite", "dist-tags": {"latest": "7.3.0"}, "versions": {"7.3.0": {"name": "vite", "version": "7.3.0", "dist": {"tarball": "http://127.0.0.1/x", "shasum": "0" * 40}}}}).encode(); self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(b)
        def log_message(self, *a): pass
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=s.serve_forever, daemon=True).start(); u = f"http://127.0.0.1:{s.server_port}/"
    (tmp_path / ".npmrc").write_text(f"registry={u}\nfetch-retries=0\n"); run(tmp_path, PIP_INDEX_URL=u, UV_DEFAULT_INDEX=u); assert seen == []      # default run is offline
    _, r, _ = run(tmp_path, "--check-packages", PIP_INDEX_URL=u, UV_DEFAULT_INDEX=u, UV_HTTP_RETRIES="0"); s.shutdown()
    assert r["packages/npm vite@7.3.0"]["status"] == "PASS" and r["packages/npm monaco-editor@0.55.1"]["status"] == "FAIL" and r["packages/pypi pytest==9.2.0"]["status"] == "FAIL" and any("fastapi" in p for p in seen) and not any(p.endswith((".whl", ".tgz")) for p in seen)
