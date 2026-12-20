"""LiveKit Agent Worker connecting WebRTC audio to Gemini Live API + HTTP /health."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import threading
from typing import Any

from aiohttp import web

from services.voice_agent.config import VoiceAgentSettings, get_voice_agent_settings
from services.voice_agent.mcp_bridge import MCPTaskBridge
from services.voice_agent.prompts import VOICE_AGENT_GREETING_INSTRUCTION, VOICE_AGENT_SYSTEM_PROMPT
from services.voice_agent.schemas import TaskCreatedEvent
from services.voice_agent.tools import _resolve_function_tool_decorator, build_livekit_tools
from services.voice_agent.vision_bridge import (
    attach_video_track_handler,
    build_vision_livekit_tools,
)
from services.voice_agent.vision_livekit import build_livekit_video_sampler

logger = logging.getLogger(__name__)


async def _health_handler(_request: web.Request) -> web.Response:
    """Kubernetes readinessProbe / livenessProbe endpoint."""
    return web.json_response({"status": "ok", "service": "voice-agent"})


def create_health_app() -> web.Application:
    """Create the aiohttp Application serving GET /health."""
    app = web.Application()
    app.router.add_get("/health", _health_handler)
    return app


async def start_health_server(
    port: int | None = None,
    host: str = "0.0.0.0",
) -> web.AppRunner:
    """Start the HTTP health server on the current event loop."""
    resolved_port = port if port is not None else get_voice_agent_settings().voice_health_port
    runner = web.AppRunner(create_health_app())
    await runner.setup()
    site = web.TCPSite(runner, host=host, port=resolved_port)
    await site.start()
    logger.info("Voice agent HTTP health server listening on %s:%s", host, resolved_port)
    return runner


def start_health_server_thread(
    port: int | None = None,
    host: str = "0.0.0.0",
) -> threading.Thread:
    """Run the HTTP /health server in a daemon thread alongside the LiveKit CLI."""
    resolved_port = port if port is not None else get_voice_agent_settings().voice_health_port
    ready = threading.Event()

    def _run() -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        loop.run_until_complete(start_health_server(port=resolved_port, host=host))
        ready.set()
        loop.run_forever()

    thread = threading.Thread(target=_run, name="voice-health-http", daemon=True)
    thread.start()
    ready.wait(timeout=5.0)
    return thread


def _extract_telegram_chat_id(room: Any) -> str | None:
    """Extract optional telegram_chat_id from LiveKit room metadata JSON."""
    raw_meta = getattr(room, "metadata", None) or ""
    if not raw_meta:
        return None
    try:
        parsed = json.loads(raw_meta)
    except (TypeError, ValueError):
        return None
    chat_id = parsed.get("telegram_chat_id") or parsed.get("chat_id")
    return str(chat_id) if chat_id is not None else None


async def _publish_task_created(room: Any, tool_result: dict[str, Any]) -> None:
    """Publish a TaskCreatedEvent JSON packet to the LiveKit room data channel."""
    local_participant = getattr(room, "local_participant", None)
    if local_participant is None:
        return
    draft = tool_result.get("draft") or {}
    event = TaskCreatedEvent(
        task_id=str(tool_result.get("task_id") or "TASK-UNKNOWN"),
        title=str(draft.get("title") or "Untitled task"),
        description=str(draft.get("description") or ""),
        priority=draft.get("priority") or "medium",
        project=str(draft.get("project") or "general"),
    )
    payload = event.model_dump_json().encode("utf-8")
    await local_participant.publish_data(payload, reliable=True, topic="voice_tasks")


def _load_silero_vad() -> Any | None:
    """Load Silero VAD when available; Gemini Live also supports server-side VAD."""
    try:
        from livekit.plugins import silero

        return silero.VAD.load()
    except Exception as exc:  # pragma: no cover - optional runtime dependency
        logger.info("Silero VAD unavailable (%s); relying on Gemini Live VAD.", exc)
        return None


def _ensure_gemini_live_v1beta() -> None:
    """Default google-genai Client to v1beta so Gemini Live BidiGenerateContent connects."""
    from google import genai

    if getattr(genai.Client.__init__, "_voice_v1beta_patched", False):
        return
    orig_init = genai.Client.__init__

    def _patched_init(self: Any, *args: Any, **kwargs: Any) -> Any:
        kwargs.setdefault("http_options", {"api_version": "v1beta"})
        return orig_init(self, *args, **kwargs)

    _patched_init._voice_v1beta_patched = True  # type: ignore[attr-defined]
    genai.Client.__init__ = _patched_init  # type: ignore[method-assign]


async def entrypoint(ctx: Any) -> None:
    """LiveKit Agent Worker entrypoint for each WebRTC voice room."""
    from livekit.agents import Agent, AgentSession, RoomInputOptions
    from livekit.plugins.google.beta.realtime import RealtimeModel

    _ensure_gemini_live_v1beta()
    settings = get_voice_agent_settings()
    await ctx.connect()

    telegram_chat_id = _extract_telegram_chat_id(ctx.room)
    bridge = MCPTaskBridge(
        base_url=settings.mcp_gateway_url,
        timeout=settings.mcp_timeout_seconds,
    )

    async def _on_created(res: dict[str, Any]) -> None:
        await _publish_task_created(ctx.room, res)

    tools = build_livekit_tools(bridge=bridge, telegram_chat_id=telegram_chat_id, on_task_created=_on_created)
    vision_dec = _resolve_function_tool_decorator() or (lambda fn: fn)
    tools.extend(build_vision_livekit_tools(vision_dec, bridge=bridge, telegram_chat_id=telegram_chat_id))
    vbridge = attach_video_track_handler(ctx.room, max_fps=settings.voice_vision_max_fps, max_bytes=settings.voice_vision_max_bytes)
    video_sampler = build_livekit_video_sampler(vbridge, room_id=getattr(ctx.room, "name", "unknown"))

    realtime_model = RealtimeModel(
        model=settings.voice_gemini_model,
        api_key=settings.gemini_api_key,
        voice=settings.voice_gemini_voice,
        instructions=VOICE_AGENT_SYSTEM_PROMPT,
    )

    agent = Agent(instructions=VOICE_AGENT_SYSTEM_PROMPT, tools=tools)
    session = AgentSession(llm=realtime_model, vad=_load_silero_vad(), allow_interruptions=True, video_sampler=video_sampler)

    if hasattr(ctx, "add_shutdown_callback"):
        ctx.add_shutdown_callback(bridge.aclose)

    await session.start(room=ctx.room, agent=agent, room_input_options=RoomInputOptions(video_enabled=True))
    await session.generate_reply(instructions=VOICE_AGENT_GREETING_INSTRUCTION)


def _sync_livekit_env(settings: VoiceAgentSettings) -> None:
    """Propagate LIVEKIT_* settings to process env for LiveKit CLI discovery."""
    os.environ.setdefault("LIVEKIT_URL", settings.livekit_url)
    os.environ.setdefault("LIVEKIT_API_KEY", settings.livekit_api_key)
    os.environ.setdefault("LIVEKIT_API_SECRET", settings.livekit_api_secret)


def main() -> None:
    """Start the HTTP health server and run the LiveKit Agent Worker CLI."""
    from livekit.agents import WorkerOptions, cli

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    settings = get_voice_agent_settings()
    _sync_livekit_env(settings)
    start_health_server_thread(port=settings.voice_health_port)
    cli.run_app(WorkerOptions(entrypoint_fnc=entrypoint, port=0))


if __name__ == "__main__":
    main()
