"""Shared request context and busy error; no service imports."""
from contextvars import ContextVar
ACTIVE_REQUEST = ContextVar("operator_request", default="")

class BusyError(RuntimeError):
    pass
