"""Runs M0's unmodified LSP scenarios inside the Ubuntu sandbox. Set M0_JRE25, M0_JDK21 and M0_JDTLS."""
import functools, os, platform, shutil, subprocess, sys
import pytest
import test_lsp as m
from sandbox_linux import LinuxSandboxed
from test_lsp import root  # noqa: F401  (fixture)

pytestmark = pytest.mark.skipif(not (sys.platform.startswith("linux") and shutil.which("bwrap")), reason="needs Ubuntu with bubblewrap")


def test_pyright(root, tmp_path, capsys, monkeypatch):
    if not m.PYRIGHT: pytest.skip("set M0_PYRIGHT to pyright-langserver.js")
    monkeypatch.setattr(m, "Sandboxed", LinuxSandboxed); m.test_pyright(root, tmp_path, capsys)


def test_jdtls(root, tmp_path, capsys, monkeypatch):
    if not all(os.environ.get(k) for k in ("M0_JRE25", "M0_JDK21", "M0_JDTLS")): pytest.skip("set M0_JRE25, M0_JDK21 and M0_JDTLS")
    shim = tmp_path / "jdtls"; shutil.copytree(os.environ["M0_JDTLS"], shim); shutil.rmtree(shim / "config_mac_arm", ignore_errors=True)
    shutil.copytree(shim / ("config_linux_arm" if platform.machine() == "aarch64" else "config_linux"), shim / "config_mac_arm")      # M0's scenario uses this fixed name
    monkeypatch.setattr(m, "JDTLS", str(shim)); monkeypatch.setattr(m, "Sandboxed", functools.partial(LinuxSandboxed, memory_mb=3072)); m.test_jdtls(root, tmp_path, capsys)
    assert subprocess.run(["pgrep", "-f", str(shim)], capture_output=True).returncode == 1
