"""Read-only update discovery for source installs. Never reset or overwrite a checkout."""
import importlib.metadata
from pathlib import Path
import subprocess
import re

ROOT = Path(__file__).resolve().parents[2]
REPOSITORY = "https://github.com/JenkinsRobotics/jaeger-module-agent"


def git(*args):
    result = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True,
                            timeout=20, check=False)
    if result.returncode:
        raise ValueError("Could not read the source checkout or reach its upstream")
    return result.stdout.strip()


def info(check=False):
    try:
        version = importlib.metadata.version("jaeger-agent")
    except importlib.metadata.PackageNotFoundError:
        version = "source"
    from .. import __version__
    result = {"version": __version__, "package_version": version, "repository": REPOSITORY, "releases": REPOSITORY + "/releases",
              "installation": "manual", "migration_available": True}
    if check:
        try:
            refs = git("ls-remote", "--tags", "--refs", REPOSITORY + ".git")
            versions = []
            for line in refs.splitlines():
                match = re.search(r"refs/tags/(v?(\d+)\.(\d+)\.(\d+))$", line)
                if match:
                    versions.append((tuple(int(match[i]) for i in (2, 3, 4)), match[1]))
            if versions:
                number, tag = max(versions)
                current = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", __version__)
                result.update(latest_release=tag, release_url=REPOSITORY + "/releases/tag/" + tag,
                              update_available=bool(current and number > tuple(map(int, current.groups()))))
        except (OSError, ValueError, subprocess.TimeoutExpired):
            result["release_error"] = "Release lookup unavailable; retry when connected."
    try:
        branch, commit = git("branch", "--show-current"), git("rev-parse", "HEAD")
        result.update(branch=branch or "detached", commit=commit, dirty=bool(git("status", "--porcelain")))
        if check and branch:
            # Fixed repository URL: no shell, credentials, arbitrary URL or local git hooks.
            remote = git("ls-remote", REPOSITORY + ".git", "refs/heads/" + branch).split()
            if not remote:
                result["message"] = "This branch has no published upstream."
            else:
                result.update(upstream_commit=remote[0], differs=remote[0] != commit,
                              compare=REPOSITORY + "/compare/" + commit + "..." + remote[0])
                result["message"] = "Upstream matches this build." if remote[0] == commit else "Upstream differs from this build. Review the comparison before updating."
    except (OSError, ValueError, subprocess.TimeoutExpired):
        result["message"] = "Update check unavailable. Use the repository releases page or retry when connected."
    return result

