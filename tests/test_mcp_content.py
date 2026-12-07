"""MCP image blocks are saved where vision_analyze can read them."""

from __future__ import annotations

import base64
from types import SimpleNamespace

from jaeger_agent.core import mcp_content, workspace

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32
B64 = base64.b64encode(PNG).decode()


def _bind(monkeypatch, tmp_path):
    monkeypatch.setattr(workspace, "_layout", SimpleNamespace(skills_dir=tmp_path))


def test_text_passes_through_and_unknown_blocks_keep_the_placeholder():
    items = [SimpleNamespace(type="text", text="5"), SimpleNamespace(type="audio")]
    assert mcp_content.render_content(items) == "5\n[non-text content]"


def test_image_is_saved_under_skills_and_named_in_the_output(monkeypatch, tmp_path):
    _bind(monkeypatch, tmp_path)
    image = SimpleNamespace(type="image", mimeType="image/png", data=B64)
    out = mcp_content.render_content([image, image], server="cad server")
    saved = list((tmp_path / "mcp_images").iterdir())
    assert len(saved) == 1 and saved[0].read_bytes() == PNG  # same image, one file
    assert saved[0].name.startswith("cad_server_")
    assert f"mcp_images/{saved[0].name}" in out and B64 not in out


def test_embedded_image_resource_is_saved(monkeypatch, tmp_path):
    _bind(monkeypatch, tmp_path)
    item = SimpleNamespace(type="resource", resource=SimpleNamespace(
        mimeType="image/png", blob=B64))
    assert "image saved: mcp_images/" in mcp_content.render_content([item])


def test_no_workspace_or_oversize_never_fails_the_call(monkeypatch, tmp_path):
    image = SimpleNamespace(type="image", mimeType="image/png", data=B64)
    monkeypatch.setattr(workspace, "_layout", None)
    assert "not saved" in mcp_content.render_content([image])
    _bind(monkeypatch, tmp_path)
    monkeypatch.setattr(mcp_content, "MAX_IMAGE_BYTES", 8)
    assert "too large" in mcp_content.render_content([image])
    assert not (tmp_path / "mcp_images").exists()


def test_svg_is_not_saved(monkeypatch, tmp_path):
    _bind(monkeypatch, tmp_path)
    svg = SimpleNamespace(type="image", mimeType="image/svg+xml", data=B64)
    assert mcp_content.render_content([svg]) == "[non-text content]"
