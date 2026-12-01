// Bewertungsbogen: baut sich aus /api/feedback/form, ein Bogen je Handy, speichert automatisch.
// Die Bogen-ID liegt im localStorage; ohne localStorage gilt der Bogen nur, solange die Seite offen ist.
const $ = (id) => document.getElementById(id);
const ID_KEY = "gt_feedback_id";
const BACKUP_KEY = "gt_feedback_backup";
const SAVE_DELAY_MS = 800;

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

function toast(text, level = "info") {
  const el = document.createElement("div");
  el.className = `toast ${level}`;
  el.textContent = text;
  $("toasts").append(el);
  setTimeout(() => el.remove(), 4000);
}

function store(key, value) {
  try {
    if (value === undefined) return localStorage.getItem(key);
    if (value === null) localStorage.removeItem(key);
    else localStorage.setItem(key, value);
  } catch { /* privater Modus: dann eben ohne */ }
  return null;
}

function newId() {
  const b = new Uint8Array(18);
  crypto.getRandomValues(b);
  return btoa(String.fromCharCode(...b)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

const fid = store(ID_KEY) || newId();
store(ID_KEY, fid);

let sections = [];
let answers = {};
let saveTimer = null;
let dirty = false;
let version = 0;          // zählt Änderungen; das Backup verschwindet erst, wenn alles gespeichert ist

// --- Speichern -------------------------------------------------------------------------------
function pill(text, cls = "") {
  const el = $("saved");
  el.textContent = text;
  el.className = `pill ${cls}`;
}

function changed() {
  dirty = true;
  version += 1;
  store(BACKUP_KEY, JSON.stringify(answers));
  pill("speichert …", "wait");
  clearTimeout(saveTimer);
  saveTimer = setTimeout(save, SAVE_DELAY_MS);
  update();
}

async function save() {
  clearTimeout(saveTimer);
  const v = version;
  try {
    const r = await fetch(`/api/feedback/${fid}`, {
      method: "PUT", cache: "no-store", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ answers }),
    });
    const d = await r.json();
    if (!d.ok) throw new Error(d.error);
    if (v === version) {
      dirty = false;
      store(BACKUP_KEY, null);                  // nichts mehr offen
    }
    const t = new Date();
    pill(`gespeichert ${String(t.getHours()).padStart(2, "0")}:${String(t.getMinutes()).padStart(2, "0")}`, "ok");
    return true;
  } catch {
    pill("nicht gespeichert", "bad");
    saveTimer = setTimeout(save, 10000);       // später noch einmal versuchen
    return false;
  }
}

// --- Fortschritt -------------------------------------------------------------------------------
function visible(it) {
  return !it.when || answers[it.when[0]] === it.when[1];
}

function answered(it) {
  const v = answers[it.id];
  if (v == null || v === "") return false;
  if (Array.isArray(v)) return v.length > 0;
  if (typeof v === "object") return Object.keys(v).length > 0;
  return true;
}

function update() {
  let total = 0, done = 0;
  for (const s of sections) {
    const its = s.items.filter(visible);
    const n = its.filter(answered).length;
    total += its.length;
    done += n;
    document.querySelector(`.fb-toc a[href="#s-${s.id}"]`)?.classList.toggle("full", n === its.length);
  }
  $("progress").firstElementChild.style.width = `${total ? (100 * done) / total : 0}%`;
  for (const el of document.querySelectorAll("[data-when]")) {
    const [id, val] = JSON.parse(el.dataset.when);
    el.hidden = answers[id] !== val;
  }
}

// --- Bausteine ---------------------------------------------------------------------------------
function dots(n, value, attrs) {
  return `<div class="fb-dots" style="--n:${n}">${Array.from({ length: n }, (_, i) => i + 1).map((v) =>
    `<button class="btn fb-dot" type="button" ${attrs} data-v="${v}" aria-pressed="${value === v}" aria-label="${v}">${v}</button>`).join("")}</div>`;
}

const RENDER = {
  text(it) {
    const v = esc(answers[it.id] ?? "");
    const field = it.short
      ? `<input class="input" data-text="${it.id}" maxlength="200" value="${v}">`
      : `<textarea class="input" data-text="${it.id}" maxlength="1000" rows="3">${v}</textarea>`;
    return `<p class="q"><label>${esc(it.q)}</label></p>${it.hint ? `<p class="hint">${esc(it.hint)}</p>` : ""}${field}`;
  },
  single(it) {
    return `<p class="q">${esc(it.q)}</p>${it.hint ? `<p class="hint">${esc(it.hint)}</p>` : ""}
      <div class="fb-opts" role="group">${it.options.map((o, i) =>
        `<button class="btn fb-opt" type="button" data-single="${it.id}" data-v="${i}" aria-pressed="${answers[it.id] === i}">${esc(o)}</button>`).join("")}</div>`;
  },
  grade(it) {
    return `<p class="q">${esc(it.q)}</p>${dots(6, answers[it.id], `data-grade="${it.id}"`)}
      <div class="fb-ends"><span>sehr gut</span><span>ungenügend</span></div>`;
  },
  scale(it) {
    const cur = answers[it.id] ?? {};
    return it.rows.map(([rid, text]) => `<div class="fb-row">
        <p class="stmt">${esc(text)}</p>${dots(5, cur[rid], `data-scale="${it.id}" data-row="${rid}"`)}
      </div>`).join("") + `<div class="fb-ends"><span>1 = ${esc(it.low)}</span><span>5 = ${esc(it.high)}</span></div>`;
  },
  games(it) {
    const cur = answers[it.id] ?? {};
    return it.rows.map(([gid, name]) => `<div class="fb-game"><strong>${esc(name)}</strong>
      ${it.cols.map(([cid, label, low, high]) => `<p class="lbl">${esc(label)} <span>(1 = ${esc(low)}, 5 = ${esc(high)})</span></p>
        ${dots(5, cur[gid]?.[cid], `data-game="${it.id}" data-row="${gid}" data-col="${cid}"`)}`).join("")}
      </div>`).join("");
  },
  bugs(it) {
    const list = answers[it.id] ?? [];
    const games = ["", ...it.games, "Lobby / Spielauswahl", "Etwas anderes"];
    return `<p class="q">Was ist schiefgegangen?</p>
      <p class="hint">Am wichtigsten: Was hast du gemacht, was ist passiert? Die Uhrzeit hilft beim Suchen im Protokoll.</p>
      <div data-buglist="${it.id}">${list.map((b, i) => `<div class="fb-bug">
        <label>Was hast du gemacht?<textarea class="input" rows="2" data-bug="${i}" data-k="what">${esc(b.what)}</textarea></label>
        <label>Was ist passiert?<textarea class="input" rows="2" data-bug="${i}" data-k="happened">${esc(b.happened)}</textarea></label>
        <div class="pair">
          <label>Spiel<select class="select" data-bug="${i}" data-k="game">${games.map((g) =>
            `<option value="${esc(g)}" ${g === (b.game ?? "") ? "selected" : ""}>${g ? esc(g) : "–"}</option>`).join("")}</select></label>
          <label>Uhrzeit<input class="input" data-bug="${i}" data-k="time" value="${esc(b.time)}" maxlength="5" inputmode="numeric"></label>
        </div>
        <button class="btn small" type="button" data-bugdel="${i}">Eintrag löschen</button>
      </div>`).join("")}</div>
      <button class="btn fb-addbug" type="button" data-bugadd="${it.id}">${list.length ? "Noch einen Fehler melden" : "Fehler melden"}</button>`;
  },
};

function renderItem(it) {
  const when = it.when ? ` data-when='${JSON.stringify(it.when)}' ${answers[it.when[0]] === it.when[1] ? "" : "hidden"}` : "";
  return `<div class="card fb-q" data-item="${it.id}"${when}>${RENDER[it.type](it)}</div>`;
}

function render() {
  $("toc").innerHTML = sections.map((s, i) => `<a href="#s-${s.id}">${i + 1} ${esc(s.title)}</a>`).join("");
  $("form").innerHTML = sections.map((s, i) => `<section class="fb-sec" id="s-${s.id}">
      <h2><span class="n">${i + 1}</span>${esc(s.title)}</h2>
      ${s.intro ? `<p class="hint">${esc(s.intro)}</p>` : ""}
      ${s.items.map(renderItem).join("")}
    </section>`).join("");
  update();
}

function rerenderItem(id) {
  const it = sections.flatMap((s) => s.items).find((x) => x.id === id);
  const el = document.querySelector(`[data-item="${id}"]`);
  if (it && el) el.outerHTML = renderItem(it);
}

function press(btn, group) {
  for (const b of group) b.setAttribute("aria-pressed", String(b === btn && b.getAttribute("aria-pressed") !== "true"));
  return btn.getAttribute("aria-pressed") === "true";
}

// --- Eingaben ------------------------------------------------------------------------------------
$("form").addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  const v = Number(b.dataset.v);
  if (b.dataset.single || b.dataset.grade) {
    const id = b.dataset.single || b.dataset.grade;
    const sel = b.dataset.single ? `[data-single="${id}"]` : `[data-grade="${id}"]`;
    if (press(b, document.querySelectorAll(sel))) answers[id] = v;
    else delete answers[id];
  } else if (b.dataset.scale) {
    const id = b.dataset.scale, row = b.dataset.row;
    const cur = (answers[id] ??= {});
    if (press(b, document.querySelectorAll(`[data-scale="${id}"][data-row="${row}"]`))) cur[row] = v;
    else delete cur[row];
    if (!Object.keys(cur).length) delete answers[id];
  } else if (b.dataset.game) {
    const id = b.dataset.game, row = b.dataset.row, col = b.dataset.col;
    const all = (answers[id] ??= {});
    const cur = (all[row] ??= {});
    if (press(b, document.querySelectorAll(`[data-game="${id}"][data-row="${row}"][data-col="${col}"]`))) cur[col] = v;
    else delete cur[col];
    if (!Object.keys(cur).length) delete all[row];
    if (!Object.keys(all).length) delete answers[id];
  } else if (b.dataset.bugadd) {
    const id = b.dataset.bugadd;
    const t = new Date();
    (answers[id] ??= []).push({ time: `${String(t.getHours()).padStart(2, "0")}:${String(t.getMinutes()).padStart(2, "0")}` });
    rerenderItem(id);
    const boxes = document.querySelectorAll(`[data-buglist="${id}"] .fb-bug`);
    boxes[boxes.length - 1]?.querySelector("textarea")?.focus();
    return;                                      // leerer Eintrag: erst speichern, wenn etwas drinsteht
  } else if (b.dataset.bugdel !== undefined) {
    const id = b.closest("[data-item]").dataset.item;
    answers[id].splice(Number(b.dataset.bugdel), 1);
    if (!answers[id].length) delete answers[id];
    rerenderItem(id);
  } else {
    return;
  }
  changed();
});

function onField(e) {
  const el = e.target;
  if (el.dataset.text) {
    const v = el.value;
    if (v.trim()) answers[el.dataset.text] = v;
    else delete answers[el.dataset.text];
    changed();
  } else if (el.dataset.bug !== undefined) {
    const id = el.closest("[data-item]").dataset.item;
    answers[id][Number(el.dataset.bug)][el.dataset.k] = el.value;
    changed();
  }
}
$("form").addEventListener("input", onField);
$("form").addEventListener("change", (e) => { if (e.target.tagName === "SELECT") onField(e); });

$("done").addEventListener("click", async () => {
  $("done").disabled = true;
  const ok = await save();
  $("done").disabled = false;
  if (ok) {
    $("done").textContent = "Gespeichert – danke!";
    $("done-hint").textContent = "Danke! Fällt dir später noch etwas ein, öffne diese Seite einfach wieder und schreib weiter.";
    $("done").parentElement.classList.add("thanks");
  } else {
    toast("Keine Verbindung zum Tisch. Deine Antworten bleiben auf dem Handy, wir versuchen es gleich noch einmal.", "error");
  }
});

document.addEventListener("visibilitychange", () => { if (document.hidden && dirty) save(); });

// --- Start -------------------------------------------------------------------------------------
async function start() {
  try {
    const [f, a] = await Promise.all([
      fetch("/api/feedback/form", { cache: "no-store" }).then((r) => r.json()),
      fetch(`/api/feedback/${fid}`, { cache: "no-store" }).then((r) => r.json()),
    ]);
    sections = f.sections;
    answers = a.answers ?? {};
    if (a.answers) pill("bisherige Antworten geladen", "ok");
  } catch {
    $("form").innerHTML = '<div class="card">Keine Verbindung zum Tisch. Bitte die Seite neu laden.</div>';
    return;
  }
  // Ein Backup gibt es nur, wenn beim letzten Mal etwas nicht gespeichert wurde (z. B. Verbindung weg)
  try {
    const backup = JSON.parse(store(BACKUP_KEY) || "null");
    if (backup && typeof backup === "object") {
      answers = backup;
      dirty = true;
      save();
    }
  } catch { /* kaputtes Backup ignorieren */ }
  render();
}
start();
