import pytest
from jaeger_agent.ui.workspace_files import listing, read, write, LARGEST


def test_workspace_files_refuse_paths_and_parent_symlinks(tmp_path):
    root = tmp_path / "workspace"
    (root / "notes").mkdir(parents=True)
    (root / "notes/plan.md").write_text("# Plan")
    (root / "image.bin").write_bytes(b"\xff\xfe\x00")
    (tmp_path / "secret.txt").write_text("no")
    (root / "link.txt").symlink_to(tmp_path / "secret.txt")
    (root / "directory-link").symlink_to(tmp_path, target_is_directory=True)
    assert {row["path"] for row in listing(root)} == {"notes/plan.md", "image.bin"}
    assert read(root, "notes/plan.md")["text"] == "# Plan"
    for bad in (
        "../secret.txt",
        "link.txt",
        "",
        "missing.txt",
        "image.bin",
        "notes",
        "directory-link/secret.txt",
        str(tmp_path / "secret.txt"),
    ):
        with pytest.raises(ValueError):
            read(root, bad)
    for bad in ("../escape", "link.txt", "directory-link/new.txt", str(tmp_path / "outside")):
        with pytest.raises(ValueError):
            write(root, bad, "no")
    assert not (tmp_path / "new.txt").exists()


def test_create_edit_and_stale_revision_cannot_overwrite_agent_work(tmp_path):
    saved = write(tmp_path, "notes/plan.md", "# Plan")
    with pytest.raises(ValueError, match="exists"):
        write(tmp_path, saved["path"], "clobber")
    edited = write(tmp_path, saved["path"], "Reviewed", saved["revision"])
    with pytest.raises(ValueError, match="changed"):
        write(tmp_path, saved["path"], "stale", saved["revision"])
    assert read(tmp_path, saved["path"])["text"] == "Reviewed"
    assert edited["revision"] != saved["revision"]
    with pytest.raises(ValueError):
        write(tmp_path, "big.txt", "a" * (LARGEST + 1))
    with pytest.raises(ValueError):
        write(tmp_path, "binary.txt", "\0")


def test_bounded_preview_handles_partial_utf8_but_rejects_binary(tmp_path):
    file = tmp_path / "long.txt"
    file.write_bytes(b"a" * (LARGEST - 1) + "💙".encode() + b"end")
    result = read(tmp_path, file.name)
    assert result["cut"] and result["revision"] is None and len(result["text"]) == LARGEST - 1
    file.write_bytes(b"\xff" + b"a" * (LARGEST + 1))
    with pytest.raises(ValueError):
        read(tmp_path, file.name)
