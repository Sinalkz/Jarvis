"""Tests for the risk-tiered ToolRegistry, MCP bridge, and idea memory tools."""

from __future__ import annotations

from pathlib import Path

import pytest

from jarvis.core.memory import MemoryStore
from jarvis.tools.idea_tools import register_idea_tools
from jarvis.tools.mcp_bridge import MCPBridge, MCPServerConfig, MCPToolDescriptor
from jarvis.tools.registry import RiskTier, ToolRegistry, ToolSpec


@pytest.mark.asyncio
async def test_registry_gates_mutating_and_system_exec_tools(tmp_path: Path) -> None:
    memory = MemoryStore(tmp_path / "jarvis.db")
    registry = ToolRegistry()
    executed: list[str] = []

    async def delete_fn(args: dict) -> dict:
        executed.append(args["target"])
        return {"deleted": args["target"]}

    registry.register(
        ToolSpec(
            name="delete_thing",
            description="Delete something",
            parameters={"type": "object", "properties": {"target": {"type": "string"}}},
            handler=delete_fn,
            risk_tier=RiskTier.MUTATING,
            requires_confirmation=True,
            describe_action=lambda a: f"Delete {a['target']}",
        )
    )

    gated = await registry.execute("delete_thing", {"target": "event-1"}, memory=memory)
    assert gated.status == "approval_required"
    assert gated.pending_approval is not None
    assert gated.pending_approval.summary == "Delete event-1"
    assert executed == []

    approved = await registry.execute(
        "delete_thing", {"target": "event-1"}, approved=True, memory=memory
    )
    assert approved.status == "ok"
    assert executed == ["event-1"]

    audit = memory.list_tool_audit()
    assert [a["decision"] for a in audit[:2]] == ["approved", "pending_confirmation"]
    memory.close()


@pytest.mark.asyncio
async def test_mcp_bridge_registers_system_tools_behind_confirmation() -> None:
    registry = ToolRegistry()
    bridge = MCPBridge(registry)

    async def fake_invoker(name: str, args: dict) -> dict:
        return {"tool": name, "args": args}

    count = bridge.register_server(
        MCPServerConfig(name="docker"),
        [
            MCPToolDescriptor(
                name="restart_container",
                description="Restart a Docker container",
                input_schema={"type": "object", "properties": {"id": {"type": "string"}}},
                risk_tier=RiskTier.SYSTEM_EXEC,
            )
        ],
        invoker=fake_invoker,
    )
    assert count == 1
    assert bridge.registered_servers == ["docker"]

    res = await registry.execute("mcp_docker_restart_container", {"id": "web"})
    assert res.status == "approval_required"

    res_ok = await registry.execute(
        "mcp_docker_restart_container", {"id": "web"}, approved=True
    )
    assert res_ok.status == "ok"
    assert "restart_container" in res_ok.output


@pytest.mark.asyncio
async def test_idea_tools_save_debate_and_search(tmp_path: Path) -> None:
    memory = MemoryStore(tmp_path / "jarvis.db")
    registry = ToolRegistry()
    register_idea_tools(registry, memory)

    saved = await registry.execute(
        "save_idea",
        {"title": "Edge Voice Router", "thesis": "Keep VAD local before calling cloud STT"},
    )
    assert saved.status == "ok"
    ideas_res = await registry.execute("list_active_ideas", {})
    assert "Edge Voice Router" in ideas_res.output

    counter_res = await registry.execute(
        "add_idea_counterargument",
        {"idea_id": 1, "counterargument": "Client-side AudioWorklet handles VAD with less jitter"},
    )
    assert counter_res.status == "ok"

    search_res = await registry.execute("search_past_discussions", {"query": "AudioWorklet"})
    assert "Edge Voice Router" in search_res.output
    memory.close()
