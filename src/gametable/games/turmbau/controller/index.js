// Turmbau-Controller: Der ganze Bildschirm ist ein Knopf, geschaut wird auf den Tisch.
// Sendet {press: 1, rtt: ms}; die Ping-Zeit gleicht unterschiedliches WLAN aus. Am PC: Leertaste.

let cleanup = [];

export function mount(root, pb) {
  const css = document.createElement("link");
  css.rel = "stylesheet";
  css.href = new URL("./style.css", import.meta.url);
  root.append(css);

  const ui = document.createElement("div");
  ui.className = "trm";
  ui.style.setProperty("--me", pb.me.color);
  ui.innerHTML = `
    <div class="trm-head">
      <div class="trm-box"><div class="trm-k">Punkte</div><div class="trm-v trm-score">0</div></div>
      <div class="trm-box"><div class="trm-k">Höhe</div><div class="trm-v trm-height">0</div></div>
      <div class="trm-box trm-round-box" hidden><div class="trm-k">Runde</div><div class="trm-v trm-round">1</div></div>
      <div class="trm-box trm-best-box" hidden><div class="trm-k">Rekord</div><div class="trm-v trm-best">–</div></div>
    </div>
    <div class="trm-pad" role="button" aria-label="Stein fallen lassen">
      <div class="trm-big">Gleich geht's los</div>
      <div class="trm-small"></div>
    </div>
    <ol class="trm-table"></ol>`;
  root.append(ui);

  const pad = ui.querySelector(".trm-pad");
  const big = ui.querySelector(".trm-big");
  const small = ui.querySelector(".trm-small");

  const press = () => {
    pb.send({ press: 1, rtt: Math.round(pb.rtt?.() ?? 0) });
    pad.classList.remove("hit");
    void pad.offsetWidth;
    pad.classList.add("hit");
  };
  pad.addEventListener("pointerdown", (e) => { e.preventDefault(); press(); });
  pad.addEventListener("contextmenu", (e) => e.preventDefault());
  const keydown = (e) => {
    if (e.code !== "Space" || e.repeat) return;
    e.preventDefault();
    press();
  };
  window.addEventListener("keydown", keydown);

  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  pb.on("view", (v) => {
    ui.querySelector(".trm-score").textContent = v.score;
    ui.querySelector(".trm-height").textContent = v.height;
    ui.querySelector(".trm-best-box").hidden = !v.solo;
    ui.querySelector(".trm-best").textContent = v.best ?? "–";
    ui.querySelector(".trm-round-box").hidden = !(v.rounds > 1);
    ui.querySelector(".trm-round").textContent = `${v.round}/${v.rounds}`;
    if (v.pause) {
      big.textContent = `Runde ${v.round + 1} von ${v.rounds}`;
      small.textContent = "Gleich geht's weiter – alle bauen wieder mit.";
    } else if (!v.alive) {
      big.textContent = "Daneben!";
      small.textContent = "Du bist raus – schau den anderen zu.";
    } else if (v.my_turn) {
      big.textContent = "Du bist dran!";
      small.textContent = "Drück, wenn der Stein über dem Turm steht.";
    } else {
      big.textContent = v.solo ? "…" : `${v.active} ist dran`;
      small.textContent = "";
    }
    pad.classList.toggle("mine", v.my_turn);
    pad.classList.toggle("dead", !v.alive && !v.pause);
    ui.querySelector(".trm-table").innerHTML = v.solo ? "" : v.table.map((r) =>
      `<li class="${r.me ? "me" : ""} ${r.out ? "out" : ""}"><span class="trm-c" style="background:${r.color}"></span>${esc(r.name)}<b>${r.points}</b></li>`).join("");
  });

  pb.layout.lockPortrait();
  pb.wakeLock();
  cleanup = [() => window.removeEventListener("keydown", keydown)];
}

export function unmount() {
  cleanup.forEach((fn) => fn());
  cleanup = [];
}
