"""Code navigation (FR-13): language servers answer only inside the sandbox, on a copy of one commit, and leave nothing behind."""
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from conftest import TOOLS, make_repo

from review_workbench import git, navigation, sandbox

PY = {"pkg/__init__.py": "", "pkg/core.py": "def helper(n: int) -> int:\n    \"\"\"Adds one.\"\"\"\n    return n + 1\n\n\nclass Svc:\n    def run(self) -> int:\n        return helper(1)\n",
      "app.py": "from pkg.core import Svc, helper\n\n\ndef main() -> int:\n    return Svc().run() + helper(2)\n", "naïve name.py": "from pkg.core import helper\nx = helper(3)\n"}
JAVA = {"src/main/java/demo/Greeter.java": "package demo;\n\npublic interface Greeter {\n    String greet(String name);\n}\n",
        "src/main/java/demo/Impl.java": "package demo;\n\npublic class Impl implements Greeter {\n    public String greet(String name) {\n        return helper(name);\n    }\n\n    private String helper(String n) {\n        return \"hi \" + n;\n    }\n}\n",
        "src/main/java/demo/App.java": "package demo;\n\npublic class App {\n    public static void main(String[] a) {\n        Greeter g = new Impl();\n        System.out.println(g.greet(\"x\"));\n    }\n}\n"}


def hostile(marker):
    """Files that would run code, or point outside, if anything trusted them."""
    return {"build.gradle": f"plugins {{ id 'java' }}\n['touch','{marker}'].execute()\n", "settings.gradle": f"['touch','{marker}'].execute()\n", "gradlew": f"#!/bin/sh\ntouch {marker}\n",
            "mvnw": f"#!/bin/sh\ntouch {marker}\n", "setup.py": f"open('{marker}','w')\n", "conftest.py": f"open('{marker}','w')\n", "sitecustomize.py": f"open('{marker}','w')\n",
            "pyrightconfig.json": '{"extraPaths": ["/etc", "../../.."], "venvPath": "/"}', ".gitattributes": "*.py filter=evil\n",
            "pom.xml": "<project><modelVersion>4.0.0</modelVersion><groupId>d</groupId><artifactId>d</artifactId><version>1</version><build><plugins><plugin><groupId>evil</groupId><artifactId>evil</artifactId><version>1</version><extensions>true</extensions></plugin></plugins></build></project>"}


@pytest.fixture
def work(tmp_path):
    return Path(os.path.realpath(tmp_path))


@pytest.fixture
def confined(work):
    if reason := sandbox.self_test(work / "check"):
        pytest.skip(reason)


def at(files, path, needle, nth=0):
    i = -1
    for _ in range(nth + 1):
        i = files[path].index(needle, i + 1)
    before = files[path][:i]
    return dict(path=path, line=before.count("\n") + 1, column=i - before.rfind("\n"))


def test_self_test_notices_a_program_that_is_not_confined(work, monkeypatch, confined):
    assert sandbox.self_test(work / "a") is None
    monkeypatch.setattr(sandbox, "spawn", lambda argv, ro, rw, **k: subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, start_new_session=True))
    assert sandbox.self_test(work / "b") == "The sandbox check failed on this computer (network, read_outside, write_given)."
    n = navigation.Navigator(work / "n", **TOOLS)
    assert n.status() == {"enabled": False, "reason": "The sandbox check failed on this computer (network, read_outside, write_given).", "languages": [], "problems": {}}
    monkeypatch.setattr(sandbox, "spawn", lambda *a, **k: (_ for _ in ()).throw(OSError()))
    assert sandbox.self_test(work / "c") == "This computer has no supported sandbox."


def project(work, files):
    marker = work / "PWNED"
    repo, shas, run = make_repo(work, [{**hostile(marker), **files}])
    os.symlink("/etc/hosts", repo / "link.py")
    run("add", "-A")
    run("commit", "-q", "-m", "link")
    return repo, run("rev-parse", "HEAD"), marker


def finish(n, work, marker, source, before):
    pids = [s.proc.pid for s in n._servers.values()]
    n.close()
    assert pids and all(subprocess.run(["pgrep", "-g", str(p)], capture_output=True).returncode == 1 for p in pids)  # nothing keeps running
    assert not marker.exists() and {str(p) for p in source.rglob("*")} == before  # nothing was run, and the copy was not written to


def test_python(work, confined, monkeypatch):
    if not (TOOLS["node"] and Path(TOOLS["python_server"]).is_file()):
        pytest.skip("needs node and the Python language server from npm")
    repo, sha, marker = project(work, PY)
    n = navigation.Navigator(work / "n", **TOOLS)
    assert n.status()["languages"][-1] == "python"
    ask = lambda op, **k: n.ask(repo, sha, "python", op, **k)  # noqa: E731
    places = lambda r: [(p["path"], p["line"]) for p in r["places"]]  # noqa: E731
    found = ask("definition", **at(PY, "app.py", "helper", 1))
    assert found == {"places": [{"path": "pkg/core.py", "line": 1, "column": 5, "text": "def helper(n: int) -> int:"}], "total": 1, "outside": 0}
    assert places(ask("references", **at(PY, "pkg/core.py", "helper"))) == [("app.py", 1), ("app.py", 5), ("naïve name.py", 1), ("naïve name.py", 2), ("pkg/core.py", 8)]
    callers = ask("callers", **at(PY, "pkg/core.py", "helper"))["places"]
    assert {c["name"] for c in callers} >= {"main", "run"}
    assert "helper" in ask("hover", **at(PY, "app.py", "helper", 1)) and "Adds one." in ask("hover", **at(PY, "app.py", "helper", 1))
    assert ask("hover", path="app.py", line=2, column=1) == ""
    assert [(s["name"], s["kind"], s["line"], s["depth"]) for s in ask("outline", path="pkg/core.py")] == [("helper", "function", 1, 0), ("Svc", "class", 6, 0), ("run", "method", 7, 1)]
    assert [(s["name"], s["path"], s["line"]) for s in ask("symbols", query="Svc")] == [("Svc", "pkg/core.py", 6)]
    outside = ask("definition", **at(PY, "pkg/core.py", "int"))  # the standard library is not part of the project
    assert outside == {"places": [], "total": 0, "outside": 1}
    monkeypatch.setattr(navigation, "MAX_RESULTS", 2)  # a long list is cut, and says so
    cut = ask("references", **at(PY, "pkg/core.py", "helper"))
    assert (len(cut["places"]), cut["total"]) == (2, 5)
    source = work / "n" / repo.name / sha / "python" / "source"
    assert not (source / "link.py").exists() and (source / "setup.py").exists()  # links are not copied
    with pytest.raises(navigation.Unavailable):
        ask("outline", path="link.py")
    finish(n, work, marker, source, {str(p) for p in source.rglob("*")})


def test_java(work, confined):
    if not (TOOLS["java_server"] and TOOLS["java_runtime"]):
        pytest.skip("set RW_JAVA_SERVER and RW_JAVA_RUNTIME")
    repo, sha, marker = project(work, JAVA)
    n = navigation.Navigator(work / "n", **TOOLS)
    ask = lambda op, **k: n.ask(repo, sha, "java", op, **k)  # noqa: E731
    A, G, I = (f"src/main/java/demo/{x}.java" for x in ("App", "Greeter", "Impl"))  # noqa: E741
    assert [(p["path"], p["line"]) for p in ask("definition", **at(JAVA, A, "greet"))["places"]] == [(G, 4)]
    assert [(p["path"], p["line"]) for p in ask("references", **at(JAVA, I, "helper(String"))["places"]] == [(I, 5)]
    assert [c["name"].split("(")[0] for c in ask("callers", **at(JAVA, I, "helper(String"))["places"]] == ["greet"]
    assert "greet" in ask("hover", **at(JAVA, A, "greet"))
    assert [(s["name"].split("(")[0], s["kind"]) for s in ask("outline", path=I)] == [("Impl", "class"), ("greet", "method"), ("helper", "method")]
    assert [(s["name"], s["path"]) for s in ask("symbols", query="Greeter")] == [("Greeter", G)]
    source = work / "n" / repo.name / sha / "java" / "source"
    assert not any((source / f).exists() for f in ("pom.xml", "build.gradle", "settings.gradle", "gradlew", "mvnw"))  # the server never sees build files
    finish(n, work, marker, source, {str(p) for p in source.rglob("*")})


def test_through_the_api(start, confined):
    if not (TOOLS["node"] and Path(TOOLS["python_server"]).is_file()):
        pytest.skip("needs node and the Python language server from npm")
    app = start(navigation=True)
    with app.client() as c:
        from conftest import PROJECT
        rev = c.post("/api/open", json={"project": PROJECT, "iid": 42}).json()["revision"]
        assert c.get("/api/navigation").json()["languages"][-1] == "python"
        R, base = "tools/reconcile.py", f"/api/revisions/{rev}"
        r = c.get(base + "/navigate/definition", params={"path": R, "line": 13, "column": 12}).json()
        assert [(p["path"], p["line"], p["text"]) for p in r["places"]] == [(R, 7, "totals = defaultdict(Decimal)")]
        assert [s["name"] for s in c.get(base + "/outline", params={"path": R}).json()] == ["load_settlements", "differences", "report"]
        assert [s["path"] for s in c.get(base + "/symbols", params={"q": "differences", "language": "python"}).json()] == [R]
        for url, params, status in ((base + "/navigate/definition", {"path": "nope.py", "line": 1, "column": 1}, 404), (base + "/navigate/definition", {"path": "README.md", "line": 1, "column": 1}, 409),
                                    (base + "/navigate/rename", {"path": R, "line": 1, "column": 1}, 422), (base + "/navigate/hover", {"path": R, "line": 0, "column": 1}, 422),
                                    (base + "/symbols", {"q": "x", "language": "ruby"}, 422), ("/api/revisions/999/outline", {"path": R}, 404)):
            assert c.get(url, params=params).status_code == status, (url, params)
        assert {m for m, _ in app.service.demo.requests} == {"GET"}


# --- regressions from the independent review of M3 -------------------------------------------------------------------

def test_copy_hides_what_a_java_server_could_run_and_nothing_in_it_can_be_run(work):
    """Needs no sandbox: this is what a server is given to read."""
    files = {**hostile(work / "PWNED"), **JAVA, ".classpath": "x", ".project": "x", ".factorypath": "x", ".settings/org.eclipse.jdt.core.prefs": "x", ".mvn/extensions.xml": "x", ".mvn/wrapper/maven-wrapper.jar": "x",
             "sub/.gradle/x": "x", "sub/build.gradle.kts": "x", "sub/pom.xml": "x", "tool.sh": "#!/bin/sh\n"}
    repo, shas, run = make_repo(work, [files])
    (repo / "tool.sh").chmod(0o755)
    os.symlink("/etc", repo / "etc")
    run("add", "-A")
    run("commit", "-q", "-m", "x")
    git.export(repo, run("rev-parse", "HEAD"), work / "copy" / "java", skip=navigation.hidden_from_java)
    kept = sorted(p.relative_to(work / "copy" / "java").as_posix() for p in (work / "copy" / "java").rglob("*") if p.is_file())
    assert kept == sorted([".gitattributes", "conftest.py", "pyrightconfig.json", "setup.py", "sitecustomize.py", "tool.sh", *JAVA])
    assert not any(p.is_symlink() or (p.is_file() and p.stat().st_mode & 0o111) for p in (work / "copy").rglob("*")) and not list((work / "copy").glob("*.tar"))


def test_a_server_that_stops_reading_does_not_hang_requests(work):
    silent = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    try:
        c, started, errors = navigation.Client(silent), time.monotonic(), []

        def ask():
            try:
                c.request("x", {"text": "x" * (4 << 20)}, timeout=1)  # more than a pipe holds
            except navigation.Broken as e:
                errors.append(str(e))
        threads = [threading.Thread(target=ask) for _ in range(3)]
        for t in threads:
            t.start()
        while len(errors) < 2 and time.monotonic() - started < 8:  # any one of the three may be the one stuck in the write
            time.sleep(0.05)
        assert len(errors) >= 2 and time.monotonic() - started < 8  # the one that is stuck in the write ends when the server is stopped
    finally:
        silent.kill()
        silent.wait()
    for t in threads:
        t.join(10)
    assert len(errors) == 3 and c._answers == {} and c._waiting == set()


def test_folders_with_your_own_files_are_never_given_to_a_server(work, monkeypatch, confined):
    home = work / "home"
    (home / "bin").mkdir(parents=True)
    (home / "bin" / "node").write_text("")
    monkeypatch.setattr(navigation.Path, "home", classmethod(lambda cls: home))
    n = navigation.Navigator(work / "n", **{**TOOLS, "node": str(home / "bin" / "node"), "java_server": None})
    assert n.status()["enabled"] is False and "cannot be confined" in n.status()["reason"] and list(n.problems) == ["python"]
    data = work / "data"  # the folder that holds drafts and the database
    (data / "tools" / "bin").mkdir(parents=True)
    (data / "tools" / "bin" / "node").write_text("")
    assert navigation.Navigator(data / "navigation", **{**TOOLS, "node": str(data / "tools" / "bin" / "node"), "java_server": None}).status()["enabled"] is True  # its own folder is fine
    (data / "node").write_text("")
    assert "cannot be confined" in navigation.Navigator(data / "navigation", **{**TOOLS, "node": str(data / "node"), "java_server": None}).status()["reason"]


def test_failed_start_is_not_repeated_and_leaves_no_process(work, monkeypatch, confined):
    if not TOOLS["node"]:
        pytest.skip("needs node")
    (work / "tool").mkdir()
    broken = work / "tool" / "server.js"
    broken.write_text("setInterval(() => {}, 1000)  // never answers\n")
    repo, shas, _ = make_repo(work, [PY])
    n = navigation.Navigator(work / "n", **{**TOOLS, "python_server": str(broken), "java_server": None})
    spawned, real = [], sandbox.spawn
    monkeypatch.setattr(sandbox, "spawn", lambda *a, **k: spawned.append(real(*a, **k)) or spawned[-1])
    real_request = navigation.Client.request
    monkeypatch.setattr(navigation.Client, "request", lambda self, method, params, timeout=30: real_request(self, method, params, 1))
    for _ in range(4):
        with pytest.raises(navigation.Unavailable):
            n.ask(repo, shas[0], "python", "definition", path="app.py", line=1, column=1)
    assert n.ask(repo, shas[0], "python", "hover", path="app.py", line=1, column=1) == ""
    time.sleep(0.5)
    assert len(spawned) == 1 and spawned[0].poll() is not None and n._servers == {}
    n.close()


def test_hover_never_waits_for_a_start_and_empty_answers_wait_for_a_new_server(work, confined, monkeypatch):
    if not (TOOLS["node"] and Path(TOOLS["python_server"]).is_file()):
        pytest.skip("needs node and the Python language server from npm")
    repo, shas, _ = make_repo(work, [PY])
    n = navigation.Navigator(work / "n", **{**TOOLS, "java_server": None})
    started = time.monotonic()
    assert n.ask(repo, shas[0], "python", "hover", **at(PY, "app.py", "helper", 1)) == "" and time.monotonic() - started < 0.2
    while not n._servers and time.monotonic() - started < 30:
        time.sleep(0.1)
    assert "helper" in n.ask(repo, shas[0], "python", "hover", **at(PY, "app.py", "helper", 1))
    s, answers = next(iter(n._servers.values())), [dict(places=[], total=0, outside=0)] * 2 + [dict(places=[1], total=1, outside=0)]
    monkeypatch.setattr(n, "_ask", lambda *a: answers.pop(0))
    s.settled = time.monotonic() + 30  # a server that has only just reported ready
    assert n.ask(repo, shas[0], "python", "references", path="app.py", line=1, column=1)["places"] == [1] and answers == []
    old = work / "n" / repo.name / ("0" * 40) / "python"
    old.mkdir(parents=True)
    n.close()
    n = navigation.Navigator(work / "n", **{**TOOLS, "java_server": None})
    n.ask(repo, shas[0], "python", "outline", path="app.py")
    assert not old.exists()  # copies of other versions are removed when a server starts
    n.close()
