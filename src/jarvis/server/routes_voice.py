"""Bidirectional WebSocket voice endpoint with streaming STT, TTS, and barge-in."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
from collections.abc import AsyncIterator
from typing import Any, Literal

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from jarvis.core.persona import PersonaMode
from jarvis.providers.voice.elevenlabs_stt import ElevenLabsSTTStream
from jarvis.providers.voice.elevenlabs_tts import ElevenLabsTTSStream
from jarvis.providers.voice.openrouter_voice import (
    OpenRouterSTTClient,
    OpenRouterTTSClient,
    PCMUtteranceBuffer,
)
from jarvis.server.state import AppContainer

router = APIRouter(tags=["voice"])


class VoiceSession:
    """Manages one WebSocket voice connection's STT, LLM, TTS, and barge-in lifecycle."""

    def __init__(
        self,
        websocket: WebSocket,
        container: AppContainer,
        *,
        conversation_id: str,
        mode: PersonaMode = "jarvis",
        voice_mode: Literal["hands_free", "push_to_talk"] = "hands_free",
    ) -> None:
        self.ws = websocket
        self.container = container
        self.conversation_id = conversation_id
        self.mode: PersonaMode = mode
        self.voice_mode: Literal["hands_free", "push_to_talk"] = voice_mode
        self.use_tts: bool = True

        self._send_lock = asyncio.Lock()
        self._stt: ElevenLabsSTTStream | None = None
        self._stt_reader_task: asyncio.Task[None] | None = None
        self._stt_task: asyncio.Task[None] | None = None
        self._pcm_buffer = PCMUtteranceBuffer()
        self._turn_task: asyncio.Task[None] | None = None
        self._tts: ElevenLabsTTSStream | OpenRouterTTSClient | None = None
        self._warned_no_stt = False

    async def send_json(self, payload: dict[str, Any]) -> None:
        async with self._send_lock:
            with contextlib.suppress(Exception):
                await self.ws.send_json(payload)

    async def interrupt(self) -> None:
        """Immediately abort active TTS synthesis and agent turn on user barge-in."""
        if self._tts is not None:
            await self._tts.abort()
            self._tts = None
        if self._turn_task is not None and not self._turn_task.done():
            self._turn_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._turn_task
        self._turn_task = None
        await self.send_json({"type": "interrupted"})
        await self.send_json({"type": "state", "state": "listening"})

    async def ensure_stt(self) -> ElevenLabsSTTStream | None:
        if self._stt is not None:
            return self._stt
        if not self.container.settings.has_elevenlabs_key():
            return None

        strategy: Literal["vad", "manual"] = (
            "vad" if self.voice_mode == "hands_free" else "manual"
        )
        stt = ElevenLabsSTTStream(
            api_key=self.container.settings.elevenlabs_api_key,
            model_id=self.container.settings.elevenlabs_stt_model,
            commit_strategy=strategy,
        )
        try:
            await stt.connect()
        except Exception as exc:
            await self.send_json({"type": "error", "message": f"STT connection error: {exc}"})
            return None

        self._stt = stt
        self._stt_reader_task = asyncio.create_task(self._read_stt_events(stt))
        return stt

    async def handle_audio_chunk(self, pcm: bytes) -> None:
        settings = self.container.settings
        if settings.has_elevenlabs_key():
            stt = await self.ensure_stt()
            if stt is not None:
                await stt.send_pcm(pcm)
            return

        if settings.has_openrouter_key():
            manual_only = self.voice_mode == "push_to_talk"
            utterance = self._pcm_buffer.push(pcm, manual_only=manual_only)
            if utterance:
                self._dispatch_openrouter_stt(utterance)
            return

        if not self._warned_no_stt:
            self._warned_no_stt = True
            await self.send_json(
                {
                    "type": "info",
                    "message": (
                        "Add OPENROUTER_API_KEY or ELEVENLABS_API_KEY in Setup Wizard for "
                        "voice transcription, or use typed chat."
                    ),
                }
            )

    async def commit_audio(self) -> None:
        settings = self.container.settings
        if settings.has_elevenlabs_key():
            if self._stt is not None:
                await self._stt.commit()
            return
        if settings.has_openrouter_key():
            utterance = self._pcm_buffer.flush()
            if utterance:
                self._dispatch_openrouter_stt(utterance)

    def _dispatch_openrouter_stt(self, pcm_bytes: bytes) -> None:
        if self._stt_task is not None and not self._stt_task.done():
            self._stt_task.cancel()
        self._stt_task = asyncio.create_task(self._transcribe_openrouter_utterance(pcm_bytes))

    async def _transcribe_openrouter_utterance(self, pcm_bytes: bytes) -> None:
        settings = self.container.settings
        client = OpenRouterSTTClient(
            api_key=settings.openrouter_api_key,
            model=settings.openrouter_stt_model,
            http_client=self.container.http_client,
        )
        await self.send_json({"type": "partial_transcript", "text": "Transcribing..."})
        try:
            text = await client.transcribe_pcm(pcm_bytes)
        except asyncio.CancelledError:
            await self.send_json({"type": "partial_transcript", "text": ""})
            return
        except Exception as exc:
            await self.send_json({"type": "partial_transcript", "text": ""})
            await self.send_json({"type": "error", "message": f"OpenRouter STT error: {exc}"})
            return

        if not text:
            await self.send_json({"type": "partial_transcript", "text": ""})
            return
        await self.send_json({"type": "committed_transcript", "text": text})
        await self.start_turn(text)

    async def close_stt(self) -> None:
        if self._stt_task is not None and not self._stt_task.done():
            self._stt_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._stt_task
        self._stt_task = None
        if self._stt_reader_task is not None and not self._stt_reader_task.done():
            self._stt_reader_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._stt_reader_task
        self._stt_reader_task = None
        if self._stt is not None:
            await self._stt.close()
            self._stt = None
        self._pcm_buffer.flush()

    async def _read_stt_events(self, stt: ElevenLabsSTTStream) -> None:
        try:
            async for ev in stt.events():
                if ev.type == "partial":
                    await self.send_json({"type": "partial_transcript", "text": ev.text})
                elif ev.type == "committed":
                    await self.send_json({"type": "committed_transcript", "text": ev.text})
                    await self.start_turn(ev.text)
                elif ev.type == "error":
                    await self.send_json({"type": "error", "message": ev.text})
        except asyncio.CancelledError:
            return

    async def start_turn(self, user_text: str) -> None:
        await self.interrupt()
        self._turn_task = asyncio.create_task(self._run_turn(user_text))

    def _build_tts_backend(
        self,
    ) -> tuple[str, ElevenLabsTTSStream | OpenRouterTTSClient] | None:
        settings = self.container.settings
        if not self.use_tts:
            return None
        if settings.has_elevenlabs_key():
            return (
                "audio_chunk",
                ElevenLabsTTSStream(
                    api_key=settings.elevenlabs_api_key,
                    voice_id=settings.elevenlabs_voice_id,
                    model_id=settings.elevenlabs_tts_model,
                ),
            )
        if settings.has_openrouter_key():
            return (
                "audio_mp3_chunk",
                OpenRouterTTSClient(
                    api_key=settings.openrouter_api_key,
                    model=settings.openrouter_tts_model,
                    voice=settings.openrouter_tts_voice,
                    http_client=self.container.http_client,
                ),
            )
        return None

    async def _stream_tts_from_queue(
        self,
        tts: ElevenLabsTTSStream | OpenRouterTTSClient,
        event_type: str,
        queue: asyncio.Queue[str | None],
    ) -> None:
        async def _token_gen() -> AsyncIterator[str]:
            while True:
                item = await queue.get()
                if item is None:
                    break
                yield item

        try:
            async for chunk in tts.stream_audio(_token_gen()):
                await self.send_json(
                    {
                        "type": event_type,
                        "audio_base_64": base64.b64encode(chunk).decode("ascii"),
                    }
                )
            await self.send_json({"type": "audio_end"})
        except asyncio.CancelledError:
            await tts.abort()
        except Exception as exc:
            await self.send_json({"type": "error", "message": f"TTS error: {exc}"})
            await self.send_json({"type": "audio_end"})

    async def _run_turn(self, user_text: str) -> None:
        await self.send_json({"type": "state", "state": "thinking"})
        tts_spec = self._build_tts_backend()
        tts_queue: asyncio.Queue[str | None] | None = None
        tts_task: asyncio.Task[None] | None = None

        if tts_spec is not None:
            event_type, tts = tts_spec
            self._tts = tts
            tts_queue = asyncio.Queue()
            tts_task = asyncio.create_task(self._stream_tts_from_queue(tts, event_type, tts_queue))

        full_text = ""
        started_speaking = False
        try:
            async for ev in self.container.agent.stream_turn(
                conversation_id=self.conversation_id,
                user_text=user_text,
                mode=self.mode,
                channel="voice",
            ):
                ev_type = ev["type"]
                if ev_type == "text_delta":
                    delta = ev["text"]
                    if not started_speaking:
                        started_speaking = True
                        await self.send_json({"type": "state", "state": "speaking"})
                    await self.send_json({"type": "assistant_delta", "text": delta})
                    if tts_queue is not None:
                        await tts_queue.put(delta)
                elif ev_type == "done":
                    full_text = ev["full_text"]
                    await self.send_json(
                        {
                            "type": "turn_done",
                            "conversation_id": self.conversation_id,
                            "full_text": full_text,
                        }
                    )
                else:
                    await self.send_json(ev)

            if tts_queue is not None and tts_task is not None:
                await tts_queue.put(None)
                await tts_task
            elif self.use_tts and full_text:
                await self.send_json({"type": "browser_tts", "text": full_text})
        except asyncio.CancelledError:
            if tts_task is not None and not tts_task.done():
                tts_task.cancel()
            raise
        finally:
            self._tts = None
            await self.send_json({"type": "state", "state": "idle"})

    async def speak_only(self, text: str) -> None:
        """Speak arbitrary pre-generated text (e.g., Daily Briefing summary)."""
        await self.interrupt()

        async def _speak() -> None:
            await self.send_json({"type": "state", "state": "speaking"})
            tts_spec = self._build_tts_backend()
            if tts_spec is not None:
                event_type, tts = tts_spec
                self._tts = tts
                q: asyncio.Queue[str | None] = asyncio.Queue()
                await q.put(text)
                await q.put(None)
                await self._stream_tts_from_queue(tts, event_type, q)
                self._tts = None
            else:
                await self.send_json({"type": "browser_tts", "text": text})
            await self.send_json({"type": "state", "state": "idle"})

        self._turn_task = asyncio.create_task(_speak())


@router.websocket("/ws/voice")
async def voice_websocket(websocket: WebSocket) -> None:
    await websocket.accept()
    container: AppContainer = websocket.app.state.container
    qp = websocket.query_params
    conv = container.memory.ensure_conversation(qp.get("conversation_id") or None)
    mode: PersonaMode = "debate" if qp.get("mode") == "debate" else "jarvis"
    vmode: Literal["hands_free", "push_to_talk"] = (
        "push_to_talk" if qp.get("voice_mode") == "push_to_talk" else "hands_free"
    )

    session = VoiceSession(
        websocket,
        container,
        conversation_id=conv["id"],
        mode=mode,
        voice_mode=vmode,
    )
    await session.send_json({"type": "session", "conversation_id": conv["id"]})

    try:
        while True:
            raw = await websocket.receive_text()
            msg = json.loads(raw)
            msg_type = msg.get("type")

            if msg_type == "audio_chunk" and msg.get("audio_base_64"):
                pcm = base64.b64decode(msg["audio_base_64"])
                await session.handle_audio_chunk(pcm)
            elif msg_type == "commit_turn":
                await session.commit_audio()
            elif msg_type == "interrupt":
                await session.interrupt()
            elif msg_type == "text_turn":
                text = str(msg.get("text") or "").strip()
                if text:
                    await session.start_turn(text)
            elif msg_type == "speak_text":
                text = str(msg.get("text") or "").strip()
                if text:
                    await session.speak_only(text)
            elif msg_type == "set_config":
                if msg.get("mode") in ("jarvis", "debate"):
                    session.mode = msg["mode"]
                if msg.get("voice_mode") in ("hands_free", "push_to_talk"):
                    next_vm = msg["voice_mode"]
                    if next_vm != session.voice_mode:
                        session.voice_mode = next_vm
                        await session.close_stt()
                if "use_tts" in msg:
                    session.use_tts = bool(msg["use_tts"])
                if msg.get("conversation_id"):
                    c_row = container.memory.ensure_conversation(str(msg["conversation_id"]))
                    session.conversation_id = c_row["id"]
    except WebSocketDisconnect:
        pass
    finally:
        await session.interrupt()
        await session.close_stt()
