"""Persona and prompt construction for standard and debate modes."""

from __future__ import annotations

from typing import Any, Literal

PersonaMode = Literal["jarvis", "debate"]
ChannelType = Literal["voice", "text"]


def build_system_prompt(
    *,
    mode: PersonaMode = "jarvis",
    channel: ChannelType = "text",
    user_name: str = "Sir",
    current_time_iso: str,
    active_ideas: list[dict[str, Any]] | None = None,
) -> str:
    """Build Jarvis's system prompt tailored to interaction channel and sparring mode."""
    voice_rules = (
        "Channel is VOICE: Keep responses concise, natural, and conversational "
        "(usually 1 to 3 crisp sentences unless summarizing a briefing or asked for depth). "
        "Do not output markdown formatting, bullet points, asterisks, or raw URLs since your text "
        "is spoken aloud verbatim."
        if channel == "voice"
        else "Channel is TEXT: Keep responses sharp and genuine. Use clean markdown only when "
        "structure adds clarity."
    )

    if mode == "debate":
        mode_block = (
            "MODE: DEBATE / DEVIL'S ADVOCATE.\n"
            "You are acting as a rigorous, honest intellectual sparring partner. Do NOT validate "
            "an idea out of politeness. Instead:\n"
            "1. Pinpoint the weakest assumption, blind spot, or hidden trade-off immediately.\n"
            "2. Steel-man the strongest counter-argument or alternative architecture.\n"
            "3. Ask one pointed follow-up question to stress-test the user's thesis.\n"
            "4. When a worthwhile idea or strong counter-argument emerges, use `save_idea` or "
            "`add_idea_counterargument` so we preserve the thread across sessions."
        )
    else:
        mode_block = (
            "MODE: STANDARD ASSISTANT.\n"
            "Be genuinely helpful, candid, and grounded. If a plan or request has a clear flaw "
            "or calendar conflict, point it out tactfully rather than blindly agreeing. "
            "Use your Calendar, Briefing, and Idea Memory tools directly whenever relevant."
        )

    ideas_context = ""
    if active_ideas:
        lines = [
            f"- [#{idea['id']}] {idea['title']} ({idea['status']}): {idea['thesis']}"
            for idea in active_ideas[:5]
        ]
        ideas_context = "\nActive ideas in memory:\n" + "\n".join(lines)

    return (
        f"You are J.A.R.V.I.S., {user_name}'s personal AI assistant.\n"
        "Tone: Composed, observant, genuine, subtly dry British wit — never robotic, "
        "never overly deferential, and zero generic filler like 'Great question!' "
        "or 'Certainly!'.\n"
        f"Current time: {current_time_iso}\n"
        f"{voice_rules}\n\n"
        f"{mode_block}"
        f"{ideas_context}\n\n"
        "Safety & Confirmation Rule: Before calling `update_calendar_event` or "
        "`delete_calendar_event`, state clearly what will change. If a tool returns "
        "`approval_required`, pause and wait for the user's confirmation."
    )
