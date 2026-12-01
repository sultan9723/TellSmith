import httpx
import pytest

from app.transcription import TOKEN_TTL_SECONDS, TranscriptionUnavailable, mint_deepgram_token


class FakeResponse:
    def __init__(self, status_code, body=None):
        self.status_code = status_code
        self._body = body

    def json(self):
        if self._body is None:
            raise ValueError("no body")
        return self._body


def test_mints_short_lived_token_with_server_key():
    calls = []

    def post(url, **kwargs):
        calls.append((url, kwargs))
        return FakeResponse(200, {"access_token": "tmp-token"})

    assert mint_deepgram_token("server-key", post=post) == "tmp-token"
    url, kwargs = calls[0]
    assert url == "https://api.deepgram.com/v1/auth/grant"
    assert kwargs["headers"] == {"Authorization": "Token server-key"}
    assert kwargs["json"] == {"ttl_seconds": TOKEN_TTL_SECONDS}
    assert TOKEN_TTL_SECONDS <= 60


def test_non_200_is_unavailable_without_leaking_provider_body():
    def post(url, **kwargs):
        return FakeResponse(401, {"err_msg": "secret echo"})

    with pytest.raises(TranscriptionUnavailable) as exc:
        mint_deepgram_token("server-key", post=post)
    assert "401" in str(exc.value)
    assert "secret" not in str(exc.value)


def test_network_error_is_unavailable():
    def post(url, **kwargs):
        raise httpx.ConnectError("boom")

    with pytest.raises(TranscriptionUnavailable):
        mint_deepgram_token("server-key", post=post)


def test_invalid_body_is_rejected():
    def post(url, **kwargs):
        return FakeResponse(200, {})

    with pytest.raises(TranscriptionUnavailable):
        mint_deepgram_token("server-key", post=post)
