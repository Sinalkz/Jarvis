"""Application dependency container supporting live settings reload."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import httpx

from jarvis.config import Settings, load_settings
from jarvis.core.agent import AgentEngine, ApprovalStore
from jarvis.core.briefing_service import BriefingService
from jarvis.core.memory import MemoryStore
from jarvis.core.persona import PersonaMode
from jarvis.integrations.google_calendar.client import CalendarProvider, GoogleCalendarClient
from jarvis.providers.llm.base import LLMProvider
from jarvis.providers.llm.router import build_llm_provider
from jarvis.tools.briefing_tools import register_briefing_tools
from jarvis.tools.calendar_tools import register_calendar_tools
from jarvis.tools.idea_tools import register_idea_tools
from jarvis.tools.mcp_bridge import MCPBridge
from jarvis.tools.registry import ToolRegistry


class AppContainer:
    """Holds initialized services and cleanly rebuilds adapters on settings save."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        env_file: Path | str = ".env",
        calendar_provider: CalendarProvider | None = None,
        llm_factory: Callable[[Settings, PersonaMode], LLMProvider] = build_llm_provider,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.env_file = Path(env_file)
        self.settings = settings or load_settings(self.env_file)
        self.memory = MemoryStore(self.settings.db_path)
        self.approvals = ApprovalStore()
        self._custom_calendar = calendar_provider
        self._llm_factory = llm_factory
        self._http_client = http_client
        self._build_wiring()

    def _build_wiring(self) -> None:
        if self._custom_calendar is not None:
            self.calendar: CalendarProvider = self._custom_calendar
        else:
            self.calendar = GoogleCalendarClient(
                credentials_path=self.settings.jarvis_google_credentials_path,
                token_path=self.settings.jarvis_google_token_path,
                timezone_name=self.settings.jarvis_timezone,
            )

        self.registry = ToolRegistry()
        self.mcp_bridge = MCPBridge(self.registry)
        self.briefing_service = BriefingService(
            settings=self.settings,
            memory=self.memory,
            calendar=self.calendar,
            http_client=self._http_client,
        )
        register_idea_tools(self.registry, self.memory)
        register_calendar_tools(
            self.registry,
            self.calendar,
            default_timezone=self.settings.jarvis_timezone,
        )
        register_briefing_tools(self.registry, self.briefing_service)

        self.agent = AgentEngine(
            settings=self.settings,
            memory=self.memory,
            registry=self.registry,
            approvals=self.approvals,
            llm_factory=self._llm_factory,
        )

    def reload(self, new_settings: Settings) -> None:
        """Swap active configuration and rebind Calendar/Briefing/Agent tools live."""
        self.settings = new_settings
        self._build_wiring()

    def close(self) -> None:
        self.memory.close()
