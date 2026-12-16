"""Decision 1: git is canonical, Monaco only presents, unverifiable positions are refused."""
import functools, glob, http.server, json, os, random, re, subprocess, threading
from pathlib import Path
import pytest
from anchors import FileMap, Unverified
from gitsafe import git, read_blob
from test_git import dev, DEV_ENV

HERE = Path(__file__).parent
CH = os.environ.get("M0_CHROMIUM") or next(iter(sorted(glob.glob(os.path.expanduser("~/Library/Caches/ms-playwright/chromium_headless_shell-*/*/chrome-headless-shell")) + glob.glob(os.path.expanduser("~/.cache/ms-playwright/chromium_headless_shell-*/*/chrome-headless-shell")))), None)


def repetitive(seed, n=400):
    r = random.Random(seed); pool = ["    }", "", "    {", "    return x;", "    @Override", "    foo();"]
    A = [r.choice(pool) if r.random() < .7 else f"    v{i}();" for i in range(n)]; B = []
    for x in A:
        k = r.random()
        if k < .08: continue
        B.append(x)
        if k > .92: B += [r.choice(pool), r.choice(pool)]
    return "\n".join(A) + "\n", "\n".join(B) + "\n"


J = "".join(f"line {i}\n" for i in range(1, 61))
CASES = {f"repetitive{s}": ("A.java", "A.java", *repetitive(s)) for s in range(10)} | {
    "multiline": ("M.java", "M.java", J, J.replace("line 10\nline 11\nline 12\n", "x\ny\nz\nw\nv\n").replace("line 30\nline 31\nline 32\nline 33\n", "one\n").replace("line 50\n", "line 50\n/* a\n b */\n")),
    "renamed": ("old/Name.java", "new/Other.java", J, J.replace("line 20\n", "changed\n").replace("line 40\n", "")),
    "first_and_last": ("F.java", "F.java", J, "top\n" + J.replace("line 60\n", "")),
    "no_final_newline": ("N.java", "N.java", "a\nb\nc", "a\nB\nc\nd"),
    "added": (None, "Add.java", "", "a\nb\n"), "deleted": ("Del.java", None, "a\nb\n", ""),
    "eol_only_change": ("E.java", "E.java", "a\r\nb\r\nc\n", "a\r\nb\nc\n"),
    "crlf": ("C.java", "C.java", "a\r\nb\r\nc\r\n", "a\r\nB\r\nc\r\n"),
    "unicode": ("測試 檔.java", "測試 檔.java", "// 中文 x\nb\n", "// 中文 x\nB 👩‍💻\n"),
}


def make(tmp, old_p, new_p, a, b):
    r = tmp / "r"; r.mkdir(); dev(r, "init", "-q", "-b", "main"); (r / "keep").write_text("k"); w = lambda p, t: ((r / p).parent.mkdir(parents=True, exist_ok=True), (r / p).write_bytes(t.encode() if isinstance(t, str) else t))
    if old_p: w(old_p, a)
    dev(r, "add", "-A"); dev(r, "commit", "-qm", "1"); base = dev(r, "rev-parse", "HEAD")
    if old_p and old_p != new_p: (r / old_p).unlink()
    if new_p: w(new_p, b)
    dev(r, "add", "-A"); dev(r, "commit", "-qm", "2"); return r, base, dev(r, "rev-parse", "HEAD")


def gitlab_entry(r, base, head, o, n):
    """What GitLab is documented to return: -U3 hunks without the file header. Synthetic, not an observation."""
    raw = git(r, "diff", "-M", base, head, "--", o, n).decode(); i = raw.find("\n@@ ")
    return dict(old_path=o, new_path=n, diff=raw[i + 1:] if i >= 0 else "")


def load(tmp, name):
    o, n, a, b = CASES[name]; r, base, head = make(tmp, o, n, a, b); o, n = o or n, n or o
    m = FileMap(r, base, head, o, n).verify(gitlab_entry(r, base, head, o, n)); return m, a, b, dict(base_sha=base, start_sha=base, head_sha=head)


@pytest.mark.parametrize("name", CASES)
def test_map_reproduces_both_files(tmp_path, name):
    m, a, b, refs = load(tmp_path, name); L = lambda t: t.split("\n")[: -1 if t.endswith("\n") else None] if t else []
    assert [r.text for r in m.rows if r.old] == L(a) and [r.text for r in m.rows if r.new] == L(b)
    for r in m.rows:
        p = m.position(refs, ("new", r.new) if r.new else ("old", r.old))
        assert (p.get("old_line"), p.get("new_line")) == (r.old, r.new) and (p["old_path"], p["new_path"]) == (m.old_path, m.new_path)


def test_multiline_range(tmp_path):
    m, *_, refs = load(tmp_path, "multiline"); dels = [r for r in m.rows if r.kind == "del"]; add = [r for r in m.rows if r.kind == "add"]
    lr = m.position(refs, ("new", add[4].new), ("old", dels[0].old))["line_range"]
    assert (lr["start"]["type"], lr["start"]["old_line"], lr["end"]["type"], lr["end"]["new_line"]) == ("old", 10, "new", 14) and re.fullmatch(r"[0-9a-f]{40}_13_14", lr["end"]["line_code"])
    with pytest.raises(Unverified, match="reversed"): m.position(refs, ("old", dels[0].old), ("new", add[0].new))


def test_fails_closed(tmp_path):
    r, base, head = make(tmp_path, "a.txt", "a.txt", J, J.replace("line 9\n", "nine\n")); refs = dict(base_sha=base, start_sha=base, head_sha=head)
    e = gitlab_entry(r, base, head, "a.txt", "a.txt"); fm = lambda: FileMap(r, base, head, "a.txt", "a.txt")
    with pytest.raises(Unverified, match="not verified"): fm().position(refs, ("new", 9))
    for bad in ({**e, "too_large": True}, {**e, "collapsed": True}, {**e, "diff": ""}, {**e, "new_path": "b"}, {**e, "diff": e["diff"].replace("nine", "ten")}, {**e, "diff": e["diff"].replace("@@ -6", "@@ -7")}):
        m = fm()
        with pytest.raises(Unverified): m.verify(bad)
        with pytest.raises(Unverified): m.position(refs, ("new", 9))
    with pytest.raises(Unverified, match="not part"): fm().verify(e).position(refs, ("new", 999))


@pytest.mark.parametrize("a,b,why", [(b"\x00\x01", b"\x00\x02", "binary"), ("é\n".encode("latin-1"), "è\n".encode("latin-1"), "UTF-8"), (b"a\rb\nc\n", b"a\rb\nd\n", "carriage")])
def test_unsupported_content_is_refused(tmp_path, a, b, why):
    r, base, head = make(tmp_path, "f", "f", a, b)
    with pytest.raises(Unverified, match=why): FileMap(r, base, head, "f", "f")


def test_only_the_adapter_touches_monaco():
    src = {p.name: p.read_text() for p in (HERE / "ui").glob("*.js")}; imp = lambda t: re.findall(r"""(?:from|import)\s*\(?['"](monaco-editor[^'"]*)""", t)
    assert [n for n, t in src.items() if imp(t)] == ["diffAdapter.js"]
    allowed = r"monaco-editor/esm/vs/(editor/editor\.(api|all)\.js|editor/editor\.worker\.js\?worker|basic-languages/\w+/\w+\.contribution\.js)"
    assert all(re.fullmatch(allowed, i) for i in imp(src["diffAdapter.js"])) and "createDiffEditor" not in src["diffAdapter.js"]
    pkg = json.loads((HERE / "ui/package.json").read_text()); assert re.fullmatch(r"\d+\.\d+\.\d+", pkg["dependencies"]["monaco-editor"])
    assert json.loads((HERE / "ui/node_modules/monaco-editor/package.json").read_text())["version"] == pkg["dependencies"]["monaco-editor"]


@pytest.fixture(scope="module")
def page():
    from api import CSP
    from playwright.sync_api import sync_playwright
    if not CH: pytest.skip("no Chromium; set M0_CHROMIUM")
    class H(http.server.SimpleHTTPRequestHandler):
        def end_headers(self): self.send_header("Content-Security-Policy", CSP); super().end_headers()
        def log_message(self, *a): pass
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(H, directory=HERE / "ui/dist")); threading.Thread(target=s.serve_forever, daemon=True).start()
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=CH); pg = b.new_page(viewport={"width": 1400, "height": 800}); pg.errs, pg.urls = [], []
        pg.on("pageerror", lambda e: pg.errs.append(str(e))); pg.on("console", lambda m: m.type == "error" and pg.errs.append(m.text)); pg.on("request", lambda r: pg.urls.append(r.url))
        pg.base = f"http://127.0.0.1:{s.server_port}/"; pg.goto(pg.base); pg.wait_for_timeout(800); yield pg; b.close()
    s.shutdown()


def opened(pg, m, a, b, layout):
    rows = [[r.kind, r.old, r.new] for r in m.rows]; return rows, pg.evaluate("([f,l])=>spike.open(f,l)", [dict(oldText=a, newText=b, rows=rows, language="java"), layout])


def click(pg, ed, line):
    x, y = pg.evaluate("([e,l])=>spike.show(e,l)", [ed, line]); pg.mouse.click(x, y); return pg.evaluate("spike.got()")


@pytest.mark.parametrize("name", CASES)
def test_clicks_map_to_canonical_rows(page, tmp_path, name):
    m, a, b, refs = load(tmp_path, name); pick = random.Random(1).sample(range(len(m.rows)), min(12, len(m.rows)))
    pick += [i for i, r in enumerate(m.rows) if r.kind == "del"][:4]
    want = lambda r: [{"kind": r.kind, "old": r.old, "new": r.new}]
    rows, res = opened(page, m, a, b, "unified"); assert "error" not in res, res
    for i in pick: assert click(page, "unified", i + 1) == want(m.rows[i])      # removed lines included
    rows, res = opened(page, m, a, b, "split"); assert "error" not in res, res
    assert page.evaluate("r=>spike.misaligned(r)", rows) == 0
    for i in pick:
        r = m.rows[i]
        if r.old: assert click(page, "old", r.old) == want(r)
        if r.new: assert click(page, "new", r.new) == want(r)


def test_padding_is_not_an_anchor_and_scroll_is_synced(page, tmp_path):
    m, a, b, _ = load(tmp_path, "multiline"); opened(page, m, a, b, "split"); page.evaluate("spike.show('old',12)")
    x, y = page.evaluate("spike.zone()"); page.mouse.click(x, y); assert page.evaluate("spike.got()") == []
    page.evaluate("spike.show('new',55)"); t = page.evaluate("spike.tops()"); assert t[0] == t[1] > 0


def test_view_refuses_wrong_map(page, tmp_path):
    m, a, b, _ = load(tmp_path, "multiline"); rows = [[r.kind, r.old, r.new] for r in m.rows]
    for bad in (rows[1:], rows[:-1], [*rows[:5], ["add", None, 6], *rows[5:]]): assert "mismatch" in page.evaluate("([f,l])=>spike.open(f,l)", [dict(oldText=a, newText=b, rows=bad, language="java"), "split"])["error"]
    assert "error" in page.evaluate("([f,l])=>spike.open(f,l)", [dict(oldText="a\rb\n", newText="a\rb\n", rows=[["ctx", 1, 1]], language="java"), "split"])


def test_perf_and_hygiene(page, tmp_path, capsys):
    out = {}
    for n in (1000, 10000, 50000):
        a, b = repetitive(n, n); d = tmp_path / str(n); d.mkdir(); r, base, head = make(d, "P.java", "P.java", a, b); m = FileMap(r, base, head, "P.java", "P.java")
        for l in ("split", "unified"): _, res = opened(page, m, a, b, l); out[f"{n}/{l}"] = {**res, "scroll_p95": page.evaluate("spike.scroll(60)")}
    with capsys.disabled(): print("\nPERF public-API view:", json.dumps(out))
    # Monaco rejects pending background work with "Canceled" when a view is disposed; anything else is a failure
    assert [e for e in page.errs if e != "Canceled"] == [] and all(u.startswith((page.base, "data:", "blob:")) for u in page.urls)
