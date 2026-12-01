// Admin-Seite: PIN-Anmeldung, Übersicht (alle 3 s), Regler, Spieler entfernen, Ein/Aus.
const $ = (id) => document.getElementById(id);
const TOKEN_KEY = "gt_admin";
let token = null;
try { token = sessionStorage.getItem(TOKEN_KEY); } catch { /* egal */ }
let data = null;
let dragging = null;     // Regler, der gerade bewegt wird (nicht überschreiben)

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

async function api(path, body, method = "POST") {
  try {
    const r = await fetch(path, {
      method, cache: "no-store",
      headers: { "Content-Type": "application/json", ...(token ? { "X-Admin-Token": token } : {}) },
      body: method === "GET" ? undefined : JSON.stringify(body ?? {}),
    });
    const d = await r.json();
    if (d.code === "auth") logout();
    else if (!d.ok && d.error) toast(d.error, "error");
    return d;
  } catch {
    toast("Keine Verbindung zum Tisch", "error");
    return { ok: false };
  }
}

function logout() {
  token = null;
  try { sessionStorage.removeItem(TOKEN_KEY); } catch { /* egal */ }
  $("dash").hidden = true;
  $("login").hidden = false;
}

const fmt = {
  dur(s) {
    if (s == null) return "–";
    const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60);
    return h ? `${h} h ${m} min` : `${m} min`;
  },
  ms: (v) => (v == null ? "–" : `${v} ms`),
};

function render() {
  const d = data;
  $("login").hidden = true;
  $("dash").hidden = false;

  const players = d.members.filter((m) => m.role === "player");
  $("table-info").innerHTML = `${esc(d.playing ? `Spiel läuft: ${d.playing}` : d.app_state === "lobby" ? "Spieler sind am Tisch" : "Niemand am Tisch")}
    · ${players.length} Spieler · ${d.members.length - players.length} Zuschauer`;
  $("quit").hidden = !d.playing;

  $("members").innerHTML = d.members.map((m) => `
    <li class="${m.connected ? "" : "off"}">
      <span class="badge">${m.number ?? "Z"}</span>
      <span class="name">${esc(m.name)}</span>
      ${m.host ? '<span class="badge host">Spielleiter</span>' : ""}
      ${m.ai ? '<span class="badge">KI</span>' : ""}
      ${!m.connected ? '<span class="badge">getrennt</span>' : ""}
      <button class="btn small kick" data-pid="${m.pid}" data-name="${esc(m.name)}">entfernen</button>
    </li>`).join("") || "<li>Niemand am Tisch.</li>";

  const s = d.settings;
  const setSlider = (id, value, text) => {
    if (dragging !== id) $(id).value = value;
    $(`${id}-v`).textContent = text;
  };
  $("brightness").max = s.max_brightness;
  setSlider("brightness", s.brightness, `${Math.round(s.brightness * 100)} %`);
  setSlider("contrast", s.status_contrast, `${s.status_contrast}`);
  setSlider("volume", s.volume, `${Math.round(s.volume * 100)} %`);

  renderAnims(d.attract);
  renderDemo(d.demo);

  const sys = d.system, mx = d.matrix, g = d.game, lat = mx.input_to_led_ms;
  const rows = [
    ["Temperatur", sys.temp_c == null ? "–" : `${sys.temp_c} °C`, sys.temp_c > 75 ? "bad" : ""],
    ["Unterspannung", sys.undervoltage == null ? "–" : sys.undervoltage ? "JA" : "nein", sys.undervoltage ? "bad" : "ok"],
    ["Pi läuft seit", fmt.dur(sys.uptime_s)],
    ["Last (1/5/15 min)", sys.load.join(" / ")],
    ["Speicher frei", sys.memory_mb ? `${sys.memory_mb.MemAvailable} von ${sys.memory_mb.MemTotal} MB` : "–"],
    ["Dienst-Speicher", sys.rss_mb == null ? "–" : `${sys.rss_mb} MB (Spitze ${sys.rss_peak_mb})`],
    ["Matrix", `${mx.fps} FPS · ${mx.dropped} verworfen · SPI ${mx.write_ms} ms`],
    ["Eingabe → LED", lat ? `${lat.p50} ms (95 %: ${lat.p95})` : "–"],
    ["Tick (Spiel)", g && g.n ? `${g.p50} ms (95 %: ${g.p95}, max ${g.max}) · ${g.overruns} Überläufe` : "–"],
    ["Zustand", d.health ?? "alles in Ordnung", d.health ? "bad" : "ok"],
  ];
  $("system").innerHTML = rows.map(([k, v, cls]) => `<dt>${k}</dt><dd class="${cls ?? ""}">${esc(v)}</dd>`).join("");

  const n = d.net;
  $("net-info").textContent = n.available ? `${n.mode}${n.ssid ? ` · ${n.ssid}` : ""}${n.ip ? ` · ${n.ip}` : ""}` : "netd nicht erreichbar";
  $("power-hint").textContent = d.power === "simulate"
    ? "Entwicklungsmodus: Ausschalten wird nur simuliert (power = \"simulate\")." : "";
}

function renderAnims(a) {
  if (!a) return;
  const on = new Set(a.enabled);
  $("anims").innerHTML = a.available.map((x) => `
    <li>
      <label><input type="checkbox" data-anim="${x.id}" ${on.has(x.id) ? "checked" : ""}> ${esc(x.name)}</label>
      ${x.id === a.current ? '<span class="badge ok">läuft</span>' : ""}
      <button class="btn small" data-show="${x.id}" type="button">zeigen</button>
    </li>`).join("");
  const sel = $("interval");
  if (document.activeElement !== sel) {
    if (![...sel.options].some((o) => Number(o.value) === a.interval_s)) {
      sel.add(new Option(`${a.interval_s} s`, a.interval_s));
    }
    sel.value = String(a.interval_s);
  }
  $("shuffle").checked = a.shuffle;
  const cur = a.available.find((x) => x.id === a.current)?.name ?? a.current;
  $("anim-now").textContent = a.enabled.length > 1
    ? `Gerade: ${cur} · nächster Wechsel in ${a.next_in_s} s`
    : `Nur „${cur}“ ausgewählt – es wird nicht gewechselt.`;
}

function renderDemo(demo) {
  if (!demo) return;
  $("demo-on").checked = demo.enabled;
  const sel = $("demo-wait");
  if (document.activeElement !== sel) {
    if (![...sel.options].some((o) => Number(o.value) === demo.wait_min)) sel.add(new Option(`${demo.wait_min} min`, demo.wait_min));
    sel.value = String(demo.wait_min);
  }
  $("demo-now").textContent = demo.showing ? `Gerade läuft: ${demo.showing}` : `Gezeigt werden: ${demo.games.join(", ")}`;
}

async function saveDemo() {
  const d = await api("/api/admin/demo", { enabled: $("demo-on").checked, wait_min: Number($("demo-wait").value) });
  if (d.ok) renderDemo(d.demo);
}
$("demo-on").addEventListener("change", saveDemo);
$("demo-wait").addEventListener("change", saveDemo);
$("demo-show").addEventListener("click", async () => {
  if ((await api("/api/admin/demo/show")).ok) toast("Die Demo startet gleich auf dem Tisch.");
});

async function saveAnims(extra = {}) {
  const enabled = [...document.querySelectorAll("[data-anim]")].filter((c) => c.checked).map((c) => c.dataset.anim);
  if (!enabled.length) {
    toast("Mindestens eine Animation muss ausgewählt sein.", "error");
    poll();
    return;
  }
  const d = await api("/api/admin/attract", { enabled, interval_s: Number($("interval").value), shuffle: $("shuffle").checked, ...extra });
  if (d.ok) { data.attract = d.attract; renderAnims(d.attract); }
}

$("anims").addEventListener("change", (e) => { if (e.target.dataset.anim) saveAnims(); });
$("anims").addEventListener("click", async (e) => {
  const id = e.target.closest("[data-show]")?.dataset.show;
  if (!id) return;
  const d = await api("/api/admin/attract/show", { id });
  if (d.ok) { data.attract = d.attract; renderAnims(d.attract); toast("Wird jetzt auf dem Tisch gezeigt."); }
});
$("interval").addEventListener("change", () => saveAnims());
$("shuffle").addEventListener("change", () => saveAnims());

async function poll() {
  if (!token) { logout(); return; }
  const d = await api("/api/admin/overview", null, "GET");
  if (d.ok) { data = d; render(); }
}

$("pin-show").addEventListener("click", async () => {
  if ((await api("/api/admin/pin")).ok) toast("Die PIN steht jetzt auf der Statusanzeige.");
});
$("login-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const d = await api("/api/admin/login", { pin: $("pin").value });
  if (d.ok) {
    token = d.token;
    try { sessionStorage.setItem(TOKEN_KEY, token); } catch { /* egal */ }
    $("pin").value = "";
    poll();
  }
});

for (const [id, path, toNum] of [["brightness", "/api/admin/brightness", Number],
                                  ["contrast", "/api/admin/contrast", Number],
                                  ["volume", "/api/admin/volume", Number]]) {
  const el = $(id);
  el.addEventListener("input", () => { dragging = id; });
  el.addEventListener("change", async () => {
    dragging = null;
    await api(path, { value: toNum(el.value) });
    poll();
  });
}

$("members").addEventListener("click", async (e) => {
  const b = e.target.closest("[data-pid]");
  if (b && confirm(`${b.dataset.name} entfernen?`)) {
    if ((await api("/api/admin/kick", { pid: b.dataset.pid })).ok) poll();
  }
});
$("quit").addEventListener("click", async () => {
  if (confirm("Laufendes Spiel abbrechen?")) await api("/api/admin/quit");
});
for (const [id, action, question] of [["reboot", "reboot", "Den Tisch neu starten?"],
                                      ["poweroff", "poweroff", "Den Tisch herunterfahren? Danach nur durch Stecker ziehen und wieder einstecken einschaltbar."]]) {
  $(id).addEventListener("click", async () => {
    if (!confirm(question)) return;
    const d = await api("/api/admin/power", { action });
    if (d.ok) toast(d.simulated ? "Simuliert – im Entwicklungsmodus passiert nichts." :
      action === "poweroff" ? "Der Tisch fährt herunter …" : "Der Tisch startet neu …");
  });
}

// --- Bewertungen ---------------------------------------------------------------------------
let fbLoaded = false;

function avg(list) {
  return list.length ? list.reduce((a, b) => a + b, 0) / list.length : null;
}

function stat(label, values, max = 5, lowIsGood = false) {
  const a = avg(values);
  if (a == null) return "";
  const share = lowIsGood ? (max - a) / (max - 1) : (a - 1) / (max - 1);
  return `<span>${esc(label)}</span><span class="v ${share < 0.5 ? "low" : ""}">${a.toFixed(1).replace(".", ",")}
    <span class="bar"><span style="width:${Math.round(share * 100)}%"></span></span><span class="n">${values.length}×</span></span>`;
}

function renderFeedback(d) {
  const entries = d.entries;
  $("fb-count").textContent = entries.length
    ? `${entries.length} ${entries.length === 1 ? "Bogen" : "Bögen"}, zuletzt geändert ${new Date(entries[0].updated * 1000).toLocaleString("de-DE", { dateStyle: "short", timeStyle: "short" })}.`
    : "Noch keine Bewertungen.";
  if (!entries.length) { $("fb-summary").innerHTML = ""; return; }
  const who = (e) => e.answers.name || "ohne Namen";
  const parts = [];
  for (const sec of d.sections) {
    const out = [];
    for (const it of sec.items) {
      const vals = entries.map((e) => e.answers[it.id]).filter((v) => v != null);
      if (it.type === "scale") {
        const rows = it.rows.map(([rid, text]) => stat(text, vals.map((v) => v[rid]).filter(Number.isInteger))).join("");
        if (rows) out.push(`<div class="fb-stat">${rows}</div>`);
      } else if (it.type === "games") {
        for (const [gid, name] of it.rows) {
          const rows = it.cols.map(([cid, label]) => stat(label, vals.map((v) => v[gid]?.[cid]).filter(Number.isInteger))).join("");
          if (rows) out.push(`<div><h4>${esc(name)}</h4><div class="fb-stat">${rows}</div></div>`);
        }
      } else if (it.type === "grade") {
        if (vals.length) out.push(`<div><h4>${esc(it.q)}</h4><div class="fb-stat">${stat("Durchschnitt (1 = sehr gut)", vals, 6, true)}</div></div>`);
      } else if (it.type === "single") {
        if (!vals.length) continue;
        const rows = it.options.map((o, i) => {
          const n = vals.filter((v) => v === i).length;
          return `<span>${esc(o)}</span><span class="v">${n}<span class="bar"><span style="width:${Math.round((100 * n) / vals.length)}%"></span></span></span>`;
        }).join("");
        out.push(`<div><h4>${esc(it.q)}</h4><div class="fb-stat">${rows}</div></div>`);
      } else if (it.type === "text" && it.id !== "name") {
        const texts = entries.filter((e) => e.answers[it.id]);
        if (texts.length) out.push(`<div><h4>${esc(it.q)}</h4><ul class="fb-texts">${texts.map((e) =>
          `<li><span class="who">${esc(who(e))}</span>${esc(e.answers[it.id])}</li>`).join("")}</ul></div>`);
      } else if (it.type === "bugs") {
        const bugs = entries.flatMap((e) => (e.answers[it.id] ?? []).map((b) => ({ ...b, who: who(e) })))
          .sort((a, b) => String(a.time ?? "").localeCompare(String(b.time ?? "")));
        if (bugs.length) out.push(`<div><h4>${bugs.length} Fehlermeldungen</h4><ul class="fb-texts">${bugs.map((b) =>
          `<li><span class="who">${esc([b.time, b.game, b.who].filter(Boolean).join(" · "))}</span>${b.what ? `<strong>Gemacht:</strong> ${esc(b.what)}\n` : ""}${b.happened ? `<strong>Passiert:</strong> ${esc(b.happened)}` : ""}</li>`).join("")}</ul></div>`);
      }
    }
    if (out.length) parts.push(`<h3>${esc(sec.title)}</h3>${out.join("")}`);
  }
  $("fb-summary").innerHTML = parts.join("");
}

async function loadFeedback() {
  const d = await api("/api/admin/feedback", null, "GET");
  if (d.ok) { fbLoaded = true; renderFeedback(d); }
}
$("fb-load").addEventListener("click", loadFeedback);
$("fb-csv").addEventListener("click", async () => {
  try {
    const r = await fetch("/api/admin/feedback.csv", { cache: "no-store", headers: { "X-Admin-Token": token ?? "" } });
    if (!(r.headers.get("Content-Type") ?? "").startsWith("text/csv")) { logout(); return; }
    const url = URL.createObjectURL(await r.blob());
    const a = document.createElement("a");
    a.href = url;
    a.download = /filename="([^"]+)"/.exec(r.headers.get("Content-Disposition") ?? "")?.[1] ?? "bewertungen.csv";
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  } catch {
    toast("Keine Verbindung zum Tisch", "error");
  }
});
$("fb-clear").addEventListener("click", async () => {
  if (!confirm("Alle Bewertungen löschen? Vorher am besten die CSV herunterladen.")) return;
  const d = await api("/api/admin/feedback/clear");
  if (d.ok) { toast(`${d.deleted} Bögen gelöscht.`); loadFeedback(); }
});

poll();
setInterval(poll, 3000);
setInterval(() => { if (token && !fbLoaded) loadFeedback(); }, 1000);   // einmal nach dem Anmelden laden
