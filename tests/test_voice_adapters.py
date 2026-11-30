"""Tests for ElevenLabs Scribe STT, Flash TTS chunking, and barge-in cancellation."""

from __future__ import annotations

import asyncio
import base64
import json
import struct

import httpx
import pytest
import websockets

from jarvis.providers.voice.elevenlabs_stt import ElevenLabsSTTStream, pcm16_to_wav_bytes
from jarvis.providers.voice.elevenlabs_tts import (
    ElevenLabsTTSStream,
    SentenceChunker,
    strip_markdown_for_speech,
)
from jarvis.providers.voice.openrouter_voice import (
    OpenRouterSTTClient,
    OpenRouterTTSClient,
    PCMUtteranceBuffer,
)


def test_sentence_chunker_and_markdown_cleanup() -> None:
    assert strip_markdown_for_speech("**Hello** [Sir](https://x.ai) `code`") == "Hello Sir code"
    chunker = SentenceChunker(min_clause_chars=20)
    out = []
    for tok in ["Good ", "morning. ", "Your 3.5 ", "hour block, ", "is open! ", "Ready?"]:
        out.extend(chunker.push(tok))
    tail = chunker.flush()
    if tail:
        out.append(tail)
    assert out[0] == "Good morning."
    assert "Your 3.5 hour block," in out
    assert out[-1] == "Ready?"


def test_pcm16_to_wav_bytes_header() -> None:
    wav = pcm16_to_wav_bytes(b"\x00\x00" * 160, sample_rate=16000)
    assert wav[:4] == b"RIFF"
    assert wav[8:12] == b"WAVE"


@pytest.mark.asyncio
async def test_elevenlabs_stt_websocket_flow() -> None:
    async def handler(ws):
        raw = await ws.recv()
        msg = json.loads(raw)
        assert msg["message_type"] == "input_audio_chunk"
        await ws.send(json.dumps({"message_type": "partial_transcript", "text": "check my"}))
        raw2 = await ws.recv()
        msg2 = json.loads(raw2)
        assert msg2["commit"] is True
        await ws.send(
            json.dumps({"message_type": "committed_transcript", "text": "check my calendar"})
        )
        await ws.close()

    async with websockets.serve(handler, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        stt = ElevenLabsSTTStream(
            api_key="test-key",
            base_ws_url=f"ws://127.0.0.1:{port}/stt",
        )
        await stt.connect()
        await stt.send_pcm(b"\x01\x02" * 50)
        await stt.commit()
        events = [ev async for ev in stt.events()]
        await stt.close()

    assert [(e.type, e.text) for e in events] == [
        ("partial", "check my"),
        ("committed", "check my calendar"),
    ]


@pytest.mark.asyncio
async def test_elevenlabs_tts_streaming_and_barge_in_abort() -> None:
    received_texts: list[str] = []

    async def handler(ws):
        bos = json.loads(await ws.recv())
        assert bos["xi_api_key"] == "el-key"
        async for raw in ws:
            frame = json.loads(raw)
            received_texts.append(frame["text"])
            if frame.get("flush"):
                await ws.send(
                    json.dumps(
                        {
                            "audio": base64.b64encode(b"PCMCHUNK").decode("ascii"),
                            "isFinal": True,
                        }
                    )
                )
                break
            await ws.send(
                json.dumps(
                    {
                        "audio": base64.b64encode(b"PART1").decode("ascii"),
                        "isFinal": False,
                    }
                )
            )

    async def token_gen():
        for word in ["First sentence. ", "Second sentence."]:
            yield word

    async with websockets.serve(handler, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        tts = ElevenLabsTTSStream(
            api_key="el-key",
            voice_id="voice-1",
            base_ws_url=f"ws://127.0.0.1:{port}/tts",
        )
        audio_chunks = [c async for c in tts.stream_audio(token_gen())]

    assert audio_chunks == [b"PART1", b"PART1", b"PCMCHUNK"]
    assert any("First sentence." in t for t in received_texts)

    # Verify abort stops active TTS stream immediately
    async def slow_handler(ws):
        await ws.recv()
        await ws.send(
            json.dumps({"audio": base64.b64encode(b"FIRST").decode("ascii"), "isFinal": False})
        )
        await asyncio.sleep(5)

    async def slow_tokens():
        yield "Wait here. "
        await asyncio.sleep(5)
        yield "Never reached."

    async with websockets.serve(slow_handler, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        tts = ElevenLabsTTSStream(
            api_key="el-key",
            voice_id="voice-1",
            base_ws_url=f"ws://127.0.0.1:{port}/tts",
        )
        collected: list[bytes] = []
        async for chunk in tts.stream_audio(slow_tokens()):
            collected.append(chunk)
            await tts.abort()

    assert collected == [b"FIRST"]


@pytest.mark.asyncio
async def test_openrouter_tts_stt_and_vad_buffer() -> None:
    seen_payloads: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/audio/speech"):
            seen_payloads.append(json.loads(request.content))
            return httpx.Response(200, content=b"ID3MP3BYTES")
        if request.url.path.endswith("/audio/transcriptions"):
            return httpx.Response(200, json={"text": "OpenRouter transcription check"})
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        tts = OpenRouterTTSClient(
            api_key="or-key",
            model="elevenlabs/eleven-flash-v2.5",
            voice="george",
            http_client=http_client,
        )

        async def tokens():
            yield "Hello Sir. "
            yield "Ready."

        chunks = [c async for c in tts.stream_audio(tokens())]
        assert chunks == [b"ID3MP3BYTES", b"ID3MP3BYTES"]
        assert seen_payloads[0]["voice"] == "george"
        assert seen_payloads[0]["model"] == "elevenlabs/eleven-flash-v2.5"

        stt = OpenRouterSTTClient(api_key="or-key", http_client=http_client)
        transcript = await stt.transcribe_pcm(b"\x01\x00" * 200)
        assert transcript == "OpenRouter transcription check"

    vad = PCMUtteranceBuffer(silence_frames_to_commit=2, preroll_frames=1)
    loud = struct.pack("<1600h", *([4000] * 1600))
    quiet = struct.pack("<1600h", *([0] * 1600))
    assert vad.push(loud) is None
    assert vad.push(loud) is None
    assert vad.push(quiet) is None
    utterance = vad.push(quiet)
    assert utterance is not None
    assert len(utterance) >= 8000
