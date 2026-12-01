// Lobby-UI: Spielerplakette, Name, Farbe, Spielerfelder 1–4, Spielauswahl und Spielleiter-Bereich.
// Der Server schickt lobby.state bei jeder Änderung vollständig; hier wird nur angezeigt.
import { dotText } from "/static/dots.js";

const $ = (id) => document.getElementById(id);

// KI-Schwierigkeit in drei Stufen → Wert 0…1 für create_ai
const LEVELS = { aus: null, leicht: 0.2, mittel: 0.5, schwer: 0.85 };
const levelName = (d) => (d == null ? "mittel" : d < 0.35 ? "leicht" : d < 0.7 ? "mittel" : "schwer");

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

export class LobbyView {
  constructor(client) {
    this.client = client;
    this.state = null;
    const name = $("name");
    const commitName = () => {
      const v = name.value.trim();
      if (v && v !== this.me?.name) {
        client.send("lobby.set_name", { name: v });
        client.savePrefs({ name: v });
      }
    };
    name.addEventListener("change", commitName);
    name.addEventListener("keydown", (e) => { if (e.key === "Enter") name.blur(); });

    $("colors").addEventListener("click", (e) => {
      const color = e.target.closest("[data-color]")?.dataset.color;
      if (!color || e.target.closest(".taken")) return;
      client.send("lobby.set_color", { color });
      client.savePrefs({ color });
    });
    $("fields").addEventListener("click", (e) => {
      const btn = e.target.closest("[data-number]");
      if (btn) client.send("lobby.set_number", { number: Number(btn.dataset.number) });
      const swap = e.target.closest("[data-swap]");
      if (swap) client.send("lobby.swap", { number: Number(swap.dataset.swap) });
    });
    $("leave").addEventListener("click", () => {
      if (confirm("Tisch wirklich verlassen? Deine Nummer wird frei.")) client.send("lobby.leave", {});
    });
    const area = $("game-area");
    area.addEventListener("click", (e) => {
      const game = e.target.closest("[data-game]")?.dataset.game;
      if (game) client.send("lobby.select_game", { game });
      const el = e.target.closest("[data-action]");
      if (!el) return;
      const a = el.dataset.action;
      if (a === "kick" && confirm(`${el.dataset.name} vom Tisch entfernen?`)) client.send("lobby.kick", { pid: el.dataset.pid });
      if (a === "host") {
        const pid = $("host-target").value;
        if (pid) client.send("lobby.set_host", { pid });
      }
      if (a === "start") client.send("lobby.start", {});
      if (a === "evening") {
        const games = [...area.querySelectorAll("[data-eve]:checked")].map((c) => c.dataset.eve);
        client.send("evening.start", { games });
      }
    });
    area.addEventListener("change", (e) => {
      if (e.target.dataset.aiNumber) {         // KI: aus / leicht / mittel / schwer
        const level = LEVELS[e.target.value];
        client.send("lobby.set_ai", { number: Number(e.target.dataset.aiNumber), enabled: Boolean(level), difficulty: level ?? 0.5 });
      }
      if (e.target.dataset.setting) {
        const settings = {};
        for (const el of area.querySelectorAll("[data-setting]")) {
          settings[el.dataset.setting] = el.dataset.type === "integer" ? Number(el.value) : el.value;
        }
        client.send("lobby.select_game", { game: this.state.game, settings });
      }
    });
  }

  get me() { return this.client.me; }
  get myPlayer() { return this.state?.players.find((p) => p.pid === this.me?.pid) ?? null; }

  render(state = this.state) {
    if (!state || !this.me) return;
    this.state = state;
    const me = this.me;
    const mine = this.myPlayer;
    const spectator = me.role === "spectator";
    const isHost = state.host === me.pid;
    if (mine?.color) document.documentElement.style.setProperty("--me", mine.color);

    // Plakette
    const plate = $("plate");
    plate.classList.toggle("watching", spectator);
    $("plate-number").innerHTML = spectator ? "" : dotText(mine?.number ?? "", `Spieler ${mine?.number ?? ""}`);
    $("plate-number").hidden = spectator;
    $("plate-role").textContent = spectator ? `Du schaust zu, Platz ${me.queue_pos ?? "?"} in der Warteschlange`
      : isHost ? `Spieler ${mine?.number ?? ""} und Spielleiter` : `Spieler ${mine?.number ?? ""}`;
    const name = $("name");
    const myName = mine?.name ?? state.queue.find((q) => q.pid === me.pid)?.name ?? me.name;
    if (document.activeElement !== name && myName) name.value = myName;

    const banner = $("banner");
    banner.hidden = !spectator;
    banner.textContent = spectator ? "Alle Nummern sind vergeben. Sobald eine frei wird, rückst du automatisch nach." : "";

    // Farben
    $("colors").hidden = spectator;
    const used = new Map(state.players.filter((p) => p.pid !== me.pid).map((p) => [p.color, p.name]));
    $("colors").innerHTML = state.colors.map((c) => {
      const cls = c === mine?.color ? "mine" : used.has(c) ? "taken" : "";
      const label = used.has(c) ? `vergeben an ${used.get(c)}` : "frei";
      return `<button class="swatch ${cls}" data-color="${c}" style="background:${c}" aria-label="Farbe ${c}, ${esc(label)}"></button>`;
    }).join("");

    // Spielerfelder: angeordnet wie an der Nordkante, in der Mitte sitzt die Statusanzeige
    const byNumber = Object.fromEntries(state.players.map((p) => [p.number, p]));
    const field = (n) => {
      const p = byNumber[n];
      const isMine = p?.pid === me.pid;
      const canTake = !spectator && !isMine && (!p || p.ai);
      // Besetzt von einem Menschen: tauschen (Spielleiter sofort, sonst wird gefragt)
      const canSwap = !spectator && !isMine && p && !p.ai && (p.connected || isHost);
      const cls = [p ? "taken" : "", isMine ? "mine" : "", p && !p.connected ? "off" : ""].join(" ");
      const tag = !p ? "frei" : isMine ? "Du" : p.ai ? `Computer, ${levelName(p.difficulty)}`
        : !p.connected ? "getrennt" : p.pid === state.host ? "Spielleiter" : "";
      const act = canTake ? `data-number="${n}"` : canSwap ? `data-swap="${n}"` : "disabled";
      return `<button class="field ${cls}" ${p ? `style="--c:${p.color}"` : ""} ${act}
        aria-label="Feld ${n}: ${p ? esc(p.name) : "frei"}">
        <span class="num">${dotText(n, "")}</span>
        <span class="who">${p ? esc(p.name) : ""}</span><span class="tag">${tag}</span></button>`;
    };
    $("fields").innerHTML = `${field(1)}${field(2)}<span class="fields-display">Anzeige</span>${field(3)}${field(4)}`;
    $("fields-hint").textContent = spectator ? "" : isHost
      ? "Die Felder leuchten am Tisch genauso. Tippe auf ein freies Feld, um die Nummer zu wechseln, oder auf einen Spieler, um mit ihm zu tauschen."
      : "Die Felder leuchten am Tisch genauso. Tippe auf ein freies Feld, um die Nummer zu wechseln, oder auf einen Spieler, um ihn zu fragen, ob er tauscht.";
    $("queue").textContent = state.queue.length ? `Warten: ${state.queue.map((q) => q.name).join(", ")}` : "";

    this.renderGames(state, isHost, byNumber);
  }

  renderGames(state, isHost, byNumber) {
    const area = $("game-area");
    const games = state.games ?? [];
    const selected = games.find((g) => g.id === state.game);
    const hostName = state.players.find((p) => p.pid === state.host)?.name;
    $("game-title").textContent = isHost ? "Was wollt ihr spielen?" : "Spiel";
    if (!isHost) {
      area.innerHTML = `<div class="card">${selected
        ? `<strong>${esc(selected.name)}</strong><p class="hint">${esc(selected.description)}</p>`
        : ""}<p class="hint">${esc(hostName ?? "Der Spielleiter")} wählt das Spiel und startet es.</p></div>`;
      return;
    }
    const focused = document.activeElement?.id;
    const keepTarget = $("host-target")?.value;
    // 2-Spieler-Spiele mit Turnier (LEDtris, Pixelflug) gehen mit bis zu 4 Spielern
    const asTour = (g) => g.tournament && g.max_players === 2;
    const count = (g) => {
      const max = asTour(g) ? 4 : g.max_players;
      const n = g.min_players === max ? `${max}` : `${g.min_players} bis ${max}`;
      return `${n} Spieler${asTour(g) ? " · ab 3 als Turnier" : ""}`;
    };
    const rows = games.map((g) => `
      <button class="game-row ${g.id === state.game ? "on" : ""}" data-game="${esc(g.id)}">
        <strong>${esc(g.name)}</strong><span>${g.id === state.game ? esc(g.description) : count(g)}</span>
      </button>`).join("") || '<p class="hint">Noch keine Spiele verfügbar.</p>';
    const tour = selected?.tournament ? '<p class="hint">Mit 3 oder 4 Spielern wird ein Turnier gespielt, jeder gegen jeden.</p>' : "";
    const ai = !selected || selected.supports_ai ? state.numbers.map((n) => {
      const p = byNumber[n];
      if (p && !p.ai) return "";
      const cur = p?.ai ? levelName(p.difficulty) : "aus";
      return `<label class="ai-pick">Feld ${n}
        <select class="select" data-ai-number="${n}">
          ${["aus", "leicht", "mittel", "schwer"].map((l) => `<option value="${l}" ${l === cur ? "selected" : ""}>${l === "aus" ? "frei lassen" : `Computer ${l}`}</option>`).join("")}
        </select></label>`;
    }).join("") : "";
    const others = state.players.filter((p) => !p.ai && p.pid !== this.me.pid);
    const manage = others.length ? `<details class="manage card">
      <summary>Spieler verwalten</summary>
      <ul class="list">${others.map((p) => `<li><span class="dot" style="background:${p.color}"></span>
        <span class="name">${esc(p.name)}</span>
        <button class="btn small" data-action="kick" data-pid="${p.pid}" data-name="${esc(p.name)}">Entfernen</button></li>`).join("")}</ul>
      <div class="host-row">
        <select id="host-target" class="select grow" aria-label="Neuer Spielleiter">
          ${others.filter((p) => p.connected).map((p) => `<option value="${p.pid}">${esc(p.name)}</option>`).join("")}
        </select>
        <button class="btn small" data-action="host">Spielleiter abgeben</button>
      </div></details>` : "";
    const wasOpen = area.querySelector("details.manage")?.open;
    const eveOpen = area.querySelector("details.eve")?.open;
    const eveChecked = new Set([...area.querySelectorAll("[data-eve]:checked")].map((c) => c.dataset.eve));
    area.innerHTML = `<div class="stack">
      <div class="games">${rows}</div>
      ${selected ? `${this.settingsForm(selected.settings, state.settings)}${tour}` : ""}
      ${ai ? `<div class="card"><div class="label">Computer spielt mit</div><div class="ai-picks">${ai}</div></div>` : ""}
      <button class="btn big primary" data-action="start" ${state.game ? "" : "disabled"}>${state.game ? "Spiel starten" : "Erst ein Spiel wählen"}</button>
      ${this.eveningCard(state, games)}
      ${manage}</div>`;
    if (wasOpen && area.querySelector("details.manage")) area.querySelector("details.manage").open = true;
    if (eveOpen && area.querySelector("details.eve")) area.querySelector("details.eve").open = true;
    for (const c of area.querySelectorAll("[data-eve]")) if (eveChecked.has(c.dataset.eve)) c.checked = true;
    if (keepTarget && others.some((p) => p.pid === keepTarget) && $("host-target")) $("host-target").value = keepTarget;
    if (focused) $(focused)?.focus();
  }

  // Spieleabend: mehrere Spiele nacheinander, Gesamtwertung über Platzpunkte
  eveningCard(state, games) {
    const n = state.players.length;
    const fits = (g) => g.ranked && ((g.min_players <= n && n <= g.max_players) || (g.max_players === 2 && n >= 3 && n <= 4));
    const list = games.filter(fits);
    if (n < 2 || !list.length) return "";
    return `<details class="eve card"><summary>Spieleabend: mehrere Spiele nacheinander</summary>
      <p class="hint">Die Spiele laufen in dieser Reihenfolge, jedes bringt Platzpunkte. Wer am Ende vorn liegt, gewinnt den Abend.</p>
      <ul class="eve-pick">${list.map((g) => `<li><label><input type="checkbox" data-eve="${esc(g.id)}"> ${esc(g.name)}
        ${g.max_players === 2 && n > 2 ? `<span class="hint">${n === 4 ? "als K.-o." : "jeder gegen jeden"}</span>` : ""}</label></li>`).join("")}</ul>
      <button class="btn big" data-action="evening" type="button">Spieleabend starten</button></details>`;
  }

  // Einfaches Formular aus dem JSON-Schema der Spieleinstellungen (Auswahllisten für enum und integer)
  settingsForm(schema, values) {
    const props = schema?.properties ?? {};
    const rows = Object.entries(props).map(([key, p]) => {
      const current = values?.[key] ?? p.default;
      let options = p.enum;
      if (!options && p.type === "integer" && p.minimum !== undefined && p.maximum !== undefined) {
        options = Array.from({ length: p.maximum - p.minimum + 1 }, (_, i) => p.minimum + i);
      }
      if (!options) return "";
      return `<label for="set-${key}">${esc(p.title ?? key)}</label>
        <select id="set-${key}" class="select" data-setting="${esc(key)}" data-type="${p.type}">
          ${options.map((o) => `<option value="${esc(o)}" ${o == current ? "selected" : ""}>${esc(o)}</option>`).join("")}
        </select>`;
    }).join("");
    return rows ? `<div class="settings">${rows}</div>` : "";
  }
}
