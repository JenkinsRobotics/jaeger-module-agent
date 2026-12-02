"""Argument-aware permission checks and honest registry metadata.

The host still decides each request. Metadata alone never grants permission.
"""
from functools import wraps
from inspect import signature
import json

from jaeger_os.core.safety.permissions import PermissionRequest, current_policy
from jaeger_os.core.tools.tool_registry import get_tool, register_tool_from_function


def scoped_permission(tier, *, skill, operation):
    """Show the exact bound arguments before invoking an effectful function."""
    def decorate(fn):
        sig = signature(fn)

        @wraps(fn)
        def checked(*args, **kwargs):
            bound = sig.bind(*args, **kwargs)
            bound.apply_defaults()
            current_policy().check(PermissionRequest(
                tier, skill, operation,
                json.dumps(bound.arguments, ensure_ascii=False, default=str),
            ))
            return fn(*args, **kwargs)

        checked.__lilith_permission__ = PermissionRequest(tier, skill, operation, "")
        return checked
    return decorate


def register_guarded_tool(*, name, guarded, **options):
    """Register a forwarding wrapper with its implementation's permission tier."""
    def decorate(fn):
        request = guarded.__lilith_permission__
        fn.__lilith_permission__ = request
        register_tool_from_function(name=name, **options)(fn)
        get_tool(name).permission_tier = request.tier.name
        return fn
    return decorate
