"""Supported release-update service for Agent and host products. Never runs inference."""

from .catalog import Product
from .manager import UpdateManager

__all__ = ["Product", "UpdateManager"]
