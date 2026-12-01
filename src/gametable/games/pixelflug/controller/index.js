// Pixelflug-Controller: Der ganze Bildschirm ist ein Knopf, geschaut wird auf den Tisch.
// Jeder Druck hebt die eigene Figur an ({flap: 1}). Am PC: Leertaste.

let cleanup = [];

export function mount(root, pb) {
  const css = document.createElement("link");
  css.rel = "stylesheet";
  css.href = new URL("./style.css", import.meta.url);
  root.append(css);

  const ui = document.createElement("div");
  ui.className = "pxf";
  ui.style.setProperty("--me", pb.me.color);
  ui.innerHTML = `
    <div class="pxf-head">
      <div class="pxf-box"><div class="pxf-k">Säulen</div><div class="pxf-v pxf-score">0</div></div>
      <div class="pxf-box pxf-best-box" hidden><div class="pxf-k">Rekord</div><div class="pxf-v pxf-best">–</div></div>
    </div>
    <div class="pxf-pad" role="button" aria-label="Figur anheben">
      <div class="pxf-big">Drück, um zu steigen</div>
      <div class="pxf-small">Deine Figur ist der Punkt in deiner Farbe. Flieg durch die Lücken.</div>
    </div>
    <ol class="pxf-table"></ol>`;
  root.append(ui);

  const pad = ui.querySelector(".pxf-pad");
  const big = ui.querySelector(".pxf-big");
  const small = ui.querySelector(".pxf-small");

  const flap = () => {
    pb.send({ flap: 1 });
    pad.classList.remove("hit");
    void pad.offsetWidth;
    pad.classList.add("hit");
  };
  pad.addEventListener("pointerdown", (e) => { e.preventDefault(); flap(); });
  pad.addEventListener("contextmenu", (e) => e.preventDefault());
  const keydown = (e) => {
    if (e.code !== "Space" || e.repeat) return;
    e.preventDefault();
    flap();
  };
  window.addEventListener("keydown", keydown);

  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  pb.on("view", (v) => {
    ui.querySelector(".pxf-score").textContent = v.score;
    ui.querySelector(".pxf-best-box").hidden = !v.solo;
    ui.querySelector(".pxf-best").textContent = v.best ?? "–";
    if (!v.alive) {
      big.textContent = "Abgestürzt!";
      small.textContent = v.solo ? "" : "Du bist raus – schau, wie weit die anderen kommen.";
    } else if (!v.started) {
      big.textContent = "Drück, um zu steigen";
      small.textContent = "Deine Figur ist der Punkt in deiner Farbe. Flieg durch die Lücken.";
    } else {
      big.textContent = "Flieg!";
      small.textContent = "";
    }
    pad.classList.toggle("dead", !v.alive);
    ui.querySelector(".pxf-table").innerHTML = v.solo ? "" : v.table.map((r) =>
      `<li class="${r.me ? "me" : ""} ${r.out ? "out" : ""}"><span class="pxf-c" style="background:${r.color}"></span>${esc(r.name)}<b>${r.points}</b></li>`).join("");
  });

  pb.layout.lockPortrait();
  pb.wakeLock();
  cleanup = [() => window.removeEventListener("keydown", keydown)];
}

export function unmount() {
  cleanup.forEach((fn) => fn());
  cleanup = [];
}
