let authToken = localStorage.getItem("tg_token") || "";
let chatHistory = [];
let lastOrderId = null;
let lastOrderData = null;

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
  if (profile) {
    if (outEl) outEl.classList.add("hidden");
    inEl.classList.remove("hidden");
    const algs = profile.allergens && profile.allergens.length ? profile.allergens.join(", ") : "none";
    sumEl.textContent = `${profile.name} · ${profile.city} · diet=${profile.diet} · avoid=[${algs}]`;
    showScreen("dashboard");
  } else {
    if (outEl) outEl.classList.remove("hidden");
    inEl.classList.add("hidden");
    sumEl.textContent = "";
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

function resetDashboardPanels() {
  const chatBox = document.getElementById("chatMessages");
  if (chatBox) {
    chatBox.innerHTML = `<div class="msg msg-system">Ask Genie for a meal, edit your cart, or test dietary guardrails.</div>`;
  }
  const traceList = document.getElementById("traceList");
  const traceCount = document.getElementById("traceCount");
  if (traceList) {
    traceList.innerHTML = `<p class="muted">Tool calls and guardrail blocks will appear here.</p>`;
  }
  if (traceCount) {
    traceCount.textContent = "0 calls";
  }
  const orderBox = document.getElementById("orderStatusBox");
  if (orderBox) {
    orderBox.classList.add("hidden");
    orderBox.innerHTML = "";
  }
  renderCart({ items: [], subtotal: 0 });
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
    await refreshCart();
  } catch (err) {
    setLoginError(`Login failed: ${err.message}`);
  }
}

function logout() {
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

  input.value = "";
  appendMsg("user", message);
  const thinkingEl = appendTypingIndicator();
  const chatBox = document.getElementById("chatMessages");
  document.getElementById("sendBtn").disabled = true;

  try {
    const data = await apiFetch("/api/chat", {
      method: "POST",
      body: JSON.stringify({ message, history: chatHistory }),
    });
    thinkingEl.className = "msg msg-model";
    thinkingEl.innerHTML = formatChatMarkdown(data.reply || "");
    chatBox.scrollTop = chatBox.scrollHeight;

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
    thinkingEl.className = "msg msg-model msg-error";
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
  if (!el) return;
  if (!cart || !cart.items || cart.items.length === 0) {
    el.innerHTML = `
      <div class="empty-card">
        <p class="muted">Cart is empty. Ask Genie for a dish to build an order.</p>
      </div>
    `;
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
          <div class="muted cart-item-meta">Qty ${escapeHtml(it.quantity)} × ₹${escapeHtml(it.unit_price)}</div>
        </div>
        <div class="cart-item-price">₹${escapeHtml(it.line_total)}</div>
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
        <button class="btn btn-xs btn-accent-soft" onclick="sendQuick('Preview my order')">Preview Order</button>
        <button class="btn btn-xs" onclick="clearCartUI()">Clear Cart</button>
      </div>
    </div>
  `;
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
        ? `<span class="badge badge-danger">BLOCKED: ${escapeHtml(t.result?.reason || "GUARDRAIL")}</span>`
        : `<span class="badge badge-ok">OK</span>`;
      return `<div class="trace-item ${t.blocked ? "blocked" : ""}">
        <div class="trace-head"><span>${escapeHtml(t.tool)}(${escapeHtml(JSON.stringify(t.args || {}))})</span>${badge}</div>
        <pre>${escapeHtml(JSON.stringify(t.result, null, 2))}</pre>
      </div>`;
    })
    .join("");
}

(async function init() {
  if (!authToken) {
    showScreen("welcome");
    return;
  }
  try {
    const me = await apiFetch("/api/auth/me");
    setAuthUI(me);
    await refreshCart();
  } catch (_) {
    logout();
  }
})();
