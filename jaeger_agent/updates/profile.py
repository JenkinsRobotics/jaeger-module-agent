"""Installation ownership and extras from distribution metadata, not import probes."""

import importlib.metadata as metadata
import json
import os
from pathlib import Path
import sys
import tempfile
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name


def read(path):
    try:
        value = json.loads(Path(path).read_text())
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        json.dump(value, stream, indent=2)
        stream.flush()
        os.fsync(stream.fileno())
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def extras(product, prefix=None):
    """Old pip installs lack requested extras. Expose metadata-derived suggestions for review.

    Once the user confirms a profile, keep that exact list for subsequent releases.
    New dependencies in an extra are then resolved by pip from the NEW metadata.
    """
    prefix = Path(prefix or sys.prefix)
    recorded = read(prefix / ".jaeger-update-profile.json").get(product.distribution)
    try:
        dist = metadata.distribution(product.distribution)
    except metadata.PackageNotFoundError:
        return {"extras": [], "available_extras": [], "extras_source": "unrecorded"}
    available = sorted(set(dist.metadata.get_all("Provides-Extra") or []) - {"dev"})
    if isinstance(recorded, list):
        return {"extras": recorded, "available_extras": available, "extras_source": "recorded"}
    requirements = [Requirement(row) for row in dist.requires or []]
    selected = []
    for extra in available:
        optional = [
            r
            for r in requirements
            if r.marker
            and r.marker.evaluate({"extra": extra})
            and not r.marker.evaluate({"extra": ""})
        ]

        def installed(r):
            try:
                return metadata.version(r.name) in r.specifier
            except metadata.PackageNotFoundError:
                return False

        if optional and all(installed(r) for r in optional):
            selected.append(extra)
    return {"extras": selected, "available_extras": available, "extras_source": "review"}


def policy(product, *, project=None, prefix=None):
    prefix = Path(prefix or sys.prefix)
    if os.name == "nt":
        return (
            "managed",
            "Windows installations are updated through their installer; in-app environment replacement is currently supported on macOS and Linux.",
        )
    if (product.source / ".git").exists():
        return "source", "Source checkout: update through Git, rebuild, then relaunch."
    if project:
        return "managed", "This project pins its runtime. Update through the project installer."
    if os.environ.get("JAEGER_MANAGED_INSTALL"):
        return (
            "managed",
            "This Applications bundle is managed by its installer. Rebuild or update that bundle explicitly.",
        )
    try:
        direct = json.loads(
            metadata.distribution(product.distribution).read_text("direct_url.json") or "{}"
        )
        if direct.get("dir_info", {}).get("editable"):
            return "source", "Editable source install: update through Git and rebuild."
    except metadata.PackageNotFoundError:
        return "managed", "No installed product distribution was found. Use the product installer."
    # A host pin owns its dependency; never independently upgrade Agent under it.
    for dist in metadata.distributions():
        if canonicalize_name(dist.metadata.get("Name", "")) == canonicalize_name(
            product.distribution
        ):
            continue
        for row in dist.requires or []:
            requirement = Requirement(row)
            if canonicalize_name(requirement.name) == canonicalize_name(product.distribution) and (
                not requirement.marker or requirement.marker.evaluate({"extra": ""})
            ):
                return (
                    "managed",
                    f"Managed by {dist.metadata['Name']}; update that application as a whole.",
                )
    if not (prefix / "pyvenv.cfg").is_file():
        return (
            "managed",
            "Use a dedicated virtual environment or the product installer to update this installation.",
        )
    if "include-system-site-packages = true" in (prefix / "pyvenv.cfg").read_text().lower():
        return "managed", "This environment shares system packages; update through its installer."
    return (
        "package",
        "Packaged install. Updates are prepared separately; your current app remains available until restart.",
    )
