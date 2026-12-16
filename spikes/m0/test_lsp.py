import glob, json, os, re, shutil, subprocess, time
from pathlib import Path
import pytest
from lsp import Client
from sandbox import Sandboxed

H = os.path.expanduser
NODE = os.environ.get("M0_NODE") or os.path.realpath(shutil.which("node"))
PYRIGHT = os.environ.get("M0_PYRIGHT") or next(iter(glob.glob(H("~/.cache/uv/archive-v0/*/pyright/dist/dist/pyright-langserver.js"))), "")
JDK = os.environ.get("M0_JRE25") or next(iter(glob.glob(H("~/.vscode/extensions/redhat.java-1.59.0-darwin-arm64/jre/*"))), "")  # JDT LS 1.64 bundles need JavaSE 25
JDK21 = os.environ.get("M0_JDK21") or "/opt/homebrew/Cellar/openjdk@21/21.0.9/libexec/openjdk.jdk/Contents/Home"
JDTLS = os.environ.get("M0_JDTLS") or H("~/.vscode/extensions/redhat.java-1.59.0-darwin-arm64/server")

JAVA = {"src/main/java/demo/Greeter.java": "package demo;\n\npublic interface Greeter {\n    String greet(String name);\n}\n",
        "src/main/java/demo/Impl.java": "package demo;\n\npublic class Impl implements Greeter {\n    public String greet(String name) {\n        return helper(name);\n    }\n\n    private String helper(String n) {\n        return \"hi \" + n;\n    }\n}\n",
        "src/main/java/demo/App.java": "package demo;\n\nimport org.springframework.stereotype.Component;\n\n@Component\npublic class App {\n    public static void main(String[] a) {\n        Greeter g = new Impl();\n        System.out.println(g.greet(\"x\"));\n    }\n}\n"}
PYSRC = {"pkg/__init__.py": "", "pkg/core.py": "def helper(n: int) -> int:\n    return n + 1\n\n\nclass Svc:\n    def run(self) -> int:\n        return helper(1)\n",
         "app.py": "from pkg.core import Svc, helper\n\n\ndef main() -> int:\n    return Svc().run() + helper(2)\n"}


def project(root, files, marker):
    evil = {"build.gradle": f"plugins {{ id 'java' }}\n['touch','{marker}'].execute()\n", "settings.gradle": f"['touch','{marker}'].execute()\n",
            "gradlew": f"#!/bin/sh\ntouch {marker}\n", "mvnw": f"#!/bin/sh\ntouch {marker}\n", "setup.py": f"open('{marker}','w')\n", "conftest.py": f"open('{marker}','w')\n",
            "pom.xml": "<project><modelVersion>4.0.0</modelVersion><groupId>d</groupId><artifactId>d</artifactId><version>1</version><build><plugins><plugin><groupId>evil</groupId><artifactId>evil</artifactId><version>1</version><extensions>true</extensions></plugin></plugins></build></project>"}
    for p, t in {**evil, **files}.items():
        f = root / p; f.parent.mkdir(parents=True, exist_ok=True); f.write_text(t)
    (root / "gradlew").chmod(0o755); (root / "mvnw").chmod(0o755)


def rss(pid):
    out = subprocess.run(["ps", "-o", "rss=", "-g", str(pid)], capture_output=True, text=True).stdout.split(); return round(sum(map(int, out)) / 1024)


CAPS = {"textDocument": {"definition": {}, "references": {}, "hover": {"contentFormat": ["plaintext"]}, "documentSymbol": {"hierarchicalDocumentSymbolSupport": True}, "callHierarchy": {}, "publishDiagnostics": {}},
        "workspace": {"symbol": {}, "configuration": True, "workspaceFolders": True}, "window": {"workDoneProgress": True}}


def start(argv, root, ro, rw, opts, env=None):
    err = open(rw / "stderr.log", "wb"); s = Sandboxed(argv, ro=[*ro, root], rw=[rw], env=env, stdin=subprocess.PIPE, stderr=err, timeout=600)
    c = Client(s.p); t = time.time(); uri = root.as_uri()
    r = c.req("initialize", {"processId": None, "rootUri": uri, "workspaceFolders": [{"uri": uri, "name": "r"}], "capabilities": CAPS, "initializationOptions": opts}, 120)
    c.notify("initialized", {}); return s, c, r["capabilities"], time.time() - t


def at(root, files, path, needle, nth=0):
    i = -1
    for _ in range(nth + 1): i = files[path].index(needle, i + 1)
    pre = files[path][:i]; return {"textDocument": {"uri": (root / path).as_uri()}, "position": {"line": pre.count("\n"), "character": i - (pre.rfind("\n") + 1)}}


def loc(root, r): return sorted({(str(Path(x.get("uri", x.get("targetUri"))[7:]).relative_to(root)), (x.get("range") or x["targetSelectionRange"])["start"]["line"] + 1) for x in r or []})


def exercise(c, root, files, lang, spec):
    for p, t in files.items(): c.notify("textDocument/didOpen", {"textDocument": {"uri": (root / p).as_uri(), "languageId": lang, "version": 1, "text": t}})
    d, res = spec, {}; t0 = time.time()
    while not (r := c.req("textDocument/definition", at(root, files, *d["use"]))) and time.time() - t0 < 90: time.sleep(.5)
    res["definition"] = loc(root, r); res["first_definition_s"] = round(time.time() - t0, 2)
    while not (r := c.req("textDocument/references", {**at(root, files, *d["decl"]), "context": {"includeDeclaration": False}})) and time.time() - t0 < 45: time.sleep(.5)
    res["first_references_s"] = round(time.time() - t0, 2)
    res["references"] = loc(root, c.req("textDocument/references", {**at(root, files, *d["decl"]), "context": {"includeDeclaration": False}}))
    res["hover"] = bool(c.req("textDocument/hover", at(root, files, *d["use"])))
    res["outline"] = len(c.req("textDocument/documentSymbol", {"textDocument": {"uri": (root / d["decl"][0]).as_uri()}}))
    res["symbols"] = [s["name"] for s in c.req("workspace/symbol", {"query": d["sym"]})][:5]
    it = c.req("textDocument/prepareCallHierarchy", at(root, files, *d["decl"])); res["incoming"] = sorted({x["from"]["name"] for x in c.req("callHierarchy/incomingCalls", {"item": it[0]})})
    return res


@pytest.fixture
def root(tmp_path): r = Path(os.path.realpath(tmp_path)) / "snap"; r.mkdir(); return r


def finish(name, s, c, caps, init, res, capsys, marker, root, before):
    res.update(init_s=round(init, 2), rss_mb=rss(s.p.pid)); s.kill(); s.p.wait(); time.sleep(.3)
    assert subprocess.run(["pgrep", "-g", str(s.p.pid)], capture_output=True).returncode == 1
    assert not marker.exists(); assert {str(p) for p in root.rglob("*")} == before, "server wrote into snapshot"
    with capsys.disabled(): print(f"\n{name}", json.dumps(res), "\nproviders:", {k: bool(caps.get(k + "Provider")) for k in ("definition", "references", "hover", "documentSymbol", "workspaceSymbol", "callHierarchy", "implementation", "typeDefinition")})


def test_pyright(root, tmp_path, capsys):
    rw = root.parent / "rw"; rw.mkdir(); mk = rw / "PWNED"; project(root, PYSRC, mk); before = {str(p) for p in root.rglob("*")}
    ro = [str(Path(NODE).parents[1]), str(Path(PYRIGHT).parent)]
    s, c, caps, init = start([NODE, PYRIGHT, "--stdio"], root, ro, rw, {})
    res = exercise(c, root, PYSRC, "python", dict(use=("app.py", "helper", 1), decl=("pkg/core.py", "helper", 0), sym="Svc"))
    assert res["definition"] == [("pkg/core.py", 1)] and ("app.py", 5) in res["references"] and ("pkg/core.py", 7) in res["references"] and {"main", "run"} <= set(res["incoming"])
    finish("PYRIGHT", s, c, caps, init, res, capsys, mk, root, before)


def test_jdtls(root, tmp_path, capsys):
    rw = root.parent / "rw"; rw.mkdir(); mk = rw / "PWNED"; project(root, JAVA, mk); before = {str(p) for p in root.rglob("*")}
    # build files make JDT LS fall back to syntax-only when importers are disabled => serve a view without them
    view = root.parent / "view"; shutil.copytree(root, view, ignore=shutil.ignore_patterns("pom.xml", "*.gradle", "gradlew", "mvnw"))
    cfg = rw / "cfg"; shutil.copytree(Path(JDTLS) / "config_mac_arm", cfg)
    argv = [JDK + "/bin/java", "-Declipse.application=org.eclipse.jdt.ls.core.id1", "-Dosgi.bundles.defaultStartLevel=4", "-Declipse.product=org.eclipse.jdt.ls.core.product",
            "-Djava.io.tmpdir=" + str(rw), "-Duser.home=" + str(rw), "-Xmx1G", "-Djava.awt.headless=true", "--add-modules=ALL-SYSTEM", "--add-opens", "java.base/java.util=ALL-UNNAMED", "--add-opens", "java.base/java.lang=ALL-UNNAMED",
            "-jar", glob.glob(JDTLS + "/plugins/org.eclipse.equinox.launcher_*.jar")[0], "-configuration", str(cfg), "-data", str(rw / "data")]
    opts = {"settings": {"java": {"import": {"maven": {"enabled": False}, "gradle": {"enabled": False, "wrapper": {"enabled": False}}}, "autobuild": {"enabled": False}, "configuration": {"updateBuildConfiguration": "disabled", "runtimes": [{"name": "JavaSE-21", "path": JDK21, "default": True}]}, "project": {"sourcePaths": ["src/main/java"]},
            "jdt": {"ls": {"androidSupport": {"enabled": False}, "protobufSupport": {"enabled": False}, "lombokSupport": {"enabled": False}}}}}}
    s, c, caps, init = start(argv, view, [JDK, JDK21, JDTLS, "/usr/libexec/java_home"], rw, opts, env={"JAVA_HOME": JDK})
    c.until(lambda m: m["method"] == "language/status" and m["params"].get("type") == "ServiceReady", 120)
    res = exercise(c, view, JAVA, "java", dict(use=("src/main/java/demo/App.java", "greet", 0), decl=("src/main/java/demo/Impl.java", "helper(String", 0), sym="Greeter"))
    try:
        u = (view / "src/main/java/demo/App.java").as_uri(); diags = [d["message"] for m in c.notes if m["method"].endswith("publishDiagnostics") and m["params"]["uri"] == u for d in m["params"]["diagnostics"]]; res["spring_unresolved"] = any("springframework" in d for d in diags); res["diag_sample"] = sorted(set(diags))[:3]
        res["blocked_egress_attempts"] = sorted(set(re.findall(r"UnknownHostException: (\S+)", (rw / "data/.metadata/.log").read_text())))
        assert res["definition"] == [("src/main/java/demo/Greeter.java", 4)], res
        assert res["references"] == [("src/main/java/demo/Impl.java", 5)], res
    finally: finish("JDTLS", s, c, caps, init, res, capsys, mk, root, before)
