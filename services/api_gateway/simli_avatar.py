"""Simli Real-Time Talking Avatar Mini App, Token Proxy & Hebrew TTS for API Gateway."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
from fastapi import APIRouter, HTTPException
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field

DEFAULT_SIMLI_FACE_ID = "tmp9i8bbq7c"
DEFAULT_VOICE_NAME = "he-IL-HilaNeural"
_AVATAR_HTML_PATH = Path(__file__).with_name("avatar_ui.html")


class AvatarTTSRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=1000)
    voice: str = DEFAULT_VOICE_NAME


async def _synthesize_mp3(text: str, voice: str = DEFAULT_VOICE_NAME) -> bytes:
    import edge_tts  # type: ignore[import-not-found]

    communicate = edge_tts.Communicate(text.strip(), voice=voice)
    chunks: list[bytes] = []
    async for chunk in communicate.stream():
        if chunk.get("type") == "audio" and chunk.get("data"):
            chunks.append(bytes(chunk["data"]))
    return b"".join(chunks)


def create_simli_avatar_router(settings: Any) -> APIRouter:
    """Create API Gateway router exposing /avatar, /api/v1/avatar/simli/token and /api/v1/avatar/tts."""
    router = APIRouter(tags=["Avatar"])

    @router.get("/avatar", response_class=HTMLResponse)
    async def avatar_mini_app() -> HTMLResponse:
        html_content = _AVATAR_HTML_PATH.read_text(encoding="utf-8")
        return HTMLResponse(content=html_content)

    @router.post("/api/v1/avatar/simli/token")
    async def create_simli_session_token() -> dict[str, Any]:
        api_key = str(getattr(settings, "simli_api_key", "") or "").strip()
        face_id = str(getattr(settings, "simli_face_id", "") or DEFAULT_SIMLI_FACE_ID).strip()
        if not api_key:
            return {
                "mode": "demo",
                "configured": False,
                "face_id": face_id,
                "ice_servers": [],
                "message": "SIMLI_API_KEY is not configured; using built-in animated Hebrew voice avatar.",
            }

        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(
                    "https://api.simli.ai/startAudioToVideoSession",
                    json={"apiKey": api_key, "faceId": face_id, "syncAudio": True},
                )
                resp.raise_for_status()
                payload = resp.json()

                ice_servers: list[Any] = []
                try:
                    ice_resp = await client.get(
                        "https://api.simli.ai/compose/ice",
                        headers={"x-simli-api-key": api_key},
                    )
                    if ice_resp.status_code == 200:
                        ice_data = ice_resp.json()
                        if isinstance(ice_data, list):
                            ice_servers = ice_data
                        elif isinstance(ice_data, dict) and isinstance(ice_data.get("iceServers"), list):
                            ice_servers = ice_data["iceServers"]
                except Exception:
                    ice_servers = []

            return {
                "mode": "live",
                "configured": True,
                "face_id": face_id,
                "session_token": payload.get("session_token") or payload.get("sessionToken"),
                "ice_servers": ice_servers,
            }
        except Exception as exc:
            return {
                "mode": "demo",
                "configured": True,
                "face_id": face_id,
                "ice_servers": [],
                "error": str(exc),
                "message": "Simli upstream unavailable; falling back to built-in animated voice avatar.",
            }

    @router.post("/api/v1/avatar/tts")
    async def synthesize_avatar_tts(req: AvatarTTSRequest) -> Response:
        try:
            audio_bytes = await _synthesize_mp3(req.text, voice=req.voice)
        except Exception as exc:
            raise HTTPException(status_code=503, detail=f"TTS synthesis unavailable: {exc}") from exc
        if not audio_bytes:
            raise HTTPException(status_code=502, detail="TTS returned empty audio")
        return Response(content=audio_bytes, media_type="audio/mpeg")

    return router
