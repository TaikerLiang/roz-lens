"""Portable version of M0's large-repository measurement (M0's hardcodes a macOS ripgrep path)."""
import shutil, subprocess, time
from gitsafe import git, read_blob, snapshot, diff
from test_git import dev


def test_perf(tmp_path, capsys):
    up = tmp_path / "big"; up.mkdir(); dev(up, "init", "-q", "-b", "main")
    for d in range(100):
        (up / f"d{d}").mkdir(); [(up / f"d{d}/f{f}.java").write_text("".join(f"int v{d}_{f}_{i} = {i};\n" for i in range(200))) for f in range(50)]
    dev(up, "add", "-A"); dev(up, "commit", "-qm", "b"); base = dev(up, "rev-parse", "HEAD"); [(up / f"d{d}/f0.java").write_text("changed\n" * 200) for d in range(100)]; dev(up, "commit", "-qam", "c"); head = dev(up, "rev-parse", "HEAD")
    res, rg = {}, shutil.which("rg")
    jobs = dict(diff_100_files=lambda: diff(up, base, head), read_blob=lambda: read_blob(up, head, "d5/f5.java"), snapshot_5000=lambda: snapshot(up, head, tmp_path / "s"), git_grep=lambda: git(up, "grep", "-nE", "v42_7_19[0-9]", head))
    if rg: jobs["ripgrep"] = lambda: subprocess.run([rg, "--no-config", "-n", "v42_7_19[0-9]", str(tmp_path / "s")], capture_output=True, check=True)
    for n, f in jobs.items(): t = time.perf_counter(); f(); res[n] = round((time.perf_counter() - t) * 1000)
    with capsys.disabled(): print("\nPERF ms:", res)
