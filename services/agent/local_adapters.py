"""LiveKit Agents adapters for the private Faster-Whisper/Piper service."""
import io
import time
import wave
from collections.abc import AsyncIterable

import httpx


def _wav(frames) -> bytes:
    first = frames[0]
    output = io.BytesIO()
    with wave.open(output, "wb") as wav:
        wav.setnchannels(first.num_channels)
        wav.setsampwidth(2)
        wav.setframerate(first.sample_rate)
        for frame in frames:
            wav.writeframes(frame.data)
    return output.getvalue()


class LocalWhisperSTT:
    """Factory wrapper; the concrete LiveKit STT base is imported in Linux."""

    @staticmethod
    def create(base_url: str, timeout: float, latency: dict[str, float]):
        from livekit.agents import stt

        class _STT(stt.STT):
            def __init__(self):
                super().__init__(capabilities=stt.STTCapabilities(streaming=False, interim_results=False, offline_recognize=True))

            @property
            def model(self):
                return "faster-whisper"

            @property
            def provider(self):
                return "local"

            async def _recognize_impl(self, buffer, *, language, conn_options):
                frames = buffer if isinstance(buffer, list) else [buffer]
                started = time.perf_counter()
                async with httpx.AsyncClient(timeout=timeout) as client:
                    response = await client.post(
                        f"{base_url.rstrip('/')}/v1/audio/transcriptions",
                        files={"file": ("turn.wav", _wav(frames), "audio/wav")},
                    )
                    response.raise_for_status()
                latency["local_stt_seconds"] = time.perf_counter() - started
                text = response.json().get("text", "").strip()
                return stt.SpeechEvent(
                    type=stt.SpeechEventType.FINAL_TRANSCRIPT,
                    alternatives=[stt.SpeechData(language="en", text=text)],
                )

        return _STT()


async def local_tts_node(text: AsyncIterable[str], *, base_url: str, timeout: float, latency: dict[str, float]):
    """Sentence-batched Piper output; cancellation interrupts the HTTP request."""
    from livekit import rtc

    pending = ""
    async for chunk in text:
        pending += chunk
        if pending and (pending[-1] in ".!?\n" or len(pending) >= 180):
            async for frame in _synthesize(pending, base_url, timeout, latency, rtc):
                yield frame
            pending = ""
    if pending.strip():
        async for frame in _synthesize(pending, base_url, timeout, latency, rtc):
            yield frame


async def _synthesize(text: str, base_url: str, timeout: float, latency: dict[str, float], rtc):
    started = time.perf_counter()
    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.post(f"{base_url.rstrip('/')}/v1/audio/speech", json={"input": text})
        response.raise_for_status()
    latency["local_tts_seconds"] = time.perf_counter() - started
    with wave.open(io.BytesIO(response.content), "rb") as wav:
        sample_rate = wav.getframerate()
        channels = wav.getnchannels()
        while data := wav.readframes(max(1, sample_rate // 10)):
            yield rtc.AudioFrame(data=data, sample_rate=sample_rate, num_channels=channels,
                                 samples_per_channel=len(data) // (2 * channels))
