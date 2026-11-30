"""Risk-tiered tool registry with confirmation gates and audit logging."""

from __future__ import annotations

import json
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from jarvis.core.memory import MemoryStore


class RiskTier(StrEnum):
    """Execution risk classification for tools."""

    READ_ONLY = "read_only"
    MUTATING = "mutating"
    SYSTEM_EXEC = "system_exec"


@dataclass(slots=True)
class PendingApproval:
    """Action awaiting explicit user approval in the HUD or via voice."""

    id: str
    tool_call_id: str
    tool_name: str
    risk_tier: RiskTier
    arguments: dict[str, Any]
    summary: str
    created_at: str


@dataclass(slots=True)
class ToolExecutionResult:
    """Outcome of running or gating a tool invocation."""

    status: str  # "ok" | "approval_required" | "error"
    output: str
    pending_approval: PendingApproval | None = None


ToolHandler = Callable[[dict[str, Any]], Awaitable[dict[str, Any] | str]]
ActionDescriber = Callable[[dict[str, Any]], str]


@dataclass(slots=True)
class ToolSpec:
    """Definition of a callable Jarvis tool."""

    name: str
    description: str
    parameters: dict[str, Any]
    handler: ToolHandler
    risk_tier: RiskTier = RiskTier.READ_ONLY
    requires_confirmation: bool = False
    describe_action: ActionDescriber | None = None

    def to_openai_schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


@dataclass
class ToolRegistry:
    """Central registry enforcing risk tiers, confirmation gates, and audit logs."""

    _tools: dict[str, ToolSpec] = field(default_factory=dict)

    def register(self, spec: ToolSpec) -> None:
        self._tools[spec.name] = spec

    def get(self, name: str) -> ToolSpec | None:
        return self._tools.get(name)

    def list_tools(self) -> list[dict[str, Any]]:
        return [
            {
                "name": spec.name,
                "description": spec.description,
                "risk_tier": spec.risk_tier.value,
                "requires_confirmation": (
                    spec.requires_confirmation or spec.risk_tier == RiskTier.SYSTEM_EXEC
                ),
            }
            for spec in self._tools.values()
        ]

    def openai_schemas(self) -> list[dict[str, Any]]:
        return [spec.to_openai_schema() for spec in self._tools.values()]

    async def execute(
        self,
        name: str,
        arguments: dict[str, Any],
        *,
        tool_call_id: str = "",
        approved: bool = False,
        memory: MemoryStore | None = None,
    ) -> ToolExecutionResult:
        spec = self._tools.get(name)
        if spec is None:
            return ToolExecutionResult(
                status="error",
                output=json.dumps({"error": f"Unknown tool: {name}"}),
            )

        needs_gate = spec.requires_confirmation or spec.risk_tier == RiskTier.SYSTEM_EXEC
        if needs_gate and not approved:
            summary = (
                spec.describe_action(arguments)
                if spec.describe_action
                else f"Run {spec.name} with {json.dumps(arguments)}"
            )
            pending = PendingApproval(
                id=str(uuid.uuid4()),
                tool_call_id=tool_call_id or str(uuid.uuid4()),
                tool_name=spec.name,
                risk_tier=spec.risk_tier,
                arguments=arguments,
                summary=summary,
                created_at=datetime.now(UTC).isoformat(),
            )
            if memory is not None:
                memory.log_tool_audit(
                    tool_name=spec.name,
                    risk_tier=spec.risk_tier.value,
                    args=arguments,
                    decision="pending_confirmation",
                    result_summary=summary,
                )
            return ToolExecutionResult(
                status="approval_required",
                output=json.dumps(
                    {
                        "status": "approval_required",
                        "approval_id": pending.id,
                        "summary": summary,
                    }
                ),
                pending_approval=pending,
            )

        try:
            raw = await spec.handler(arguments)
            output = raw if isinstance(raw, str) else json.dumps(raw, default=str)
            decision = "approved" if approved else "auto_executed"
            if memory is not None:
                memory.log_tool_audit(
                    tool_name=spec.name,
                    risk_tier=spec.risk_tier.value,
                    args=arguments,
                    decision=decision,
                    result_summary=output[:240],
                )
            return ToolExecutionResult(status="ok", output=output)
        except Exception as exc:
            err = json.dumps({"error": str(exc)})
            if memory is not None:
                memory.log_tool_audit(
                    tool_name=spec.name,
                    risk_tier=spec.risk_tier.value,
                    args=arguments,
                    decision="error",
                    result_summary=str(exc)[:240],
                )
            return ToolExecutionResult(status="error", output=err)
