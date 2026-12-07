"""OS confinement for shell commands: macOS Seatbelt (`sandbox-exec`), off unless the setting turns it on.

A confined command may read the disk except secret stores, write only inside the roots it is given (the
workspace and its scratch directory), and reach the network only on loopback. Children inherit the profile.

`AgentConfig.shell_sandbox` turns it on; `AgentRuntime` passes that here with `configure`. When it is on
and this machine cannot confine a command, `confine` raises: the caller refuses to run rather than run
unconfined.

Ported from Jaeger AI's `jaeger_authority.sandbox` (base policy adapted from Chromium / openai-codex,
Apache-2.0).

# ponytail: macOS only. Add Linux `bwrap` and a container backend (both in the source) when the Agent is
# run with the setting on somewhere other than a Mac; until then such a host refuses confined commands.
# ponytail: no network switch. Add an `allow_network` setting if "confined but online" is wanted; today a
# command that needs the network uses the approved `unsandboxed` escape.
"""
import json
import sys
from pathlib import Path

SEATBELT = Path("/usr/bin/sandbox-exec")
SECRET_DIRS = (".ssh", ".aws", ".gnupg", ".kube")

_enabled = False

_BASE = r"""(version 1)
(deny default)

; Child processes inherit parent policy
(allow process-exec)
(allow process-fork)
(allow signal (target same-sandbox))
(allow process-info* (target same-sandbox))

; Standard read-only sysctls needed by Python, git, Node, Rust, and macOS frameworks
(allow sysctl-read
  (sysctl-name "hw.activecpu")
  (sysctl-name "hw.busfrequency_compat")
  (sysctl-name "hw.byteorder")
  (sysctl-name "hw.cacheconfig")
  (sysctl-name "hw.cachelinesize_compat")
  (sysctl-name "hw.cpufamily")
  (sysctl-name "hw.cpufrequency_compat")
  (sysctl-name "hw.cputype")
  (sysctl-name "hw.l1dcachesize_compat")
  (sysctl-name "hw.l1icachesize_compat")
  (sysctl-name "hw.l2cachesize_compat")
  (sysctl-name "hw.l3cachesize_compat")
  (sysctl-name "hw.logicalcpu_max")
  (sysctl-name "hw.machine")
  (sysctl-name "hw.model")
  (sysctl-name "hw.memsize")
  (sysctl-name "hw.ncpu")
  (sysctl-name "hw.nperflevels")
  (sysctl-name-prefix "hw.optional.arm.")
  (sysctl-name-prefix "hw.optional.armv8_")
  (sysctl-name "hw.packages")
  (sysctl-name "hw.pagesize_compat")
  (sysctl-name "hw.pagesize")
  (sysctl-name "hw.physicalcpu")
  (sysctl-name "hw.physicalcpu_max")
  (sysctl-name "hw.logicalcpu")
  (sysctl-name "hw.cpufrequency")
  (sysctl-name "hw.tbfrequency_compat")
  (sysctl-name "hw.vectorunit")
  (sysctl-name "machdep.cpu.brand_string")
  (sysctl-name "kern.argmax")
  (sysctl-name "kern.hostname")
  (sysctl-name "kern.maxfilesperproc")
  (sysctl-name "kern.maxproc")
  (sysctl-name "kern.osproductversion")
  (sysctl-name "kern.osrelease")
  (sysctl-name "kern.ostype")
  (sysctl-name "kern.osvariant_status")
  (sysctl-name "kern.osversion")
  (sysctl-name "kern.secure_kernel")
  (sysctl-name "kern.sysv.semmns")
  (sysctl-name "kern.usrstack64")
  (sysctl-name "kern.version")
  (sysctl-name "sysctl.proc_cputype")
  (sysctl-name "vm.loadavg")
  (sysctl-name-prefix "hw.perflevel")
  (sysctl-name-prefix "kern.proc.pgrp.")
  (sysctl-name-prefix "kern.proc.pid.")
  (sysctl-name-prefix "net.routetable.")
)

; User lookup & Python multiprocessing semaphores
(allow mach-lookup
  (global-name "com.apple.system.opendirectoryd.libinfo")
  (global-name "com.apple.PowerManagement.control")
)
(allow ipc-posix-sem)

; Interactive PTY support
(allow pseudo-tty)
(allow file-read* file-write* file-ioctl (literal "/dev/ptmx"))
(allow file-read* file-write*
  (require-all
    (regex #"^/dev/ttys[0-9]+")
    (extension "com.apple.sandbox.pty")))
(allow file-ioctl (regex #"^/dev/ttys[0-9]+"))

; Writes are denied by (deny default); the only ones allowed are /dev/null and the roots added below.
(allow file-write-data
  (require-all
    (path "/dev/null")
    (vnode-type CHARACTER-DEVICE)))

; Loopback and local IPC only (a local test server); nothing leaves the machine.
(allow network-bind (local ip "localhost:*"))
(allow network-inbound (local ip "localhost:*"))
(allow network-outbound (remote ip "localhost:*"))
(allow network* (local unix))
"""


def configure(enabled):
    """Set by the runtime from its config. Process-wide: the last runtime built decides."""
    global _enabled
    _enabled = bool(enabled)


def enabled():
    return _enabled


def _forms(path):
    """The path as written and as resolved, so a symlink names no way round a rule."""
    path = Path(path).expanduser()
    return dict.fromkeys((path.absolute(), path.resolve(strict=False)))


def _quote(path):
    return json.dumps(str(path), ensure_ascii=True)


def profile(writable, secrets=()):
    """The Seatbelt profile text. Later rules win, so the order below is the policy."""
    lines = [_BASE, "(allow file-read*)"]
    for root in writable:
        for path in _forms(root):
            lines.append(f"(allow file-write* (subpath {_quote(path)}))")
            # A repository's hooks and config run later, outside any sandbox.
            lines.append(f"(deny file-write* (subpath {_quote(path / '.git')}))")
    for secret in [Path.home() / name for name in SECRET_DIRS] + list(secrets):
        for path in _forms(secret):
            lines.append(f"(deny file-read* file-write* (subpath {_quote(path)}))")
            # Moving an ancestor away would let a symlink stand in for the denied path.
            for parent in path.parents:
                if parent != Path("/"):
                    lines.append(f"(deny file-write-unlink (literal {_quote(parent)}))")
    return "\n".join(dict.fromkeys(lines))


def confine(argv, writable, secrets=()):
    """`argv` wrapped to run confined. Raises PermissionError when this machine cannot confine it."""
    if not argv:
        raise ValueError("Nothing to run")
    if sys.platform != "darwin" or not SEATBELT.is_file():
        raise PermissionError("The shell sandbox is on, but this machine has no sandbox-exec to confine a command with.")
    return [str(SEATBELT), "-p", profile(writable, secrets), *argv]
