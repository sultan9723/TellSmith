"""Explicitly dispatched, read-only voice worker. No database or execution access."""
import asyncio
import contextlib
import json
import logging
import os
import time
from dataclasses import asdict

import httpx
from dotenv import load_dotenv

from provider_config import instructions, local_endpoints, provider_mode, validate_environment

load_dotenv()
log = logging.getLogger("tellsmith.agent")


async def entrypoint(ctx):
    from livekit.agents import Agent, AgentSession, function_tool, metrics, room_io
    from livekit.plugins import cartesia, deepgram, openai, silero

    metadata = json.loads(ctx.job.metadata)
    run_id = metadata["run_id"]
    client = httpx.AsyncClient(base_url=os.environ["TELLSMITH_API_URL"].rstrip("/"), timeout=10,
                              headers={"Authorization": "Bearer " + metadata["credential"]})
    started = time.monotonic()
    usage = metrics.UsageCollector()
    latency = {}
    heartbeat = None
    failed = False

    async def report(status):
        values = asdict(usage.get_summary()) | latency | {"session_seconds": time.monotonic() - started}
        response = await client.post(f"/api/v1/internal/agent-runs/{run_id}/status", json={"status": status, "metrics": values})
        response.raise_for_status()

    async def safe_report(status):
        try:
            await report(status)
        except Exception:
            ctx.shutdown(reason="Business authorization unavailable")

    def schedule_report(status):
        # LiveKit emits state changes from its event loop; never block that loop
        # on the business API heartbeat/status request.
        asyncio.create_task(safe_report(status))

    async def pulse():
        while True:
            await asyncio.sleep(20)
            try:
                await report("running")
            except Exception:
                ctx.shutdown(reason="Business authorization unavailable")
                return

    async def finish():
        if heartbeat:
            heartbeat.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await heartbeat
        with contextlib.suppress(Exception):
            await report("failed" if failed else "stopped")
        await client.aclose()

    ctx.add_shutdown_callback(finish)
    try:
        response = await client.get(f"/api/v1/internal/agent-runs/{run_id}/context")
        response.raise_for_status()
        context = response.json()
        if context["room_name"] != ctx.room.name:
            raise ValueError("Dispatch room does not match authorized context")
        validate_environment()

        @function_tool
        async def propose_requirement(title: str, rationale: str, evidence: str = "") -> str:
            """Create a proposed requirement for human review. Never approve it or execute code.

            Args:
                title: A concise requirement title.
                rationale: Why the conversation supports this requirement.
                evidence: Short paraphrase of the user's statement; never include secrets.
            """
            response = await client.post(f"/api/v1/internal/agent-runs/{run_id}/proposals",
                                         json={"title": title, "rationale": rationale, "evidence": evidence})
            response.raise_for_status()
            return "Requirement proposal saved for human review; it is not approved."

        mode = provider_mode()
        local_tts = False
        if mode == "local":
            from local_adapters import LocalWhisperSTT, local_tts_node

            ollama_url, local_voice_url = local_endpoints()
            ollama_health = await client.get(ollama_url.rstrip("/") + "/api/tags", timeout=5)
            ollama_health.raise_for_status()
            model_names = {row.get("name") for row in ollama_health.json().get("models", [])}
            if os.environ["OLLAMA_MODEL"] not in model_names:
                raise RuntimeError("Configured Ollama model is not installed")
            voice_health = await client.get(local_voice_url.rstrip("/") + "/health/ready", timeout=5)
            voice_health.raise_for_status()
            local_stt = LocalWhisperSTT.create(local_voice_url, float(os.getenv("LOCAL_VOICE_TIMEOUT_SECONDS", "15")), latency)
            llm = openai.LLM(model=os.environ["OLLAMA_MODEL"], base_url=ollama_url.rstrip("/") + "/v1", api_key="ollama")
            local_tts = True
        else:
            local_voice_url = ""
            local_stt = deepgram.STT(model=os.getenv("DEEPGRAM_MODEL", "nova-3"))
            llm = openai.LLM(model=os.environ["OPENAI_MODEL"])

        class TellSmithEngineer(Agent):
            async def tts_node(self, text, model_settings):
                if local_tts:
                    async for frame in local_tts_node(text, base_url=local_voice_url,
                                                       timeout=float(os.getenv("LOCAL_VOICE_TIMEOUT_SECONDS", "15")), latency=latency):
                        yield frame
                else:
                    async for frame in Agent.default.tts_node(self, text, model_settings):
                        yield frame

        session = AgentSession(
            stt=local_stt,
            llm=llm,
            tts=None if local_tts else cartesia.TTS(voice=os.environ["CARTESIA_VOICE_ID"]),
            vad=silero.VAD.load(),
            turn_handling={"turn_detection": "vad", "interruption": {"enabled": True, "mode": "vad"}},
        )

        @session.on("metrics_collected")
        def collected(ev):
            usage.collect(ev.metrics)
            for name in ("ttft", "ttfb", "end_of_utterance_delay"):
                value = getattr(ev.metrics, name, None)
                if isinstance(value, (float, int)):
                    latency[name + "_seconds"] = value

        @session.on("agent_state_changed")
        def agent_state_changed(ev):
            state = getattr(getattr(ev, "new_state", None), "name", str(getattr(ev, "new_state", ""))).lower()
            if "speaking" in state:
                schedule_report("speaking")
            elif "thinking" in state:
                schedule_report("thinking")
            elif "listening" in state or "idle" in state:
                schedule_report("running")

        @session.on("user_state_changed")
        def user_state_changed(ev):
            state = getattr(getattr(ev, "new_state", None), "name", str(getattr(ev, "new_state", ""))).lower()
            if "speaking" in state or "listening" in state:
                schedule_report("running")

        @session.on("error")
        def provider_error(ev):
            nonlocal failed
            if not getattr(ev.error, "recoverable", False):
                failed = True
                log.error("Voice provider failed; run=%s", run_id)
                ctx.shutdown(reason="Voice provider unavailable")

        @session.on("close")
        def closed(_ev):
            ctx.shutdown(reason="Voice session closed")

        await ctx.connect()
        await session.start(room=ctx.room, agent=TellSmithEngineer(instructions=instructions(context), tools=[propose_requirement]),
                            room_options=room_io.RoomOptions(participant_identity=metadata["participant_identity"], close_on_disconnect=True))
        await report("thinking")
        heartbeat = asyncio.create_task(pulse())
        await session.generate_reply(instructions="Introduce yourself briefly and ask what problem we should clarify.")
        await report("running")
    except Exception:
        failed = True
        with contextlib.suppress(Exception):
            await report("failed")
        log.error("Voice startup failed; run=%s", run_id)
        ctx.shutdown(reason="Voice startup unavailable")


if __name__ == "__main__":
    validate_environment()
    from livekit.agents import WorkerOptions, cli

    cli.run_app(WorkerOptions(entrypoint_fnc=entrypoint, agent_name=os.getenv("AGENT_NAME", "tellsmith-engineer")))
