#!/usr/bin/env python3
"""Local NotebookLM auth helper supporting Google's notebook.google.com domain."""

from __future__ import annotations

import os
from typing import Any
from urllib.parse import quote

NOTEBOOK_DOMAINS = ("notebook.google.com", "notebooklm.google.com")
NOTEBOOK_HOME_URL = os.getenv("NOTEBOOKLM_BASE_URL", "https://notebook.google.com").rstrip("/") + "/"


def _is_notebook_url(url: str) -> bool:
    low = (url or "").lower()
    return any(domain in low for domain in NOTEBOOK_DOMAINS)


def _check_logged_in(url: str) -> bool:
    low = (url or "").lower()
    if "accounts.google.com" in low:
        return False
    return _is_notebook_url(low)


def main() -> None:
    import httpx
    from notebooklm_mcp import auth_cli

    def _find_or_create_page(port: int = auth_cli.CDP_DEFAULT_PORT) -> dict[str, Any] | None:
        for page in auth_cli.get_chrome_pages(port):
            if _is_notebook_url(page.get("url", "")):
                return page
        try:
            encoded = quote(NOTEBOOK_HOME_URL, safe="")
            resp = httpx.put(f"http://localhost:{port}/json/new?{encoded}", timeout=15)
            if resp.status_code == 200 and resp.text.strip():
                return resp.json()
        except Exception as exc:
            print(f"Failed to create new page: {exc}")
        return None

    auth_cli.NOTEBOOKLM_URL = NOTEBOOK_HOME_URL
    auth_cli.check_if_logged_in_by_url = _check_logged_in
    auth_cli.find_or_create_notebooklm_page = _find_or_create_page
    auth_cli.main()


if __name__ == "__main__":
    main()
