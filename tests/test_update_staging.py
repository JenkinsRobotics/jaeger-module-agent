"""The running environment is never a pip target, including repair and failure."""

from pathlib import Path
from types import SimpleNamespace
import pytest
from jaeger_agent.updates import staging, profile


def environment(tmp_path):
    prefix = tmp_path / "venv"
    (prefix / "bin").mkdir(parents=True)
    (prefix / "bin/python").write_text("original interpreter placeholder")
    (prefix / "old-package").write_text("1.6.0")
    return prefix


def product():
    return SimpleNamespace(
        distribution="jaeger-agent",
        repository="https://github.com/JenkinsRobotics/jaeger-module-agent",
        module="jaeger_agent",
    )


def test_reinstall_refetches_and_preserves_exact_extra_names(tmp_path, monkeypatch):
    prefix = environment(tmp_path)
    commands = []

    def run(cmd, **kw):
        commands.append(cmd)
        assert Path(cmd[0]).parent.parent != prefix
        if "install" in cmd:
            script = Path(cmd[0]).with_name("agent")
            script.write_text("#!" + cmd[0] + '\nprint("new")')

    monkeypatch.setattr(staging, "run", run)
    result = staging.stage(
        product(), "v1.6.0", "abc123", ["desktop", "mcp"], lambda _: None, prefix=prefix
    )
    staged = Path(result["staged"])
    assert (prefix / "old-package").read_text() == "1.6.0"
    assert commands[0][2:] == ["pip", "uninstall", "-y", "jaeger-agent"]
    assert (
        commands[1][-1]
        == "jaeger-agent[desktop,mcp] @ git+https://github.com/JenkinsRobotics/jaeger-module-agent.git@abc123"
    )
    assert "--no-cache-dir" in commands[1] and "--report" in commands[1]
    assert profile.read(staged / ".jaeger-update-profile.json")["jaeger-agent"] == [
        "desktop",
        "mcp",
    ]
    assert (staged / "bin/agent").read_text().startswith("#!" + str(prefix / "bin/python"))
    assert commands[2][2:] == ["pip", "check"]


def test_failed_pip_cleans_only_staging_and_original_still_exists(tmp_path, monkeypatch):
    prefix = environment(tmp_path)

    def run(cmd, **kw):
        if "install" in cmd:
            raise ValueError("Network disconnected")

    monkeypatch.setattr(staging, "run", run)
    with pytest.raises(ValueError, match="Network disconnected"):
        staging.stage(product(), "v1.6.1", "abc123", ["desktop"], lambda _: None, prefix=prefix)
    assert (prefix / "old-package").read_text() == "1.6.0"
    assert (prefix / "bin/python").read_text() == "original interpreter placeholder"
    assert list(tmp_path.iterdir()) == [prefix]
