"""Discover stable tags from a product-owned repository; no caller-controlled refs."""

from dataclasses import dataclass
from pathlib import Path
import re
import subprocess


@dataclass(frozen=True)
class Product:
    name: str
    distribution: str
    module: str
    version: str
    repository: str
    source: Path


def number(value):
    found = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", value or "")
    return tuple(map(int, found.groups())) if found else None


def latest(product):
    result = subprocess.run(
        ["git", "ls-remote", "--tags", "--refs", product.repository + ".git"],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    if result.returncode:
        raise ValueError(
            "Could not reach the release repository. Check your connection and try again."
        )
    releases = []
    for line in result.stdout.splitlines():
        fields = line.split()
        if len(fields) != 2 or not fields[1].startswith("refs/tags/"):
            continue
        tag = fields[1].removeprefix("refs/tags/")
        if number(tag):
            releases.append((number(tag), tag, fields[0]))
    if not releases:
        raise ValueError("No stable release tags have been published yet.")
    _, tag, commit = max(releases)
    return {
        "latest_release": tag,
        "release_commit": commit,
        "release_url": product.repository + "/releases/tag/" + tag,
        "update_available": number(tag) > (number(product.version) or (0, 0, 0)),
    }
