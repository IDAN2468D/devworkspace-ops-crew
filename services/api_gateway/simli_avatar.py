"""Simli Real-Time Talking Avatar Mini App & Token Proxy for API Gateway."""

from __future__ import annotations

from typing import Any

import httpx
from fastapi import APIRouter
from fastapi.responses import HTMLResponse

DEFAULT_SIMLI_FACE_ID = "tmp9i8bbq7c"

_AVATAR_HTML = """<!DOCTYPE html>
<html lang="he" dir="rtl">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>DevWorkspace Ops Crew — Simli Avatar</title>
<script src="https://telegram.org/js/telegram-web-app.js"></script>
<style>
  body{margin:0;font-family:system-ui,-apple-system,sans-serif;background:#0f172a;color:#f8fafc;display:flex;flex-direction:column;min-height:100vh;align-items:center;padding:16px;box-sizing:border-box}
  .card{width:100%;max-width:520px;background:#1e293b;border-radius:18px;padding:18px;box-shadow:0 12px 32px rgba(0,0,0,.35)}
  .stage{position:relative;height:250px;border-radius:14px;background:radial-gradient(circle at 50% 35%,#1d4ed8,#0f172a 75%);display:flex;align-items:center;justify-content:center;overflow:hidden;margin-bottom:14px}
  video{width:100%;height:100%;object-fit:cover;display:none}
  .badge{position:absolute;top:10px;right:10px;font-size:12px;padding:4px 10px;border-radius:999px;background:rgba(15,23,42,.8);border:1px solid #38bdf8;color:#7dd3fc}
  .mouth{transition:transform .09s ease;transform-origin:center}
  .speaking .mouth{animation:talk .22s infinite alternate}
  @keyframes talk{from{transform:scaleY(.35)}to{transform:scaleY(1.35)}}
  .log{max-height:180px;overflow-y:auto;background:#0f172a;border-radius:12px;padding:10px;font-size:14px;line-height:1.5;margin-bottom:12px;white-space:pre-wrap}
  .row{display:flex;gap:8px}
  input{flex:1;padding:10px 12px;border-radius:10px;border:1px solid #334155;background:#0f172a;color:#fff;font-size:14px}
  button{padding:10px 14px;border:none;border-radius:10px;background:#2563eb;color:#fff;font-weight:600;cursor:pointer}
  button.mic{background:#0ea5e9}
  button:disabled{opacity:.5;cursor:not-allowed}
</style>
</head>
<body>
<div class="card">
  <div class="stage" id="stage">
    <span class="badge" id="modeBadge">מתחבר...</span>
    <video id="simliVideo" autoplay playsinline></video>
    <svg id="fallbackAvatar" width="160" height="160" viewBox="0 0 160 160">
      <circle cx="80" cy="80" r="68" fill="#1e293b" stroke="#38bdf8" stroke-width="4"/>
      <circle cx="58" cy="68" r="7" fill="#f8fafc"/>
      <circle cx="102" cy="68" r="7" fill="#f8fafc"/>
      <ellipse class="mouth" cx="80" cy="106" rx="22" ry="9" fill="#38bdf8"/>
    </svg>
  </div>
  <div class="log" id="chatLog">👋 שלום! אני האוואטר של DevWorkspace Ops Crew. דבר אליי או כתוב משימה למטה.</div>
  <div class="row">
    <input id="promptInput" placeholder="בקש משימה (למשל: מה יש לי היום ביומן?)..." />
    <button class="mic" id="micBtn" title="דיבור בעברית">🎙️</button>
    <button id="sendBtn">שלח</button>
  </div>
</div>
<script>
const tg = window.Telegram && window.Telegram.WebApp;
if (tg) { tg.ready(); tg.expand(); }
const stage = document.getElementById("stage");
const logEl = document.getElementById("chatLog");
const badge = document.getElementById("modeBadge");
const input = document.getElementById("promptInput");
const sendBtn = document.getElementById("sendBtn");
const micBtn = document.getElementById("micBtn");

async function initSimli() {
  try {
    const r = await fetch("/api/v1/avatar/simli/token", { method: "POST" });
    const data = await r.json();
    badge.textContent = data.mode === "live" ? "Simli Live WebRTC" : "אוואטר קולי מובנה";
  } catch { badge.textContent = "אוואטר קולי מובנה"; }
}

function speakHebrew(text) {
  if (!("speechSynthesis" in window)) return;
  window.speechSynthesis.cancel();
  const u = new SpeechSynthesisUtterance(text.replace(/[*_`#]/g, "").slice(0, 600));
  u.lang = "he-IL";
  u.onstart = () => stage.classList.add("speaking");
  u.onend = () => stage.classList.remove("speaking");
  window.speechSynthesis.speak(u);
}

async function sendPrompt() {
  const prompt = input.value.trim();
  if (!prompt) return;
  input.value = "";
  sendBtn.disabled = true;
  logEl.textContent = "🧑 " + prompt + "\\n\\n⏳ מפעיל את צוות הסוכנים...";
  try {
    const r = await fetch("/api/v1/ops/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ prompt, session_id: "simli-mini-app", auto_approve: false, source: "telegram_avatar" })
    });
    const data = await r.json();
    const answer = data.supervisor_output || data.detail || "המשימה הושלמה.";
    logEl.textContent = "🤖 " + answer;
    speakHebrew(answer);
  } catch (e) {
    logEl.textContent = "⚠️ שגיאה: " + e.message;
  } finally {
    sendBtn.disabled = false;
  }
}

sendBtn.onclick = sendPrompt;
input.addEventListener("keydown", (e) => { if (e.key === "Enter") sendPrompt(); });

const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
if (SR) {
  const rec = new SR();
  rec.lang = "he-IL";
  rec.onresult = (e) => { input.value = e.results[0][0].transcript; sendPrompt(); };
  micBtn.onclick = () => rec.start();
} else { micBtn.disabled = true; }

initSimli();
</script>
</body>
</html>
"""


def create_simli_avatar_router(settings: Any) -> APIRouter:
    """Create API Gateway router exposing /avatar Mini App and /api/v1/avatar/simli/token."""
    router = APIRouter(tags=["Avatar"])

    @router.get("/avatar", response_class=HTMLResponse)
    async def avatar_mini_app() -> HTMLResponse:
        return HTMLResponse(content=_AVATAR_HTML)

    @router.post("/api/v1/avatar/simli/token")
    async def create_simli_session_token() -> dict[str, Any]:
        api_key = str(getattr(settings, "simli_api_key", "") or "").strip()
        face_id = str(getattr(settings, "simli_face_id", "") or DEFAULT_SIMLI_FACE_ID).strip()
        if not api_key:
            return {
                "mode": "demo",
                "configured": False,
                "face_id": face_id,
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
            return {
                "mode": "live",
                "configured": True,
                "face_id": face_id,
                "session_token": payload.get("session_token") or payload.get("sessionToken"),
            }
        except Exception as exc:
            return {
                "mode": "demo",
                "configured": True,
                "face_id": face_id,
                "error": str(exc),
                "message": "Simli upstream unavailable; falling back to built-in animated voice avatar.",
            }

    return router
