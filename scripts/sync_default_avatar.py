#!/usr/bin/env python3
"""Vendor Jaeger's three visual representations from the canonical Avatar pack.

The application supplies its own identity and permissions. Archived source
media and character personas are intentionally outside this small visual bundle.
"""
import argparse
import hashlib
import json
import shutil
from pathlib import Path
import yaml


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pack", type=Path)
    args = parser.parse_args()
    source = args.pack / "avatar.yaml"
    pack = yaml.safe_load(source.read_text())
    names = ("mascot_2d", "mascot_3d", "mascot_led")
    reps = {key: pack["representations"][key] for key in names}
    if any(rep["root"] != "." or rep["presentation"]["render"]["adapter"] != "jaeger-head" for rep in reps.values()):
        raise ValueError("The default visual bundle needs the built-in Jaeger head renderer")
    target = Path(__file__).resolve().parents[1] / "jaeger_agent/ui/avatars/jaeger"
    target.mkdir(parents=True, exist_ok=True)
    assets = {}
    for rep in reps.values():
        render = rep['presentation']['render']
        if not render.get('asset'):
            raise ValueError('The Jaeger head needs its pack-owned rig asset')
        for relative in filter(None, (render.get('asset'), render.get('performance_asset'))):
            source_asset = (args.pack / relative).resolve()
            if args.pack.resolve() not in source_asset.parents:
                raise ValueError('An asset must stay inside its avatar pack')
            destination = target / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source_asset, destination)
            assets[relative] = hashlib.sha256(source_asset.read_bytes()).hexdigest()
    data = {"schema": "avatar/v1", "avatar": "jaeger", "name": "Jaeger", "version": pack["version"],
            "description": "Jaeger Agent's default visual bundle, exported from JaegerAvatar.",
            "default_profile": None, "default_representation": "mascot_2d", "profiles": {},
            "representations": reps, "sources": {}}
    (target / "avatar.yaml").write_text(yaml.safe_dump(data, sort_keys=False))
    (target / "provenance.json").write_text(json.dumps({
        "repository": "https://github.com/JenkinsRobotics/JaegerAvatar", "path": "avatars/jaeger/avatar.yaml",
        "sha256": hashlib.sha256(source.read_bytes()).hexdigest(), "representations": names, "assets": assets,
        "renderer": "jaeger-animation · jaeger-head", "rebuild": "python scripts/sync_default_avatar.py /path/to/JaegerAvatar/avatars/jaeger",
    }, indent=2) + "\n")


if __name__ == "__main__":
    main()
