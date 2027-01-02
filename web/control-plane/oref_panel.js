(() => {
  "use strict";

  const SSE_URL = "/api/v1/command-center/stream";
  const MAX_EVENTS = 15;
  const HEX_RE = /^#[0-9a-fA-F]{6}$/;
  const THREAT_COLORS = Object.freeze({
    rockets: "#DC2626",
    uav_aircraft: "#7C3AED",
    earthquake: "#EA580C",
    radiological: "#B91C1C",
    hazardous_materials: "#CA8A04",
    tsunami: "#0284C7",
    terrorist_infiltration: "#991B1B",
    all_clear: "#16A34A",
    pre_alert: "#D97706",
    pre_alert_update: "#D97706",
    unknown: "#6B7280",
  });
  const STATE_LABELS = Object.freeze({
    running: "פעיל (Live)",
    offline_fallback: "Fallback מקומי",
    degraded: "תקלה (Degraded)",
    idle: "ממתין",
    disabled: "כבוי",
    offline: "לא זמין",
  });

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

  function threatColor(category, candidateHex) {
    if (typeof candidateHex === "string" && HEX_RE.test(candidateHex)) return candidateHex;
    return THREAT_COLORS[category] || THREAT_COLORS.unknown;
  }

  function setSseBadge(live, label) {
    const badge = byId("orefSseBadge");
    if (!badge) return;
    badge.textContent = label;
    badge.className = `cc-badge ${live ? "cc-ok" : "cc-offline"}`;
  }

  function renderPollerBadge(state, mode, online) {
    const badge = byId("orefPollerBadge");
    if (!badge) return;
    const key = String(state || (online ? "running" : "offline"));
    const safeKey = Object.prototype.hasOwnProperty.call(STATE_LABELS, key) ? key : "offline";
    const modeNote = mode && mode !== key ? ` • ${mode}` : "";
    badge.textContent = `${STATE_LABELS[safeKey]}${modeNote}`;
    badge.className = `cc-badge oref-state-${safeKey}`;
  }

  function renderCategories(categories) {
    const wrap = byId("orefCategories");
    if (!wrap) return;
    clearNode(wrap);
    const entries = categories && typeof categories === "object" ? Object.entries(categories) : [];
    if (!entries.length) {
      wrap.appendChild(el("span", "oref-cat-chip oref-cat-empty", "אין התראות פעילות כעת"));
      return;
    }
    for (const [category, count] of entries) {
      const chip = el("span", "oref-cat-chip", `${category}: ${count}`);
      const dot = el("span", "oref-cat-dot");
      dot.style.backgroundColor = threatColor(category);
      chip.prepend(dot);
      wrap.appendChild(chip);
    }
  }

  function renderEventRow(kind, payload) {
    const li = el("li", "oref-event-item");
    const cat = String(payload.threat_category || (kind === "oref_alert_cleared" ? "all_clear" : "unknown"));
    const color = threatColor(cat, payload.map_color_hex);
    li.style.borderInlineStartColor = color;

    const head = el("span", "oref-event-kind", kind);
    head.style.color = color;
    li.appendChild(head);

    const cities = Array.isArray(payload.cities) && payload.cities.length
      ? payload.cities.slice(0, 6).join(", ")
      : "כלל הארץ";
    const label = payload.threat_label_he ? `${payload.threat_label_he} • ` : "";
    const migun = typeof payload.migun_seconds === "number" ? ` • מיגון ${payload.migun_seconds}ש'` : "";
    const drill = payload.is_drill ? " • [תרגיל]" : "";
    const masked = payload.chat_id_masked ? ` • ${payload.chat_id_masked}` : "";
    li.appendChild(el("span", "event-detail", `${label}${cities}${migun}${drill}${masked}`));
    return li;
  }

  function prependEvent(kind, payload) {
    const list = byId("orefEventsList");
    if (!list) return;
    const empty = list.querySelector(".empty-note");
    if (empty) clearNode(list);
    list.prepend(renderEventRow(kind, payload));
    while (list.children.length > MAX_EVENTS) list.removeChild(list.lastChild);
  }

  function renderRecentEvents(events) {
    const list = byId("orefEventsList");
    if (!list) return;
    clearNode(list);
    if (!Array.isArray(events) || !events.length) {
      list.appendChild(el("li", "empty-note", "אין אירועים אחרונים להצגה."));
      return;
    }
    for (const ev of events.slice(0, MAX_EVENTS)) {
      const kind = ev.is_all_clear ? "oref_alert_cleared" : "oref_alert_triggered";
      list.appendChild(renderEventRow(kind, ev));
    }
  }

  function updateDisclaimer(text) {
    const node = byId("orefDisclaimer");
    if (node && text) node.textContent = String(text);
  }

  function applyStatus(oref) {
    if (!oref || typeof oref !== "object") return;
    renderPollerBadge(oref.poller_state, oref.mode, Boolean(oref.online));
    const countNode = byId("orefActiveCount");
    if (countNode) countNode.textContent = String(oref.active_count ?? 0);
    renderCategories(oref.categories);
    if (Array.isArray(oref.recent_events)) renderRecentEvents(oref.recent_events);
    updateDisclaimer(oref.safety_disclaimer);
  }

  function safeParse(raw) {
    try {
      return JSON.parse(raw);
    } catch (_err) {
      return null;
    }
  }

  function connectOrefSse() {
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
      const data = safeParse(ev.data);
      if (data && data.oref) applyStatus(data.oref);
    });
    eventSource.addEventListener("oref_status", (ev) => {
      const data = safeParse(ev.data);
      if (data) applyStatus(data);
    });
    eventSource.addEventListener("oref_alert_triggered", (ev) => {
      const data = safeParse(ev.data);
      if (!data) return;
      prependEvent("oref_alert_triggered", data);
      updateDisclaimer(data.safety_disclaimer);
    });
    eventSource.addEventListener("oref_alert_cleared", (ev) => {
      const data = safeParse(ev.data);
      if (!data) return;
      prependEvent("oref_alert_cleared", data);
      updateDisclaimer(data.safety_disclaimer);
    });
    eventSource.onerror = () => {
      setSseBadge(false, "מתחבר מחדש...");
      if (eventSource) {
        eventSource.close();
        eventSource = null;
      }
      if (reconnectTimer) window.clearTimeout(reconnectTimer);
      reconnectTimer = window.setTimeout(connectOrefSse, retryDelayMs);
      retryDelayMs = Math.min(retryDelayMs * 2, 15000);
    };
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", connectOrefSse);
  } else {
    connectOrefSse();
  }
})();
