"""Deterministic catalog and allowlist validator for Smart Routines & Context Macros."""

from __future__ import annotations

import json
import logging
from typing import Any, Literal

from pydantic import ValidationError

from services.local_pc_bridge.app_catalog import DEFAULT_ALLOWED_APPS
from services.notification_service.services.phone_bridge import parse_allowed_android_apps
from shared.schemas_macro import MacroDefinition, MacroStepSpec

logger = logging.getLogger(__name__)

DEFAULT_MACROS: dict[str, MacroDefinition] = {
    "work": MacroDefinition(
        name="work",
        description="פתיחת סביבת פיתוח בוקר: VS Code, טרמינל, Chrome, סטטוס מחשב ותחזית",
        steps=[
            MacroStepSpec(kind="pc_open", target="vscode", label="פתיחת VS Code"),
            MacroStepSpec(kind="pc_open", target="terminal", label="פתיחת Windows Terminal"),
            MacroStepSpec(kind="pc_open", target="chrome", label="פתיחת Chrome"),
            MacroStepSpec(kind="pc_status", target="", label="בדיקת עומס מחשב"),
            MacroStepSpec(kind="weather", target="Rishon LeZion", label="תחזית ראשון לציון"),
        ],
    ),
    "focus": MacroDefinition(
        name="focus",
        description="כניסה לסשן Deep Focus: VS Code, Spotify וסטטוס מחשב",
        steps=[
            MacroStepSpec(kind="pc_open", target="vscode", label="פתיחת VS Code"),
            MacroStepSpec(kind="pc_open", target="spotify", label="פתיחת Spotify במחשב"),
            MacroStepSpec(kind="pc_status", target="", label="בדיקת משאבי מערכת"),
        ],
    ),
    "drive": MacroDefinition(
        name="drive",
        description="הכנת רכב ונסיעה: Waze ו-Spotify באנדרואיד + מזג אוויר",
        steps=[
            MacroStepSpec(kind="phone_open", target="waze", label="פתיחת Waze באנדרואיד"),
            MacroStepSpec(kind="phone_open", target="spotify", label="פתיחת Spotify באנדרואיד"),
            MacroStepSpec(kind="weather", target="Rishon LeZion", label="מזג אוויר לדרך"),
        ],
    ),
    "dev_review": MacroDefinition(
        name="dev_review",
        description="סביבת PR Review ובדיקות API: Antigravity, Postman, Docker וסטטוס PC",
        steps=[
            MacroStepSpec(kind="pc_open", target="antigravity", label="פתיחת Antigravity"),
            MacroStepSpec(kind="pc_open", target="postman", label="פתיחת Postman"),
            MacroStepSpec(kind="pc_open", target="docker", label="פתיחת Docker Desktop"),
            MacroStepSpec(kind="pc_status", target="", label="בדיקת עומס מחשב"),
        ],
    ),
    "chill": MacroDefinition(
        name="chill",
        description="מצב מנוחה ומוזיקה: Spotify במחשב ו-YouTube באנדרואיד",
        steps=[
            MacroStepSpec(kind="pc_open", target="spotify", label="פתיחת Spotify במחשב"),
            MacroStepSpec(kind="phone_open", target="youtube", label="פתיחת YouTube באנדרואיד"),
        ],
    ),
    "shelter": MacroDefinition(
        name="shelter",
        description="שגרת מרחב מוגן (opt-in): השתקת מדיה, השהיית focus_guard והתראת desktop",
        steps=[
            MacroStepSpec(kind="shelter_routine", target="shelter", label="הפעלת שגרת מרחב מוגן"),
        ],
    ),
}


def parse_custom_macros_strict(raw_json: str) -> dict[str, MacroDefinition]:
    """Parse and strictly validate custom macro JSON; raises ValueError/ValidationError on bad input."""
    cleaned = (raw_json or "").strip()
    if not cleaned:
        return {}
    parsed = json.loads(cleaned)
    items: list[dict[str, Any]]
    if isinstance(parsed, dict):
        items = [{"name": k, **v} if isinstance(v, dict) and "name" not in v else v for k, v in parsed.items()]
    elif isinstance(parsed, list):
        items = parsed
    else:
        raise ValueError("MACRO_CATALOG_JSON must be a JSON object or array")
    validated: dict[str, MacroDefinition] = {}
    for entry in items:
        macro = MacroDefinition.model_validate(entry)
        validated[macro.name] = macro
    return validated


def load_macro_catalog(raw_json: str = "") -> dict[str, MacroDefinition]:
    """Return built-in macros merged with any valid custom overrides from MACRO_CATALOG_JSON."""
    catalog = dict(DEFAULT_MACROS)
    cleaned = (raw_json or "").strip()
    if not cleaned:
        return catalog
    try:
        parsed = json.loads(cleaned)
    except Exception as exc:
        logger.warning("Ignoring invalid MACRO_CATALOG_JSON: %s", exc)
        return catalog
    raw_items: list[Any]
    if isinstance(parsed, dict):
        raw_items = [{"name": k, **v} if isinstance(v, dict) and "name" not in v else v for k, v in parsed.items()]
    elif isinstance(parsed, list):
        raw_items = parsed
    else:
        logger.warning("Ignoring MACRO_CATALOG_JSON: expected dict or list")
        return catalog
    for entry in raw_items:
        try:
            macro = MacroDefinition.model_validate(entry)
            catalog[macro.name] = macro
        except ValidationError as exc:
            logger.warning("Rejected invalid custom macro definition: %s", exc)
    return catalog


def classify_step_risk(step: MacroStepSpec) -> tuple[Literal["READ_ONLY", "MEDIUM"], bool]:
    """Return (risk_level, requires_hitl) for a macro step."""
    if step.kind in ("pc_open", "shelter_routine"):
        return "MEDIUM", True
    if step.kind == "phone_open":
        return "MEDIUM", False
    return "READ_ONLY", False


def validate_step_allowlist(
    step: MacroStepSpec,
    *,
    pc_allowed: set[str] | None = None,
    phone_allowed: dict[str, str] | None = None,
) -> tuple[bool, str]:
    """Verify step target against PC_ALLOWED_APPS and PHONE_ALLOWED_APPS allowlists."""
    target = (step.target or "").strip().lower()
    if step.kind == "pc_open":
        allowed_pc = pc_allowed if pc_allowed is not None else set(DEFAULT_ALLOWED_APPS.keys())
        if target not in allowed_pc:
            return False, "app_not_allowed"
    elif step.kind == "phone_open":
        allowed_phone = phone_allowed if phone_allowed is not None else parse_allowed_android_apps("")
        if target not in allowed_phone:
            return False, "app_not_allowed"
    return True, ""
