// GameTable Client-SDK: besitzt die eine WebSocket-Verbindung (Reconnect, Ping, Token).
// Spiel-Controller bekommen ab Phase 2 eine schmale Sicht darauf (pb.send, pb.on, …).

export const PROTO = 2;
// Token im localStorage: gilt für alle Tabs desselben Browsers, übersteht Neuladen, neuen Tab und erneutes
// Scannen des QR-Codes. Zwei Tabs gleichzeitig: Der neuere übernimmt, der ältere bekommt CLOSE_REPLACED.
// (Bis 2026-11 lag es im sessionStorage, also pro Tab – beim Beta-Test wurden so Spieler doppelt angemeldet.)
const TOKEN_KEY = "gt_token";
const PREFS_KEY = "gt_prefs";   // localStorage: Name/Farbe als Vorschlag für neue Sitzungen
export const CLOSE_REPLACED = 4001;
export const CLOSE_LEFT = 4003;     // Tisch verlassen oder entfernt: nicht neu verbinden

function storage(kind) {
  try { return kind === "session" ? window.sessionStorage : window.localStorage; } catch { return null; }
}

export class GameTableClient {
  constructor() {
    this.handlers = new Map();
    this.ws = null;
    this.me = null;
    this.rtt = null;
    this.status = "connecting";
    this._retryMs = 500;
    this._pingTimer = null;
    this._retryTimer = null;
    this._stopped = true;          // erst connect() verbindet (Startseite: Anmelden ist ein Klick)
    this.resume = null;            // pid für „Weiter als …“ (Startseite), nur beim nächsten hello
    document.addEventListener("visibilitychange", () => {
      // Handy aus dem Standby: nicht auf den Backoff warten
      if (document.visibilityState === "visible" && !this.ws && !this._stopped) this.connect();
    });
  }

  on(t, fn) {
    if (!this.handlers.has(t)) this.handlers.set(t, []);
    this.handlers.get(t).push(fn);
    return this;
  }

  _emit(t, d) {
    for (const fn of this.handlers.get(t) ?? []) fn(d);
  }

  get prefs() {
    try { return JSON.parse(storage("local")?.getItem(PREFS_KEY) ?? "{}") ?? {}; } catch { return {}; }
  }

  savePrefs(p) {
    try { storage("local")?.setItem(PREFS_KEY, JSON.stringify({ ...this.prefs, ...p })); } catch { /* egal */ }
  }

  /** Ist dieser Tab schon angemeldet (z. B. nach einem Neuladen)? Dann direkt wieder verbinden. */
  get hasSession() {
    return Boolean(this._token);
  }

  get _token() {
    try {
      const local = storage("local")?.getItem(TOKEN_KEY);
      if (local) return local;
      const old = storage("session")?.getItem(TOKEN_KEY);   // Sitzung von vor dem Umbau übernehmen
      if (old) storage("local")?.setItem(TOKEN_KEY, old);
      return old ?? null;
    } catch { return null; }
  }

  set _token(v) {
    try { storage("local")?.setItem(TOKEN_KEY, v); } catch { /* egal */ }
  }

  connect() {
    clearTimeout(this._retryTimer);
    this._stopped = false;
    const scheme = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${scheme}://${location.host}/ws`);
    this.ws = ws;
    this._setStatus("connecting");
    ws.onopen = () => {
      const p = this.prefs;
      this.send("hello", { proto: PROTO, token: this._token, name: p.name, color: p.color, resume: this.resume });
      this.resume = null;
      this._pingTimer = setInterval(() => this.send("ping", { c: performance.now() }), 2000);
    };
    ws.onmessage = (ev) => {
      let msg;
      try { msg = JSON.parse(ev.data); } catch { return; }
      this._handle(msg.t, msg.d ?? {});
    };
    ws.onclose = (ev) => {
      clearInterval(this._pingTimer);
      if (this.ws === ws) this.ws = null;
      if (ev.code === CLOSE_REPLACED) {
        this._stopped = true;
        this._setStatus("replaced");
        return;
      }
      if (ev.code === CLOSE_LEFT) {
        this._stopped = true;
        this.forgetIdentity();
        this._setStatus("left");
        return;
      }
      if (this._stopped) return;
      this._setStatus("offline");
      this._retryTimer = setTimeout(() => this.connect(), this._retryMs);
      this._retryMs = Math.min(this._retryMs * 2, 5000);
    };
  }

  _handle(t, d) {
    if (t === "welcome") {
      this.me = d;
      this._token = d.token;
      this._retryMs = 500;
      this._setStatus("online");
    } else if (t === "pong") {
      this.rtt = performance.now() - d.c;
      this._emit("rtt", this.rtt);
      return;
    } else if (t === "error" && d.code === "proto") {
      location.reload();   // Seite aus dem Cache ist veraltet
      return;
    } else if (t === "error" && d.code === "full") {
      this._stopped = true;
      this._setStatus("full");
    }
    this._emit(t, d);
  }

  /** Nach Verlassen/Entfernen: nächster Beitritt ist ein neuer Spieler. */
  forgetIdentity() {
    try {
      storage("local")?.removeItem(TOKEN_KEY);
      storage("session")?.removeItem(TOKEN_KEY);
    } catch { /* egal */ }
    this.me = null;
  }

  send(t, d = {}) {
    if (this.ws?.readyState === WebSocket.OPEN) this.ws.send(JSON.stringify({ t, d }));
  }

  _setStatus(s) {
    this.status = s;
    this._emit("status", s);
  }
}
