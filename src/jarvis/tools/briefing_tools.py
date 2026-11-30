"""Tool wrapper exposing Daily Briefing generation to Jarvis's agent loop."""

from __future__ import annotations

from typing import Any

from jarvis.core.briefing_service import BriefingService
from jarvis.tools.registry import RiskTier, ToolRegistry, ToolSpec


def register_briefing_tools(registry: ToolRegistry, service: BriefingService) -> None:
    """Register the daily briefing generator tool."""

    async def generate_daily_briefing(args: dict[str, Any]) -> dict[str, Any]:
        force = bool(args.get("force_refresh", False))
        return await service.generate_daily_briefing(force_refresh=force)

    registry.register(
        ToolSpec(
            name="generate_daily_briefing",
            description=(
                "Compile today's morning briefing (Google Calendar agenda, conflicts, "
                "open ideas, local weather, and configured news headlines)."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "force_refresh": {
                        "type": "boolean",
                        "default": False,
                        "description": "Bypass today's cached briefing and pull live data.",
                    }
                },
            },
            handler=generate_daily_briefing,
            risk_tier=RiskTier.READ_ONLY,
        )
    )
