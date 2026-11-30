"""ElevenLabs WebSocket streaming TTS with sentence chunking and barge-in abort."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import re
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import urlencode

import httpx
import websockets

_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_MD_DECOR_RE = re.compile(r"[`*_~]+")
_HEADING_RE = re.compile(r"(?m)^#{1,6}\s+")


def strip_markdown_for_speech(text: str) -> str:
    """Remove markdown syntax so spoken TTS output sounds natural."""
    cleaned = _MD_LINK_RE.sub(r"\1", text)
    cleaned = _HEADING_RE.sub("", cleaned)
    cleaned = _MD_DECOR_RE.sub("", cleaned)
    return cleaned


class SentenceChunker:
    """Incrementally breaks LLM token deltas into natural low-latency TTS phrases."""

    def __init__(
        self,
        *,
        min_clause_chars: int = 28,
        first_clause_chars: int | None = None,
    ) -> None:
        self._buf = ""
        self._min_clause_chars = min_clause_chars
        self._first_clause_chars = first_clause_chars
        self._emitted_count = 0

    def push(self, delta: str) -> list[str]:
        if not delta:
            return []
        self._buf += delta
        chunks: list[str] = []

        while self._buf:
            split_idx = self._find_split_index()
            if split_idx is None:
                break
            raw_piece = self._buf[: split_idx + 1]
            self._buf = self._buf[split_idx + 1 :].lstrip()
            cleaned = strip_markdown_for_speech(raw_piece).strip()
            if cleaned:
                chunks.append(cleaned)
                self._emitted_count += 1
        return chunks

    def flush(self) -> str | None:
        cleaned = strip_markdown_for_speech(self._buf).strip()
        self._buf = ""
        return cleaned or None

    def _find_split_index(self) -> int | None:
        clause_limit = (
            self._first_clause_chars
            if self._emitted_count == 0 and self._first_clause_chars is not None
            else self._min_clause_chars
        )
        for i, ch in enumerate(self._buf):
            if ch in ".!?\n":
                # Keep numbers like 3.14 together when followed directly by a digit.
                if ch == "." and i + 1 < len(self._buf) and self._buf[i + 1].isdigit():
                    continue
                if i + 1 == len(self._buf) or self._buf[i + 1].isspace():
                    if len(self._buf[: i + 1].strip()) >= 4:
                        return i
            elif ch in ",;:" and i + 1 >= clause_limit:
                if i + 1 == len(self._buf) or self._buf[i + 1].isspace():
                    return i
        return None


class ElevenLabsTTSStream:
    """Streams LLM text chunks into ElevenLabs WebSocket TTS and yields 24kHz PCM audio."""

    def __init__(
        self,
        *,
        api_key: str,
        voice_id: str,
        model_id: str = "eleven_flash_v2_5",
        output_format: str = "pcm_24000",
        base_ws_url: str = "wss://api.elevenlabs.io/v1/text-to-speech",
    ) -> None:
        self.api_key = api_key
        self.voice_id = voice_id
        self.model_id = model_id
        self.output_format = output_format
        self.base_ws_url = base_ws_url.rstrip("/")
        self._ws: Any = None
        self._aborted = asyncio.Event()

    def build_url(self) -> str:
        params = urlencode(
            {
                "model_id": self.model_id,
                "output_format": self.output_format,
            }
        )
        return f"{self.base_ws_url}/{self.voice_id}/stream-input?{params}"

    async def abort(self) -> None:
        """Immediately cancel synthesis and close socket on user barge-in."""
        self._aborted.set()
        if self._ws is not None:
            with contextlib.suppress(Exception):
                await self._ws.close()

    async def stream_audio(self, text_iter: AsyncIterator[str]) -> AsyncIterator[bytes]:
        """Feed streaming text tokens and yield decoded raw PCM bytes."""
        self._aborted.clear()
        chunker = SentenceChunker()
        self._ws = await websockets.connect(self.build_url(), open_timeout=10)

        bos = {
            "text": " ",
            "voice_settings": {"stability": 0.45, "similarity_boost": 0.8},
            "xi_api_key": self.api_key,
        }
        await self._ws.send(json.dumps(bos))

        async def _sender() -> None:
            try:
                async for delta in text_iter:
                    if self._aborted.is_set():
                        return
                    for phrase in chunker.push(delta):
                        await self._ws.send(
                            json.dumps(
                                {
                                    "text": phrase + " ",
                                    "try_trigger_generation": True,
                                }
                            )
                        )
                tail = chunker.flush()
                if tail and not self._aborted.is_set():
                    await self._ws.send(
                        json.dumps({"text": tail + " ", "try_trigger_generation": True})
                    )
                if not self._aborted.is_set():
                    await self._ws.send(json.dumps({"text": "", "flush": True}))
            except websockets.ConnectionClosed:
                return

        sender_task = asyncio.create_task(_sender())
        try:
            async for raw in self._ws:
                if self._aborted.is_set():
                    break
                data = json.loads(raw)
                audio_b64 = data.get("audio")
                if audio_b64:
                    yield base64.b64decode(audio_b64)
                if data.get("isFinal"):
                    break
        except websockets.ConnectionClosed:
            pass
        finally:
            if not sender_task.done():
                sender_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await sender_task
            if self._ws is not None:
                with contextlib.suppress(Exception):
                    await self._ws.close()
                self._ws = None


async def list_elevenlabs_voices(api_key: str) -> list[dict[str, str]]:
    """Fetch available ElevenLabs voices for the HUD Setup Wizard."""
    if not api_key.strip():
        return []
    async with httpx.AsyncClient(timeout=8.0) as client:
        resp = await client.get(
            "https://api.elevenlabs.io/v1/voices",
            headers={"xi-api-key": api_key.strip()},
        )
        resp.raise_for_status()
        voices = resp.json().get("voices", [])
        return [
            {
                "voice_id": str(v.get("voice_id", "")),
                "name": str(v.get("name", "")),
                "category": str(v.get("category", "")),
                "preview_url": str(v.get("preview_url") or ""),
            }
            for v in voices
            if v.get("voice_id")
        ]
