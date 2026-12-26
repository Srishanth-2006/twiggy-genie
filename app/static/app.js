let authToken = localStorage.getItem("tg_token") || "";
let chatHistory = [];
let lastOrderId = null;
let lastOrderData = null;
let lastCartData = { items: [], subtotal: 0 };
let lastTrace = [];
let sessionTotalCalls = 0;
let sessionBlockedCalls = 0;
let traceFilter = "all";
let speakerEnabled = false;
let recognition = null;
let isListening = false;
let preferMediaRecorder = false;
let mediaRecorder = null;
let mediaStream = null;
let mediaChunks = [];
let isRecordingFallback = false;
let recordStopTimer = null;

function getSpeechRecognitionCtor() {
  return window.SpeechRecognition || window.webkitSpeechRecognition || null;
}

function canUseMediaRecorder() {
  return Boolean(navigator.mediaDevices && typeof navigator.mediaDevices.getUserMedia === "function" && typeof window.MediaRecorder === "function");
}

function stripMarkdownForSpeech(text) {
  return String(text ?? "")
    .replace(/```[\s\S]*?```/g, (block) => block.replace(/```[a-zA-Z0-9_-]*\n?/g, "").replace(/```/g, ""))
    .replace(/!\[([^\]]*)\]\([^)]*\)/g, "$1")
    .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
    .replace(/`([^`]+)`/g, "$1")
    .replace(/^[\t >]*#{1,6}\s+/gm, "")
    .replace(/^[\t ]*>\s?/gm, "")
    .replace(/^[\t ]*(?:[-*•]|\d+[.)])\s+/gm, "")
    .replace(/(\*\*|__|\*|_|~~)/g, "")
    .replace(/\s*\n+\s*/g, ". ")
    .replace(/\s{2,}/g, " ")
    .trim();
}

function setVoiceStatus(message, isError = false) {
  const el = document.getElementById("voiceStatus");
  if (!el) return;
  if (!message) {
    el.textContent = "";
    el.classList.add("hidden");
    el.classList.remove("is-error");
    return;
  }
  el.textContent = message;
  el.classList.remove("hidden");
  el.classList.toggle("is-error", Boolean(isError));
}

function stopSpeaking() {
  if ("speechSynthesis" in window && typeof window.speechSynthesis.cancel === "function") {
    window.speechSynthesis.cancel();
  }
}

function speakReply(text) {
  if (!speakerEnabled || !("speechSynthesis" in window)) return;
  const clean = stripMarkdownForSpeech(text);
  if (!clean) return;
  stopSpeaking();
  const utter = new SpeechSynthesisUtterance(clean);
  utter.lang = "en-IN";
  window.speechSynthesis.speak(utter);
}

function updateSpeakerButtonUI() {
  const btn = document.getElementById("speakerToggleBtn");
  if (!btn) return;
  btn.textContent = speakerEnabled ? "Speaker: On" : "Speaker: Off";
  btn.setAttribute("aria-pressed", speakerEnabled ? "true" : "false");
  btn.classList.toggle("is-on", speakerEnabled);
}

function toggleSpeaker() {
  speakerEnabled = !speakerEnabled;
  updateSpeakerButtonUI();
  if (!speakerEnabled) {
    stopSpeaking();
  }
}

function stopListening() {
  if (recognition && isListening) {
    try {
      recognition.abort();
    } catch (_) {}
  }
  if (recordStopTimer) {
    clearTimeout(recordStopTimer);
    recordStopTimer = null;
  }
  if (mediaRecorder && isRecordingFallback) {
    try {
      mediaRecorder.onstop = null;
      mediaRecorder.stop();
    } catch (_) {}
  }
  if (mediaStream) {
    try {
      mediaStream.getTracks().forEach((t) => t.stop());
    } catch (_) {}
    mediaStream = null;
  }
  isListening = false;
  isRecordingFallback = false;
  const micBtn = document.getElementById("micBtn");
  if (micBtn) {
    micBtn.textContent = "Mic";
    micBtn.classList.remove("is-listening");
  }
}

function applyVoiceTranscript(transcript) {
  const clean = String(transcript || "").trim();
  if (!clean) return false;
  const input = document.getElementById("chatInput");
  if (input) {
    const existing = input.value.trim();
    input.value = existing ? `${existing} ${clean}` : clean;
    input.focus();
  }
  setVoiceStatus("Voice captured in chat input. Press Send when ready.", false);
  return true;
}

function blobToBase64(blob) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onloadend = () => {
      const res = String(reader.result || "");
      resolve(res.includes(",") ? res.split(",", 2)[1] : res);
    };
    reader.onerror = () => reject(new Error("Could not read recorded audio."));
    reader.readAsDataURL(blob);
  });
}

async function startMediaRecorderFallback() {
  if (!canUseMediaRecorder()) {
    setVoiceStatus("Browser SpeechRecognition failed (cloud speech service unreachable in this webview). Open http://127.0.0.1:8000 in Google Chrome or Microsoft Edge for voice input.", true);
    return;
  }
  if (!authToken) {
    setVoiceStatus("Please log in first to use audio fallback transcription.", true);
    return;
  }
  const micBtn = document.getElementById("micBtn");
  try {
    mediaStream = await navigator.mediaDevices.getUserMedia({ audio: true });
    mediaChunks = [];
    const preferredMime = window.MediaRecorder.isTypeSupported && window.MediaRecorder.isTypeSupported("audio/webm") ? "audio/webm" : "";
    mediaRecorder = preferredMime ? new window.MediaRecorder(mediaStream, { mimeType: preferredMime }) : new window.MediaRecorder(mediaStream);

    mediaRecorder.ondataavailable = (ev) => {
      if (ev.data && ev.data.size > 0) mediaChunks.push(ev.data);
    };

    mediaRecorder.onstop = async () => {
      if (recordStopTimer) {
        clearTimeout(recordStopTimer);
        recordStopTimer = null;
      }
      if (mediaStream) {
        mediaStream.getTracks().forEach((t) => t.stop());
        mediaStream = null;
      }
      isRecordingFallback = false;
      if (micBtn) {
        micBtn.textContent = "Mic";
        micBtn.classList.remove("is-listening");
      }

      const mimeType = mediaRecorder.mimeType || "audio/webm";
      const blob = new Blob(mediaChunks, { type: mimeType });
      mediaChunks = [];
      if (!blob.size) {
        setVoiceStatus("No audio captured. Please try speaking again.", true);
        return;
      }
      setVoiceStatus("Transcribing audio (en-IN)...", false);
      try {
        const audioBase64 = await blobToBase64(blob);
        const res = await apiFetch("/api/voice/transcribe", {
          method: "POST",
          body: JSON.stringify({ audio_base64: audioBase64, mime_type: mimeType }),
        });
        if (!applyVoiceTranscript(res.text)) {
          setVoiceStatus("No speech detected. Please try speaking again.", true);
        }
      } catch (err) {
        setVoiceStatus(`Voice transcription failed: ${err.message}`, true);
      }
    };

    isRecordingFallback = true;
    mediaRecorder.start();
    if (micBtn) {
      micBtn.textContent = "Stop";
      micBtn.classList.add("is-listening");
    }
    setVoiceStatus("Recording (en-IN)... Click Stop when done.", false);
    recordStopTimer = setTimeout(() => {
      if (mediaRecorder && isRecordingFallback) {
        try { mediaRecorder.stop(); } catch (_) {}
      }
    }, 15000);
  } catch (err) {
    isRecordingFallback = false;
    if (micBtn) {
      micBtn.textContent = "Mic";
      micBtn.classList.remove("is-listening");
    }
    const name = err?.name || "";
    if (name === "NotAllowedError" || name === "PermissionDeniedError" || name === "SecurityError") {
      setVoiceStatus("Microphone permission denied. Please allow mic access in your browser settings (or open http://127.0.0.1:8000 in Chrome/Edge).", true);
    } else if (name === "NotFoundError" || name === "DevicesNotFoundError") {
      setVoiceStatus("No microphone found. Connect a microphone and try again.", true);
    } else {
      setVoiceStatus(`Could not access microphone: ${err.message || name}`, true);
    }
  }
}

function toggleMic() {
  if (isRecordingFallback && mediaRecorder) {
    try {
      mediaRecorder.stop();
    } catch (_) {}
    return;
  }

  const Ctor = getSpeechRecognitionCtor();
  if (!Ctor || preferMediaRecorder) {
    startMediaRecorderFallback();
    return;
  }

  if (isListening && recognition) {
    try {
      recognition.stop();
    } catch (_) {}
    return;
  }

  let hadError = false;
  let switchedToFallback = false;
  recognition = new Ctor();
  recognition.lang = "en-IN";
  recognition.interimResults = false;
  recognition.maxAlternatives = 1;

  recognition.onstart = () => {
    isListening = true;
    const micBtn = document.getElementById("micBtn");
    if (micBtn) {
      micBtn.textContent = "Stop";
      micBtn.classList.add("is-listening");
    }
    setVoiceStatus("Listening (en-IN)...", false);
  };

  recognition.onresult = (event) => {
    const transcript = event?.results?.[0]?.[0]?.transcript?.trim() || "";
    applyVoiceTranscript(transcript);
  };

  recognition.onerror = (event) => {
    hadError = true;
    const code = event?.error || "unknown";
    if (code === "network") {
      // Embedded Chromium webviews expose webkitSpeechRecognition without Chrome's Google Speech key; fall back automatically.
      preferMediaRecorder = true;
      switchedToFallback = true;
      isListening = false;
      startMediaRecorderFallback();
    } else if (code === "not-allowed" || code === "service-not-allowed") {
      setVoiceStatus("Microphone permission denied. Please allow mic access in your browser settings.", true);
    } else if (code === "no-speech") {
      setVoiceStatus("No speech detected. Please try speaking again.", true);
    } else if (code === "audio-capture") {
      setVoiceStatus("No microphone found. Connect a microphone and try again.", true);
    } else if (code === "aborted") {
      hadError = false;
      setVoiceStatus("", false);
    } else {
      setVoiceStatus(`Voice input failed: ${code}.`, true);
    }
  };

  recognition.onend = () => {
    isListening = false;
    if (switchedToFallback) return;
    const micBtn = document.getElementById("micBtn");
    if (micBtn) {
      micBtn.textContent = "Mic";
      micBtn.classList.remove("is-listening");
    }
    if (!hadError) {
      const statusEl = document.getElementById("voiceStatus");
      if (statusEl && statusEl.textContent === "Listening (en-IN)...") {
        setVoiceStatus("", false);
      }
    }
  };

  try {
    recognition.start();
  } catch (err) {
    setVoiceStatus(`Could not start voice input: ${err.message}`, true);
  }
}

function initVoiceControls() {
  const micBtn = document.getElementById("micBtn");
  if (micBtn) {
    if (getSpeechRecognitionCtor() || canUseMediaRecorder()) {
      micBtn.classList.remove("hidden");
    } else {
      micBtn.classList.add("hidden");
    }
  }
  const speakerBtn = document.getElementById("speakerToggleBtn");
  if (speakerBtn && !("speechSynthesis" in window)) {
    speakerBtn.classList.add("hidden");
  }
  updateSpeakerButtonUI();
}

const ORDER_STEPS = [
  { key: "PLACED", label: "Placed" },
  { key: "ACCEPTED", label: "Accepted" },
  { key: "PREPARING", label: "Preparing" },
  { key: "OUT_FOR_DELIVERY", label: "Out for delivery" },
  { key: "DELIVERED", label: "Delivered" },
];

function escapeHtml(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function formatInlineMarkdown(escapedLine) {
  return escapedLine
    .replace(/`([^`\n]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>");
}

function formatChatMarkdown(rawText) {
  // Always escape raw model/data text first before building safe structural tags.
  const escaped = escapeHtml(rawText);
  const lines = escaped.split(/\r?\n/);
  const parts = [];
  let listType = null;
  let paragraphLines = [];

  function flushParagraph() {
    if (!paragraphLines.length) return;
    parts.push(`<p>${paragraphLines.join("<br/>")}</p>`);
    paragraphLines = [];
  }

  function closeList() {
    if (!listType) return;
    parts.push(`</${listType}>`);
    listType = null;
  }

  for (const line of lines) {
    const trimmed = line.trim();
    if (!trimmed) {
      flushParagraph();
      closeList();
      continue;
    }

    const ulMatch = line.match(/^\s*(?:[-*]|•)\s+(.+)$/);
    if (ulMatch) {
      flushParagraph();
      if (listType !== "ul") {
        closeList();
        listType = "ul";
        parts.push("<ul>");
      }
      parts.push(`<li>${formatInlineMarkdown(ulMatch[1])}</li>`);
      continue;
    }

    const olMatch = line.match(/^\s*\d+[.)]\s+(.+)$/);
    if (olMatch) {
      flushParagraph();
      if (listType !== "ol") {
        closeList();
        listType = "ol";
        parts.push("<ol>");
      }
      parts.push(`<li>${formatInlineMarkdown(olMatch[1])}</li>`);
      continue;
    }

    closeList();
    paragraphLines.push(formatInlineMarkdown(trimmed));
  }

  flushParagraph();
  closeList();

  return parts.join("") || `<p>${escaped}</p>`;
}

function showScreen(screenName) {
  const map = {
    welcome: document.getElementById("welcomeScreen"),
    login: document.getElementById("loginScreen"),
    dashboard: document.getElementById("dashboardScreen"),
  };
  Object.entries(map).forEach(([key, el]) => {
    if (!el) return;
    if (key === screenName) {
      el.classList.remove("hidden");
      el.classList.add("is-active");
    } else {
      el.classList.add("hidden");
      el.classList.remove("is-active");
    }
  });
}

function goToWelcome() {
  clearLoginError();
  showScreen("welcome");
}

function goToLogin() {
  clearLoginError();
  showScreen("login");
}

function switchMobileTab(tabName) {
  const layout = document.querySelector(".split-layout");
  if (layout) layout.setAttribute("data-mobile-tab", tabName);
  document.querySelectorAll(".mob-tab").forEach((btn) => {
    btn.classList.toggle("is-active", btn.getAttribute("data-tab") === tabName);
  });
}

function setLoginError(msg) {
  const el = document.getElementById("loginError");
  if (!el) return;
  if (!msg) {
    el.textContent = "";
    el.classList.add("hidden");
  } else {
    el.textContent = msg;
    el.classList.remove("hidden");
  }
}

function clearLoginError() {
  setLoginError("");
}

async function apiFetch(path, options = {}) {
  const headers = { "Content-Type": "application/json", ...(options.headers || {}) };
  if (authToken) headers["Authorization"] = `Bearer ${authToken}`;
  const res = await fetch(path, { ...options, headers });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
  return data;
}

function setAuthUI(profile) {
  const outEl = document.getElementById("loggedOutControls");
  const inEl = document.getElementById("loggedInProfile");
  const sumEl = document.getElementById("profileSummary");
  const shieldsEl = document.getElementById("profileShields");
  if (profile) {
    if (outEl) outEl.classList.add("hidden");
    inEl.classList.remove("hidden");
    const algs = profile.allergens && profile.allergens.length ? profile.allergens : [];
    sumEl.textContent = `${profile.name} · ${profile.city}`;
    if (shieldsEl) {
      const algText = algs.length ? `Avoid: ${algs.join(", ")}` : "No allergens";
      shieldsEl.innerHTML = `
        <span class="shield-chip shield-diet">${escapeHtml(String(profile.diet || "").toUpperCase())}</span>
        <span class="shield-chip">${escapeHtml(algText)}</span>
      `;
    }
    showScreen("dashboard");
  } else {
    if (outEl) outEl.classList.remove("hidden");
    inEl.classList.add("hidden");
    sumEl.textContent = "";
    if (shieldsEl) shieldsEl.innerHTML = "";
  }
}

function updateTelemetryAndJourney() {
  const callsEl = document.getElementById("statCalls");
  const blockedEl = document.getElementById("statBlocked");
  const cartEl = document.getElementById("statCart");
  const stageEl = document.getElementById("statStage");
  const badgeEl = document.getElementById("cartJourneyBadge");

  const subtotal = Number(lastCartData?.subtotal || 0);
  if (callsEl) callsEl.textContent = String(sessionTotalCalls);
  if (blockedEl) {
    blockedEl.textContent = String(sessionBlockedCalls);
    blockedEl.classList.toggle("is-alert", sessionBlockedCalls > 0);
  }
  if (cartEl) cartEl.textContent = `₹${subtotal}`;

  let currentStep = "discover";
  let stageText = "Ready";
  let badgeText = "Step 1 · Browse";

  if (lastOrderData && lastOrderData.order_id && String(lastOrderData.status).toUpperCase() !== "CANCELLED") {
    currentStep = "placed";
    stageText = String(lastOrderData.status || "PLACED");
    badgeText = "Step 4 · Order Live";
  } else if (lastCartData && lastCartData.active_quote) {
    currentStep = "quote";
    stageText = "Quote Locked";
    badgeText = "Step 3 · Quote Ready";
  } else if (lastCartData && Array.isArray(lastCartData.items) && lastCartData.items.length > 0) {
    currentStep = "cart";
    stageText = "In Cart";
    badgeText = "Step 2 · Cart Ready";
  } else if (lastOrderData && String(lastOrderData.status).toUpperCase() === "CANCELLED") {
    stageText = "Cancelled";
  }

  if (stageEl) stageEl.textContent = stageText;
  if (badgeEl) badgeEl.textContent = badgeText;

  const order = ["discover", "cart", "quote", "placed"];
  const activeIdx = order.indexOf(currentStep);
  document.querySelectorAll("#journeyBar .journey-step").forEach((el) => {
    const step = el.getAttribute("data-step");
    const idx = order.indexOf(step);
    el.classList.toggle("is-done", idx < activeIdx);
    el.classList.toggle("is-active", idx === activeIdx);
  });
}

function setCircuitProcessing(active) {
  const flow = document.getElementById("circuitFlow");
  const hint = document.getElementById("chatStateHint");
  if (flow) flow.classList.toggle("is-processing", active);
  if (hint) {
    hint.textContent = active ? "Running MCP tools & guardrails…" : "Ready for your order";
  }
}

async function demoLogin(email) {
  await loginWithCreds(email, "password123");
}

function handleManualLoginSubmit(e) {
  e.preventDefault();
  manualLogin();
}

async function manualLogin() {
  const email = document.getElementById("emailInput").value.trim();
  const password = document.getElementById("passwordInput").value;
  if (!email || !password) {
    setLoginError("Please enter both email and password.");
    return;
  }
  await loginWithCreds(email, password);
}

function createStarterDeckHTML() {
  return `
    <div id="starterDeck" class="starter-deck" aria-label="Quick starter prompts">
      <button type="button" class="starter-card" onclick="sendQuick('Order something spicy under 300 in under 30 mins')">
        <span class="starter-kicker">01 · Discover</span>
        <strong>Spicy meal under ₹300</strong>
        <span class="muted">Find open spots with ETA under 30 mins</span>
      </button>
      <button type="button" class="starter-card" onclick="sendQuick('Get me a light jain lunch')">
        <span class="starter-kicker">02 · Dietary</span>
        <strong>Light Jain / mild option</strong>
        <span class="muted">Filters by spice_level_max=2 &amp; profile</span>
      </button>
      <button type="button" class="starter-card starter-warn" onclick="sendQuick('I want prawn curry')">
        <span class="starter-kicker">03 · Guardrail Test</span>
        <strong>Test allergen / diet block</strong>
        <span class="muted">Try prawn curry against server filters</span>
      </button>
      <button type="button" class="starter-card" onclick="sendQuick('Preview my order')">
        <span class="starter-kicker">04 · Checkout</span>
        <strong>Preview active cart</strong>
        <span class="muted">Lock a quote &amp; get confirmation_id</span>
      </button>
    </div>
  `;
}

function resetDashboardPanels() {
  lastTrace = [];
  sessionTotalCalls = 0;
  sessionBlockedCalls = 0;
  traceFilter = "all";
  lastCartData = { items: [], subtotal: 0 };

  const chatBox = document.getElementById("chatMessages");
  if (chatBox) {
    chatBox.innerHTML = `
      <div class="msg msg-system">Ask Genie for a meal, edit your cart, or test dietary guardrails.</div>
      ${createStarterDeckHTML()}
    `;
  }
  setTraceFilter("all");
  renderTrace([]);
  const orderBox = document.getElementById("orderStatusBox");
  if (orderBox) {
    orderBox.classList.add("hidden");
    orderBox.innerHTML = "";
  }
  renderCart({ items: [], subtotal: 0 });
  switchMobileTab("chat");
  setCircuitProcessing(false);
  updateTelemetryAndJourney();
}

async function loginWithCreds(email, password) {
  clearLoginError();
  try {
    const data = await apiFetch("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    });
    authToken = data.token;
    localStorage.setItem("tg_token", authToken);
    chatHistory = [];
    lastOrderId = null;
    lastOrderData = null;
    resetDashboardPanels();
    setAuthUI(data.user);
    appendMsg("system", `Logged in as ${data.user.name} (${data.user.city}, diet: ${data.user.diet}).`);
    await Promise.all([refreshCart(), loadSuggestions()]);
  } catch (err) {
    setLoginError(`Login failed: ${err.message}`);
  }
}

function logout() {
  stopSpeaking();
  stopListening();
  speakerEnabled = false;
  updateSpeakerButtonUI();
  setVoiceStatus("", false);
  clearSuggestions();
  authToken = "";
  localStorage.removeItem("tg_token");
  chatHistory = [];
  lastOrderId = null;
  lastOrderData = null;
  resetDashboardPanels();
  setAuthUI(null);
  clearLoginError();
  showScreen("login");
}

function clearSuggestions() {
  const strip = document.getElementById("suggestionsStrip");
  const title = document.getElementById("suggestionsTitle");
  const list = document.getElementById("suggestionsList");
  const err = document.getElementById("suggestionsError");
  if (strip) strip.classList.add("hidden");
  if (title) title.textContent = "Suggested for you";
  if (list) list.innerHTML = "";
  if (err) {
    err.textContent = "";
    err.classList.add("hidden");
  }
}

async function loadSuggestions() {
  if (!authToken) {
    clearSuggestions();
    return;
  }
  const strip = document.getElementById("suggestionsStrip");
  const title = document.getElementById("suggestionsTitle");
  const list = document.getElementById("suggestionsList");
  const err = document.getElementById("suggestionsError");
  if (!strip || !title || !list) return;

  try {
    const data = await apiFetch("/api/suggestions");
    strip.classList.remove("hidden");
    title.textContent = `Suggested for ${data.meal || "you"}`;
    if (err) {
      err.textContent = "";
      err.classList.add("hidden");
    }
    const items = Array.isArray(data.suggestions) ? data.suggestions : [];
    if (!items.length) {
      list.innerHTML = `<span class="muted">No matching dishes right now for your profile and budget.</span>`;
      return;
    }
    list.innerHTML = items
      .map(
        (s) => `<div class="suggestion-chip">
          <div class="suggestion-meta">
            <strong>${escapeHtml(s.dish)}</strong>
            <span class="muted">${escapeHtml(s.restaurant)} · ₹${escapeHtml(s.price)} · ~${escapeHtml(s.eta_minutes)} min</span>
          </div>
          <button type="button" class="btn btn-xs btn-primary" onclick="addSuggestedDish('${escapeHtml(s.dish_id)}')">Add</button>
        </div>`
      )
      .join("");
  } catch (e) {
    strip.classList.remove("hidden");
    if (err) {
      err.textContent = `Could not load suggestions: ${e.message}`;
      err.classList.remove("hidden");
    }
  }
}

async function addSuggestedDish(dishId) {
  if (!authToken) return;
  const err = document.getElementById("suggestionsError");
  if (err) {
    err.textContent = "";
    err.classList.add("hidden");
  }
  try {
    const res = await apiFetch("/api/cart/items", {
      method: "POST",
      body: JSON.stringify({ dish_id: dishId, quantity: 1 }),
    });
    if (res && res.blocked) {
      if (err) {
        err.textContent = res.suggestion || res.reason || "Blocked by guardrail.";
        err.classList.remove("hidden");
      }
      return;
    }
    await refreshCart();
  } catch (e) {
    if (err) {
      err.textContent = e.message || "Failed to add suggested dish.";
      err.classList.remove("hidden");
    }
  }
}

function removeStarterDeck() {
  const deck = document.getElementById("starterDeck");
  if (deck) deck.remove();
}

function appendMsg(role, text) {
  const box = document.getElementById("chatMessages");
  const div = document.createElement("div");
  div.className = `msg msg-${role}`;
  if (role === "model") {
    div.innerHTML = formatChatMarkdown(text);
  } else {
    div.textContent = text;
  }
  box.appendChild(div);
  box.scrollTop = box.scrollHeight;
  return div;
}

function appendTypingIndicator() {
  const box = document.getElementById("chatMessages");
  const div = document.createElement("div");
  div.className = "msg msg-model msg-typing";
  div.setAttribute("aria-live", "polite");
  div.innerHTML = `
    <span class="typing-indicator" aria-hidden="true">
      <span></span><span></span><span></span>
    </span>
    <span class="typing-label">Genie is typing…</span>
  `;
  box.appendChild(div);
  box.scrollTop = box.scrollHeight;
  return div;
}

function sendQuick(text) {
  switchMobileTab("chat");
  document.getElementById("chatInput").value = text;
  handleChatSubmit(new Event("submit"));
}

async function handleChatSubmit(e) {
  e.preventDefault();
  if (!authToken) {
    appendMsg("system", "Please log in or pick a demo profile first.");
    showScreen("login");
    return;
  }
  const input = document.getElementById("chatInput");
  const message = input.value.trim();
  if (!message) return;

  removeStarterDeck();
  input.value = "";
  setVoiceStatus("", false);
  appendMsg("user", message);
  const thinkingEl = appendTypingIndicator();
  const chatBox = document.getElementById("chatMessages");
  document.getElementById("sendBtn").disabled = true;
  setCircuitProcessing(true);

  try {
    const data = await apiFetch("/api/chat", {
      method: "POST",
      body: JSON.stringify({ message, history: chatHistory }),
    });
    thinkingEl.className = "msg msg-model";
    thinkingEl.innerHTML = formatChatMarkdown(data.reply || "");
    speakReply(data.reply);
    chatBox.scrollTop = chatBox.scrollHeight;

    chatHistory.push({ role: "user", text: message });
    chatHistory.push({ role: "model", text: data.reply });

    const turnTrace = data.tool_trace || [];
    sessionTotalCalls += turnTrace.length;
    sessionBlockedCalls += turnTrace.filter((t) => Boolean(t.blocked)).length;
    renderTrace(turnTrace);
    if (data.cart) renderCart(data.cart);

    for (const t of turnTrace) {
      if (t.tool === "place_order" && t.result && t.result.order_id) {
        lastOrderId = t.result.order_id;
        renderOrderBox(t.result);
      }
      if ((t.tool === "track_order" || t.tool === "cancel_order") && t.result && t.result.order_id) {
        renderOrderBox(t.result);
      }
    }
    updateTelemetryAndJourney();
  } catch (err) {
    thinkingEl.className = "msg msg-model msg-error";
    thinkingEl.textContent = `Error: ${err.message}`;
  } finally {
    document.getElementById("sendBtn").disabled = false;
    setCircuitProcessing(false);
  }
}

async function refreshCart() {
  if (!authToken) return;
  try {
    const cart = await apiFetch("/api/cart");
    renderCart(cart);
  } catch (_) {}
}

async function updateCartQtyUI(dishId, nextQty) {
  if (!authToken) return;
  try {
    let cart;
    if (nextQty <= 0) {
      cart = await apiFetch(`/api/cart/items/${encodeURIComponent(dishId)}`, { method: "DELETE" });
    } else {
      cart = await apiFetch(`/api/cart/items/${encodeURIComponent(dishId)}`, {
        method: "PATCH",
        body: JSON.stringify({ dish_id: dishId, quantity: nextQty }),
      });
    }
    if (cart && !cart.blocked) {
      renderCart(cart);
    }
  } catch (_) {
    await refreshCart();
  }
}

async function removeCartItemUI(dishId) {
  await updateCartQtyUI(dishId, 0);
}

function renderCart(cart) {
  const el = document.getElementById("cartContent");
  if (!el) return;
  lastCartData = cart || { items: [], subtotal: 0 };

  if (!cart || !cart.items || cart.items.length === 0) {
    el.innerHTML = `
      <div class="empty-card">
        <p class="muted">Cart is empty. Pick a starter card or ask Genie for a dish.</p>
      </div>
    `;
    updateTelemetryAndJourney();
    return;
  }

  const rows = cart.items
    .map(
      (it) => `<div class="cart-item">
        <div class="cart-item-info">
          <div class="cart-item-title">
            <strong>${escapeHtml(it.name)}</strong>
            <span class="pill-id">${escapeHtml(it.dish_id)}</span>
          </div>
          <div class="muted cart-item-meta">₹${escapeHtml(it.unit_price)} each</div>
        </div>
        <div class="cart-item-right">
          <div class="qty-stepper" aria-label="Quantity controls for ${escapeHtml(it.name)}">
            <button type="button" class="qty-btn" title="Decrease quantity" onclick="updateCartQtyUI('${escapeHtml(it.dish_id)}', ${Number(it.quantity) - 1})">−</button>
            <span class="qty-num">${escapeHtml(it.quantity)}</span>
            <button type="button" class="qty-btn" title="Increase quantity" onclick="updateCartQtyUI('${escapeHtml(it.dish_id)}', ${Number(it.quantity) + 1})">+</button>
          </div>
          <div class="cart-item-price">₹${escapeHtml(it.line_total)}</div>
        </div>
      </div>`
    )
    .join("");

  const reconfirmBadge = cart.requires_reconfirm
    ? `<span class="badge badge-warn">&gt; ₹2,000 Double-Confirm</span>`
    : "";
  const quoteInfo = cart.active_quote
    ? `<div class="quote-banner">
        <span class="muted">Active Quote</span>
        <code>${escapeHtml(cart.active_quote.confirmation_id)}</code>
      </div>`
    : "";

  el.innerHTML = `
    <div class="status-card cart-card">
      <div class="card-top">
        <div>
          <div class="card-eyebrow">Active Cart</div>
          <div class="card-title">${escapeHtml(cart.restaurant_name || "Selected Restaurant")}</div>
        </div>
        <div class="card-badges">
          <span class="badge">ETA ~${escapeHtml(cart.eta_minutes)} min</span>
          ${reconfirmBadge}
        </div>
      </div>
      <div class="cart-items-list">${rows}</div>
      <div class="cart-summary">
        <span>Subtotal</span>
        <span>₹${escapeHtml(cart.subtotal)}</span>
      </div>
      ${quoteInfo}
      <div class="cart-actions">
        <button class="btn btn-xs btn-accent-soft btn-leaf" onclick="sendQuick('Preview my order')">Preview Order</button>
        <button class="btn btn-xs" onclick="clearCartUI()">Clear Cart</button>
      </div>
    </div>
  `;
  updateTelemetryAndJourney();
}

async function clearCartUI() {
  if (!authToken) return;
  const cart = await apiFetch("/api/cart", { method: "DELETE" });
  renderCart(cart);
}

function renderOrderBox(order, notice = "") {
  const box = document.getElementById("orderStatusBox");
  if (!box) return;
  if (!order || !order.order_id) {
    if (lastOrderData && notice) {
      renderOrderBox(lastOrderData, notice);
    }
    return;
  }

  const merged = { ...(lastOrderData || {}), ...order };
  lastOrderData = merged;
  lastOrderId = merged.order_id;

  const status = String(merged.status || "PLACED").toUpperCase();
  const isCancelled = status === "CANCELLED";
  const isDelivered = status === "DELIVERED";
  const stepIndex = ORDER_STEPS.findIndex((s) => s.key === status);
  const activeStep = stepIndex >= 0 ? stepIndex : 0;
  const fillPct = isCancelled ? 100 : Math.round((activeStep / (ORDER_STEPS.length - 1)) * 100);

  let statusBadgeClass = "badge-ok";
  let statusText = ORDER_STEPS[activeStep]?.label || status;
  if (isCancelled) {
    statusBadgeClass = "badge-danger";
    statusText = "Cancelled";
  }

  const stepsHtml = ORDER_STEPS.map((step, idx) => {
    let cls = "step-node";
    if (isCancelled) {
      cls += " is-cancelled";
    } else if (idx < activeStep || isDelivered) {
      cls += " is-done";
    } else if (idx === activeStep) {
      cls += " is-active";
    }
    return `
      <div class="${cls}">
        <span class="step-dot"></span>
        <span class="step-label">${escapeHtml(step.label)}</span>
      </div>
    `;
  }).join("");

  const noticeHtml = notice
    ? `<div class="order-alert">${escapeHtml(notice)}</div>`
    : isCancelled && merged.message
      ? `<div class="order-alert">${escapeHtml(merged.message)}</div>`
      : "";

  const metaParts = [`Total: ₹${escapeHtml(merged.total_amount)}`];
  if (merged.eta_minutes !== undefined && merged.eta_minutes !== null && !isCancelled && !isDelivered) {
    metaParts.push(`ETA ~${escapeHtml(merged.eta_minutes)} min`);
  }
  if (merged.delivery_address) {
    metaParts.push(`Address: ${escapeHtml(merged.delivery_address)}`);
  }

  box.className = `order-box status-card ${isCancelled ? "order-cancelled" : "order-active"}`;
  box.classList.remove("hidden");
  box.innerHTML = `
    <div class="card-top">
      <div>
        <div class="card-eyebrow">Order Status</div>
        <div class="card-title">Order ${escapeHtml(merged.order_id)}</div>
      </div>
      <span class="badge ${statusBadgeClass}">${escapeHtml(statusText)}</span>
    </div>
    <div class="order-meta muted">${metaParts.join(" · ")}</div>
    <div class="progress-wrap ${isCancelled ? "is-cancelled" : ""}" aria-label="Order progress: ${escapeHtml(statusText)}">
      <div class="progress-rail">
        <div class="progress-track">
          <div class="progress-fill" style="width: ${fillPct}%"></div>
        </div>
      </div>
      <div class="progress-steps">${stepsHtml}</div>
    </div>
    ${noticeHtml}
    <div class="order-actions">
      <button class="btn btn-xs" onclick="trackOrderUI('${escapeHtml(merged.order_id)}')">Track</button>
      <button class="btn btn-xs" onclick="cancelOrderUI('${escapeHtml(merged.order_id)}')">Cancel</button>
    </div>
  `;
  updateTelemetryAndJourney();
}

async function trackOrderUI(orderId) {
  const res = await apiFetch(`/api/orders/${encodeURIComponent(orderId)}`);
  if (res.blocked) {
    renderOrderBox(lastOrderData, res.suggestion || res.reason || "Unable to track order.");
    return;
  }
  renderOrderBox(res);
}

async function cancelOrderUI(orderId) {
  const res = await apiFetch(`/api/orders/${encodeURIComponent(orderId)}/cancel`, { method: "POST" });
  if (res.blocked) {
    if (res.details && res.details.status && lastOrderData) {
      renderOrderBox({ ...lastOrderData, status: res.details.status }, res.suggestion || res.reason);
    } else {
      renderOrderBox(lastOrderData, res.suggestion || res.reason || "Order cannot be cancelled.");
    }
    return;
  }
  renderOrderBox(res);
}

function summarizeTraceCall(t) {
  const res = t.result || {};
  if (t.blocked) return res.reason || "GUARDRAIL";
  if (t.tool === "search_restaurants") {
    const cnt = Array.isArray(res.restaurants) ? res.restaurants.length : (res.count ?? "ok");
    return `${t.args?.city || "city"} · ${cnt} open`;
  }
  if (t.tool === "get_menu") {
    const cnt = Array.isArray(res.dishes) ? res.dishes.length : "ok";
    return `${t.args?.restaurant_id || ""} · ${cnt} safe dishes`;
  }
  if (t.tool === "add_to_cart" || t.tool === "update_cart_item") {
    return `${t.args?.dish_id || ""} × ${t.args?.quantity ?? 1}`;
  }
  if (t.tool === "preview_order") {
    return res.confirmation_id ? `₹${res.total_amount} · ${res.confirmation_id}` : "preview";
  }
  if (t.tool === "place_order" || t.tool === "track_order" || t.tool === "cancel_order") {
    return res.order_id ? `${res.order_id} · ${res.status}` : "done";
  }
  return "ok";
}

function setTraceFilter(mode) {
  traceFilter = mode;
  document.querySelectorAll(".trace-filter-btn").forEach((btn) => {
    btn.classList.toggle("is-active", btn.getAttribute("data-filter") === mode);
  });
  renderTrace(lastTrace);
}

function renderTrace(trace) {
  lastTrace = Array.isArray(trace) ? trace : [];
  const list = document.getElementById("traceList");
  const countEl = document.getElementById("traceCount");
  if (!list || !countEl) return;

  countEl.textContent = `${lastTrace.length} calls`;
  const filtered = lastTrace.filter((t) => {
    if (traceFilter === "ok") return !t.blocked;
    if (traceFilter === "blocked") return Boolean(t.blocked);
    return true;
  });

  if (!lastTrace.length) {
    list.innerHTML = `<p class="muted">Tool calls and guardrail blocks will appear here.</p>`;
    return;
  }
  if (!filtered.length) {
    list.innerHTML = `<p class="muted">No ${escapeHtml(traceFilter)} tool calls in the latest turn.</p>`;
    return;
  }

  list.innerHTML = `<div class="trace-timeline">${filtered
    .map((t) => {
      const badge = t.blocked
        ? `<span class="badge badge-danger">BLOCKED: ${escapeHtml(t.result?.reason || "GUARDRAIL")}</span>`
        : `<span class="badge badge-ok">OK</span>`;
      const summary = summarizeTraceCall(t);
      const openAttr = t.blocked ? " open" : "";
      return `<details class="trace-item ${t.blocked ? "blocked" : ""}"${openAttr}>
        <summary class="trace-summary">
          <span class="trace-node-dot" aria-hidden="true"></span>
          <span class="trace-main-meta">
            <span class="trace-tool-name">${escapeHtml(t.tool)}</span>
            <span class="trace-sub">${escapeHtml(summary)}</span>
          </span>
          <span class="trace-right">
            ${badge}
            <span class="trace-chevron" aria-hidden="true">▾</span>
          </span>
        </summary>
        <div class="trace-detail-body">
          <div class="trace-args">args: <code>${escapeHtml(JSON.stringify(t.args || {}))}</code></div>
          <pre>${escapeHtml(JSON.stringify(t.result, null, 2))}</pre>
        </div>
      </details>`;
    })
    .join("")}</div>`;
}

(async function init() {
  initVoiceControls();
  if (!authToken) {
    showScreen("welcome");
    return;
  }
  try {
    const me = await apiFetch("/api/auth/me");
    setAuthUI(me);
    await Promise.all([refreshCart(), loadSuggestions()]);
  } catch (_) {
    logout();
  }
})();
