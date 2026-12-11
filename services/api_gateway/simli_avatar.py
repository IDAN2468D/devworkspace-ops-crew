"""Simli Real-Time Talking Avatar Mini App, Token Proxy & Hebrew TTS for API Gateway."""

from __future__ import annotations

import base64
import os
from pathlib import Path
from typing import Any

import httpx
from fastapi import APIRouter, HTTPException
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field

DEFAULT_SIMLI_FACE_ID = "14c60d62-6ebf-424d-b626-1f4f91c33b04"
DEFAULT_VOICE_NAME = "he-IL-HilaNeural"
_AVATAR_HTML_PATH = Path(__file__).with_name("avatar_ui.html")


class AvatarTTSRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=1000)
    voice: str = DEFAULT_VOICE_NAME


class AvatarSTTRequest(BaseModel):
    audio_base64: str = Field(..., min_length=16, max_length=8_000_000)
    mime_type: str = "audio/webm"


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
        return HTMLResponse(
            content=html_content,
            headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
        )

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
                    "https://api.simli.ai/compose/token",
                    headers={"x-simli-api-key": api_key, "Content-Type": "application/json"},
                    json={
                        "faceId": face_id,
                        "handleSilence": True,
                        "maxSessionLength": 600,
                        "maxIdleTime": 180,
                    },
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

    @router.post("/api/v1/avatar/stt")
    async def transcribe_avatar_audio(req: AvatarSTTRequest) -> dict[str, Any]:
        api_key = str(getattr(settings, "google_api_key", "") or os.getenv("GOOGLE_API_KEY", "")).strip()
        if not api_key:
            raise HTTPException(status_code=503, detail="GOOGLE_API_KEY is not configured for STT")
        try:
            base64.b64decode(req.audio_base64, validate=True)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid base64 audio: {exc}") from exc

        model = (
            os.getenv("GEMINI_STT_MODEL_ID")
            or os.getenv("GEMINI_MODEL_ID")
            or "gemini-3.5-flash-lite"
        ).strip()
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
        mime = (req.mime_type or "audio/webm").split(";")[0].strip()
        body = {
            "contents": [
                {
                    "parts": [
                        {
                            "text": (
                                "תמלל במדויק את ההקלטה הקולית בעברית (או אנגלית אם נאמרה). "
                                "החזר אך ורק את הטקסט המתומלל ללא הסברים או מרכאות."
                            )
                        },
                        {"inline_data": {"mime_type": mime, "data": req.audio_base64}},
                    ]
                }
            ]
        }
        try:
            async with httpx.AsyncClient(timeout=25.0) as client:
                resp = await client.post(url, json=body)
                resp.raise_for_status()
                data = resp.json()
            candidates = data.get("candidates") or []
            parts = (candidates[0].get("content") or {}).get("parts") or [] if candidates else []
            transcript = " ".join(str(p.get("text", "")).strip() for p in parts if p.get("text")).strip()
            return {"text": transcript}
        except Exception as exc:
            raise HTTPException(status_code=503, detail=f"STT transcription failed: {exc}") from exc

    return router
