import httpx

DEEPGRAM_GRANT_URL = "https://api.deepgram.com/v1/auth/grant"
TOKEN_TTL_SECONDS = 30
REQUEST_TIMEOUT_SECONDS = 5.0


class TranscriptionUnavailable(Exception):
    """Carries a safe message. Never includes the server key or provider response bodies."""


def mint_deepgram_token(api_key: str, post=httpx.post) -> str:
    """Exchange the server-side Deepgram key for a short-lived token the browser can use to stream audio."""
    try:
        response = post(
            DEEPGRAM_GRANT_URL,
            headers={"Authorization": f"Token {api_key}"},
            json={"ttl_seconds": TOKEN_TTL_SECONDS},
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
    except httpx.HTTPError as exc:
        raise TranscriptionUnavailable("Deepgram token request failed") from exc
    if response.status_code != 200:
        raise TranscriptionUnavailable(f"Deepgram token request returned HTTP {response.status_code}")
    try:
        body = response.json()
    except ValueError:
        body = None
    token = body.get("access_token") if isinstance(body, dict) else None
    if not isinstance(token, str) or not token:
        raise TranscriptionUnavailable("Deepgram token response was invalid")
    return token
