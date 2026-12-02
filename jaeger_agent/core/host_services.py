"""Optional host services scoped to one runtime turn, including its helpers.

An embedding application supplies callbacks, never module imports or globals.
Permissions remain enforced by the calling tools and the host's policy.
"""
from contextlib import contextmanager
from contextvars import ContextVar

_services = ContextVar("agent_host_services", default={})


def service(name):
    return _services.get().get(name)


@contextmanager
def use_services(services):
    token = _services.set(services)
    try:
        yield
    finally:
        _services.reset(token)
