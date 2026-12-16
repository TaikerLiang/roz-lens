"""Spike T0.4. Needs ui/dist (vite build) and a Chromium at $M0_CHROMIUM."""
import functools, glob, http.server, json, os, random, subprocess, threading
from pathlib import Path
import pytest
from playwright.sync_api import sync_playwright
from api import CSP
from gitsafe import git, lines

HERE = Path(__file__).parent
CH = os.environ.get("M0_CHROMIUM") or next(iter(glob.glob(os.path.expanduser("~/Library/Caches/ms-playwright/chromium_headless_shell-1228/*/chrome-headless-shell"))), "")


class H(http.server.SimpleHTTPRequestHandler):
    def end_headers(self): self.send_header("Content-Security-Policy", CSP); super().end_headers()
    def log_message(self, *a): pass


@pytest.fixture(scope="module")
def page():
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(H, directory=HERE / "ui/dist"))
    threading.Thread(target=s.serve_forever, daemon=True).start()
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=CH, args=["--enable-precise-memory-info", "--js-flags=--expose-gc"])
        pg = b.new_page(viewport={"width": 1600, "height": 900}); pg.urls, pg.errs = [], []
        pg.on("request", lambda r: pg.urls.append(r.url)); pg.on("console", lambda m: m.type == "error" and pg.errs.append(m.text)); pg.on("pageerror", lambda e: pg.errs.append(str(e)))
        pg.base = f"http://127.0.0.1:{s.server_port}/"; pg.goto(pg.base); pg.wait_for_timeout(1000); assert pg.evaluate("!!window.spike"); print("\nChromium", b.version)
        yield pg; b.close()
    s.shutdown()


def op(pg, id, a, b, lang="java", **o): return pg.evaluate("([i,a,b,l,o])=>spike.open(i,a,b,l,o)", [id, a, b, lang, o])


def edit(n, seed, rate=0.02):
    r = random.Random(seed); A = [f"    int v{i} = compute({r.randrange(50)}); // {r.choice(['a','b'])}" for i in range(n)]; B = []
    for x in A:
        k = r.random()
        if k < rate: continue
        if k < 2 * rate: B.append(x + " changed"); continue
        B.append(x)
        if k > 1 - rate: B.append(r.choice(["    }", "", "    inserted();"]))
    return A, B


def canonical(tmp, A, B):
    (tmp / "a").write_text("\n".join(A) + "\n"); (tmp / "b").write_text("\n".join(B) + "\n")
    r = subprocess.run(["git", "diff", "--no-index", "-U3", "a", "b"], cwd=tmp, capture_output=True, text=True)
    ls = lines(r.stdout); return {x.old for x in ls if x.kind == "del"}, {x.new for x in ls if x.kind == "add"}


def sets(ch):
    rng = lambda s, e: range(s, e + 1) if e else ()
    return {i for c in ch for i in rng(c["originalStartLineNumber"], c["originalEndLineNumber"])}, {i for c in ch for i in rng(c["modifiedStartLineNumber"], c["modifiedEndLineNumber"])}


def repetitive(n, seed):
    """Java-like text with many identical lines, where diff algorithms legitimately disagree."""
    r = random.Random(seed); pool = ["    }", "", "    {", "    return x;", "    @Override", "    foo();"]
    A = [r.choice(pool) if r.random() < .7 else f"    v{i}();" for i in range(n)]; B = []
    for x in A:
        k = r.random()
        if k < .08: continue
        B.append(x)
        if k > .92: B += [r.choice(pool), r.choice(pool)]
    return A, B


@pytest.mark.parametrize("gen", [lambda s: edit(400, s, .06), lambda s: repetitive(400, s)], ids=["unique", "repetitive"])
def test_monaco_diff_vs_git(page, tmp_path, capsys, gen):
    differs = 0
    for s in range(20):
        A, B = gen(s); r = op(page, f"g{gen(0)[0][0]}{s}", "\n".join(A) + "\n", "\n".join(B) + "\n"); assert r["changes"]
        c = canonical(tmp_path, A, B); assert c[0] and c[1]
        differs += sets(page.evaluate("spike.changes()")) != c
    with capsys.disabled(): print(f"\nMonaco changed-line set != git for {differs}/20 files")


def hunks(ls):
    """[oldStart, oldCount, newStart, newCount] per change run, from the single canonical patch."""
    out, o, n, cur = [], 1, 1, None
    for x in ls:
        if x.kind == "ctx": o, n, cur = x.old + 1, x.new + 1, None; continue
        if cur is None: out.append(cur := [x.old or o, 0, x.new or n, 0])
        if x.kind == "del": cur[1] += 1; o = x.old + 1; cur[0] = o - cur[1]
        else: cur[3] += 1; n = x.new + 1; cur[2] = n - cur[3]
    return out


def test_git_hunks_can_drive_monaco(page, tmp_path):
    """Feeding the canonical patch through an (internal) service override makes Monaco agree with git.
    The override only applies when Monaco's standalone services initialise, so it must be passed to the FIRST editor: use a fresh page."""
    page.reload(); page.wait_for_timeout(1000)
    for s in range(20):
        A, B = repetitive(400, s); want = canonical(tmp_path, A, B)
        # full context => one hunk, so the cursor arithmetic above is always anchored
        ls = lines(subprocess.run(["git", "diff", "--no-index", "-U100000", "a", "b"], cwd=tmp_path, capture_output=True, text=True).stdout)
        full = {x.old for x in ls if x.kind == "del"}, {x.new for x in ls if x.kind == "add"}
        got = sets(page.evaluate("([i,a,b,h])=>spike.openGit(i,a,b,h)", [f"git{s}", "\n".join(A) + "\n", "\n".join(B) + "\n", hunks(ls)]))
        assert got == full, s
        if full != want: page.ctx_dep = getattr(page, "ctx_dep", 0) + 1
    page.reload(); page.wait_for_timeout(1000)
    print("git itself differs between -U3 and full context for", getattr(page, "ctx_dep", 0), "/20")


def click(page, sel, nth=0):
    bb = page.locator(sel).nth(nth).bounding_box(); page.mouse.click(bb["x"] + bb["width"] / 2, bb["y"] + 8); return page.evaluate("spike.clicks()")


def test_gutter_and_modes(page, capsys):
    A = [f"l{i}" for i in range(1, 31)]; B = A[:4] + ["new5"] + A[4:9] + A[12:]
    op(page, "gut", "\n".join(A), "\n".join(B)); out = {}
    for side, cls in (("old", ".original"), ("new", ".modified")):
        page.evaluate("s=>spike.reveal(s,1)", side); out[side] = click(page, f"#ed .editor{cls} .line-numbers", 2)[0]
        assert out[side]["side"] == side and out[side]["line"]
    page.evaluate("spike.opts({renderSideBySide:false})"); page.wait_for_timeout(400)
    assert page.locator("#ed .monaco-diff-editor.side-by-side").count() == 0
    out["unified_deleted"] = click(page, ".modified .inline-deleted-margin-view-zone")
    page.evaluate("spike.opts({renderSideBySide:true,hideUnchangedRegions:{enabled:true}})")
    with capsys.disabled(): print("\nGUTTER", json.dumps(out))


def test_untrusted_source_is_inert(page):
    op(page, "xss", "a", "<img src=http://evil.example/x onerror=window.PWN=1><script>window.PWN=1</script>\nhttp://evil.example/‮")
    page.wait_for_timeout(300); assert page.evaluate("window.PWN") is None


def test_tab_state_restore(page):
    A, B = edit(3000, 1); t = ["\n".join(A), "\n".join(B)]
    op(page, "t1", *t); page.evaluate("spike.reveal('new',2000)"); page.wait_for_timeout(300); top = page.evaluate("spike.top()"); st = page.evaluate("spike.save()")
    op(page, "t2", "x", "y"); op(page, "t1", *t); page.evaluate("s=>spike.restore(s)", st); page.wait_for_timeout(300)
    assert top > 1000 and abs(page.evaluate("spike.top()") - top) < 25


def test_perf(page, capsys):
    res = {}; heap = "(gc&&gc(),Math.round(performance.memory.usedJSHeapSize/1e6))"; res["heap_before_mb"] = page.evaluate(heap)
    for n in (1000, 10000, 50000):
        A, B = edit(n, n); r = op(page, f"p{n}", "\n".join(A), "\n".join(B)); assert r["changes"]; res[n] = {**r, "scroll": page.evaluate("spike.scroll(60)"), "heap_mb": page.evaluate(heap)}
        page.evaluate("spike.opts({renderSideBySide:false})"); page.wait_for_timeout(300); res[n]["unified_scroll"] = page.evaluate("spike.scroll(60)")
    page.evaluate("spike.disposeAll()"); page.wait_for_timeout(300); res["heap_after_dispose_mb"] = page.evaluate(heap)
    with capsys.disabled(): print("\nPERF UI", json.dumps(res))


def test_no_external_requests_or_csp_errors(page):
    assert not [u for u in page.urls if not u.startswith((page.base, "data:", "blob:" + page.base))]
    assert page.errs == []
