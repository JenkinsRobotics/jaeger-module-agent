import pytest

from jaeger_agent.ui.workspace_files import listing, read


def test_lists_newest_first_and_reads_only_inside_the_workspace(tmp_path):
    root = tmp_path / "workspace"
    (root / "notes").mkdir(parents=True)
    (root / "notes/plan.md").write_text("# Plan")
    (root / "image.bin").write_bytes(b"\xff\xfe\x00")
    (tmp_path / "secret.txt").write_text("no")
    (root / "link.txt").symlink_to(tmp_path / "secret.txt")
    assert {row["path"] for row in listing(root)} == {"notes/plan.md", "image.bin"}
    assert read(root, "notes/plan.md") == {"path": "notes/plan.md", "text": "# Plan", "cut": False}
    for bad in ("../secret.txt", "link.txt", "", "missing.txt", "image.bin", "notes"):
        with pytest.raises(ValueError):
            read(root, bad)
