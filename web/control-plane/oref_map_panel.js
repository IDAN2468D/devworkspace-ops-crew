(() => {
  "use strict";

  const SVG_NS = "http://www.w3.org/2000/svg";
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
    unknown: "#6B7280",
  });

  const ZONE_POINTS = Object.freeze([
    { key: "קריית שמונה", label: "גליל עליון", x: 165, y: 24 },
    { key: "חיפה", label: "חיפה", x: 112, y: 78 },
    { key: "תל אביב", label: "גוש דן", x: 94, y: 146 },
    { key: "לוד", label: "נתב\"ג / לוד", x: 112, y: 162 },
    { key: "ירושלים", label: "ירושלים", x: 148, y: 178 },
    { key: "אשדוד", label: "אשדוד", x: 82, y: 184 },
    { key: "שדרות", label: "עוטף עזה", x: 74, y: 212 },
    { key: "באר שבע", label: "באר שבע", x: 108, y: 246 },
    { key: "אילת", label: "אילת", x: 118, y: 342 },
  ]);

  const byId = (id) => document.getElementById(id);

  function clearNode(node) {
    while (node && node.firstChild) node.removeChild(node.firstChild);
  }

  function svgEl(tag, attrs) {
    const node = document.createElementNS(SVG_NS, tag);
    if (attrs) {
      for (const [k, v] of Object.entries(attrs)) {
        node.setAttribute(k, String(v));
      }
    }
    return node;
  }

  function domEl(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function renderMapSvg(countsByZone, activeCategory) {
    const wrap = byId("orefSvgMapWrap");
    if (!wrap) return;
    clearNode(wrap);
    const svg = svgEl("svg", {
      viewBox: "0 0 240 370",
      width: "100%",
      height: "280",
      role: "img",
      "aria-label": "מפת אזורי התרעה ישראלית מקומית",
    });

    const outline = svgEl("polygon", {
      points: "160,12 184,32 172,72 168,128 176,184 156,246 130,352 108,350 96,282 62,216 74,168 88,124 102,72 140,24",
      fill: "rgba(30, 41, 59, 0.72)",
      stroke: "rgba(148, 163, 184, 0.45)",
      "stroke-width": "1.5",
    });
    svg.appendChild(outline);

    const maxCount = Math.max(1, ...Object.values(countsByZone || {}));
    const baseColor = THREAT_COLORS[activeCategory] || THREAT_COLORS.rockets;

    for (const z of ZONE_POINTS) {
      const cnt = Number((countsByZone && countsByZone[z.key]) || 0);
      const radius = cnt > 0 ? Math.min(22, 8 + Math.round((cnt / maxCount) * 14)) : 6;
      const fill = cnt > 0 ? baseColor : "#475569";
      const opacity = cnt > 0 ? Math.min(0.95, 0.45 + (cnt / maxCount) * 0.5) : 0.65;

      svg.appendChild(svgEl("circle", {
        cx: z.x,
        cy: z.y,
        r: radius,
        fill,
        "fill-opacity": opacity.toFixed(2),
        stroke: cnt > 0 ? "#f8fafc" : "#94a3b8",
        "stroke-width": cnt > 0 ? "1.4" : "0.8",
      }));

      const lbl = svgEl("text", {
        x: z.x + 12,
        y: z.y + 4,
        fill: "#e2e8f0",
        "font-size": "10",
        "font-family": "sans-serif",
      });
      lbl.textContent = cnt > 0 ? `${z.label} (${cnt})` : z.label;
      svg.appendChild(lbl);
    }

    wrap.appendChild(svg);
  }

  function renderQuietestHours(hours) {
    const out = byId("orefQuietestHours");
    if (!out) return;
    clearNode(out);
    if (!Array.isArray(hours) || !hours.length) {
      out.appendChild(domEl("span", "oref-cat-chip oref-cat-empty", "אין נתוני שעות שקטות עדיין"));
      return;
    }
    for (const h of hours.slice(0, 5)) {
      const hr = String(h.hour).padStart(2, "0");
      out.appendChild(domEl("span", "oref-cat-chip", `${hr}:00 (${Number(h.count || 0)})`));
    }
  }

  async function refreshMapStats() {
    const daysEl = byId("orefDaysFilter");
    const catEl = byId("orefCatFilter");
    const days = daysEl ? Number(daysEl.value || 7) : 7;
    const cat = catEl ? String(catEl.value || "all") : "all";
    const statusNote = byId("orefMapStatus");
    if (statusNote) statusNote.textContent = "טוען נתונים...";
    try {
      const resp = await fetch(`/api/v1/oref/stats?days=${encodeURIComponent(days)}`);
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      const counts = {};
      for (const item of data.top_cities || []) {
        const city = String(item.city || "");
        const cnt = Number(item.count || 0);
        for (const z of ZONE_POINTS) {
          if (city.includes(z.key) || z.key.includes(city)) {
            counts[z.key] = (counts[z.key] || 0) + cnt;
          }
        }
      }
      renderMapSvg(counts, cat === "all" ? "rockets" : cat);
      renderQuietestHours(data.quietest_hours);
      if (statusNote) statusNote.textContent = `עודכן (${days} ימים)`;
    } catch (_err) {
      renderMapSvg({}, cat === "all" ? "rockets" : cat);
      renderQuietestHours([]);
      if (statusNote) statusNote.textContent = "מצב Offline מקומי";
    }
  }

  function initMapPanel() {
    if (!byId("orefSvgMapWrap")) return;
    renderMapSvg({}, "rockets");
    const daysEl = byId("orefDaysFilter");
    const catEl = byId("orefCatFilter");
    const profEl = byId("orefProfileFilter");
    if (daysEl) daysEl.addEventListener("change", refreshMapStats);
    if (catEl) catEl.addEventListener("change", refreshMapStats);
    if (profEl) profEl.addEventListener("change", refreshMapStats);
    refreshMapStats();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initMapPanel);
  } else {
    initMapPanel();
  }
})();
