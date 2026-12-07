/* Thin API client shared by every JARVIS surface. */
const TOKEN_KEY = "jarvis.token";

export const api = {
  token() {
    try { return localStorage.getItem(TOKEN_KEY) || ""; } catch { return ""; }
  },
  setToken(value) {
    try {
      if (value) localStorage.setItem(TOKEN_KEY, value);
      else localStorage.removeItem(TOKEN_KEY);
    } catch { /* private mode */ }
  },
  headers(extra = {}) {
    const headers = { ...extra };
    const token = api.token();
    if (token) headers["X-Jarvis-Token"] = token;
    return headers;
  },
  async request(method, path, body, options = {}) {
    const init = { method, headers: api.headers({ "Content-Type": "application/json" }), ...options };
    if (body !== undefined) init.body = JSON.stringify(body);
    const response = await fetch(path, init);
    const text = await response.text();
    let data = null;
    try { data = text ? JSON.parse(text) : null; } catch { data = { raw: text }; }
    if (!response.ok) {
      const message = (data && (data.detail || data.message)) || `HTTP ${response.status}`;
      const error = new Error(message);
      error.status = response.status;
      error.data = data;
      throw error;
    }
    return data;
  },
  get(path) { return api.request("GET", path); },
  post(path, body) { return api.request("POST", path, body ?? {}); },
  put(path, body) { return api.request("PUT", path, body ?? {}); },
  del(path) { return api.request("DELETE", path); },

  async upload(path, file, field = "file") {
    const form = new FormData();
    form.append(field, file, file.name || "upload.bin");
    const response = await fetch(path, { method: "POST", headers: api.headers(), body: form });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.detail || `Upload failed (${response.status})`);
    return data;
  },

  socketUrl(path) {
    const proto = location.protocol === "https:" ? "wss:" : "ws:";
    const token = api.token();
    const suffix = token ? `?token=${encodeURIComponent(token)}` : "";
    return `${proto}//${location.host}${path}${suffix}`;
  },

  openChat() { return new WebSocket(api.socketUrl("/ws/chat")); },
  openEvents() { return new WebSocket(api.socketUrl("/ws/events")); },
};
