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
