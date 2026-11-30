"""LiveKit administrative calls. Browser tokens never grant these capabilities."""
import asyncio
from datetime import timedelta

import aiohttp
from fastapi import HTTPException
from livekit import api

from app.config import get_settings


def call_media(service: str, method: str, request):
    settings = get_settings()
    if not settings.livekit_configured:
        raise HTTPException(503, "LiveKit is not configured")

    async def invoke():
        async with api.LiveKitAPI(
            settings.livekit_url, settings.livekit_api_key, settings.livekit_api_secret,
            timeout=aiohttp.ClientTimeout(total=10),
        ) as client:
            return await getattr(getattr(client, service), method)(request)

    try:
        return asyncio.run(invoke())
    except api.TwirpError as exc:
        if exc.code == "not_found" and method in {"delete_room", "remove_participant"}:
            return None
        raise HTTPException(503, "LiveKit service unavailable") from None
    except (aiohttp.ClientError, TimeoutError, OSError):
        raise HTTPException(503, "LiveKit service unavailable") from None


def participant_token(room: str, identity: str) -> str:
    settings = get_settings()
    return (api.AccessToken(settings.livekit_api_key, settings.livekit_api_secret)
            .with_identity(identity).with_name(identity)
            .with_ttl(timedelta(minutes=settings.livekit_token_minutes))
            .with_grants(api.VideoGrants(
                room_join=True, room=room, can_publish=True, can_subscribe=True,
                can_publish_data=False, can_update_own_metadata=False,
                can_publish_sources=["camera", "microphone", "screen_share", "screen_share_audio"],
            )).to_jwt())
