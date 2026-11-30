import pytest

from provider_config import instructions, local_endpoints, validate_environment


def test_provider_configuration_fails_closed_without_secret_values(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER_MODE", "cloud")
    for key in (
        "LIVEKIT_URL", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET", "TELLSMITH_API_URL",
        "DEEPGRAM_API_KEY", "OPENAI_API_KEY", "OPENAI_MODEL", "CARTESIA_API_KEY", "CARTESIA_VOICE_ID",
    ):
        monkeypatch.delenv(key, raising=False)

    with pytest.raises(RuntimeError, match="missing configuration") as error:
        validate_environment()

    assert "super-secret" not in str(error.value)


def test_instructions_are_project_scoped_and_read_only():
    prompt = instructions({"room_name": "tellsmith-room", "project": {"name": "Payments"}, "artifacts": []})
    assert "tellsmith-room" in prompt
    assert "Never approve artifacts" in prompt
    assert "execute code" in prompt


def test_local_mode_requires_private_explicit_endpoints(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER_MODE", "local")
    monkeypatch.setenv("OLLAMA_BASE_URL", "https://public.example.test")
    monkeypatch.setenv("LOCAL_VOICE_URL", "http://local-inference:8787")
    with pytest.raises(RuntimeError, match="allowed private host"):
        local_endpoints()


def test_local_mode_does_not_require_cloud_keys(monkeypatch):
    for key, value in {
        "AI_PROVIDER_MODE": "local", "LIVEKIT_URL": "ws://livekit:7880", "LIVEKIT_API_KEY": "dev",
        "LIVEKIT_API_SECRET": "dev-secret", "TELLSMITH_API_URL": "http://api:8001",
        "OLLAMA_BASE_URL": "http://ollama:11434", "LOCAL_VOICE_URL": "http://local-inference:8787",
        "OLLAMA_MODEL": "llama3.2:3b", "FASTER_WHISPER_MODEL": "base.en", "PIPER_MODEL": "/models/piper.onnx",
    }.items():
        monkeypatch.setenv(key, value)
    for key in ("DEEPGRAM_API_KEY", "OPENAI_API_KEY", "CARTESIA_API_KEY", "OPENAI_MODEL", "CARTESIA_VOICE_ID"):
        monkeypatch.delenv(key, raising=False)
    validate_environment()
