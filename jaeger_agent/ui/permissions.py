"""Desktop tool grants, supplied to the runtime rather than installed globally.

Enabling Agent tools permits their scoped local writes (files, memory and
schedules). External and supported privileged effects ask once in the desktop
when the standalone host has no confirmation provider. Hardware retains the host policy.
Read-only admission also applies at the permission layer, including child turns.
"""
from jaeger_os.core.safety.permissions import PermissionPolicy, PermissionTier, PolicyMode, current_policy

# Explicit software operations with argument-aware prompts. Never include
# hardware or developer overrides, and never replace an embedder's provider.
DESKTOP_PRIVILEGED = frozenset({("shell", "run_shell"), ("shell", "run_shell_unsandboxed"), ("models", "download_model")})


def tool_policy(config, approvals=None):
    host = current_policy()

    class LocalWrites:
        def confirm(self, request):
            if request.tier == PermissionTier.WRITE_LOCAL:
                return config.tools_enabled and not config.read_only_tools
            from jaeger_os.core.safety.permissions import DenyAllProvider
            if (approvals is not None and host.mode == PolicyMode.NORMAL
                    and type(host.confirmation) is DenyAllProvider
                    and (request.tier == PermissionTier.EXTERNAL_EFFECT
                         or (request.tier == PermissionTier.PRIVILEGED
                             and (request.skill, request.operation) in DESKTOP_PRIVILEGED))):
                return approvals.confirm(request)
            host.check(request)
            return True

    mode = host.mode
    if mode == PolicyMode.NORMAL and (not config.tools_enabled or config.read_only_tools):
        mode = PolicyMode.READ_ONLY
    return PermissionPolicy(mode=mode, confirmation=LocalWrites())
