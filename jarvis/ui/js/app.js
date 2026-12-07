/* JARVIS interface controller: dashboard, chat, devices, automation, settings. */
import { api } from "./api.js";
import { Reactor, startClock } from "./core.js";

const $ = (id) => document.getElementById(id);
const TITLES = {
  dashboard: ["Dashboard", "Live telemetry from your machine and your phone."],
  chat: ["Conversation", "Talk or type. JARVIS keeps context and remembers what matters."],
  devices: ["Device manager", "Pair your Android phone with an encrypted channel."],
  automation: ["Automation centre", "Every tool, every permission, every action logged."],
  settings: ["Settings", "AI providers, voice, memory and security."],
};

const state = {
  screen: "dashboard",
  status: null,
  settings: null,
  conversationId: null,
  streaming: false,
  lastReply: "",
  chatSocket: null,
  eventsSocket: null,
  muted: false,
  listening: false,
  wakeOn: false,
  recognition: null,
  recorder: null,
  pairExpiry: 0,
};

/* ------------------------------------------------------------------ utilities */
function toast(message, kind = "info") {
  const box = $("toasts");
  if (!box) return;
  const el = document.createElement("div");
  el.className = `toast ${kind}`;
  el.textContent = message;
  box.appendChild(el);
  setTimeout(() => el.classList.remove("in"), 20);
  el.classList.add("in");
  setTimeout(() => {
    el.classList.remove("in");
    setTimeout(() => el.remove(), 300);
  }, 4600);
}

function clear(node) {
  while (node && node.firstChild) node.removeChild(node.firstChild);
}

function chip(el, text, tone) {
  if (!el) return;
  el.classList.remove("ok", "warn", "bad");
  if (tone) el.classList.add(tone);
  if (text !== undefined) el.textContent = text;
}

function pct(value) {
  const n = Number(value);
  return Number.isFinite(n) ? Math.max(0, Math.min(100, n)) : 0;
}

function setBar(barId, valId, value, text) {
  const bar = $(barId);
  const val = $(valId);
  if (bar) bar.style.width = `${pct(value)}%`;
  if (val) val.textContent = text;
}

function timeOf(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? String(iso) : d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

/* ----------------------------------------------------------------- navigation */
function setScreen(name) {
  state.screen = name;
  document.querySelectorAll("[data-screen]").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.screen === name);
  });
  document.querySelectorAll(".screen").forEach((section) => {
    section.classList.toggle("active", section.id === `screen-${name}`);
  });
  const [title, sub] = TITLES[name] || ["JARVIS", ""];
  if ($("screen-title")) $("screen-title").textContent = title;
  if ($("screen-sub")) $("screen-sub").textContent = sub;
  if (name === "devices") {
    loadPairing();
    loadDevices();
    loadTransfers();
  } else if (name === "automation") {
    loadTools();
    loadAudit();
  } else if (name === "settings") {
    loadSettings();
  } else if (name === "chat") {
    loadConversations();
  }
}

/* --------------------------------------------------------------------- status */
async function refreshStatus() {
  try {
    const data = await api.get("/api/status");
    applyStatus(data);
  } catch (err) {
    chip($("chip-ai-text"), "Server unreachable", "bad");
    toast(`Cannot reach JARVIS: ${err.message}`, "error");
  }
}

function applyStatus(d) {
  state.status = d;
  const snap = d.snapshot || {};
  const settings = d.settings || {};
  const sys = d.system || {};
  const providers = (d.ai && (d.ai.providers || d.ai.statuses)) || [];
  const active = (d.ai && (d.ai.active || d.ai.provider)) || providers.find((p) => p.online) || null;
  const demo = Boolean(snap.demo_mode);

  if ($("demo-banner")) $("demo-banner").classList.toggle("hidden", !demo);

  const aiName = active ? `${active.name || "AI"}${active.model ? " · " + active.model : ""}` : "no model reachable";
  chip($("chip-ai"), aiName, active && active.online ? "ok" : "warn");
  chip($("chip-ai-text"), aiName, active && active.online ? "ok" : "warn");
  chip($("chip-online"), d.online ? "Online" : "Offline", d.online ? "ok" : "warn");
  chip($("chip-online-text"), d.online ? "Internet reachable" : "Local only", d.online ? "ok" : "warn");

  const devices = d.devices || [];
  const live = d.devices_online || 0;
  const phoneText = devices.length ? `${devices.length} paired · ${live} live` : "no phone paired";
  chip($("chip-phone"), phoneText, devices.length ? "ok" : "");
  chip($("chip-phone-text"), phoneText, devices.length ? "ok" : "");

  if ($("core-provider")) $("core-provider").textContent = aiName;
  if ($("ai-mode-tag")) $("ai-mode-tag").textContent = settings.ai_mode || "auto";
  if ($("sys-platform")) $("sys-platform").textContent = sys.system || snap.platform || "unknown";

  // rail dots
  dot($("rail-ai-dot"), active && active.online ? "ok" : "warn");
  dot($("rail-net-dot"), d.online ? "ok" : "warn");
  dot($("rail-phone-dot"), live ? "ok" : devices.length ? "warn" : "");
  if ($("rail-ai")) $("rail-ai").title = aiName;
  if ($("rail-net")) $("rail-net").title = d.online ? "Internet reachable" : "No internet";
  if ($("rail-phone")) $("rail-phone").title = phoneText;
  if ($("rail-version")) $("rail-version").textContent = `v${snap.version || "1.0.0"}`;

  // system meters
  setBar("bar-cpu", "val-cpu", sys.cpu_percent, `${Math.round(pct(sys.cpu_percent))}%`);
  const mem = sys.memory || {};
  setBar("bar-ram", "val-ram", mem.percent, `${Math.round(pct(mem.percent))}% · ${mem.used_gb || 0}/${mem.total_gb || 0} GB`);
  const disk = (sys.disks || [])[0];
  setBar("bar-disk", "val-disk", disk ? disk.percent : 0, disk ? `${Math.round(pct(disk.percent))}% · ${disk.free_gb} GB free` : "no disk");
  if ($("val-battery")) {
    const bat = sys.battery;
    $("val-battery").textContent = bat ? `${bat.percent}% ${bat.plugged ? "· charging" : ""}` : "no battery";
  }
  if ($("val-storage")) {
    const total = (sys.disks || []).reduce((sum, x) => sum + (x.free_gb || 0), 0);
    $("val-storage").textContent = `${total.toFixed(1)} GB free`;
  }
  if ($("val-internet")) $("val-internet").textContent = sys.internet ? "reachable" : "offline";

  // providers
  renderProviders(providers, active);

  // runtime card
  const voice = d.voice || {};
  if ($("rt-version")) $("rt-version").textContent = `v${snap.version || "1.0.0"}`;
  if ($("rt-platform")) $("rt-platform").textContent = snap.platform || "—";
  if ($("rt-python")) $("rt-python").textContent = snap.python || "—";
  if ($("rt-uptime")) $("rt-uptime").textContent = `${Math.round((snap.uptime_seconds || 0) / 60)} min`;
  if ($("rt-demo")) $("rt-demo").textContent = demo ? "read-only preview" : "full local control";
  if ($("rt-conv")) $("rt-conv").textContent = state.conversationId ? "active" : "new";
  if ($("rt-secrets")) $("rt-secrets").textContent = demo ? "environment" : "OS vault";
  if ($("runtime-tag")) $("runtime-tag").textContent = demo ? "hosted preview" : "local";

  // safety switches
  const estop = Boolean(settings.emergency_stop);
  if ($("estop-state")) $("estop-state").textContent = estop ? "ACTIVE" : "standby";
  if ($("btn-estop")) $("btn-estop").classList.toggle("danger-on", estop);
  if ($("safety-tag")) $("safety-tag").textContent = estop ? "halted" : "guarded";
  if ($("toggle-confirm")) $("toggle-confirm").checked = settings.require_confirmation !== false;
  if ($("toggle-voice")) $("toggle-voice").checked = settings.voice_enabled !== false;
  if ($("toggle-wake")) $("toggle-wake").checked = Boolean(voice.wake && voice.wake.running);
  state.wakeOn = Boolean(voice.wake && voice.wake.running);
  if ($("wake-status")) {
    const wake = voice.wake || {};
    $("wake-status").textContent = wake.running ? "listening for “Hey JARVIS”" : wake.detail || "wake word idle";
  }
  if ($("btn-wake")) $("btn-wake").classList.toggle("active", state.wakeOn);
  if ($("mic-status")) $("mic-status").textContent = state.listening ? "listening…" : voice.stt && voice.stt.available ? "microphone ready" : "browser voice input";
}

function dot(el, tone) {
  if (!el) return;
  el.classList.remove("ok", "warn", "bad");
  if (tone) el.classList.add(tone);
}

function renderProviders(providers, active) {
  const list = $("provider-list");
  if (!list) return;
  clear(list);
  if (!providers.length) {
    const row = document.createElement("div");
    row.className = "provider-row";
    row.textContent = "No providers reported yet.";
    list.appendChild(row);
    return;
  }
  providers.forEach((p) => {
    const row = document.createElement("div");
    row.className = "provider-row";
    const name = document.createElement("span");
    name.className = "provider-name";
    name.textContent = p.name || "provider";
    const model = document.createElement("span");
    model.className = "provider-model";
    model.textContent = p.model || p.kind || "";
    const tag = document.createElement("span");
    tag.className = `tag ${p.online ? "ok" : p.configured ? "warn" : ""}`;
    tag.textContent = p.online ? "ready" : p.configured ? "configured" : "not set";
    if (active && active.name === p.name) row.classList.add("is-active");
    row.append(name, model, tag);
    if (p.detail) row.title = p.detail;
    list.appendChild(row);
  });
}

/* --------------------------------------------------------------------- events */
function connectEvents() {
  try {
    const socket = api.openEvents();
    state.eventsSocket = socket;
    socket.onmessage = (msg) => {
      let event;
      try {
        event = JSON.parse(msg.data);
      } catch {
        return;
      }
      handleEvent(event);
    };
    socket.onclose = () => {
      state.eventsSocket = null;
      setTimeout(connectEvents, 4000);
    };
    socket.onerror = () => socket.close();
  } catch {
    setTimeout(connectEvents, 6000);
  }
}

function handleEvent(event) {
  if (!event || !event.type || event.type === "heartbeat" || event.type === "pong") return;
  const feed = $("feed");
  if (feed) {
    const row = document.createElement("div");
    row.className = "feed-item";
    const stamp = document.createElement("span");
    stamp.className = "feed-time";
    stamp.textContent = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
    const text = document.createElement("span");
    text.className = "feed-text";
    text.textContent = describeEvent(event);
    row.append(stamp, text);
    feed.prepend(row);
    while (feed.children.length > 40) feed.lastChild.remove();
    if ($("feed-count")) $("feed-count").textContent = `${feed.children.length} events`;
  }
  if (event.type === "phone_notification" || event.type === "phone_file") {
    toast(describeEvent(event), "info");
  }
  if (event.type === "device_paired" || event.type === "device_disconnected") {
    if (state.screen === "devices") loadDevices();
    refreshStatus();
  }
  if (event.type === "phone_battery" && $("val-battery")) {
    $("val-battery").textContent = `${event.level}% phone`;
  }
  if (event.type === "emergency_stop") {
    toast(event.active ? "Emergency stop engaged." : "Emergency stop cleared.", event.active ? "warn" : "info");
    refreshStatus();
  }
}

function describeEvent(event) {
  switch (event.type) {
    case "phone_notification":
      return `Phone notification${event.app ? ` · ${event.app}` : ""}: ${event.title || event.text || ""}`;
    case "phone_battery":
      return `Phone battery ${event.level}%${event.charging ? " (charging)" : ""}`;
    case "phone_file":
      return `Phone sent ${event.name || "a file"}`;
    case "phone_text":
      return `Phone shared text: ${(event.text || "").slice(0, 80)}`;
    case "device_paired":
      return `${event.name || "A phone"} paired`;
    case "device_disconnected":
      return "A paired device disconnected";
    case "emergency_stop":
      return event.active ? "Emergency stop engaged" : "Emergency stop cleared";
    default:
      return `${event.type}${event.message ? `: ${event.message}` : ""}`;
  }
}

/* ----------------------------------------------------------------------- chat */
function addMessage(role, text) {
  const box = $("messages");
  if (!box) return null;
  const wrap = document.createElement("div");
  wrap.className = `msg ${role}`;
  const label = document.createElement("div");
  label.className = "msg-role";
  label.textContent = role === "user" ? "You" : role === "system" ? "System" : "JARVIS";
  const body = document.createElement("div");
  body.className = "msg-body";
  body.textContent = text;
  wrap.append(label, body);
  box.appendChild(wrap);
  box.scrollTop = box.scrollHeight;
  return body;
}

function ensureChatSocket() {
  if (state.chatSocket && state.chatSocket.readyState === WebSocket.OPEN) return state.chatSocket;
  const socket = api.openChat();
  state.chatSocket = socket;
  socket.onmessage = (msg) => {
    let event;
    try {
      event = JSON.parse(msg.data);
    } catch {
      return;
    }
    onChatEvent(event);
  };
  socket.onclose = () => {
    state.chatSocket = null;
    if (state.streaming) finishStreaming();
  };
  return socket;
}

let streamBody = null;

function onChatEvent(event) {
  const type = event.type;
  if (type === "token" || type === "delta") {
    const chunk = event.text ?? event.token ?? event.delta ?? "";
    if (!streamBody) streamBody = addMessage("assistant", "");
    if (streamBody && chunk) {
      streamBody.textContent += chunk;
      const box = $("messages");
      if (box) box.scrollTop = box.scrollHeight;
    }
    return;
  }
  if (type === "conversation") {
    state.conversationId = event.conversation_id || event.id || state.conversationId;
    if ($("rt-conv")) $("rt-conv").textContent = "active";
    return;
  }
  if (type === "provider") {
    const name = `${event.name || event.provider || "AI"}${event.model ? " · " + event.model : ""}`;
    chip($("chip-ai-text"), name, "ok");
    if ($("core-provider")) $("core-provider").textContent = name;
    return;
  }
  if (type === "provider_error") {
    toast(`${event.provider || "Provider"} unavailable: ${event.message || event.detail || "no detail"}`, "warn");
    return;
  }
  if (type === "tool") {
    const summary = event.summary || event.message || `Ran ${event.tool || "a tool"}`;
    addMessage("system", summary);
    return;
  }
  if (type === "needs_confirmation") {
    addMessage("system", event.summary || "That action needs your confirmation.");
    renderPending(event.token, event.tool, event.reason || event.summary);
    return;
  }
  if (type === "done") {
    const reply = event.reply ?? (streamBody ? streamBody.textContent : "");
    if (!streamBody && reply) addMessage("assistant", reply);
    state.lastReply = reply || "";
    if (event.conversation_id) state.conversationId = event.conversation_id;
    finishStreaming();
    if (reply && $("toggle-speak") && $("toggle-speak").checked) speak(reply);
    return;
  }
  if (type === "error") {
    addMessage("system", event.message || "Something went wrong.");
    finishStreaming();
  }
}

function finishStreaming() {
  state.streaming = false;
  streamBody = null;
  if (reactor) reactor.setState(state.listening ? "listening" : "idle");
  if ($("composer-hint")) $("composer-hint").textContent = "JARVIS keeps local context. Sensitive actions always ask first.";
  if ($("btn-send")) $("btn-send").disabled = false;
}

async function sendMessage(text) {
  const message = (text ?? "").trim();
  if (!message || state.streaming) return;
  addMessage("user", message);
  if ($("chat-input")) $("chat-input").value = "";
  state.streaming = true;
  streamBody = null;
  if (reactor) reactor.setState("thinking");
  if ($("btn-send")) $("btn-send").disabled = true;

  const socket = ensureChatSocket();
  const payload = {
    type: "chat",
    message,
    conversation_id: state.conversationId,
    speak: Boolean($("toggle-speak") && $("toggle-speak").checked),
    source: "ui",
  };
  const send = () => socket.send(JSON.stringify(payload));
  if (socket.readyState === WebSocket.OPEN) {
    send();
  } else {
    socket.addEventListener("open", send, { once: true });
    // If the socket cannot open, fall back to the REST endpoint.
    setTimeout(async () => {
      if (!state.streaming) return;
      if (socket.readyState !== WebSocket.OPEN) {
        try {
          const res = await api.post("/api/chat", { message, conversation_id: state.conversationId, source: "ui" });
          if (res && res.reply) {
            addMessage("assistant", res.reply);
            state.lastReply = res.reply;
            if (res.conversation_id) state.conversationId = res.conversation_id;
            if ($("toggle-speak") && $("toggle-speak").checked) speak(res.reply);
          } else {
            addMessage("system", "No answer came back. Check Settings → AI provider.");
          }
        } catch (err) {
          addMessage("system", `Request failed: ${err.message}`);
        }
        finishStreaming();
      }
    }, 2500);
  }
}

async function loadConversations() {
  const list = $("conv-list");
  if (!list) return;
  try {
    const data = await api.get("/api/conversations");
    const items = data.conversations || [];
    clear(list);
    if (!items.length) {
      const empty = document.createElement("div");
      empty.className = "empty";
      empty.textContent = "No saved conversations yet.";
      list.appendChild(empty);
      return;
    }
    items.forEach((c) => {
      const id = c.id || c.conversation_id;
      const row = document.createElement("button");
      row.className = "conv-item";
      row.type = "button";
      const title = document.createElement("span");
      title.className = "conv-title";
      title.textContent = c.title || c.preview || "Conversation";
      const meta = document.createElement("span");
      meta.className = "conv-meta";
      meta.textContent = c.updated_at ? timeOf(c.updated_at) : "";
      row.append(title, meta);
      row.onclick = () => openConversation(id);
      list.appendChild(row);
    });
  } catch (err) {
    toast(`Could not load conversations: ${err.message}`, "error");
  }
}

async function openConversation(id) {
  if (!id) return;
  try {
    const data = await api.get(`/api/conversations/${encodeURIComponent(id)}`);
    state.conversationId = id;
    const box = $("messages");
    clear(box);
    (data.messages || []).forEach((m) => {
      const role = m.role === "user" ? "user" : m.role === "assistant" ? "assistant" : "system";
      addMessage(role, m.content || "");
    });
    if (!(data.messages || []).length) addMessage("system", "This conversation is empty.");
    setScreen("chat");
  } catch (err) {
    toast(`Could not open conversation: ${err.message}`, "error");
  }
}

/* ---------------------------------------------------------------------- voice */
function speak(text) {
  if (!text || state.muted) return;
  if (!("speechSynthesis" in window)) {
    toast("This browser has no speech synthesis. Install requirements-voice.txt for server TTS.", "warn");
    return;
  }
  try {
    window.speechSynthesis.cancel();
    const utter = new SpeechSynthesisUtterance(text.slice(0, 1200));
    const s = state.settings || {};
    utter.rate = Number(s.voice_rate) > 0 ? Number(s.voice_rate) : 1;
    utter.volume = Number.isFinite(Number(s.voice_volume)) ? Number(s.voice_volume) : 1;
    utter.lang = s.language === "en-IN" ? "en-IN" : "en-US";
    const preferred = (s.voice_name || "").toLowerCase();
    if (preferred) {
      const match = window.speechSynthesis.getVoices().find((v) => v.name.toLowerCase().includes(preferred));
      if (match) utter.voice = match;
    }
    utter.onstart = () => reactor && reactor.setState("speaking");
    utter.onend = () => reactor && reactor.setState(state.listening ? "listening" : "idle");
    window.speechSynthesis.speak(utter);
  } catch (err) {
    toast(`Speech failed: ${err.message}`, "warn");
  }
}

function stopSpeaking() {
  try {
    if ("speechSynthesis" in window) window.speechSynthesis.cancel();
  } catch {
    /* ignore */
  }
  api.post("/api/voice/stop").catch(() => {});
  if (reactor) reactor.setState(state.listening ? "listening" : "idle");
}

function showVoiceCommandResult(res) {
  if (!res) return;
  const transcript = (res.transcript || "").trim();
  if (transcript) addMessage("user", transcript);
  if (res.status === "empty") {
    toast("No speech detected.", "warn");
    return;
  }
  const reply = (res.reply || "").trim();
  if (reply) {
    addMessage("assistant", reply);
    state.lastReply = reply;
  }
  if (res.tool) {
    // Make it obvious a real laptop action ran, not a chat reply.
    addMessage("system", `Action performed: ${res.tool} (${res.status})`);
    if (typeof refreshStatus === "function") refreshStatus();
  }
  if (res.conversation_id) state.conversationId = res.conversation_id;
  if ($("toggle-speak") && $("toggle-speak").checked && reply && !res.spoken) speak(reply);
}

function startBrowserRecognition() {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) return false;
  const rec = new SR();
  rec.lang = (state.settings && state.settings.language) || "en-IN";
  rec.interimResults = true;
  rec.continuous = false;
  rec.onstart = () => {
    state.listening = true;
    if (reactor) reactor.setState("listening");
    if ($("mic-status")) $("mic-status").textContent = "listening…";
    if ($("btn-mic")) $("btn-mic").classList.add("active");
  };
  rec.onresult = (event) => {
    let finalText = "";
    let interim = "";
    for (let i = event.resultIndex; i < event.results.length; i += 1) {
      const result = event.results[i];
      if (result.isFinal) finalText += result[0].transcript;
      else interim += result[0].transcript;
    }
    if ($("chat-input")) $("chat-input").value = (finalText || interim).trim();
    if (finalText.trim()) {
      rec.stop();
      sendMessage(finalText.trim());
    }
  };
  rec.onerror = (event) => {
    toast(`Microphone error: ${event.error}. Use text input or install the server voice stack.`, "warn");
    stopListening();
  };
  rec.onend = () => stopListening();
  rec.start();
  state.recognition = rec;
  return true;
}

function stopListening() {
  state.listening = false;
  if (reactor) reactor.setState("idle");
  if ($("btn-mic")) $("btn-mic").classList.remove("active");
  if ($("mic-status")) $("mic-status").textContent = "microphone idle";
  if (state.recognition) {
    try {
      state.recognition.stop();
    } catch {
      /* ignore */
    }
    state.recognition = null;
  }
}

async function startServerRecording() {
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    toast("This browser cannot record audio. Type your message instead.", "warn");
    return;
  }
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    const recorder = new MediaRecorder(stream);
    const chunks = [];
    recorder.ondataavailable = (e) => e.data.size && chunks.push(e.data);
    recorder.onstop = async () => {
      stream.getTracks().forEach((t) => t.stop());
      stopListening();
      const blob = new Blob(chunks, { type: "audio/webm" });
      if (!blob.size) return;
      if ($("mic-status")) $("mic-status").textContent = "transcribing…";
      try {
        const file = new File([blob], "voice.webm", { type: "audio/webm" });
        // This endpoint transcribes AND performs the action (opens apps, reads
        // files, reports system stats...) then returns the spoken reply.
        const res = await api.upload("/api/voice/command", file, "file");
        showVoiceCommandResult(res);
      } catch (err) {
        toast(`Server speech-to-text unavailable (${err.message}). Install requirements-voice.txt or use Chrome voice input.`, "warn");
      }
    };
    recorder.start();
    state.recorder = recorder;
    state.listening = true;
    if (reactor) reactor.setState("listening");
    if ($("btn-mic")) $("btn-mic").classList.add("active");
    if ($("mic-status")) $("mic-status").textContent = "recording — tap the mic to stop";
  } catch (err) {
    toast(`Microphone permission denied: ${err.message}`, "warn");
  }
}

function toggleMic() {
  if (state.listening) {
    if (state.recorder && state.recorder.state === "recording") state.recorder.stop();
    stopListening();
    return;
  }
  if (!startBrowserRecognition()) startServerRecording();
}

/* -------------------------------------------------------------------- devices */
async function loadPairing() {
  const img = $("qr-img");
  try {
    const res = await fetch("/api/pairing/qr.svg?label=" + encodeURIComponent("JARVIS desktop"), {
      headers: api.headers(),
      cache: "no-store",
    });
    if (!res.ok) throw new Error(`QR endpoint returned ${res.status}`);
    const token = res.headers.get("X-Pair-Token") || "";
    const svg = await res.text();
    if (img) {
      if (img.tagName === "IMG") {
        if (img.dataset.url) URL.revokeObjectURL(img.dataset.url);
        const url = URL.createObjectURL(new Blob([svg], { type: "image/svg+xml" }));
        img.dataset.url = url;
        img.src = url;
      } else {
        img.innerHTML = svg;
      }
    }
    if ($("pair-token")) $("pair-token").textContent = token || "—";
    state.pairExpiry = Date.now() + 300000;
    const urls = (state.status && state.status.lan_urls) || [];
    if ($("pair-lan")) $("pair-lan").textContent = urls.length ? urls.join("  ·  ") : "same Wi-Fi network";
  } catch (err) {
    if ($("pair-token")) $("pair-token").textContent = "unavailable";
    toast(`Could not create a pairing code: ${err.message}`, "error");
  }
}

function tickPairExpiry() {
  const el = $("pair-expiry");
  if (!el) return;
  if (!state.pairExpiry) {
    el.textContent = "Generate a code to pair your phone.";
    return;
  }
  const left = Math.max(0, Math.round((state.pairExpiry - Date.now()) / 1000));
  const mm = Math.floor(left / 60);
  const ss = String(left % 60).padStart(2, "0");
  el.textContent = left > 0 ? `Code expires in ${mm}:${ss}` : "Code expired — generate a new one.";
}

async function loadDevices() {
  const list = $("device-list");
  if (!list) return;
  try {
    const data = await api.get("/api/devices");
    const devices = data.devices || [];
    const online = data.online || [];
    clear(list);
    if ($("device-count")) $("device-count").textContent = `${devices.length} paired · ${online.length} live`;
    if (!devices.length) {
      const empty = document.createElement("div");
      empty.className = "empty";
      empty.textContent = "No phone paired yet. Scan the QR code with the JARVIS Android app.";
      list.appendChild(empty);
      return;
    }
    devices.forEach((device) => {
      const row = document.createElement("div");
      row.className = "device-row";
      const name = document.createElement("div");
      name.className = "device-name";
      name.textContent = device.name || device.device_name || "Paired device";
      const meta = document.createElement("div");
      meta.className = "device-meta";
      const isLive = online.includes(device.id);
      meta.textContent = `${device.platform || "android"} · ${isLive ? "connected" : "offline"}${device.last_seen ? ` · seen ${timeOf(device.last_seen)}` : ""}`;
      const actions = document.createElement("div");
      actions.className = "device-actions";
      const revoke = document.createElement("button");
      revoke.className = "btn ghost small";
      revoke.type = "button";
      revoke.textContent = "Disconnect";
      revoke.onclick = async () => {
        try {
          await api.del(`/api/devices/${encodeURIComponent(device.id)}`);
          toast("Device disconnected and its credentials revoked.");
          loadDevices();
          refreshStatus();
        } catch (err) {
          toast(`Could not disconnect: ${err.message}`, "error");
        }
      };
      actions.appendChild(revoke);
      row.append(name, meta, actions);
      list.appendChild(row);
    });
  } catch (err) {
    toast(`Could not load devices: ${err.message}`, "error");
  }
}

async function loadTransfers() {
  const list = $("transfer-list");
  if (!list) return;
  try {
    const data = await api.get("/api/transfers");
    const items = data.transfers || [];
    clear(list);
    if ($("transfer-count")) $("transfer-count").textContent = `${items.length} file${items.length === 1 ? "" : "s"}`;
    if (!items.length) {
      const empty = document.createElement("div");
      empty.className = "empty";
      empty.textContent = "Nothing shared yet.";
      list.appendChild(empty);
      return;
    }
    items.forEach((t) => {
      const row = document.createElement("div");
      row.className = "transfer-row";
      const name = document.createElement("span");
      name.className = "transfer-name";
      name.textContent = t.name || t.filename || "file";
      const meta = document.createElement("span");
      meta.className = "transfer-meta";
      const kb = t.size ? `${(t.size / 1024).toFixed(1)} KB` : "";
      meta.textContent = [kb, t.device_id ? "from phone" : "from desktop", t.created ? timeOf(t.created) : ""].filter(Boolean).join(" · ");
      const del = document.createElement("button");
      del.className = "btn ghost small";
      del.type = "button";
      del.textContent = "Remove";
      del.onclick = async () => {
        try {
          await api.del(`/api/transfers/${encodeURIComponent(t.id)}`);
          loadTransfers();
        } catch (err) {
          toast(`Could not remove: ${err.message}`, "error");
        }
      };
      row.append(name, meta, del);
      list.appendChild(row);
    });
  } catch (err) {
    toast(`Could not load files: ${err.message}`, "error");
  }
}

async function uploadFile(file) {
  if (!file) return;
  if ($("upload-status")) $("upload-status").textContent = `uploading ${file.name}…`;
  try {
    await api.upload("/api/transfers", file, "file");
    if ($("upload-status")) $("upload-status").textContent = `${file.name} shared with your phone.`;
    loadTransfers();
  } catch (err) {
    if ($("upload-status")) $("upload-status").textContent = `upload failed: ${err.message}`;
    toast(`Upload failed: ${err.message}`, "error");
  }
}

/* ----------------------------------------------------------------- automation */
async function loadTools() {
  const grid = $("tool-grid");
  if (!grid) return;
  try {
    const data = await api.get("/api/tools");
    const tools = data.tools || [];
    clear(grid);
    if ($("tool-count")) $("tool-count").textContent = `${tools.length} tools`;
    if ($("safety-tag")) $("safety-tag").textContent = data.demo_mode ? "preview" : "guarded";
    tools.forEach((tool) => {
      const card = document.createElement("div");
      card.className = "tool-card";
      const head = document.createElement("div");
      head.className = "tool-head";
      const name = document.createElement("span");
      name.className = "tool-name";
      name.textContent = tool.name;
      const tag = document.createElement("span");
      tag.className = `tag ${tool.read_only ? "ok" : "warn"}`;
      tag.textContent = tool.read_only ? "read-only" : "asks first";
      head.append(name, tag);
      const desc = document.createElement("p");
      desc.className = "tool-desc";
      desc.textContent = tool.description || "";
      const form = document.createElement("div");
      form.className = "tool-form";
      const inputs = {};
      Object.entries(tool.params || {}).forEach(([key, spec]) => {
        const input = document.createElement("input");
        input.placeholder = `${key}${spec && spec.required ? " (required)" : ""}`;
        input.className = "tool-input";
        inputs[key] = input;
        form.appendChild(input);
      });
      const run = document.createElement("button");
      run.className = "btn ghost small";
      run.type = "button";
      run.textContent = "Run";
      run.onclick = () => {
        const args = {};
        Object.entries(inputs).forEach(([key, input]) => {
          if (input.value.trim()) args[key] = input.value.trim();
        });
        runTool(tool.name, args);
      };
      const out = document.createElement("div");
      out.className = "tool-output";
      card.append(head, desc, form, run, out);
      card.dataset.tool = tool.name;
      grid.appendChild(card);
    });
    (data.pending || []).forEach((p) => renderPending(p.token, p.tool, p.reason));
  } catch (err) {
    toast(`Could not load tools: ${err.message}`, "error");
  }
}

async function runTool(name, args = {}) {
  const card = document.querySelector(`.tool-card[data-tool="${name}"] .tool-output`);
  if (card) card.textContent = "running…";
  try {
    const res = await api.post(`/api/tools/${encodeURIComponent(name)}`, { args });
    const summary = res.summary || res.status || "done";
    if (card) card.textContent = summary;
    if (res.status === "needs_confirmation") {
      toast("That action needs your confirmation.", "warn");
      renderPending(res.token, res.tool || name, res.reason || summary);
    } else if (res.status === "denied") {
      toast(summary, "warn");
    } else if (res.status === "error") {
      toast(summary, "error");
    } else {
      toast(summary);
    }
    loadAudit();
    refreshStatus();
    return res;
  } catch (err) {
    if (card) card.textContent = `failed: ${err.message}`;
    toast(`${name} failed: ${err.message}`, "error");
    return null;
  }
}

function renderPending(token, tool, reason) {
  const list = $("pending-list");
  if (!list) return;
  const existing = list.querySelector(`[data-token="${token}"]`);
  if (existing) return;
  const row = document.createElement("div");
  row.className = "pending-row";
  row.dataset.token = token || "";
  const text = document.createElement("div");
  text.className = "pending-text";
  text.textContent = `${tool || "action"}: ${reason || "needs confirmation"}`;
  const actions = document.createElement("div");
  actions.className = "pending-actions";
  const yes = document.createElement("button");
  yes.className = "btn small";
  yes.type = "button";
  yes.textContent = "Approve";
  const no = document.createElement("button");
  no.className = "btn ghost small";
  no.type = "button";
  no.textContent = "Deny";
  const decide = async (approve) => {
    try {
      const res = await api.post("/api/confirm", { token, approve });
      row.remove();
      toast(res.summary || (approve ? "Approved." : "Cancelled."), approve ? "info" : "warn");
      loadAudit();
      refreshStatus();
    } catch (err) {
      toast(`Confirmation failed: ${err.message}`, "error");
    }
  };
  yes.onclick = () => decide(true);
  no.onclick = () => decide(false);
  actions.append(yes, no);
  row.append(text, actions);
  list.prepend(row);
  const count = $("pending-count");
  if (count) count.textContent = `${list.children.length} waiting`;
}

async function loadAudit() {
  const list = $("audit-list");
  if (!list) return;
  try {
    const data = await api.get("/api/audit?limit=60");
    const events = data.events || [];
    clear(list);
    if (!events.length) {
      const empty = document.createElement("div");
      empty.className = "empty";
      empty.textContent = "No actions recorded yet.";
      list.appendChild(empty);
      return;
    }
    events.forEach((e) => {
      const row = document.createElement("div");
      row.className = `audit-row status-${e.status || "ok"}`;
      const time = document.createElement("span");
      time.className = "audit-time";
      time.textContent = e.ts ? new Date(e.ts * (e.ts > 1e12 ? 1 : 1000)).toLocaleTimeString() : "";
      const action = document.createElement("span");
      action.className = "audit-action";
      action.textContent = e.action || "action";
      const actor = document.createElement("span");
      actor.className = "audit-actor";
      actor.textContent = e.actor || "";
      const status = document.createElement("span");
      status.className = "tag";
      status.textContent = e.status || "ok";
      row.append(time, action, actor, status);
      list.appendChild(row);
    });
  } catch (err) {
    toast(`Could not load the activity log: ${err.message}`, "error");
  }
}

async function toggleEmergencyStop() {
  const active = !(state.status && state.status.settings && state.status.settings.emergency_stop);
  try {
    const res = await api.post("/api/emergency-stop", { active });
    toast(active ? "Emergency stop engaged — automation is blocked." : "Emergency stop cleared.", active ? "warn" : "info");
    if ($("estop-state")) $("estop-state").textContent = res.emergency_stop ? "ACTIVE" : "standby";
    refreshStatus();
  } catch (err) {
    toast(`Could not change the emergency stop: ${err.message}`, "error");
  }
}

/* ------------------------------------------------------------------- settings */
async function loadSettings() {
  try {
    const data = await api.get("/api/settings");
    const s = data.settings || {};
    state.settings = s;
    const set = (id, value) => {
      const el = $(id);
      if (!el || value === undefined || value === null) return;
      if (el.type === "checkbox") el.checked = Boolean(value);
      else el.value = value;
    };
    set("set-ai-mode", s.ai_mode);
    set("set-gemini-model", s.gemini_model);
    set("set-openai-base", s.openai_base_url || s.openai_base);
    set("set-openai-model", s.openai_model);
    set("set-ollama-url", s.ollama_url);
    set("set-ollama-model", s.ollama_model);
    set("set-language", s.language);
    set("set-personality", s.personality);
    set("set-voice-name", s.voice_name);
    set("set-voice-rate", s.voice_rate);
    set("set-voice-volume", s.voice_volume);
    set("set-wake-word", s.wake_word);
    set("set-continuous", s.continuous_listening);
    set("set-require-confirm", s.require_confirmation);
    set("set-api-token", s.api_token_required);
    set("set-autostart", s.autostart);
    const roots = s.allowed_roots || s.roots;
    if ($("set-roots") && Array.isArray(roots)) $("set-roots").value = roots.join("\n");
    if ($("toggle-api-token")) $("toggle-api-token").checked = Boolean(s.api_token_required);
    const hints = data.secrets || {};
    if ($("rt-secrets")) {
      const configured = Object.entries(hints)
        .filter(([, v]) => v && v !== "missing")
        .map(([k]) => k.replace(/_api_key$/, ""));
      $("rt-secrets").textContent = configured.length ? configured.join(", ") : "none stored";
    }
    const apiToken = api.token();
    if ($("set-api-token-value") && apiToken) $("set-api-token-value").value = apiToken;
  } catch (err) {
    toast(`Could not load settings: ${err.message}`, "error");
  }
}

function collectForm(ids) {
  const values = {};
  ids.forEach(({ id, key, type }) => {
    const el = $(id);
    if (!el) return;
    if (type === "check") values[key] = el.checked;
    else if (type === "number") {
      if (el.value !== "") values[key] = Number(el.value);
    } else if (el.value !== "") values[key] = el.value.trim();
  });
  return values;
}

async function saveSettings(values, label) {
  try {
    const res = await api.put("/api/settings", { values });
    state.settings = res.settings || state.settings;
    toast(`${label} saved.`);
    refreshStatus();
    return res;
  } catch (err) {
    toast(`Could not save ${label.toLowerCase()}: ${err.message}`, "error");
    return null;
  }
}

/* ----------------------------------------------------------------------- init */
let reactor = null;

function initReactor() {
  const canvas = $("reactor");
  const viz = $("viz");
  if (!canvas) return;
  try {
    reactor = new Reactor(canvas, viz);
    reactor.start();
  } catch (err) {
    console.warn("reactor failed", err);
  }
}

function bind() {
  document.querySelectorAll("[data-screen]").forEach((btn) => {
    btn.addEventListener("click", () => setScreen(btn.dataset.screen));
  });
  document.querySelectorAll("[data-quick]").forEach((btn) => {
    btn.addEventListener("click", () => {
      setScreen("automation");
      runTool(btn.dataset.quick, {});
    });
  });

  $("btn-refresh-status")?.addEventListener("click", async () => {
    await refreshStatus();
    toast("Telemetry refreshed.");
  });
  $("btn-estop")?.addEventListener("click", toggleEmergencyStop);
  $("btn-ai-test")?.addEventListener("click", async () => {
    const out = $("ai-test-result");
    if (out) out.textContent = "testing providers…";
    try {
      const res = await api.post("/api/ai/test");
      if (out) {
        out.textContent = res.ok
          ? `${res.provider} · ${res.model} · ${res.latency_ms} ms · "${res.reply}"`
          : `${res.error} — ${res.hint || ""}`;
      }
      toast(res.ok ? "AI provider answered." : "No provider answered.", res.ok ? "info" : "warn");
    } catch (err) {
      if (out) out.textContent = err.message;
      toast(`AI test failed: ${err.message}`, "error");
    }
  });
  $("btn-mute")?.addEventListener("click", () => {
    state.muted = !state.muted;
    $("btn-mute").classList.toggle("active", state.muted);
    $("btn-mute").textContent = state.muted ? "Unmute" : "Mute";
    if (state.muted) stopSpeaking();
    api.post("/api/voice/mute", { muted: state.muted }).catch(() => {});
    toast(state.muted ? "Voice output muted." : "Voice output enabled.");
  });
  $("btn-core-speak")?.addEventListener("click", () => {
    if (state.lastReply) speak(state.lastReply);
    else toast("Ask me something first, then I can read it back.", "warn");
  });
  $("btn-wake")?.addEventListener("click", async () => {
    const action = state.wakeOn ? "stop" : "start";
    try {
      const res = await api.post(`/api/voice/wake/${action}`);
      state.wakeOn = action === "start" && !(res && res.error);
      $("btn-wake").classList.toggle("active", state.wakeOn);
      if ($("wake-status")) $("wake-status").textContent = res.detail || res.status || (state.wakeOn ? "listening" : "idle");
      toast(state.wakeOn ? "Wake word detection started." : "Wake word detection stopped.", state.wakeOn ? "info" : "warn");
    } catch (err) {
      toast(`Wake word unavailable: ${err.message}. Install requirements-voice.txt.`, "warn");
    }
  });

  // chat
  $("btn-send")?.addEventListener("click", () => sendMessage($("chat-input").value));
  $("chat-input")?.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendMessage($("chat-input").value);
    }
  });
  $("btn-mic")?.addEventListener("click", toggleMic);
  $("btn-stop")?.addEventListener("click", () => {
    if (state.chatSocket && state.chatSocket.readyState === WebSocket.OPEN) {
      state.chatSocket.send(JSON.stringify({ type: "stop" }));
    }
    finishStreaming();
    stopSpeaking();
    toast("Generation stopped.");
  });
  $("btn-clear")?.addEventListener("click", async () => {
    const id = state.conversationId;
    state.conversationId = null;
    clear($("messages"));
    addMessage("system", "New conversation. Previous context stays saved in memory.");
    if (id) {
      try {
        await api.del(`/api/conversations/${encodeURIComponent(id)}`);
      } catch {
        /* the conversation may already be gone */
      }
    }
    loadConversations();
  });
  $("btn-new-chat")?.addEventListener("click", () => {
    state.conversationId = null;
    clear($("messages"));
    addMessage("system", "New conversation started.");
    setScreen("chat");
  });
  $("toggle-speak")?.addEventListener("change", (e) => {
    if (!e.target.checked) stopSpeaking();
  });

  // devices
  $("btn-new-qr")?.addEventListener("click", loadPairing);
  $("dropzone")?.addEventListener("click", () => $("file-input")?.click());
  $("file-input")?.addEventListener("change", (e) => {
    const file = e.target.files && e.target.files[0];
    uploadFile(file);
    e.target.value = "";
  });
  const dz = $("dropzone");
  if (dz) {
    dz.addEventListener("dragover", (e) => {
      e.preventDefault();
      dz.classList.add("over");
    });
    dz.addEventListener("dragleave", () => dz.classList.remove("over"));
    dz.addEventListener("drop", (e) => {
      e.preventDefault();
      dz.classList.remove("over");
      const file = e.dataTransfer.files && e.dataTransfer.files[0];
      uploadFile(file);
    });
  }

  // automation toggles
  $("toggle-confirm")?.addEventListener("change", (e) => saveSettings({ require_confirmation: e.target.checked }, "Confirmation policy"));
  $("toggle-voice")?.addEventListener("change", (e) => saveSettings({ voice_enabled: e.target.checked }, "Voice"));
  $("toggle-wake")?.addEventListener("change", async (e) => {
    await saveSettings({ wake_word_enabled: e.target.checked }, "Wake word");
    try {
      await api.post(`/api/voice/wake/${e.target.checked ? "start" : "stop"}`);
      state.wakeOn = e.target.checked;
    } catch {
      /* reported by the status poll */
    }
  });
  $("toggle-api-token")?.addEventListener("change", (e) => saveSettings({ api_token_required: e.target.checked }, "API token policy"));

  // settings forms
  $("form-ai")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const values = collectForm([
      { id: "set-ai-mode", key: "ai_mode" },
      { id: "set-gemini-model", key: "gemini_model" },
      { id: "set-openai-base", key: "openai_base_url" },
      { id: "set-openai-model", key: "openai_model" },
      { id: "set-ollama-url", key: "ollama_url" },
      { id: "set-ollama-model", key: "ollama_model" },
      { id: "set-language", key: "language" },
    ]);
    const geminiKey = $("set-gemini-key")?.value.trim();
    const openaiKey = $("set-openai-key")?.value.trim();
    if (geminiKey) values.gemini_api_key = geminiKey;
    if (openaiKey) values.openai_api_key = openaiKey;
    const res = await saveSettings(values, "AI configuration");
    if (res) {
      if ($("set-gemini-key")) $("set-gemini-key").value = "";
      if ($("set-openai-key")) $("set-openai-key").value = "";
    }
  });
  $("form-voice")?.addEventListener("submit", (e) => {
    e.preventDefault();
    saveSettings(
      collectForm([
        { id: "set-personality", key: "personality" },
        { id: "set-voice-name", key: "voice_name" },
        { id: "set-voice-rate", key: "voice_rate", type: "number" },
        { id: "set-voice-volume", key: "voice_volume", type: "number" },
        { id: "set-wake-word", key: "wake_word" },
        { id: "set-continuous", key: "continuous_listening", type: "check" },
      ]),
      "Voice profile"
    );
  });
  $("form-security")?.addEventListener("submit", (e) => {
    e.preventDefault();
    const values = collectForm([
      { id: "set-require-confirm", key: "require_confirmation", type: "check" },
      { id: "set-api-token", key: "api_token_required", type: "check" },
      { id: "set-autostart", key: "autostart", type: "check" },
    ]);
    const rootsEl = $("set-roots");
    if (rootsEl) {
      values.allowed_roots = rootsEl.value
        .split(/[\n,]+/)
        .map((v) => v.trim())
        .filter(Boolean);
    }
    const tokenValue = $("set-api-token-value")?.value.trim();
    if (tokenValue) {
      api.setToken(tokenValue);
      values.api_token = tokenValue;
    }
    saveSettings(values, "Security policy");
  });

  document.querySelectorAll(".screen-link").forEach((link) => {
    link.addEventListener("click", () => setScreen(link.dataset.screen));
  });
}

function init() {
  bind();
  initReactor();
  startClock($("clock-time"), $("clock-date"));
  addMessage("system", "JARVIS online. Ask me anything, or say “Hey JARVIS” once the wake word is running.");
  setScreen("dashboard");
  refreshStatus();
  connectEvents();
  tickPairExpiry();
  setInterval(refreshStatus, 6000);
  setInterval(tickPairExpiry, 1000);
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  }
  if (location.hash === "#chat") setScreen("chat");
  if (location.hash === "#devices") setScreen("devices");
}

if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
else init();
