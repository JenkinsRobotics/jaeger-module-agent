"""User-driven updates, task exclusion, visible failure and daily discovery."""

import threading
import pytest
from jaeger_agent.updates import Product, UpdateManager, catalog, profile, staging


@pytest.fixture
def manager(monkeypatch, tmp_path):
    product = Product(
        "Test",
        "jaeger-agent",
        "jaeger_agent",
        "1.6.0",
        "https://example.test/releases",
        tmp_path / "source",
    )
    monkeypatch.setattr(profile, "policy", lambda *a, **k: ("package", "Packaged install."))
    monkeypatch.setattr(
        profile,
        "extras",
        lambda *a, **k: dict(
            extras=["desktop"], available_extras=["desktop", "mcp"], extras_source="recorded"
        ),
    )
    monkeypatch.setattr(
        catalog,
        "latest",
        lambda p: dict(
            latest_release="v1.6.1",
            release_commit="abc123",
            release_url="url",
            update_available=True,
        ),
    )
    gates = []
    m = UpdateManager(
        product,
        tmp_path / "state",
        gate=gates.append,
        restart=lambda: None,
        prefix=tmp_path / "venv",
    )
    m.gates = gates
    yield m
    if m.timer:
        m.timer.cancel()


def prepare(*args, **kwargs):
    return dict(tag=args[1], environment=str(kwargs["prefix"]), staged="/scratch/staged")


def test_installed_is_not_running_until_restart(monkeypatch, manager):
    monkeypatch.setattr(staging, "stage", prepare)
    result = manager.install("v1.6.1", background=False)
    assert result["version"] == "1.6.0" and result["pending_version"] == "v1.6.1"
    assert result["phase"] == "ready" and manager.gates == [True, False]
    with pytest.raises(ValueError, match="already"):
        manager.install("v1.6.1")
    calls = []
    manager.restart = lambda: calls.append("restart")
    assert manager.request_restart()["restarting"] and calls == ["restart"]
    assert manager.gates[-1] is True


@pytest.mark.parametrize("reason", ["network dropped", "pip dependency conflict"])
def test_failed_install_remains_usable(monkeypatch, manager, reason):
    def fail(*args, **kwargs):
        raise ValueError(reason)

    monkeypatch.setattr(staging, "stage", fail)
    result = manager.install("v1.6.1", background=False)
    assert result["phase"] == "failed" and reason in result["error"]
    assert result["version"] == "1.6.0" and not result["pending_version"]
    assert manager.gates == [True, False] and not manager.env_lock.exists()
    assert (
        UpdateManager(
            manager.product, manager.root.parent, gate=lambda _: None, prefix=manager.prefix
        ).info()["error"]
        == reason
    )


@pytest.mark.parametrize("tag", ["main", "v1.5.1", "v1.6.0", "https://evil.test/repo"])
def test_only_fresh_server_tag_is_installable(monkeypatch, manager, tag):
    monkeypatch.setattr(
        staging, "stage", lambda *a, **k: pytest.fail("Untrusted tag must not reach pip")
    )
    assert manager.install(tag, background=False)["phase"] == "failed"


def test_reinstall_requires_explicit_choice(monkeypatch, manager):
    monkeypatch.setattr(
        catalog,
        "latest",
        lambda p: dict(latest_release="v1.6.0", release_commit="immutable", update_available=False),
    )
    seen = []
    monkeypatch.setattr(staging, "stage", lambda *a, **k: seen.append(a) or prepare(*a, **k))
    assert manager.install("v1.6.0", background=False)["phase"] == "failed"
    assert not seen
    assert manager.install("v1.6.0", reinstall=True, background=False)["phase"] == "ready"
    assert seen[0][2] == "immutable"


def test_busy_task_and_queue_are_rejected_before_download(monkeypatch, manager):
    def busy(on):
        if on:
            raise ValueError("Task running or queued")

    manager.gate = busy
    monkeypatch.setattr(
        catalog, "latest", lambda p: pytest.fail("Do not look up or install while busy")
    )
    with pytest.raises(ValueError, match="queued"):
        manager.install("v1.6.1")
    with pytest.raises(ValueError, match="queued"):
        manager.request_restart()
    assert not manager.installing


def test_profile_review_and_unknown_extras(manager):
    manager.profile["extras_source"] = "review"
    with pytest.raises(ValueError, match="Review"):
        manager.install("v1.6.1")
    with pytest.raises(ValueError, match="Unknown"):
        manager.install("v1.6.1", ["arbitrary"])


def test_automatic_check_daily_opt_out_never_installs(monkeypatch, manager):
    finished = threading.Event()
    calls = []

    def lookup(p):
        calls.append(p)
        finished.set()
        return dict(latest_release="v1.6.1")

    monkeypatch.setattr(catalog, "latest", lookup)
    monkeypatch.setattr(
        staging, "stage", lambda *a, **k: pytest.fail("Automatic install is forbidden")
    )
    manager.automatic()
    assert finished.wait(2)
    manager.automatic()
    assert len(calls) == 1
    manager.preferences(False)
    manager.save(last_checked=0)
    manager.automatic()
    assert len(calls) == 1
    assert profile.read(manager.file)["automatic"] is False
    manager.preferences(True)


def test_restart_receipt_is_visible_to_new_process(manager):
    profile.write(
        manager.file, {"phase": "complete", "progress": "Restart complete.", "automatic": False}
    )
    assert manager.info()["phase"] == "complete" and not manager.info()["automatic"]


def test_source_managed_install_and_missing_restart_refused(manager):
    for kind in ["source", "managed"]:
        manager.installation = kind
        with pytest.raises(ValueError):
            manager.install("v1.6.1")
    manager.installation = "package"
    manager.restart = None
    with pytest.raises(ValueError, match="cannot restart"):
        manager.install("v1.6.1")


def test_cross_state_environment_lock(manager, tmp_path):
    manager.acquire_environment()
    other = UpdateManager(
        manager.product,
        tmp_path / "other",
        gate=lambda _: None,
        restart=lambda: None,
        prefix=manager.prefix,
    )
    with pytest.raises(ValueError, match="Another update"):
        other.install("v1.6.1")
