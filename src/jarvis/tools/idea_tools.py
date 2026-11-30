"""Tools for saving, sparring on, and searching persistent ideas in SQLite memory."""

from __future__ import annotations

from typing import Any

from jarvis.core.memory import MemoryStore
from jarvis.tools.registry import RiskTier, ToolRegistry, ToolSpec


def register_idea_tools(registry: ToolRegistry, memory: MemoryStore) -> None:
    """Register idea tracking and memory search tools on the given ToolRegistry."""

    async def save_idea(args: dict[str, Any]) -> dict[str, Any]:
        title = str(args.get("title", "")).strip()
        thesis = str(args.get("thesis", "")).strip()
        if not title or not thesis:
            return {"error": "Both 'title' and 'thesis' are required."}
        status = str(args.get("status", "exploring")).strip() or "exploring"
        tags = args.get("tags") or []
        return memory.save_idea(
            title=title,
            thesis=thesis,
            status=status,
            tags=[str(t) for t in tags] if isinstance(tags, list) else [],
        )

    async def add_idea_counterargument(args: dict[str, Any]) -> dict[str, Any]:
        idea_id = int(args["idea_id"])
        counter = str(args.get("counterargument", "")).strip()
        status = args.get("status")
        if not counter:
            return {"error": "'counterargument' cannot be empty."}
        updated = memory.add_idea_counterargument(
            idea_id=idea_id,
            counterargument=counter,
            status=str(status) if status else None,
        )
        if not updated:
            return {"error": f"Idea #{idea_id} was not found."}
        return updated

    async def list_active_ideas(args: dict[str, Any]) -> dict[str, Any]:
        status = args.get("status")
        limit = int(args.get("limit", 10))
        ideas = memory.list_ideas(status=str(status) if status else None, limit=limit)
        return {"ideas": ideas, "count": len(ideas)}

    async def search_past_discussions(args: dict[str, Any]) -> dict[str, Any]:
        query = str(args.get("query", "")).strip()
        if not query:
            return {"ideas": [], "messages": []}
        return memory.search_memory(query=query, limit=int(args.get("limit", 8)))

    registry.register(
        ToolSpec(
            name="save_idea",
            description=(
                "Save a new idea or project thesis to persistent memory for ongoing debate."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "Short descriptive title."},
                    "thesis": {"type": "string", "description": "Core claim or design thesis."},
                    "status": {
                        "type": "string",
                        "enum": ["exploring", "validated", "parked"],
                    },
                    "tags": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["title", "thesis"],
            },
            handler=save_idea,
            risk_tier=RiskTier.READ_ONLY,
        )
    )

    registry.register(
        ToolSpec(
            name="add_idea_counterargument",
            description="Record a counterargument, risk, or trade-off against a stored idea.",
            parameters={
                "type": "object",
                "properties": {
                    "idea_id": {"type": "integer", "description": "ID of the stored idea."},
                    "counterargument": {
                        "type": "string",
                        "description": "Concise critique, edge case, or trade-off.",
                    },
                    "status": {
                        "type": "string",
                        "enum": ["exploring", "validated", "parked"],
                    },
                },
                "required": ["idea_id", "counterargument"],
            },
            handler=add_idea_counterargument,
            risk_tier=RiskTier.READ_ONLY,
        )
    )

    registry.register(
        ToolSpec(
            name="list_active_ideas",
            description="List stored ideas and their recorded counterarguments.",
            parameters={
                "type": "object",
                "properties": {
                    "status": {"type": "string", "enum": ["exploring", "validated", "parked"]},
                    "limit": {"type": "integer", "default": 10},
                },
            },
            handler=list_active_ideas,
            risk_tier=RiskTier.READ_ONLY,
        )
    )

    registry.register(
        ToolSpec(
            name="search_past_discussions",
            description="Full-text search across past conversations and stored ideas.",
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Keywords to search for."},
                    "limit": {"type": "integer", "default": 8},
                },
                "required": ["query"],
            },
            handler=search_past_discussions,
            risk_tier=RiskTier.READ_ONLY,
        )
    )
