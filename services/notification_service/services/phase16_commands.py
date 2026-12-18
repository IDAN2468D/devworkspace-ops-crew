"""Phase 16 Telegram slash commands: /panel, /owasp, /scan, /shadow."""

from __future__ import annotations

import os
from typing import Any

from evals.owasp_agentic_2026 import run_owasp_agentic_audit
from services.audit_service.online_trace_eval import OnlineTraceEvaluator
from services.ops_agent_service.shadow_router import RouteContext, ShadowCanaryRouter
from services.ops_agent_service.skill_scanner import scan_skill_content
from shared.genai_semconv import REQUIRED_AGENT_ATTR_KEYS

PHASE16_COMMANDS = frozenset({"/panel", "/owasp", "/scan", "/shadow"})
PHASE16_HELP_LINE = "- `/panel` | `/owasp` | `/scan <טקסט>` | `/shadow` — לוח בקרה AG-UI, ביקורת OWASP, סריקת Skill ובריאות Shadow"


async def _handle_panel(chat_id: str, send_fn: Any, control_plane_url: str) -> dict[str, Any]:
    url = (control_plane_url or "http://localhost:8091/control-plane/").strip()
    is_https = url.lower().startswith("https://")
    if is_https:
        reply_markup: dict[str, Any] | None = {
            "inline_keyboard": [[{"text": "🖥️ פתח Ops Control Plane", "web_app": {"url": url}}]]
        }
        msg = (
            "🖥️ **לוח בקרה תפעולי (AG-UI + A2UI Control Plane)**\n"
            "לחץ על הכפתור למטה לפתיחת הממשק החי (HITL v2, APEV DAG, KG Blast Radius ו-Audit Replay)."
        )
        await send_fn(chat_id, msg, reply_markup=reply_markup)
    else:
        reply_markup = None
        msg = (
            "🖥️ **לוח בקרה תפעולי (AG-UI + A2UI Control Plane)**\n"
            f"כתובת מקומית: `{url}`\n"
            "ℹ️ כפתור Mini App של טלגרם דורש HTTPS — בסביבת פיתוח פתח את הכתובת המקומית בדפדפן."
        )
        await send_fn(chat_id, msg)
    return {
        "ok": True,
        "source": "telegram",
        "type": "panel",
        "chat_id": chat_id,
        "url": url,
        "has_web_app": is_https,
    }


async def _handle_owasp(chat_id: str, send_fn: Any) -> dict[str, Any]:
    report = run_owasp_agentic_audit()
    status_icon = "✅" if report.all_passed else "⚠️"
    lines = [
        f"🛡️ **ביקורת OWASP Agentic 2026 (ASI01-ASI10)**: {status_icon} "
        f"{report.passed_checks}/{report.total_checks} ({report.pass_rate * 100:.0f}%)"
    ]
    for item in report.results:
        mark = "✅" if item.passed else "❌"
        lines.append(f"{mark} `{item.code}` — {item.title}")
    await send_fn(chat_id, "\n".join(lines))
    return {
        "ok": True,
        "source": "telegram",
        "type": "owasp",
        "chat_id": chat_id,
        "passed_checks": report.passed_checks,
        "total_checks": report.total_checks,
        "all_passed": report.all_passed,
    }


async def _handle_scan(chat_id: str, args: str, send_fn: Any) -> dict[str, Any]:
    if not args.strip():
        await send_fn(chat_id, "⚠️ שימוש: `/scan <טקסט או תוכן SKILL.md לסריקה>`")
        return {"ok": False, "source": "telegram", "type": "scan", "chat_id": chat_id, "error": "empty_input"}

    report = scan_skill_content(args, name="telegram_input")
    verdict = "✅ בטוח (SAFE)" if report.safe else "🚨 נחסם (UNSAFE)"
    lines = [
        f"🔍 **סריקת אבטחת Skill (`SkillScanner`)**: {verdict}",
        f"- חומרה: `{report.severity}` | ציון סיכון: `{report.risk_score:.2f}` | ממצאים: `{len(report.findings)}`",
    ]
    for finding in report.findings[:5]:
        lines.append(f"  • [{finding.severity}] `{finding.category}`: {finding.message}")
    await send_fn(chat_id, "\n".join(lines))
    return {
        "ok": True,
        "source": "telegram",
        "type": "scan",
        "chat_id": chat_id,
        "safe": report.safe,
        "severity": report.severity,
        "risk_score": report.risk_score,
        "findings_count": len(report.findings),
    }


async def _handle_shadow(chat_id: str, send_fn: Any) -> dict[str, Any]:
    shadow_enabled = os.getenv("SHADOW_MODE_ENABLED", "false").strip().lower() in {"1", "true", "yes"}
    raw_rate = os.getenv("ONLINE_EVAL_SAMPLE_RATE", "0.1").strip()
    try:
        sample_rate = max(0.0, min(1.0, float(raw_rate)))
    except ValueError:
        sample_rate = 0.1

    router = ShadowCanaryRouter(mode="shadow")

    def _probe(payload: Any, ctx: RouteContext) -> dict[str, Any]:
        return {"ok": True, "lane": ctx.lane, "side_effects": ctx.side_effects_allowed}

    decision = await router.route(
        tenant_id="default",
        session_id=f"tg-{chat_id}",
        payload={"probe": True},
        primary_handler=_probe,
        candidate_handler=_probe,
    )
    evaluator = OnlineTraceEvaluator(sample_rate=1.0, min_samples_for_drift=1)
    semconv = {key: "ok" for key in REQUIRED_AGENT_ATTR_KEYS}
    eval_res = evaluator.evaluate_trace(
        {
            "trace_id": f"tg-shadow-{chat_id}",
            "tenant_id": "default",
            "latency_ms": 120.0,
            "status": "completed",
            "output": "shadow probe healthy",
            "tool_calls": ["health_probe"],
            "semconv_attrs": semconv,
        },
        force_sample=True,
    )
    shadow_isolated = bool(decision.shadow_comparison and not decision.shadow_comparison.side_effects_allowed)
    msg = (
        "🌗 **סטטוס Shadow/Canary ו-Online Trace Eval**\n"
        f"- `SHADOW_MODE_ENABLED`: `{'true' if shadow_enabled else 'false'}`\n"
        f"- `ONLINE_EVAL_SAMPLE_RATE`: `{sample_rate}`\n"
        f"- בדיקת בידוד Shadow: `{'תקין (read-only)' if shadow_isolated else 'שגיאה'}` (served_by=`{decision.served_by}`)\n"
        f"- ציון Online Eval: `{eval_res.overall_score}` | Drift: `{'כן ⚠️' if eval_res.drift_detected else 'לא ✅'}`"
    )
    await send_fn(chat_id, msg)
    return {
        "ok": True,
        "source": "telegram",
        "type": "shadow",
        "chat_id": chat_id,
        "shadow_mode_enabled": shadow_enabled,
        "online_eval_sample_rate": sample_rate,
        "shadow_isolated": shadow_isolated,
        "eval_score": eval_res.overall_score,
        "drift_detected": eval_res.drift_detected,
    }


async def handle_phase16_command(
    cmd: str,
    chat_id: str,
    args: str,
    send_fn: Any,
    *,
    control_plane_url: str = "http://localhost:8091/control-plane/",
) -> dict[str, Any]:
    """Dispatch Phase 16 Telegram slash commands (/panel, /owasp, /scan, /shadow)."""
    if cmd == "/panel":
        return await _handle_panel(chat_id, send_fn, control_plane_url)
    if cmd == "/owasp":
        return await _handle_owasp(chat_id, send_fn)
    if cmd == "/scan":
        return await _handle_scan(chat_id, args, send_fn)
    if cmd == "/shadow":
        return await _handle_shadow(chat_id, send_fn)
    return {"ok": False, "source": "telegram", "type": "unknown_phase16", "command": cmd}
