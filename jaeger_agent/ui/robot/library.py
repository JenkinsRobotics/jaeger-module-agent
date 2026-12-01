"""Default project binding. Robots may supply their own binding instead."""

from pathlib import Path
from ...core.parts import open_part
from .avatar_choice import AvatarChoice


class Library:
    def __init__(self, root, avatars=None):
        self.root = Path(root).resolve()
        self.AVATARS = Path(avatars or self.root / "avatars").resolve()
        self.choice = AvatarChoice(self.AVATARS)

    def project_root(self):
        return self.root

    def pack_looks(self):
        return open_part("animation", "pack_looks", root=self.AVATARS)[0]

    def open_pack_body(self, name, **stream):
        return open_part("animation", "open_body", **self.choice.body_request(name, stream))[0]

    def asset_path(self, relative):
        if (
            not isinstance(relative, str)
            or not relative
            or relative.startswith(("/", "~"))
            or "\\" in relative
        ):
            raise ValueError("An asset is named by its path inside this project")
        path = (self.root / relative).resolve()
        if (
            not any(path.is_relative_to(self.root / top) for top in ("assets", "scenes", "avatars"))
            or not path.is_file()
        ):
            raise ValueError(
                "The asset must be a file inside this project’s assets, scenes or avatars"
            )
        return path

    def open_asset_body(self, relative, **stream):
        path = self.asset_path(relative)
        code_roots = [self.root / "assets/math", self.AVATARS]
        if path.suffix == ".py" and not any(path.is_relative_to(p) for p in code_roots):
            raise ValueError("Code is played from assets/math and avatar packs only")
        if path.suffix == ".mscript":
            stream["params"] = {
                **(stream.get("params") or {}),
                "asset_root": str(self.root),
                "code_roots": list(map(str, code_roots)),
            }
        return open_part("animation", "open_asset_body", path=path, **stream)[0]
