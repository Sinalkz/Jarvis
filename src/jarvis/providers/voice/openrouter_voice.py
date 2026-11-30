"""OpenRouter ElevenLabs TTS and Scribe STT adapters plus client-free PCM VAD endpointing."""

from __future__ import annotations

import asyncio
import contextlib
import struct
from collections import deque
from collections.abc import AsyncIterator

import httpx

from jarvis.providers.voice.elevenlabs_stt import pcm16_to_wav_bytes
from jarvis.providers.voice.elevenlabs_tts import SentenceChunker


def pcm16_rms(pcm_bytes: bytes) -> float:
    """Compute normalized RMS amplitude (0.0..1.0) of 16-bit signed PCM audio."""
    count = len(pcm_bytes) // 2
    if count == 0:
        return 0.0
    samples = struct.unpack(f"<{count}h", pcm_bytes[: count * 2])
    mean_sq = sum(s * s for s in samples) / count
    return (mean_sq**0.5) / 32768.0


class PCMUtteranceBuffer:
    """Accumulates 16 kHz PCM frames and emits utterances on silence or manual commit."""

    def __init__(
        self,
        *,
        speech_threshold: float = 0.020,
        silence_frames_to_commit: int = 4,
        preroll_frames: int = 3,
    ) -> None:
        self._threshold = speech_threshold
        self._silence_limit = silence_frames_to_commit
        self._preroll: deque[bytes] = deque(maxlen=preroll_frames)
        self._active_frames: list[bytes] = []
        self._in_speech = False
        self._silent_streak = 0

    def push(self, pcm_bytes: bytes, *, manual_only: bool = False) -> bytes | None:
        """Feed one PCM chunk; returns completed utterance bytes if VAD triggered."""
        if not pcm_bytes:
            return None

        if manual_only:
            self._active_frames.append(pcm_bytes)
            return None

        energy = pcm16_rms(pcm_bytes)
        if energy >= self._threshold:
            if not self._in_speech:
                self._in_speech = True
                self._active_frames.extend(self._preroll)
                self._preroll.clear()
            self._silent_streak = 0
            self._active_frames.append(pcm_bytes)
            return None

        if self._in_speech:
            self._active_frames.append(pcm_bytes)
            self._silent_streak += 1
            if self._silent_streak >= self._silence_limit:
                return self.flush()
            return None

        self._preroll.append(pcm_bytes)
        return None

    def flush(self) -> bytes | None:
        if not self._active_frames:
            self._in_speech = False
            self._silent_streak = 0
            return None
        combined = b"".join(self._active_frames)
        self._active_frames.clear()
        self._in_speech = False
        self._silent_streak = 0
        # Ignore ultra-short clicks (<250ms at 16kHz 16-bit mono = 8000 bytes)
        return combined if len(combined) >= 8000 else None


class OpenRouterTTSClient:
    """Sentence-chunked ElevenLabs TTS client routed through OpenRouter /audio/speech."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str = "elevenlabs/eleven-flash-v2.5",
        voice: str = "george",
        base_url: str = "https://openrouter.ai/api/v1",
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.voice = voice
        self.base_url = base_url.rstrip("/")
        self._external_client = http_client
        self._aborted = asyncio.Event()

    async def abort(self) -> None:
        self._aborted.set()

    async def _synthesize_phrase(self, client: httpx.AsyncClient, phrase: str) -> bytes:
        resp = await client.post(
            f"{self.base_url}/audio/speech",
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": self.model,
                "input": phrase,
                "voice": self.voice,
                "response_format": "mp3",
            },
        )
        resp.raise_for_status()
        return resp.content

    async def stream_audio(self, text_iter: AsyncIterator[str]) -> AsyncIterator[bytes]:
        """Yield MP3 audio bytes per spoken phrase with concurrent phrase prefetching."""
        self._aborted.clear()
        chunker = SentenceChunker(min_clause_chars=32, first_clause_chars=16)
        owns_client = self._external_client is None
        client = self._external_client or httpx.AsyncClient(timeout=20.0)
        sem = asyncio.Semaphore(3)
        audio_tasks: asyncio.Queue[asyncio.Task[bytes] | None] = asyncio.Queue()
        pending_tasks: list[asyncio.Task[bytes]] = []

        async def _synth_bounded(phrase: str) -> bytes:
            async with sem:
                if self._aborted.is_set():
                    return b""
                return await self._synthesize_phrase(client, phrase)

        async def _producer() -> None:
            try:
                async for delta in text_iter:
                    if self._aborted.is_set():
                        return
                    for phrase in chunker.push(delta):
                        task = asyncio.create_task(_synth_bounded(phrase))
                        pending_tasks.append(task)
                        await audio_tasks.put(task)
                tail = chunker.flush()
                if tail and not self._aborted.is_set():
                    task = asyncio.create_task(_synth_bounded(tail))
                    pending_tasks.append(task)
                    await audio_tasks.put(task)
            finally:
                await audio_tasks.put(None)

        prod_task = asyncio.create_task(_producer())
        try:
            while not self._aborted.is_set():
                task = await audio_tasks.get()
                if task is None or self._aborted.is_set():
                    break
                audio = await task
                if audio and not self._aborted.is_set():
                    yield audio
        finally:
            if not prod_task.done():
                prod_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await prod_task
            for task in pending_tasks:
                if not task.done():
                    task.cancel()
            for task in pending_tasks:
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
            if owns_client:
                await client.aclose()


class OpenRouterSTTClient:
    """Speech-to-text transcription via OpenRouter ElevenLabs Scribe (/audio/transcriptions)."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str = "elevenlabs/scribe-v2",
        base_url: str = "https://openrouter.ai/api/v1",
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.base_url = base_url.rstrip("/")
        self._external_client = http_client

    async def transcribe_pcm(self, pcm_bytes: bytes, sample_rate: int = 16000) -> str:
        if not pcm_bytes:
            return ""
        wav_bytes = pcm16_to_wav_bytes(pcm_bytes, sample_rate=sample_rate)
        owns_client = self._external_client is None
        client = self._external_client or httpx.AsyncClient(timeout=20.0)
        try:
            resp = await client.post(
                f"{self.base_url}/audio/transcriptions",
                headers={"Authorization": f"Bearer {self.api_key}"},
                files={"file": ("turn.wav", wav_bytes, "audio/wav")},
                data={"model": self.model},
            )
            resp.raise_for_status()
            payload = resp.json()
            return str(payload.get("text") or "").strip()
        finally:
            if owns_client:
                await client.aclose()
