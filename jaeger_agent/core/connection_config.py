"""Portable connection settings, shared by embedded hosts and the desktop."""

from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Integration(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(pattern=r"^[a-zA-Z][a-zA-Z0-9_-]{0,47}$")
    transport: Literal["streamable_http", "stdio", "discord", "slack", "homeassistant", "fal"] = "streamable_http"
    preset: str = Field(default="custom", max_length=60)
    url: str = ""
    command: str = Field(default="", max_length=500)
    args: list[str] = Field(default_factory=list, max_length=40)
    token_env: str = Field(default="", pattern=r"^$|^[A-Za-z_][A-Za-z0-9_]*$")
    enabled: bool = False
    allowed_tools: list[str] = Field(default_factory=list, max_length=500)
    allowed_channels: list[str] = Field(default_factory=list, max_length=100)
    allowed_targets: list[str] = Field(default_factory=list, max_length=100)
    allowed_services: list[str] = Field(default_factory=list, max_length=100)
    timeout_s: float = Field(default=20, ge=1, le=120)

    @model_validator(mode="after")
    def valid_transport(self):
        if self.transport in {"streamable_http", "homeassistant"}:
            parsed = urlsplit(self.url)
            if (
                parsed.scheme not in {"http", "https"}
                or not parsed.hostname
                or parsed.username
                or parsed.password
                or parsed.fragment
                or (self.transport == "homeassistant" and (parsed.query or parsed.path not in {"", "/"}))
            ):
                raise ValueError("Use an HTTP(S) MCP endpoint without embedded credentials")
        elif self.transport == "stdio":
            if not self.command.strip() or "\x00" in self.command:
                raise ValueError("Choose the MCP server executable")
            if any(len(arg) > 2000 or "\x00" in arg for arg in self.args):
                raise ValueError("Invalid MCP command argument")
        else:
            if not self.token_env:
                raise ValueError("Choose a credential environment variable for this service")
            # Native adapters own their API hosts; credentials cannot be redirected.
            expected = {"discord": "https://discord.com/api/v10", "slack": "https://slack.com/api", "fal": "https://queue.fal.run"}[
                self.transport
            ]
            if self.url and self.url.rstrip("/") != expected:
                raise ValueError("Native messaging uses the service's fixed API endpoint")
            self.url = expected
        if self.transport == "homeassistant" and not self.token_env:
            raise ValueError("Choose a Home Assistant token environment variable")
        import re
        target_pattern = r"[a-z0-9_]+\.[a-z0-9_]+" if self.transport == "homeassistant" else r"[A-Za-z0-9_-]+(?:/[A-Za-z0-9_.-]+)+"
        if self.transport in {"homeassistant", "fal"} and any(not re.fullmatch(target_pattern, target) or any(part in {".", ".."} for part in target.split("/")) for target in self.allowed_targets):
            raise ValueError("Use valid entity IDs or model endpoint IDs")
        if any(not re.fullmatch(r"[a-z0-9_]+\.[a-z0-9_]+", service) for service in self.allowed_services):
            raise ValueError("Use domain.service names")
        if any(not name.strip() or len(name) > 200 for name in self.allowed_tools):
            raise ValueError("Use valid tool names")
        if any(not name.strip() or len(name) > 100 for name in self.allowed_channels):
            raise ValueError("Use valid channel IDs")
        return self
