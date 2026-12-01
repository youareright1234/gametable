// Client-Shell: Startseite, Verbindung, Ansichten (Verbinden / Meldung / Lobby / Spiel / Zuschauer), Toasts.
import { GameTableClient } from "/static/sdk/gametable.js";
import { LobbyView } from "/static/lobby/lobby.js";
import { GameView, escapeHtml, playSound, vibrate } from "/static/game/game.js";
import { keepAwake, letSleep } from "/static/wake.js";
import { showWebViewHint } from "/static/webview.js";

const $ = (id) => document.getElementById(id);
const client = new GameTableClient();
const lobby = new LobbyView(client);
const game = new GameView(client);
let message = false;        // Meldungsansicht (voll / anderer Tab) hat Vorrang
let tourFinal = null;       // Endstand eines Turniers, bis man „Zurück zur Lobby“ tippt
let eveFinal = null;        // Endstand eines Spieleabends, bis man „Zurück zur Lobby“ tippt
let lastSpec = null;        // letzter Live-Stand (game.spectate) für die Turnieransicht

const VIEWS = ["start", "connecting", "message", "lobby", "game", "spectate", "tournament", "seating", "evening"];
const SIDE = { N: "Nordseite", E: "Ostseite", S: "Südseite", W: "Westseite" };
function show(view) {
  for (const v of VIEWS) $(`view-${v}`).hidden = v !== view;
}

// Welche Ansicht passt zum aktuellen Zustand?
function route() {
  if (message || !client.me) return;
  const st = lobby.state;
  if (game.active) show("game");
  else if (st?.seating) show("seating");
  else if (tourFinal || st?.tournament) show("tournament");
  else if (eveFinal || (st?.evening && !st.evening.playing)) show("evening");
  else if (st?.playing) show("spectate");
  else show("lobby");
}

function showMessage(title, text, action, onAction) {
  message = true;
  $("msg-title").textContent = title;
  $("msg-text").textContent = text;
  const btn = $("msg-action");
  btn.textContent = action;
  btn.onclick = () => { message = false; onAction(); };
  show("message");
}

// --- Startseite: erst hier meldet man sich bewusst am Tisch an -----------------------------
let tableTimer = null;

function showStart(notice = null, level = "info") {
  message = false;
  game.unload();
  $("conn").hidden = true;
  const banner = $("start-notice");
  banner.hidden = !notice;
  banner.textContent = notice ?? "";
  banner.className = `banner ${level === "warn" ? "warn" : ""}`;
  $("start-name").value = client.prefs.name ?? "";
  showWebViewHint($("start-webview"));
  show("start");
  loadTable();
  clearInterval(tableTimer);
  tableTimer = setInterval(loadTable, 5000);
}

async function loadTable() {
  if ($("view-start").hidden) { clearInterval(tableTimer); return; }
  try {
    const t = await (await fetch("/api/table", { cache: "no-store" })).json();
    const who = t.players === 0 ? "Noch niemand am Tisch. Fang an!"
      : `${t.players} ${t.players === 1 ? "Person" : "Personen"} am Tisch${t.ai ? `, dazu ${t.ai} Computer` : ""}.`;
    const seats = t.free > 0 ? ` Noch ${t.free} ${t.free === 1 ? "Platz" : "Plätze"} frei.`
      : " Alle Plätze sind belegt, du kannst zuschauen.";
    $("start-info").textContent = (t.playing ? `Gerade läuft ${t.playing}. ` : "") + who + (t.players ? seats : "");
    // Dieses Handy war eben noch am Tisch, hat aber sein Token nicht mehr (anderer Browser, privater Tab …)
    const r = t.resume;
    $("start-resume").hidden = !r;
    if (r) {
      $("start-resume-btn").textContent = `Weiter als ${r.name}${r.number ? ` (Spieler ${r.number})` : ""}`;
      $("start-resume-btn").dataset.pid = r.pid;
      $("start-resume").style.setProperty("--c", r.color ?? "#ffffff");
    }
  } catch {
    $("start-info").textContent = "Der Tisch antwortet gerade nicht.";
  }
}

function joinTable(resume = null) {
  clearInterval(tableTimer);
  client.resume = resume;
  $("conn").hidden = false;
  show("connecting");
  keepAwake();               // Tipp auf den Knopf ist die Geste, die das Wachhalten erlaubt
  client.connect();
}

$("start-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const name = $("start-name").value.trim();
  if (name) client.savePrefs({ name });
  joinTable();
});
$("start-resume-btn").addEventListener("click", (e) => joinTable(e.currentTarget.dataset.pid));

function toast(text, level = "info") {
  const el = document.createElement("div");
  el.className = `toast ${level}`;
  el.textContent = text;
  $("toasts").append(el);
  setTimeout(() => el.remove(), 3500);
}

function setConn(text, cls) {
  const el = $("conn");
  el.textContent = text;
  el.className = `pill ${cls}`;
}

// --- Verbindung --------------------------------------------------------------------------
client.on("status", (s) => {
  if (s === "online") return;   // Anzeige folgt mit rtt
  if (s === "connecting") setConn("verbinde …", "wait");
  if (s === "offline") {
    setConn("getrennt", "bad");
    if (!client.me) show("connecting");
  }
  if (s === "replaced") {
    setConn("getrennt", "bad");
    game.unload();
    showMessage("In einem anderen Tab geöffnet", "Dieser Tab ist nicht mehr verbunden.", "Hier weiterspielen", () => client.connect());
  }
  if (s === "left") {
    letSleep();
    showStart(lastBye === "kicked"
      ? "Du wurdest vom Tisch entfernt. Du kannst dich jederzeit wieder anmelden."
      : "Du hast dich vom Tisch abgemeldet. Dein Platz ist jetzt frei.", lastBye === "kicked" ? "warn" : "info");
    lastBye = null;
  }
  if (s === "full") {
    showStart("Der Tisch ist voll, auch alle Zuschauerplätze sind belegt. Versuch es gleich noch einmal.", "warn");
  }
});

client.on("rtt", (ms) => setConn(`${Math.round(ms)} ms`, ms < 80 ? "ok" : "wait"));

let lastRole = null;
let lastBye = null;
client.on("bye", (d) => { lastBye = d.reason; });
client.on("welcome", (d) => {
  if (lastRole === "spectator" && d.role === "player") toast("Ein Platz ist frei geworden – du spielst mit!");
  lastRole = d.role;
  setConn("verbunden", "ok");
  keepAwake();
  lobby.render();
  route();
});

// --- Lobby -------------------------------------------------------------------------------------
client.on("lobby.state", (state) => {
  lobby.render(state);
  if (state.tournament) { tourFinal = null; renderTournament(state.tournament); }
  if (state.seating) renderSeating(state);
  if (state.evening) { eveFinal = null; renderEvening(state.evening, null, state.host === client.me?.pid); }
  game.setHost(state.host === client.me?.pid);
  if (!state.playing && game.active) {
    const text = game.lastResult?.text;
    game.unload();
    if (text) toast(text);
  }
  if (state.playing) $("spec-game").textContent = state.games.find((g) => g.id === state.playing)?.name ?? "ein Spiel";
  route();
});
client.on("notice", (d) => toast(d.text, d.level === "warn" ? "warn" : "info"));

// --- Platztausch: ein anderer Spieler fragt, ob wir die Nummern tauschen ------------------------------
// Bewusst kein confirm(): Das hält die Seite an, Pings bleiben aus und der Tisch hält uns für getrennt.
let swapFrom = null;
client.on("swap.ask", (d) => {
  swapFrom = d.pid;
  $("swap-ask-text").textContent = `${d.name} (Spieler ${d.number}) möchte mit dir tauschen. Du wärst dann Spieler ${d.number}.`;
  $("swap-ask").style.setProperty("--c", d.color ?? "#ffffff");
  $("swap-ask").hidden = false;
  vibrate([80, 60, 80]);
  playSound("countdown");
});
function answerSwap(accept) {
  if (swapFrom) client.send("lobby.swap_answer", { pid: swapFrom, accept });
  swapFrom = null;
  $("swap-ask").hidden = true;
}
$("swap-yes").addEventListener("click", () => answerSwap(true));
$("swap-no").addEventListener("click", () => answerSwap(false));
client.on("lobby.state", (state) => {
  // Anfrage verfällt, sobald ein Spiel startet oder der Fragende nicht mehr mitspielt
  if (swapFrom && (state.playing || state.seating || !state.players.some((p) => p.pid === swapFrom))) {
    swapFrom = null;
    $("swap-ask").hidden = true;
  }
});

// --- Vibration testen: Handys, die nichts spüren lassen, liegen fast immer an den Einstellungen ------
if ("vibrate" in navigator) {
  $("vibe-test").hidden = false;
  $("vibe-test").addEventListener("click", () => {
    const ok = vibrate([200, 100, 200]);
    toast(ok ? "Gespürt? Wenn nicht: Lautlos-Modus und Vibration in den Handy-Einstellungen prüfen."
      : "Der Browser lässt keine Vibration zu.", ok ? "info" : "warn");
  });
}
client.on("error", (d) => { if (d.code !== "full") toast(d.msg ?? d.code, "error"); });

// --- Spiel -----------------------------------------------------------------------------------------
client.on("game.load", async (d) => {
  game.lastResult = null;
  await game.load(d);
  route();
});
client.on("game.countdown", (d) => game.countdown(d.seconds));
client.on("game.view", (d) => game.emit("view", d));
client.on("game.event", (d) => game.emit("event", d));
client.on("game.paused", (d) => game.paused(d));
client.on("game.over", (d) => {
  game.lastResult = d.result;
  if (d.result === null) {          // abgebrochen
    game.unload();
    toast("Das Spiel wurde beendet.");
    route();
  } else {
    game.over(d.result);
  }
});
client.on("fx", (d) => {
  if (d.sound) playSound(d.sound, game.loaded?.game);
  if (d.vibrate) vibrate(d.vibrate);
});
client.on("game.spectate", (d) => {
  lastSpec = d;
  if (lobby.state?.tournament) renderTournament(lobby.state.tournament);
  // Leben als Punkte (Pong) oder Punktestand als Zahl, je Spielernummer
  const values = d.lives ?? d.scores ?? {};
  const show = (n) => (d.lives ? "●".repeat(n) : String(n));
  $("spec-scores").innerHTML = Object.entries(values).map(([number, n]) =>
    `<li><span class="badge">${number}</span><span class="name">${escapeHtml(d.names?.[number] ?? number)}</span>
     <span>${show(n)}</span></li>`).join("") || "<li>–</li>";
});

// --- Platzwahl: nach „Spiel starten“, wenn das Spiel Tischseiten braucht --------------------------
$("seat-confirm").addEventListener("click", () => client.send("seat.confirm", {}));
$("seat-cancel").addEventListener("click", () => client.send("seat.cancel", {}));
$("seat-map").addEventListener("click", (e) => {
  const seat = e.target.closest("[data-pick]")?.dataset.pick;
  if (seat) client.send("seat.pick", { seat });
});

function renderSeating(state) {
  const s = state.seating;
  const me = client.me?.pid;
  const mine = s.seats[me];
  const byPid = Object.fromEntries(state.players.map((p) => [p.pid, p]));
  const bySide = Object.fromEntries(Object.entries(s.seats).map(([pid, seat]) => [seat, byPid[pid]]));
  $("seat-title").textContent = mine ? `Stell dich an die ${SIDE[mine]}` : `${s.name} startet gleich`;
  $("seat-hint").textContent = !mine ? "Die Spieler gehen gerade an ihre Plätze."
    : s.fixed ? `Bei ${s.name} sind die Seiten fest vorgegeben.` : "Lieber eine andere Seite? Tippe auf eine freie Seite am Tisch.";
  $("seat-map").innerHTML = ["N", "W", "E", "S"].map((side) => {
    const p = bySide[side];
    const isMine = p?.pid === me;
    const free = !p && !s.fixed && mine;
    const swap = p?.ai && !s.fixed && mine;
    return `<button class="seat ${p ? "taken" : ""} ${swap ? "ai" : ""}" data-seat="${side}" ${p ? `style="--c:${p.color}"` : ""}
      ${free || swap ? `data-pick="${side}"` : "disabled"}>
      <span>${p ? (isMine ? "Du" : escapeHtml(p.name)) : ""}</span>
      <span class="tag">${SIDE[side].replace("seite", "")}${s.confirmed.includes(p?.pid) ? " ✓" : ""}</span></button>`;
  }).join("") + `<div class="surface"><span>Anzeige</span></div>`;
  const done = s.confirmed.includes(me);
  const btn = $("seat-confirm");
  btn.hidden = !mine;
  btn.disabled = done;
  btn.textContent = done ? "Du stehst bereit ✓" : "Ich stehe hier";
  const open = Object.keys(s.seats).filter((pid) => !s.confirmed.includes(pid) && !byPid[pid]?.ai);
  $("seat-waiting").innerHTML = open.filter((pid) => pid !== me).map((pid) =>
    `<li><span class="dot" style="background:${byPid[pid]?.color}"></span>Warte auf ${escapeHtml(byPid[pid]?.name ?? "")}</li>`).join("");
  $("seat-cancel").hidden = state.host !== me;
}

// --- Turnier (jeder gegen jeden) -----------------------------------------------------------------
client.on("tour.over", (d) => {
  tourFinal = d;
  lastSpec = null;
  renderTournament(d.tournament, d.result);
  route();
});
$("tour-ready").addEventListener("click", () => client.send("tour.ready", {}));
$("tour-back").addEventListener("click", () => { tourFinal = null; route(); });
$("tour-quit").addEventListener("click", () => {
  if (confirm("Das ganze Turnier abbrechen?")) client.send("game.quit", {});
});

function renderTournament(t, final = null) {
  const me = client.me?.pid;
  const byPid = Object.fromEntries(t.players.map((p) => [p.pid, p]));
  const who = (pid) => `<span class="who"><span class="dot" style="background:${byPid[pid].color}"></span>${escapeHtml(byPid[pid].name)}</span>`;
  const done = t.matches.filter((m) => m.done).length;
  $("tour-title").textContent = `${t.name}-Turnier`;
  $("tour-progress").textContent = final ? "· beendet" : `· Partie ${Math.min(done + 1, t.matches.length)} von ${t.matches.length}`;

  const m = t.current === null ? null : t.matches[t.current];
  $("tour-next-card").hidden = Boolean(final) || !m;
  $("tour-final").hidden = !final;
  if (final) {
    const won = final.winners.includes(me);
    $("tour-final-title").textContent = won ? `Du hast gewonnen! 🏆 ${final.text}` : final.text;
  }
  if (m && !final) {
    const [sa, sb] = t.seats;
    const live = t.running && lastSpec?.scores;
    const score = (pid) => (live ? ` <span class="score">${lastSpec.scores[byPid[pid].number] ?? 0}</span>` : "");
    $("tour-next-label").textContent = t.running
      ? `Läuft gerade${lastSpec?.time_left != null ? ` · noch ${Math.floor(lastSpec.time_left / 60)}:${String(lastSpec.time_left % 60).padStart(2, "0")}` : ""}`
      : "Nächste Partie";
    $("tour-next").innerHTML = `${who(m.a)}${score(m.a)}<span class="vs">gegen</span>${score(m.b)}${who(m.b)}`;
    const mine = m.a === me || m.b === me;
    const btn = $("tour-ready");
    btn.hidden = !mine || t.running;
    if (mine && !t.running) {
      const iReady = t.ready.includes(me);
      btn.disabled = iReady;
      btn.textContent = iReady ? "Du stehst bereit ✓" : "Ich stehe hier";
    }
    const other = m.a === me ? m.b : m.a;
    let hint = "";
    if (t.running) hint = mine ? "" : "Schau zu – der Live-Stand steht oben.";
    else if (mine) hint = t.ready.includes(me) ? `Warte auf ${byPid[other].name} …` : `Stell dich an die ${SIDE[m.a === me ? sa : sb]}.`;
    else {
      const next = t.matches.findIndex((x, i) => i > t.current && !x.done && (x.a === me || x.b === me));
      hint = next < 0 ? "Du hast alle deine Partien gespielt." : `Du bist in Partie ${next + 1} wieder dran.`;
    }
    $("tour-hint").textContent = hint;
  }

  $("tour-table").innerHTML = t.table.map((r) => `
    <tr class="${r.pid === me ? "me" : ""} ${r.gone ? "gone" : ""}">
      <td>${r.rank}.</td><td class="l">${who(r.pid)}</td><td>${r.wins}</td><td>${r.draws}</td><td>${r.losses}</td><td>${r.points}</td>
    </tr>`).join("");
  $("tour-matches").innerHTML = t.matches.map((x, i) => {
    const name = (pid) => (x.done && x.winner === pid ? `<span class="win">${escapeHtml(byPid[pid].name)}</span>` : escapeHtml(byPid[pid].name));
    const res = x.done ? (x.forfeit ? " · kampflos" : ` · ${x.scores[x.a] ?? 0}:${x.scores[x.b] ?? 0}${x.winner ? "" : " unentschieden"}`) : "";
    return `<li class="${x.done ? "done" : i === t.current ? "now" : ""}">${name(x.a)} – ${name(x.b)}${res}</li>`;
  }).join("");
  $("tour-quit").hidden = Boolean(final) || lobby.state?.host !== me;
}

// --- Spieleabend: Zwischenstand zwischen den Spielen ------------------------------------------------
client.on("evening.over", (d) => {
  eveFinal = d;
  renderEvening(d.evening, d.result, false);
  route();
});
$("eve-start").addEventListener("click", () => client.send("evening.next", {}));
$("eve-back").addEventListener("click", () => { eveFinal = null; route(); });
$("eve-end").addEventListener("click", () => {
  if (confirm("Den ganzen Spieleabend beenden?")) client.send("evening.end", {});
});

function renderEvening(e, final, isHost) {
  const me = client.me?.pid;
  const fmt = (v) => String(Math.round(v * 10) / 10).replace(".", ",");
  const played = e.results.length;
  $("eve-title").textContent = final ? "Spieleabend vorbei" : "Spieleabend";
  $("eve-progress").textContent = final ? `${played} Spiele gespielt`
    : `Spiel ${Math.min(played + 1, e.games.length)} von ${e.games.length}`;
  const last = e.results.at(-1);
  $("eve-last").hidden = !last || Boolean(final);
  if (last) {
    const byPid = Object.fromEntries(e.standings.map((r) => [r.pid, r]));
    $("eve-last").innerHTML = `<div class="label">${escapeHtml(last.name)}</div><p>${escapeHtml(last.text)}</p>
      <ul class="list">${last.order.map((pid) => `<li><span class="dot" style="background:${byPid[pid]?.color}"></span>
        <span class="name">${escapeHtml(byPid[pid]?.name ?? "")}</span><b>+${fmt(last.points[pid])}</b></li>`).join("")}</ul>`;
  }
  $("eve-table").innerHTML = e.standings.map((r) => `
    <tr class="${r.pid === me ? "me" : ""} ${r.gone ? "gone" : ""}">
      <td>${r.rank}.</td><td class="l"><span class="who"><span class="dot" style="background:${r.color}"></span>${escapeHtml(r.name)}</span></td>
      <td>${fmt(r.points)}</td></tr>`).join("");
  $("eve-next-card").hidden = Boolean(final) || !e.next;
  $("eve-next").textContent = e.next ?? "";
  $("eve-start").hidden = !isHost;
  $("eve-hint").textContent = isHost ? "" : "Der Spielleiter startet das nächste Spiel.";
  $("eve-final").hidden = !final;
  if (final) {
    const won = final.winners.includes(me);
    $("eve-final-title").textContent = won ? `Du hast den Abend gewonnen! 🏆` : final.text;
  }
  $("eve-plan").innerHTML = e.games.map((g, i) => `<li class="${i < played ? "done" : i === played && !final ? "now" : ""}">${escapeHtml(g)}${
    e.results[i] ? ` · ${escapeHtml(e.standings.find((r) => r.pid === e.results[i].order[0])?.name ?? "")} vorn` : ""}</li>`).join("");
  $("eve-end").hidden = Boolean(final) || !isHost;
}

// Schon angemeldet (Neuladen, Handy aus dem Standby)? Dann direkt zurück an den Tisch.
if (client.hasSession) {
  show("connecting");
  client.connect();
} else {
  showStart();
}
