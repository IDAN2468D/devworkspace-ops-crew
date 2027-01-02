(() => {
  "use strict";

  const byId = (id) => document.getElementById(id);

  function speakHebrew(text) {
    if (!text || typeof window.speechSynthesis !== "object" || typeof window.SpeechSynthesisUtterance !== "function") {
      return false;
    }
    try {
      window.speechSynthesis.cancel();
      const utter = new window.SpeechSynthesisUtterance(String(text));
      utter.lang = "he-IL";
      utter.rate = 1.0;
      window.speechSynthesis.speak(utter);
      return true;
    } catch (_err) {
      return false;
    }
  }

  function setVoiceOutput(message, statusClass) {
    const out = byId("orefVoiceOut");
    if (!out) return;
    out.textContent = String(message || "");
    if (statusClass) out.className = `helper-text ${statusClass}`;
  }

  async function queryVoiceStatus(city, shouldSpeak) {
    const cleanCity = String(city || "").trim();
    const qs = cleanCity ? `?city=${encodeURIComponent(cleanCity)}` : "";
    setVoiceOutput("בודק מצב התראות פיקוד העורף...");
    try {
      const resp = await fetch(`/api/v1/oref/voice-status${qs}`);
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      const text = String(data.speech_text || "לא התקבל מצב זמין.");
      setVoiceOutput(text);
      if (shouldSpeak) speakHebrew(text);
      return data;
    } catch (_err) {
      const fallback = "שירות ההתראות אינו זמין כרגע — התעדכנו בפורטל פיקוד העורף.";
      setVoiceOutput(fallback);
      if (shouldSpeak) speakHebrew(fallback);
      return null;
    }
  }

  async function queryNearestShelterText(city) {
    const cleanCity = String(city || "תל אביב").trim();
    setVoiceOutput("מחפש מקלט ציבורי סמוך...");
    try {
      const resp = await fetch(`/api/v1/lifeops/shelters?city=${encodeURIComponent(cleanCity)}&limit=1`);
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      const first = (data.shelters || [])[0];
      const msg = first
        ? `המקלט הקרוב ב${cleanCity}: ${first.name}, ${first.address}.`
        : `לא נמצא מקלט קרוב ב${cleanCity}.`;
      setVoiceOutput(msg);
      speakHebrew(msg);
    } catch (_err) {
      const fallback = "שירות המקלטים אינו זמין כרגע.";
      setVoiceOutput(fallback);
      speakHebrew(fallback);
    }
  }

  function initOrefVoice() {
    const statusBtn = byId("orefVoiceStatusBtn");
    const shelterBtn = byId("orefVoiceShelterBtn");
    const cityInput = byId("orefVoiceCityInput");
    if (statusBtn) {
      statusBtn.addEventListener("click", () => {
        queryVoiceStatus(cityInput ? cityInput.value : "", true);
      });
    }
    if (shelterBtn) {
      shelterBtn.addEventListener("click", () => {
        queryNearestShelterText(cityInput ? cityInput.value : "תל אביב");
      });
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initOrefVoice);
  } else {
    initOrefVoice();
  }
})();
