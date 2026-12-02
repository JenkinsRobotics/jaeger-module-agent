"""Read-only source provenance; a checkout is never an install target."""

import subprocess


def git(root, *args):
    result = subprocess.run(
        ["git", "-C", str(root), *args], capture_output=True, text=True, timeout=20, check=False
    )
    if result.returncode:
        raise ValueError("Could not read the source checkout or reach its upstream")
    return result.stdout.strip()


def info(product, check=False, read=None):
    if not (product.source / ".git").exists():
        return {}
    read = read or (lambda *args: git(product.source, *args))
    result = {}
    try:
        branch, commit = read("branch", "--show-current"), read("rev-parse", "HEAD")
        result.update(
            branch=branch or "detached", commit=commit, dirty=bool(read("status", "--porcelain"))
        )
        if check and branch:
            remote = read("ls-remote", product.repository + ".git", "refs/heads/" + branch).split()
            if remote:
                result.update(
                    upstream_commit=remote[0],
                    differs=remote[0] != commit,
                    compare=product.repository + "/compare/" + commit + "..." + remote[0],
                )
    except (OSError, ValueError, subprocess.TimeoutExpired):
        result["source_error"] = "Source comparison unavailable; your checkout was not changed."
    return result
