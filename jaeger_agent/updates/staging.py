"""Prepare and validate a replacement environment without touching running code or data."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
import uuid
from .profile import read, write


def python_at(prefix):
    return Path(prefix) / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def clean_env():
    env = os.environ.copy()
    for name in ("PYTHONHOME", "PYTHONPATH", "__PYVENV_LAUNCHER__"):
        env.pop(name, None)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PIP_DISABLE_PIP_VERSION_CHECK"] = "1"
    return env


def run(command, *, timeout=1800):
    result = subprocess.run(
        command,
        capture_output=True,
        text=True,
        timeout=timeout,
        env=clean_env(),
        cwd=Path.home(),
        check=False,
    )
    if result.returncode:
        # URLs may contain credentials from an owner's pip configuration.
        import re

        reason = re.sub(r"https?://[^\s]+", "[package source]", result.stderr.strip()[-1600:])
        raise ValueError(reason or "The package installer failed.")
    return result.stdout


def stage(product, tag, commit, selected, progress, *, prefix=None):
    prefix = Path(prefix or sys.prefix).absolute()
    staged = prefix.parent / ("." + prefix.name + "-update-" + uuid.uuid4().hex[:12])
    try:
        progress("Preparing an isolated copy of the application environment…")
        # No hardlinks: pip/build hooks must never be able to alter the current environment.
        shutil.copytree(
            prefix,
            staged,
            symlinks=True,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".jaeger-update.lock"),
        )
        python = python_at(staged)
        profile = read(staged / ".jaeger-update-profile.json")
        profile[product.distribution] = selected
        write(staged / ".jaeger-update-profile.json", profile)
        progress(f"Downloading and installing {tag}…")
        suffix = "[" + ",".join(selected) + "]" if selected else ""
        wanted = f"{product.distribution}{suffix} @ git+{product.repository}.git@{commit}"
        # Uninstall ONLY in the staging environment. This makes an explicit same-version
        # reinstall refetch code without needlessly reinstalling all heavy dependencies.
        run([str(python), "-m", "pip", "uninstall", "-y", product.distribution])
        run(
            [
                str(python),
                "-m",
                "pip",
                "install",
                "--no-cache-dir",
                "--report",
                str(staged / ".jaeger-install-report.json"),
                wanted,
            ]
        )
        progress("Verifying the installed release and dependencies…")
        run([str(python), "-m", "pip", "check"], timeout=120)
        script = (
            f"import importlib, importlib.metadata as m; "
            f"assert m.version({product.distribution!r}) == {tag.lstrip('v')!r}; "
            f"importlib.import_module({product.module!r})"
        )
        run([str(python), "-c", script], timeout=120)
        # pip-created scripts point at staging; activation relocates to the original path.
        for file in (staged / ("Scripts" if os.name == "nt" else "bin")).iterdir():
            if file.is_symlink() or not file.is_file():
                continue
            data = file.read_bytes()
            if str(staged).encode() in data and (data.startswith(b"#!")):
                file.write_bytes(data.replace(str(staged).encode(), str(prefix).encode()))
        return {
            "staged": str(staged),
            "environment": str(prefix),
            "tag": tag,
            "distribution": product.distribution,
            "module": product.module,
        }
    except BaseException:
        shutil.rmtree(staged, ignore_errors=True)
        raise
