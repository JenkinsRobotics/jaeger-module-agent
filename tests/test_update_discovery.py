import pytest
from jaeger_agent.ui import updates


def test_release_lookup_is_independent_of_unpublished_dev_branch(monkeypatch):
    import jaeger_agent
    monkeypatch.setattr(jaeger_agent, "__version__", "1.5.1")
    calls = []
    def git(*args):
        calls.append(args)
        if "--tags" in args:
            return "a refs/tags/v1.5.1\nb refs/tags/v1.6.0\nc refs/tags/v2.0.0-rc1\nd refs/tags/bad"
        if args == ("branch", "--show-current"):
            return "dev-1.6"
        if args == ("rev-parse", "HEAD"):
            return "abc"
        return ""
    monkeypatch.setattr(updates, "git", git)
    result = updates.info(check=True)
    assert result["latest_release"] == "v1.6.0" and result["update_available"]
    assert result["branch"] == "dev-1.6" and "no published upstream" in result["message"]
    assert all(args[0] in {"ls-remote", "branch", "rev-parse", "status"} for args in calls)


@pytest.mark.parametrize("error", [ValueError("unreachable"), FileNotFoundError("git is not installed")])
def test_offline_update_check_keeps_installed_version_visible(monkeypatch, error):
    def fail(*args):
        raise error
    monkeypatch.setattr(updates, "git", fail)
    result = updates.info(check=True)
    assert result["version"] and "unavailable" in result["release_error"]
    assert result["migration_available"] and result["installation"] == "manual"


def packaged(monkeypatch, version="1.5.1"):
    import jaeger_agent
    monkeypatch.setattr(jaeger_agent, "__version__", version)
    monkeypatch.setattr(updates, "checkout", lambda: False)
    monkeypatch.setattr(updates, "git", lambda *args: "a refs/tags/v1.5.1\nb refs/tags/v1.6.0")
    ran = []
    monkeypatch.setattr(updates.subprocess, "run", lambda command, **_: ran.append(command) or type("Done", (), {"returncode": 0, "stderr": ""})())
    return ran


def test_a_packaged_install_installs_only_the_newest_release(monkeypatch):
    ran = packaged(monkeypatch)
    found = updates.info(check=True)
    assert found["can_install"] and found["installation"] == "package" and "unavailable" not in found["message"]
    with pytest.raises(ValueError):
        updates.install("v1.5.1")
    assert not ran
    assert updates.install("v1.6.0")["installed"] == "v1.6.0"
    assert ran[0][1:4] == ["-m", "pip", "install"] and ran[0][-1].endswith("jaeger-module-agent.git@v1.6.0")


def test_install_refuses_a_current_install_and_a_source_checkout(monkeypatch):
    ran = packaged(monkeypatch, "1.6.0")
    with pytest.raises(ValueError, match="No newer release"):
        updates.install("v1.6.0")
    monkeypatch.setattr(updates, "checkout", lambda: True)
    with pytest.raises(ValueError, match="source checkout"):
        updates.install("v1.6.0")
    assert not ran
