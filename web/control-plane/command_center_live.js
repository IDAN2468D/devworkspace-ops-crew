(() => {
  "use strict";

  const SSE_URL = "/api/v1/command-center/stream";
  const BASE = "/api/v1/command-center";
  const QUICK_MACROS = ["dev_mode", "morning_focus", "drive_mode"];
  const byId = (id) => document.getElementById(id);

  let eventSource = null;
  let retryDelayMs = 1500;
  let reconnectTimer = null;

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function clearNode(node) {
    while (node && node.firstChild) node.removeChild(node.firstChild);
  }

  function showToast(msg) {
    const toast = byId("toast");
    if (!toast) return;
    toast.textContent = msg;
    toast.classList.remove("hidden");
    window.setTimeout(() => toast.classList.add("hidden"), 2600);
  }

  function setSseBadge(live, label) {
    const badge = byId("ccSseBadge");
    if (!badge) return;
    badge.textContent = label;
    badge.className = `cc-badge ${live ? "cc-ok" : "cc-offline"}`;
  }

  function appendFeedItem(snap) {
    const feed = byId("ccLiveFeed");
    if (!feed) return;
    const empty = feed.querySelector(".empty-note");
    if (empty) clearNode(feed);
    const li = el("li", "event-item");
    li.appendChild(el("span", "event-type", "snapshot"));
    const clip = (snap.clipboard_meta && snap.clipboard_meta.has_content)
      ? `${snap.clipboard_meta.char_count || 0} chars`
      : "empty";
    const bridge = snap.pc_bridge_online ? "PC:online" : "PC:offline";
    li.appendChild(el("span", "event-detail", `${bridge} • HITL:${snap.pending_hitl_count ?? 0} • Alerts:${snap.active_alerts_count ?? 0} • Clip:${clip}`));
    feed.prepend(li);
    while (feed.children.length > 12) feed.removeChild(feed.lastChild);
  }

  async function triggerQuickMacro(macroName, dryRun) {
    const role = (byId("ccRoleSelect") && byId("ccRoleSelect").value) || "viewer";
    try {
      const resp = await fetch(`${BASE}/macros/${encodeURIComponent(macroName)}/run`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-User-Role": role },
        body: JSON.stringify({ dry_run: dryRun }),
      });
      if (!resp.ok) {
        const err = await resp.text();
        showToast(`שגיאה (${resp.status}): ${err.slice(0, 70)}`);
        return;
      }
      const data = await resp.json();
      showToast(`Macro ${macroName}: ${data.status || "ok"}`);
    } catch (_err) {
      showToast("שגיאת חיבור בהפעלת Macro.");
    }
  }

  function renderQuickMacros() {
    const bar = byId("ccQuickMacros");
    if (!bar) return;
    clearNode(bar);
    for (const name of QUICK_MACROS) {
      const btn = el("button", "ghost-btn cc-macro-btn", `▶ ${name} (dry_run)`);
      btn.type = "button";
      btn.addEventListener("click", () => triggerQuickMacro(name, true));
      bar.appendChild(btn);
    }
  }

  function connectSse() {
    if (eventSource) {
      eventSource.close();
      eventSource = null;
    }
    if (typeof window.EventSource !== "function") {
      setSseBadge(false, "אין SSE");
      return;
    }
    setSseBadge(false, "מתחבר...");
    eventSource = new EventSource(SSE_URL);
    eventSource.addEventListener("snapshot", (ev) => {
      retryDelayMs = 1500;
      setSseBadge(true, "SSE חי");
      try {
        const data = JSON.parse(ev.data);
        appendFeedItem(data);
        const hitlBadge = byId("ccHitlBadge");
        if (hitlBadge && typeof data.pending_hitl_count === "number") {
          hitlBadge.textContent = `${data.pending_hitl_count} ממתינות`;
        }
      } catch (_err) {
        setSseBadge(false, "שגיאת JSON");
      }
    });
    eventSource.onerror = () => {
      setSseBadge(false, "מתחבר מחדש...");
      if (eventSource) {
        eventSource.close();
        eventSource = null;
      }
      if (reconnectTimer) window.clearTimeout(reconnectTimer);
      reconnectTimer = window.setTimeout(connectSse, retryDelayMs);
      retryDelayMs = Math.min(retryDelayMs * 2, 15000);
    };
  }

  function init() {
    renderQuickMacros();
    connectSse();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
