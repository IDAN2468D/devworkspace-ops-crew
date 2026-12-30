"""Phase 38 bounded autonomous browser-use executor (Playwright live + offline CI mock)."""

from __future__ import annotations

import asyncio
import hashlib
import os
import re
import time
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

from services.local_pc_bridge.autopilot_actions_v2 import UnsafeUrlError, validate_safe_https_url
from services.local_pc_bridge.browser_use_live import (
    fetch_live_compare_offers,
    fetch_live_pages_httpx,
)
from services.local_pc_bridge.gui_guard import check_hard_deny_window, redact_screen_pii
from shared.schemas_phase38_browser import (
    MAX_BROWSER_DOMAINS,
    MAX_BROWSER_STEPS,
    MAX_BROWSER_TIMEOUT_SECONDS,
    BrowserOfferItem,
    BrowserTaskRequest,
    BrowserTaskResult,
)

try:
    from services.ops_agent_service.guardrails import wrap_untrusted_data as _wrap_untrusted
except Exception:
    def _wrap_untrusted(content: str, source: str) -> str:
        safe = re.sub(r"</\s*untrusted_data\s*>", "&lt;/untrusted_data&gt;", content or "", flags=re.I)
        return f'<untrusted_data source="{source}">\n{safe}\n</untrusted_data>'

_UNTRUSTED_CLOSE_RE = re.compile(r"</\s*untrusted_data\s*>", re.I)
_BROWSER_RUNS: dict[str, dict[str, Any]] = {}
_DEFAULT_SITES: tuple[tuple[str, str, int], ...] = (
    ("KSP", "https://ksp.co.il/web/cat/search", 1399),
    ("Zap", "https://www.zap.co.il/search.aspx", 1349),
    ("Amazon", "https://www.amazon.com/s", 1429),
)


class BrowserPlanLimitError(ValueError):
    """Raised when browser task exceeds step, domain, or timeout limits."""

    def __init__(self, message: str, *, code: str = "BROWSER_PLAN_LIMIT_EXCEEDED") -> None:
        super().__init__(message)
        self.code, self.status_code = code, 400


class BrowserUrlDeniedError(PermissionError):
    """Raised when a URL or page title violates HTTPS, SSRF, or Hard Deny policy."""

    def __init__(self, message: str, *, code: str = "BROWSER_URL_DENIED") -> None:
        super().__init__(message)
        self.code, self.status_code = code, 403


def is_browser_mock_mode() -> bool:
    """Return True when BROWSER_USE_MOCK_MODE is enabled (default 'true' for CI)."""
    return os.getenv("BROWSER_USE_MOCK_MODE", "true").strip().lower() in ("1", "true", "yes")


def validate_browser_url(url: str, *, resolve_dns: bool = False) -> str:
    """Enforce public HTTPS, SSRF blocking, and Hard Deny-List on browser target URLs."""
    try:
        safe_url = validate_safe_https_url(url, resolve_dns=resolve_dns)
    except UnsafeUrlError as exc:
        raise BrowserUrlDeniedError(f"BROWSER_URL_DENIED: {exc}") from exc
    if denied := check_hard_deny_window(safe_url):
        raise BrowserUrlDeniedError(f"BROWSER_URL_DENIED: hard_deny:{denied}")
    return safe_url


def _sanitize_dom(raw_text: str) -> tuple[str, list[str]]:
    safe_text, entities = redact_screen_pii(raw_text or "")
    return _wrap_untrusted(_UNTRUSTED_CLOSE_RE.sub("&lt;/untrusted_data&gt;", safe_text), "web_browser"), entities


def save_browser_run(result: BrowserTaskResult | dict[str, Any]) -> dict[str, Any]:
    """Persist browser run result in memory keyed by run_id with tenant metadata."""
    data = result.model_dump(mode="json") if isinstance(result, BrowserTaskResult) else dict(result)
    data["tenant_id"] = str(data.get("tenant_id") or "default").strip() or "default"
    _BROWSER_RUNS[str(data["run_id"])] = data
    return data


def get_browser_run(run_id: str, tenant_id: str = "default") -> dict[str, Any] | None:
    """Return persisted browser run enforcing strict tenant isolation."""
    data = _BROWSER_RUNS.get((run_id or "").strip())
    if data is None:
        return None
    if str(data.get("tenant_id") or "default") != ((tenant_id or "default").strip() or "default"):
        raise PermissionError("FORBIDDEN: cross-tenant browser run access denied.")
    return dict(data)


def clear_browser_runs() -> None:
    """Clear in-memory browser run store (for tests)."""
    _BROWSER_RUNS.clear()


def _coerce_request(raw: BrowserTaskRequest | dict[str, Any]) -> BrowserTaskRequest:
    if isinstance(raw, BrowserTaskRequest):
        return raw
    if len(raw.get("steps") or []) > MAX_BROWSER_STEPS or len(raw.get("target_urls") or []) > MAX_BROWSER_DOMAINS or float(raw.get("timeout_seconds") or MAX_BROWSER_TIMEOUT_SECONDS) > MAX_BROWSER_TIMEOUT_SECONDS:
        raise BrowserPlanLimitError("BROWSER_PLAN_LIMIT_EXCEEDED: exceeds <=8 steps, <=3 domains, or <=30s timeout.")
    try:
        return BrowserTaskRequest.model_validate(raw)
    except ValueError as exc:
        raise BrowserPlanLimitError(str(exc)) from exc if "BROWSER_PLAN_LIMIT_EXCEEDED" in str(exc) else exc


async def _run_playwright(urls: list[str], timeout_s: float) -> tuple[str, list[str]]:
    from playwright.async_api import async_playwright  # type: ignore[import-not-found]

    texts, visited = [], []
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        ctx = await browser.new_context()
        try:
            page = await ctx.new_page()
            for target in urls[:MAX_BROWSER_DOMAINS]:
                await page.goto(target, timeout=int(min(timeout_s, MAX_BROWSER_TIMEOUT_SECONDS) * 1000))
                final_url = validate_browser_url(page.url, resolve_dns=True)
                title = await page.title()
                if denied := check_hard_deny_window(title):
                    raise BrowserUrlDeniedError(f"BROWSER_URL_DENIED: page title blocked ({denied})")
                visited.append(urlsplit(final_url).hostname or final_url)
                texts.append(f"[{title}] {(await page.inner_text('body'))[:4000]}")
        finally:
            await ctx.close()
            await browser.close()
    return "\n---\n".join(texts), visited


def _build_mock_offers(query: str, urls: list[str]) -> tuple[list[BrowserOfferItem], list[str], str]:
    delta = (int(hashlib.sha256((query or "product").encode("utf-8")).hexdigest()[:6], 16) % 180) - 60
    q_label = (query or "Featured Product").strip()[:80]
    src = [((urlsplit(u).hostname or "site").lower().removeprefix("www.").split(".", 1)[0].capitalize(), u, 1299 + idx * 45) for idx, u in enumerate(urls[:MAX_BROWSER_DOMAINS])] if urls else _DEFAULT_SITES[:MAX_BROWSER_DOMAINS]
    offers = sorted(
        (BrowserOfferItem(site=site, title=f"{q_label} — {site} Offer", price=float(max(49, base + delta + idx * 10)), currency="ILS", url=url, in_stock=True, notes="Deterministic CI offer") for idx, (site, url, base) in enumerate(src)),
        key=lambda item: item.price,
    )
    domains = sorted({urlsplit(o.url).hostname or o.site.lower() for o in offers})
    return offers, domains, "\n".join(f"{o.site}: {o.title} - {o.price:.0f} {o.currency} ({o.url})" for o in offers)


def execute_browser_task(req: BrowserTaskRequest | dict[str, Any], *, mock_mode: bool | None = None, raw_dom_override: str | None = None) -> BrowserTaskResult:
    """Execute bounded read-only browser task with URL/SSRF/Hard-Deny & PII isolation."""
    t0, task = time.perf_counter(), _coerce_request(req)
    validated_urls = [validate_browser_url(u, resolve_dns=False) for u in (*task.target_urls, *(s.url for s in task.steps if s.url))]
    domains_req = list(dict.fromkeys(urlsplit(u).hostname or u for u in validated_urls))
    if len(domains_req) > MAX_BROWSER_DOMAINS:
        raise BrowserPlanLimitError(f"BROWSER_PLAN_LIMIT_EXCEEDED: unique domains exceed {MAX_BROWSER_DOMAINS}.")
    use_mock, query, offers = (is_browser_mock_mode() if mock_mode is None else mock_mode), (task.query or task.goal or "product").strip(), []
    if task.action == "compare":
        live_res = None if (use_mock or raw_dom_override is not None) else fetch_live_compare_offers(query, task.tenant_id, task.timeout_seconds, validate_browser_url)
        offers, domains, raw_dom = live_res if live_res is not None else _build_mock_offers(query, task.target_urls)
        raw_dom = raw_dom_override if raw_dom_override is not None else raw_dom
        summary = f"Compared {len(offers)} offers for '{query}'. Lowest: {offers[0].site} {offers[0].price:.0f} {offers[0].currency}." if offers else f"No offers found for '{query}'."
    elif use_mock or not validated_urls:
        domains = domains_req or ["example.com"]
        raw_dom = raw_dom_override if raw_dom_override is not None else f"Mock browse summary for '{query}' across {', '.join(domains)}."
        summary = f"Read-only browse completed for '{query}' ({len(domains)} domain(s))."
    else:
        try:
            raw_dom, domains = asyncio.run(_run_playwright(validated_urls, task.timeout_seconds))
        except ImportError:
            raw_dom, domains = fetch_live_pages_httpx(validated_urls, task.timeout_seconds, lambda u: validate_browser_url(u, resolve_dns=True))
        summary = f"Live read-only browse completed across {len(domains)} domain(s)."
    wrapped_dom, masked = _sanitize_dom(raw_dom)
    safe_summary, s_masked = redact_screen_pii(summary)
    result = BrowserTaskResult(
        run_id=task.run_id or f"br_{uuid4().hex[:12]}", tenant_id=task.tenant_id, status="ok",
        action=task.action, query=query, offers=offers, summary_text=safe_summary,
        wrapped_dom_context=wrapped_dom, domains_visited=domains[:MAX_BROWSER_DOMAINS],
        steps_executed=max(1, min(len(task.steps) or len(domains) or 1, MAX_BROWSER_STEPS)),
        duration_ms=max(1, int((time.perf_counter() - t0) * 1000)), executed_write=False,
        masked_entities=sorted(set(masked + s_masked)), created_at=datetime.now(UTC),
    )
    save_browser_run(result)
    return result


__all__ = ["BrowserPlanLimitError", "BrowserUrlDeniedError", "clear_browser_runs", "execute_browser_task", "get_browser_run", "is_browser_mock_mode", "save_browser_run", "validate_browser_url"]
