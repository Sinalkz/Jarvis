"""ElevenLabs Scribe Realtime WebSocket STT and Whisper REST fallback."""

from __future__ import annotations

import base64
import io
import json
import wave
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import urlencode

import websockets
from openai import AsyncOpenAI


@dataclass(slots=True)
class TranscriptEvent:
    """Normalized STT transcript update."""

    type: Literal["partial", "committed", "error"]
    text: str


class ElevenLabsSTTStream:
    """Bidirectional WebSocket session for ElevenLabs Scribe Realtime STT."""

    def __init__(
        self,
        *,
        api_key: str,
        model_id: str = "scribe_v2_realtime",
        commit_strategy: Literal["vad", "manual"] = "vad",
        base_ws_url: str = "wss://api.elevenlabs.io/v1/speech-to-text/realtime",
    ) -> None:
        self.api_key = api_key
        self.model_id = model_id
        self.commit_strategy = commit_strategy
        self.base_ws_url = base_ws_url
        self._ws: Any = None

    def build_url(self) -> str:
        params = urlencode(
            {
                "model_id": self.model_id,
                "audio_format": "pcm_16000",
                "commit_strategy": self.commit_strategy,
            }
        )
        return f"{self.base_ws_url}?{params}"

    async def connect(self) -> None:
        self._ws = await websockets.connect(
            self.build_url(),
            additional_headers={"xi-api-key": self.api_key},
            open_timeout=10,
        )

    async def send_pcm(self, pcm_bytes: bytes, *, commit: bool = False) -> None:
        if self._ws is None:
            raise RuntimeError("STT stream is not connected.")
        payload = {
            "message_type": "input_audio_chunk",
            "audio_base_64": base64.b64encode(pcm_bytes).decode("ascii"),
            "commit": commit,
        }
        await self._ws.send(json.dumps(payload))

    async def commit(self) -> None:
        if self._ws is None:
            return
        payload = {
            "message_type": "input_audio_chunk",
            "audio_base_64": "",
            "commit": True,
        }
        await self._ws.send(json.dumps(payload))

    async def events(self) -> AsyncIterator[TranscriptEvent]:
        if self._ws is None:
            return
        try:
            async for raw in self._ws:
                data = json.loads(raw)
                msg_type = str(data.get("message_type") or data.get("type") or "")
                text = str(data.get("text") or "").strip()
                if msg_type == "partial_transcript" and text:
                    yield TranscriptEvent(type="partial", text=text)
                elif msg_type in (
                    "committed_transcript",
                    "committed_transcript_with_timestamps",
                ):
                    if text:
                        yield TranscriptEvent(type="committed", text=text)
                elif "error" in msg_type or msg_type in ("auth_error", "quota_exceeded"):
                    err = str(data.get("error") or data.get("message") or msg_type)
                    yield TranscriptEvent(type="error", text=err)
        except websockets.ConnectionClosed:
            return

    async def close(self) -> None:
        if self._ws is not None:
            await self._ws.close()
            self._ws = None


def pcm16_to_wav_bytes(pcm_bytes: bytes, sample_rate: int = 16000) -> bytes:
    """Wrap raw 16-bit mono PCM audio into a WAV container for REST Whisper endpoints."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_bytes)
    return buf.getvalue()


class WhisperFallbackSTT:
    """Utterance-based Whisper fallback supporting OpenAI or Groq endpoints."""

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str = "https://api.openai.com/v1",
        model: str = "whisper-1",
    ) -> None:
        self._client = AsyncOpenAI(api_key=api_key, base_url=base_url)
        self.model = model

    async def transcribe_pcm(self, pcm_bytes: bytes, sample_rate: int = 16000) -> str:
        if not pcm_bytes:
            return ""
        wav_data = pcm16_to_wav_bytes(pcm_bytes, sample_rate=sample_rate)
        result = await self._client.audio.transcriptions.create(
            file=("turn.wav", wav_data, "audio/wav"),
            model=self.model,
        )
        return str(getattr(result, "text", "")).strip()
