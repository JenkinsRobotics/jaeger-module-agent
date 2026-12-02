"""Update discovery, and installing a release into a packaged install. Never reset or overwrite a checkout."""
import importlib.metadata
import importlib.util
from pathlib import Path
import subprocess
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
REPOSITORY = "https://github.com/JenkinsRobotics/jaeger-module-agent"


def git(*args):
    result = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True,
                            timeout=20, check=False)
    if result.returncode:
        raise ValueError("Could not read the source checkout or reach its upstream")
    return result.stdout.strip()


def checkout():
    """A source checkout is updated through Git by its owner; only a packaged install is updated here."""
    return (ROOT / ".git").exists()


def install(tag):
    """Install the newest published release into this Python environment. The app must be restarted after."""
    if checkout():
        raise ValueError("This is a source checkout; update it through Git")
    found = info(check=True)
    if not found.get("update_available"):
        raise ValueError(found.get("release_error") or "No newer release is published")
    if tag != found["latest_release"]:  # only the release just looked up, never a ref the page names
        raise ValueError("Check for updates again; the newest release changed")
    # ponytail: asks again for the extras whose packages are here; a brand-new extra is added by hand.
    extras = [name for name, module in (("desktop", "webview"), ("mcp", "mcp")) if importlib.util.find_spec(module)]
    wanted = f"jaeger-agent[{','.join(extras)}] @ git+{REPOSITORY}.git@{tag}"
    done = subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", wanted],
                          capture_output=True, text=True, timeout=1800, check=False)
    if done.returncode:
        raise ValueError("The release did not install; the current version is unchanged. " + done.stderr.strip()[-400:])
    return {"ok": True, "installed": tag, "message": f"{tag} is installed. Quit and reopen the app to use it."}


def info(check=False):
    try:
        version = importlib.metadata.version("jaeger-agent")
    except importlib.metadata.PackageNotFoundError:
        version = "source"
    from .. import __version__
    result = {"version": __version__, "package_version": version, "repository": REPOSITORY, "releases": REPOSITORY + "/releases",
              "installation": "manual" if checkout() else "package", "can_install": not checkout(),
              "migration_available": True}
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
    if not checkout():
        result["message"] = "Installed as a package. A newer release can be installed here."
        return result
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

