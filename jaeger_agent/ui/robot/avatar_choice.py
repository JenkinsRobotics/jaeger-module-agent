"""Resolve a project's pack name through the animation slot's public reader."""

from pathlib import Path
import re
from ...core.parts import open_part


class AvatarChoice:
    def __init__(self, avatars):
        self.avatars = Path(avatars).resolve()

    def resolve(self, name):
        pack, _, look = (name or "").partition("/")
        folder = (self.avatars / pack).resolve()
        if (
            not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", pack)
            or not folder.is_relative_to(self.avatars)
            or not (folder / "avatar.yaml").is_file()
        ):
            raise ValueError(f"No avatar pack {pack!r} in {self.avatars}")
        data, _ = open_part("animation", "describe_pack", pack=folder)
        if look and look not in data.get("representations", {}):
            raise ValueError(f"{pack} has no look {look!r}")
        return folder, look or None

    def body_request(self, name, stream):
        pack, representation = self.resolve(name)
        return dict(pack=pack, representation=representation, **stream)
