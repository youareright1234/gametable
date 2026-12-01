// WLAN-Portal: zeigt je nach Netzwerkzustand Einrichtung, Offline, Online oder Fortschritt.
// Holt den Zustand alle 2 s über /api/net; Aktionen gehen per POST an /api/net/*.

import { inAppWebView, showWebViewHint } from "/static/webview.js";

const $ = (id) => document.getElementById(id);
const MODES = {
  connecting_known: ["verbinde …", "wait"], scanning: ["suche …", "wait"],
  hotspot_setup: ["Einrichtung", "wait"], hotspot_offline: ["offline", "ok"],
  connecting_new: ["verbinde …", "wait"], online: ["online", "ok"],
};
let data = null;
let selected = null;        // gewähltes Netz
let adminAction = null;     // "setup" (offline/online → Einrichtung)

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function toast(text, level = "info") {
  const el = document.createElement("div");
  el.className = `toast ${level}`;
  el.textContent = text;
  $("toasts").append(el);
  setTimeout(() => el.remove(), 4000);
}

async function post(path, body = {}) {
  try {
    const r = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const d = await r.json();
    if (!d.ok) toast(d.error ?? "Fehlgeschlagen", "error");
    return d;
  } catch {
    toast("Keine Verbindung zum Tisch", "error");
    return { ok: false };
  }
}

function bars(signal) {
  const n = Math.max(1, Math.round(signal / 25));
  return "▂▄▆█".slice(0, n).padEnd(4, "·");
}

function render() {
  if (!data) return;
  const st = data.state;
  const [label, cls] = MODES[st.mode] ?? [st.mode, "wait"];
  $("mode").textContent = data.available ? label : "netd fehlt";
  $("mode").className = `pill ${data.available ? cls : "bad"}`;
  document.querySelectorAll(".ap").forEach((el) => { el.textContent = st.ap_ssid; });

  const err = $("error");
  err.hidden = !st.error;
  err.textContent = st.error ? `Verbinden fehlgeschlagen – ${st.error}` : "";

  const show = (id, on) => { $(id).hidden = !on; };
  const busy = ["connecting_known", "scanning", "connecting_new"].includes(st.mode);
  show("sec-setup", st.mode === "hotspot_setup");
  show("sec-offline", st.mode === "hotspot_offline");
  show("sec-online", st.mode === "online");
  show("sec-busy", busy);
  show("sec-admin", (st.mode === "hotspot_offline" || st.mode === "online") && data.available);

  if (busy) {
    $("busy-text").textContent = st.mode === "connecting_new"
      ? `Verbinde mit „${st.ssid}“ … Kommt der Tisch nicht zurück, ist er verbunden – die neue Adresse steht auf der Anzeige.`
      : st.mode === "scanning" ? "Suche WLANs …" : "Verbinde mit bekanntem WLAN …";
  }
  if (st.mode === "online") {
    $("online-ssid").textContent = st.ssid ?? "?";
    $("online-ip").textContent = st.ip ?? "";
    $("admin-title").textContent = "WLAN wechseln";
    $("admin-hint").textContent = "Der Tisch startet dann den Hotspot – alle Handys verlieren kurz die Verbindung. Dafür brauchst du die PIN.";
  } else if (st.mode === "hotspot_offline") {
    $("admin-title").textContent = "WLAN einrichten";
    $("admin-hint").textContent = "Zurück zur WLAN-Auswahl. Dafür brauchst du die PIN.";
  }
  adminAction = "setup";

  if (st.mode === "hotspot_setup") renderNetworks();
}

function renderNetworks() {
  const nets = data.scan.networks ?? [];
  $("networks").innerHTML = nets.length
    ? nets.map((n, i) => `<li><button type="button" data-i="${i}" class="${selected?.ssid === n.ssid ? "sel" : ""}">
        <span class="ssid">${esc(n.ssid)}</span><span>${n.secure ? "🔒" : ""}</span>
        <span class="sig" aria-label="Signal ${n.signal} %">${bars(n.signal)}</span></button></li>`).join("")
    : `<li class="empty">Keine WLANs gefunden. „Neu scannen“ oder Namen selbst eingeben.</li>`;
  const age = data.scan.age_s;
  $("scan-age").textContent = age == null ? "" : `Liste von vor ${age < 60 ? `${age} s` : `${Math.round(age / 60)} min`}.`;
}

function choose(net) {
  selected = net;
  $("connect").hidden = false;
  $("ssid").value = net?.ssid ?? "";
  $("ssid").readOnly = !!net;
  $("psk").value = "";
  $("psk").required = !net || net.secure;
  $("psk-hint").textContent = net && !net.secure ? "(offenes WLAN, kein Passwort)" : "(8–63 Zeichen)";
  (net ? $("psk") : $("ssid")).focus();
  renderNetworks();
}

$("networks").addEventListener("click", (e) => {
  const b = e.target.closest("button[data-i]");
  if (b) choose(data.scan.networks[Number(b.dataset.i)]);
});
$("manual").addEventListener("click", () => choose(null));
$("show-psk").addEventListener("click", () => {
  const p = $("psk");
  p.type = p.type === "password" ? "text" : "password";
});
$("connect").addEventListener("submit", async (e) => {
  e.preventDefault();
  const r = await post("/api/net/connect", { ssid: $("ssid").value, psk: $("psk").value });
  if (r.ok) toast("Verbinde …");
  poll();
});
$("rescan").addEventListener("click", async () => {
  if (!confirm("Der Hotspot ist dabei einige Sekunden weg. Danach ggf. neu mit „" + data.state.ap_ssid + "“ verbinden.")) return;
  await post("/api/net/rescan");
  poll();
});
$("offline").addEventListener("click", async () => {
  // Im Anmeldefenster nicht weiterleiten: dort erst in den Browser wechseln (Vibration, Wischen)
  if ((await post("/api/net/offline")).ok && !inAppWebView()) location.href = "/";
});
$("pin-show").addEventListener("click", async () => {
  if ((await post("/api/admin/pin")).ok) toast("Die PIN steht jetzt auf der Statusanzeige am Tisch.");
});
$("admin-go").addEventListener("click", async () => {
  if (adminAction !== "setup") return;
  if (data.state.mode === "online"
      && !confirm("Wirklich das WLAN wechseln? Alle Handys verlieren die Verbindung, bis sie sich mit „" + data.state.ap_ssid + "“ verbinden.")) return;
  const r = await post("/api/net/setup", { pin: $("pin").value });
  if (r.ok) $("pin").value = "";
  poll();
});

async function poll() {
  try {
    data = await (await fetch("/api/net", { cache: "no-store" })).json();
    render();
  } catch { /* Tisch gerade nicht erreichbar, z. B. beim WLAN-Wechsel */ }
}

if (showWebViewHint($("offline-webview"))) $("offline-go").classList.remove("primary");
poll();
setInterval(poll, 2000);
