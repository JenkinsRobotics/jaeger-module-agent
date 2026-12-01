"""Read-only update discovery for source installs. Never reset or overwrite a checkout."""
import importlib.metadata
from pathlib import Path
import subprocess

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
    result = {"version": version, "repository": REPOSITORY, "releases": REPOSITORY + "/releases"}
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
    except (ValueError, subprocess.TimeoutExpired):
        result["message"] = "Update check unavailable. Use the repository releases page or retry when connected."
    return result

