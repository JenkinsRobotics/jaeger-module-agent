"""Model discovery, tools and atomic downloads without JaegerAI or network."""
from pathlib import Path
from threading import Event
from types import SimpleNamespace
import pytest
from jaeger_agent.core import model_catalog as catalog, model_download
from jaeger_agent.core import workspace, policy
from jaeger_agent.tools.models import list_models
from jaeger_agent.ui.operator_catalog import models

GGUF = b"GGUF" + (3).to_bytes(4, "little") + bytes(24)


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    cache.mkdir()
    monkeypatch.setattr(catalog, "cache_dir", lambda: cache)
    monkeypatch.setattr(model_download, "cache_dir", lambda: cache)
    monkeypatch.setattr(policy, "LLMS", {})
    monkeypatch.setattr(policy, "LMSTUDIO", tmp_path / "lmstudio" / "models")
    monkeypatch.setattr(workspace, "_layout", SimpleNamespace(root=tmp_path))
    return tmp_path, cache


def test_tools_and_ui_share_persistent_folders_and_valid_files(isolated):
    root, cache = isolated
    folder = root / "extra"
    folder.mkdir()
    (folder / "ready.gguf").write_bytes(GGUF)
    (folder / "broken.gguf").write_bytes(b"bad")
    catalog.change_location(root, "add", str(folder))
    assert catalog.locations(root) == [str(folder)]
    assert list_models()["count"] == 2
    app = SimpleNamespace(root=root, settings=SimpleNamespace(agent=SimpleNamespace(model_path="")))
    assert [m["id"] for m in models(app)] == ["ready"]
    catalog.change_location(root, "remove", str(folder))
    assert not list_models()["models"]


@pytest.mark.parametrize("case", ["ok", "truncated", "html", "cancel"])
def test_download_atomicity_and_cancel(isolated, monkeypatch, case):
    root, cache = isolated
    data = b"<html>invalid</html>" if case == "html" else GGUF
    cancel = Event()
    class Response:
        headers = {"Content-Length": str(len(data) + (10 if case == "truncated" else 0))}
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def raise_for_status(self): pass
        def iter_content(self, **kwargs):
            if case == "cancel":
                cancel.set()
            yield data
    monkeypatch.setattr(model_download.requests, "get", lambda *a, **kw: Response())
    monkeypatch.setattr(model_download.shutil, "disk_usage", lambda p: SimpleNamespace(free=100 * 1024**3))
    if case == "ok":
        result = model_download.download("e4b", cancel=cancel)
        assert Path(result["path"]).read_bytes() == GGUF
        assert list_models()["registered"][0]["downloaded"]
    else:
        with pytest.raises((ValueError, InterruptedError)):
            model_download.download("e4b", cancel=cancel)
        assert not list(cache.iterdir())
    assert not list(cache.glob("*.partial"))
