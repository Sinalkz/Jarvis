"""MCP-compatible tool source interface prepared for Phase 2 system/Docker plugins."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from jarvis.tools.registry import RiskTier, ToolRegistry, ToolSpec


@dataclass(slots=True)
class MCPServerConfig:
    """Configuration for mounting an external Model Context Protocol tool server."""

    name: str
    transport: str = "stdio"  # "stdio" | "sse" | "streamable_http"
    command: str = ""
    args: list[str] = field(default_factory=list)
    url: str = ""
    default_risk_tier: RiskTier = RiskTier.SYSTEM_EXEC


@dataclass(slots=True)
class MCPToolDescriptor:
    """Normalized MCP tool schema ready for registration into ToolRegistry."""

    name: str
    description: str
    input_schema: dict[str, Any]
    risk_tier: RiskTier = RiskTier.SYSTEM_EXEC


class MCPBridge:
    """Adapter mounting external MCP tool descriptors into Jarvis's ToolRegistry."""

    def __init__(self, registry: ToolRegistry) -> None:
        self._registry = registry
        self._servers: dict[str, MCPServerConfig] = {}

    @property
    def registered_servers(self) -> list[str]:
        return sorted(self._servers)

    def register_server(
        self,
        config: MCPServerConfig,
        tools: list[MCPToolDescriptor],
        invoker: Callable[[str, dict[str, Any]], Awaitable[dict[str, Any] | str]],
    ) -> int:
        """Mount discovered MCP tools under the configured risk tier and confirmation gate."""
        self._servers[config.name] = config
        count = 0
        for tool in tools:
            namespaced = f"mcp_{config.name}_{tool.name}"

            async def _handler(
                args: dict[str, Any],
                *,
                _tool_name: str = tool.name,
            ) -> dict[str, Any] | str:
                return await invoker(_tool_name, args)

            self._registry.register(
                ToolSpec(
                    name=namespaced,
                    description=f"[{config.name}] {tool.description}",
                    parameters=tool.input_schema,
                    handler=_handler,
                    risk_tier=tool.risk_tier,
                    requires_confirmation=(tool.risk_tier != RiskTier.READ_ONLY),
                )
            )
            count += 1
        return count
