"""Private local STT/TTS HTTP service for the free development profile.

It is intentionally bound to the Compose network only. The voice worker calls
these OpenAI-shaped endpoints over an internal Docker network; no API key or
audio is sent to an external provider.
"""
import asyncio
import io
import os
import tempfile
import wave
from functools import lru_cache
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field

app = FastAPI(title="TellSmith local voice inference", docs_url=None, redoc_url=None)


@lru_cache(maxsize=1)
def whisper_model():
    from faster_whisper import WhisperModel

    return WhisperModel(
        os.environ.get("FASTER_WHISPER_MODEL", "base.en"),
        device=os.environ.get("WHISPER_DEVICE", "cpu"),
        compute_type=os.environ.get("WHISPER_COMPUTE_TYPE", "int8"),
    )


@lru_cache(maxsize=1)
def piper_voice():
    from piper import PiperVoice

    model = Path(os.environ.get("PIPER_MODEL", "/models/en_US-lessac-medium.onnx"))
    if not model.is_file():
        raise RuntimeError(f"Piper model file is missing: {model}")
    return PiperVoice.load(str(model))


class SpeechRequest(BaseModel):
    input: str = Field(min_length=1, max_length=4000)


@app.get("/health")
async def health():
    return {"status": "ready", "stt_loaded": whisper_model.cache_info().currsize > 0, "tts_loaded": piper_voice.cache_info().currsize > 0}


@app.get("/health/ready")
async def ready():
    try:
        await asyncio.to_thread(whisper_model)
        await asyncio.to_thread(piper_voice)
    except Exception as exc:
        raise HTTPException(503, "Local voice models are unavailable") from exc
    return {"status": "ready"}


def _transcribe(data: bytes) -> str:
    with tempfile.NamedTemporaryFile(suffix=".wav") as audio:
        audio.write(data)
        audio.flush()
        segments, _ = whisper_model().transcribe(audio.name, beam_size=1, vad_filter=False)
        return " ".join(segment.text.strip() for segment in segments).strip()


@app.post("/v1/audio/transcriptions")
async def transcriptions(file: UploadFile = File(...)):
    data = await file.read()
    if len(data) > 20 * 1024 * 1024:
        raise HTTPException(413, "Audio turn is too large")
    try:
        text = await asyncio.to_thread(_transcribe, data)
    except Exception as exc:
        raise HTTPException(503, "Local speech recognition unavailable") from exc
    return JSONResponse({"text": text})


def _synthesize(text: str) -> bytes:
    output = io.BytesIO()
    with wave.open(output, "wb") as wav:
        piper_voice().synthesize_wav(text, wav)
    return output.getvalue()


@app.post("/v1/audio/speech")
async def speech(request: SpeechRequest):
    try:
        audio = await asyncio.to_thread(_synthesize, request.input)
    except Exception as exc:
        raise HTTPException(503, "Local speech synthesis unavailable") from exc
    return Response(audio, media_type="audio/wav")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("LOCAL_VOICE_PORT", "8787")))
