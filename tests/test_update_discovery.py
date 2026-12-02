"""Stable release discovery and installation ownership are independent of dev branches."""

from types import SimpleNamespace
from pathlib import Path
import pytest
from jaeger_agent.updates import Product, catalog, profile


@pytest.fixture
def product(tmp_path):
    return Product(
        "Jaeger Agent",
        "jaeger-agent",
        "jaeger_agent",
        "1.6.0",
        "https://github.com/JenkinsRobotics/jaeger-module-agent",
        tmp_path,
    )


def test_only_stable_tags_not_branch_heads(monkeypatch, product):
    calls = []

    def run(command, **kwargs):
        calls.append(command)
        return SimpleNamespace(
            returncode=0,
            stdout="aaa refs/tags/v1.5.1\nbbb refs/tags/v1.6.1\nccc refs/tags/v2.0.0-rc1\nddd refs/tags/bad",
        )

    monkeypatch.setattr(catalog.subprocess, "run", run)
    found = catalog.latest(product)
    assert found["latest_release"] == "v1.6.1"
    assert found["release_commit"] == "bbb" and found["update_available"]
    assert calls == [["git", "ls-remote", "--tags", "--refs", product.repository + ".git"]]


def dist(extras=(), requires=(), direct="{}", name="jaeger-agent"):
    class Metadata(dict):
        def get_all(self, key):
            return list(extras) if key == "Provides-Extra" else []

    return SimpleNamespace(
        metadata=Metadata(Name=name), requires=list(requires), read_text=lambda _: direct
    )


def packaged(monkeypatch, product, prefix):
    (prefix / "pyvenv.cfg").write_text("include-system-site-packages = false")
    monkeypatch.setattr(profile.metadata, "distribution", lambda _: dist())
    monkeypatch.setattr(profile.metadata, "distributions", lambda: [])
    monkeypatch.delenv("JAEGER_MANAGED_INSTALL", raising=False)


def test_packaged_wording_and_pinned_projects(monkeypatch, product, tmp_path):
    packaged(monkeypatch, product, tmp_path)
    assert profile.policy(product, prefix=tmp_path)[0] == "package"
    assert "unavailable" not in profile.policy(product, prefix=tmp_path)[1]
    assert profile.policy(product, prefix=tmp_path, project=Path("/project"))[0] == "managed"
    monkeypatch.setenv("JAEGER_MANAGED_INSTALL", "application-bundle")
    assert profile.policy(product, prefix=tmp_path)[0] == "managed"
    monkeypatch.delenv("JAEGER_MANAGED_INSTALL")
    monkeypatch.setattr(
        profile.metadata,
        "distributions",
        lambda: [dist(requires=["jaeger-agent==1.6.0"], name="Mochi")],
    )
    assert "Mochi" in profile.policy(product, prefix=tmp_path)[1]
    (tmp_path / ".git").write_text("gitdir: /somewhere")
    assert profile.policy(product, prefix=tmp_path)[0] == "source"


def test_recorded_extras_survive_new_dependencies(monkeypatch, product, tmp_path):
    monkeypatch.setattr(
        profile.metadata,
        "distribution",
        lambda _: dist(["desktop", "mcp", "dev"], ['discord.py>=2; extra == "desktop"']),
    )
    profile.write(tmp_path / ".jaeger-update-profile.json", {"jaeger-agent": ["desktop", "mcp"]})
    monkeypatch.setattr(
        profile.metadata,
        "version",
        lambda _: (_ for _ in ()).throw(AssertionError("Must not infer recorded extras")),
    )
    assert profile.extras(product, tmp_path) == {
        "extras": ["desktop", "mcp"],
        "available_extras": ["desktop", "mcp"],
        "extras_source": "recorded",
    }


def test_legacy_extras_are_explicit_review_not_import_probes(monkeypatch, product, tmp_path):
    monkeypatch.setattr(
        profile.metadata,
        "distribution",
        lambda _: dist(
            ["desktop", "mcp"], ['pywebview>=5; extra == "desktop"', 'mcp>=1; extra == "mcp"']
        ),
    )
    monkeypatch.setattr(
        profile.metadata, "version", lambda name: "5.0" if name == "pywebview" else "0.1"
    )
    found = profile.extras(product, tmp_path)
    assert found["extras"] == ["desktop"] and found["extras_source"] == "review"
