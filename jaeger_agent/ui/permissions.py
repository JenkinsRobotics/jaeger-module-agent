"""Desktop tool grants, supplied to the runtime rather than installed globally.

Enabling Agent tools permits their scoped local writes (files, memory and
schedules). External, hardware and privileged effects retain the host policy.
Read-only admission also applies at the permission layer, including child turns.
"""
from jaeger_os.core.safety.permissions import PermissionPolicy, PermissionTier, PolicyMode, current_policy


def tool_policy(config, approvals=None):
    host = current_policy()

    class LocalWrites:
        def confirm(self, request):
            if request.tier == PermissionTier.WRITE_LOCAL:
                return config.tools_enabled and not config.read_only_tools
            from jaeger_os.core.safety.permissions import DenyAllProvider
            if (approvals is not None and host.mode == PolicyMode.NORMAL
                    and type(host.confirmation) is DenyAllProvider
                    and request.tier == PermissionTier.EXTERNAL_EFFECT):
                return approvals.confirm(request)
            host.check(request)
            return True

    mode = host.mode
    if mode == PolicyMode.NORMAL and (not config.tools_enabled or config.read_only_tools):
        mode = PolicyMode.READ_ONLY
    return PermissionPolicy(mode=mode, confirmation=LocalWrites())
