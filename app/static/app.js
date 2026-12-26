let authToken = localStorage.getItem("tg_token") || "";
let chatHistory = [];
let lastOrderId = null;
let speakerEnabled = false;
let recognition = null;
let isListening = false;

function getSpeechRecognitionCtor() {
  return window.SpeechRecognition || window.webkitSpeechRecognition || null;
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
  isListening = false;
  const micBtn = document.getElementById("micBtn");
  if (micBtn) {
    micBtn.textContent = "Mic";
    micBtn.classList.remove("is-listening");
  }
}

function toggleMic() {
  const Ctor = getSpeechRecognitionCtor();
  if (!Ctor) return;

  if (isListening && recognition) {
    try {
      recognition.stop();
    } catch (_) {}
    return;
  }

  let hadError = false;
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
    if (transcript) {
      const input = document.getElementById("chatInput");
      if (input) {
        const existing = input.value.trim();
        input.value = existing ? `${existing} ${transcript}` : transcript;
        input.focus();
      }
      setVoiceStatus("Voice captured in chat input. Press Send when ready.", false);
    }
  };

  recognition.onerror = (event) => {
    hadError = true;
    const code = event?.error || "unknown";
    if (code === "not-allowed" || code === "service-not-allowed") {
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
    if (getSpeechRecognitionCtor()) {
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

function escapeHtml(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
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
  if (profile) {
    outEl.classList.add("hidden");
    inEl.classList.remove("hidden");
    const algs = profile.allergens && profile.allergens.length ? profile.allergens.join(", ") : "none";
    sumEl.textContent = `${profile.name} · ${profile.city} · diet=${profile.diet} · avoid=[${algs}]`;
  } else {
    outEl.classList.remove("hidden");
    inEl.classList.add("hidden");
  }
}

async function demoLogin(email) {
  await loginWithCreds(email, "password123");
}

async function manualLogin() {
  const email = document.getElementById("emailInput").value.trim();
  const password = document.getElementById("passwordInput").value;
  if (!email || !password) return;
  await loginWithCreds(email, password);
}

async function loginWithCreds(email, password) {
  try {
    const data = await apiFetch("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    });
    authToken = data.token;
    localStorage.setItem("tg_token", authToken);
    chatHistory = [];
    setAuthUI(data.user);
    appendMsg("system", `Logged in as ${data.user.name} (${data.user.city}, diet: ${data.user.diet}).`);
    await Promise.all([refreshCart(), loadSuggestions()]);
  } catch (err) {
    appendMsg("system", `Login failed: ${err.message}`);
  }
}

function logout() {
  stopSpeaking();
  stopListening();
  speakerEnabled = false;
  updateSpeakerButtonUI();
  setVoiceStatus("", false);
  authToken = "";
  localStorage.removeItem("tg_token");
  chatHistory = [];
  setAuthUI(null);
  clearSuggestions();
  renderCart({ items: [], subtotal: 0 });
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

function appendMsg(role, text) {
  const box = document.getElementById("chatMessages");
  const div = document.createElement("div");
  div.className = `msg msg-${role}`;
  div.textContent = text;
  box.appendChild(div);
  box.scrollTop = box.scrollHeight;
  return div;
}

function sendQuick(text) {
  document.getElementById("chatInput").value = text;
  handleChatSubmit(new Event("submit"));
}

async function handleChatSubmit(e) {
  e.preventDefault();
  if (!authToken) {
    appendMsg("system", "Please log in or pick a demo profile first.");
    return;
  }
  const input = document.getElementById("chatInput");
  const message = input.value.trim();
  if (!message) return;

  input.value = "";
  setVoiceStatus("", false);
  appendMsg("user", message);
  const thinkingEl = appendMsg("model", "Thinking...");
  document.getElementById("sendBtn").disabled = true;

  try {
    const data = await apiFetch("/api/chat", {
      method: "POST",
      body: JSON.stringify({ message, history: chatHistory }),
    });
    thinkingEl.textContent = data.reply;
    speakReply(data.reply);
    chatHistory.push({ role: "user", text: message });
    chatHistory.push({ role: "model", text: data.reply });
    renderTrace(data.tool_trace || []);
    if (data.cart) renderCart(data.cart);

    for (const t of data.tool_trace || []) {
      if (t.tool === "place_order" && t.result && t.result.order_id) {
        lastOrderId = t.result.order_id;
        renderOrderBox(t.result);
      }
      if ((t.tool === "track_order" || t.tool === "cancel_order") && t.result && t.result.order_id) {
        renderOrderBox(t.result);
      }
    }
  } catch (err) {
    thinkingEl.textContent = `Error: ${err.message}`;
  } finally {
    document.getElementById("sendBtn").disabled = false;
  }
}

async function refreshCart() {
  if (!authToken) return;
  try {
    const cart = await apiFetch("/api/cart");
    renderCart(cart);
  } catch (_) {}
}

function renderCart(cart) {
  const el = document.getElementById("cartContent");
  if (!cart || !cart.items || cart.items.length === 0) {
    el.innerHTML = `<p class="muted">Cart is empty.</p>`;
    return;
  }
  const rows = cart.items
    .map(
      (it) => `<div class="cart-item">
        <div>
          <strong>${it.name}</strong> <span class="muted">(${it.dish_id})</span><br/>
          <span class="muted">Qty ${it.quantity} × ₹${it.unit_price}</span>
        </div>
        <div>₹${it.line_total}</div>
      </div>`
    )
    .join("");

  const reconfirmBadge = cart.requires_reconfirm
    ? `<span class="badge badge-warn">&gt; ₹2,000 Double-Confirm</span>`
    : "";
  const quoteInfo = cart.active_quote
    ? `<p class="muted" style="margin-top:0.35rem">Active Quote: <code>${cart.active_quote.confirmation_id}</code></p>`
    : "";

  el.innerHTML = `
    <div class="muted" style="margin-bottom:0.35rem">${cart.restaurant_name || ""} · ETA ~${cart.eta_minutes} min ${reconfirmBadge}</div>
    ${rows}
    <div class="cart-summary"><span>Subtotal</span><span>₹${cart.subtotal}</span></div>
    ${quoteInfo}
    <div class="cart-actions">
      <button class="btn btn-xs" onclick="sendQuick('Preview my order')">Preview Order</button>
      <button class="btn btn-xs" onclick="clearCartUI()">Clear Cart</button>
    </div>
  `;
}

async function clearCartUI() {
  if (!authToken) return;
  const cart = await apiFetch("/api/cart", { method: "DELETE" });
  renderCart(cart);
}

function renderOrderBox(order) {
  const box = document.getElementById("orderStatusBox");
  box.classList.remove("hidden");
  box.innerHTML = `
    <strong>Order ${order.order_id}</strong> · <span class="badge badge-ok">${order.status}</span><br/>
    <span class="muted">Total: ₹${order.total_amount} · Address: ${order.delivery_address || ""}</span>
    <div style="margin-top:0.4rem; display:flex; gap:0.4rem;">
      <button class="btn btn-xs" onclick="trackOrderUI('${order.order_id}')">Track</button>
      <button class="btn btn-xs" onclick="cancelOrderUI('${order.order_id}')">Cancel</button>
    </div>
  `;
}

async function trackOrderUI(orderId) {
  const res = await apiFetch(`/api/orders/${orderId}`);
  renderOrderBox(res);
}

async function cancelOrderUI(orderId) {
  const res = await apiFetch(`/api/orders/${orderId}/cancel`, { method: "POST" });
  renderOrderBox(res);
}

function renderTrace(trace) {
  const list = document.getElementById("traceList");
  const countEl = document.getElementById("traceCount");
  countEl.textContent = `${trace.length} calls`;
  if (!trace.length) {
    list.innerHTML = `<p class="muted">No tool calls in last turn.</p>`;
    return;
  }
  list.innerHTML = trace
    .map((t) => {
      const badge = t.blocked
        ? `<span class="badge badge-danger">BLOCKED: ${t.result?.reason || "GUARDRAIL"}</span>`
        : `<span class="badge badge-ok">OK</span>`;
      return `<div class="trace-item ${t.blocked ? "blocked" : ""}">
        <div class="trace-head"><span>${t.tool}(${JSON.stringify(t.args || {})})</span>${badge}</div>
        <pre>${JSON.stringify(t.result, null, 2)}</pre>
      </div>`;
    })
    .join("");
}

(async function init() {
  initVoiceControls();
  if (authToken) {
    try {
      const me = await apiFetch("/api/auth/me");
      setAuthUI(me);
      await Promise.all([refreshCart(), loadSuggestions()]);
    } catch (_) {
      logout();
    }
  }
})();
