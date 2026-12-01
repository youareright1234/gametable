// Reaktion-Controller: Der ganze Bildschirm ist ein Knopf, geschaut wird auf den Tisch.
// Das Handy zeigt das Aufleuchten absichtlich nicht. Sendet {press: 1, rtt: ms} beim Berühren,
// die Ping-Zeit gleicht unterschiedliches WLAN aus. Am PC: Leertaste.

let cleanup = [];

export function mount(root, pb) {
  const css = document.createElement("link");
  css.rel = "stylesheet";
  css.href = new URL("./style.css", import.meta.url);
  root.append(css);

  const ui = document.createElement("div");
  ui.className = "rea";
  ui.style.setProperty("--me", pb.me.color);
  ui.innerHTML = `
    <div class="rea-head">
      <div class="rea-box"><div class="rea-k">Punkte</div><div class="rea-v rea-points">0</div></div>
      <div class="rea-box"><div class="rea-k">Runde</div><div class="rea-v rea-round">1</div></div>
      <div class="rea-box"><div class="rea-k">Bestzeit</div><div class="rea-v rea-best">–</div></div>
    </div>
    <div class="rea-pad" role="button" aria-label="Drücken">
      <div class="rea-big">Schau auf den Tisch</div>
      <div class="rea-small">Leuchtet er auf: irgendwo drücken!</div>
    </div>
    <ol class="rea-table"></ol>`;
  root.append(ui);

  const pad = ui.querySelector(".rea-pad");
  const big = ui.querySelector(".rea-big");
  const small = ui.querySelector(".rea-small");

  const press = () => {
    pb.send({ press: 1, rtt: Math.round(pb.rtt?.() ?? 0) });
    pb.vibrate?.(20);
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
    ui.querySelector(".rea-points").textContent = v.points;
    ui.querySelector(".rea-round").textContent = `${v.round}/${v.rounds}`;
    ui.querySelector(".rea-best").textContent = v.best ? `${v.best} ms` : "–";
    if (v.phase === "result") {
      big.textContent = v.won ? "Punkt für dich!" : v.winner ? `${v.winner} war schneller` : "Niemand hat gedrückt";
      small.textContent = v.ms ? `Deine Zeit: ${v.ms} ms` : v.locked ? "Du warst zu früh." : "";
    } else if (v.locked) {
      big.textContent = "Zu früh!";
      small.textContent = "Du setzt diese Runde aus.";
    } else {
      big.textContent = "Schau auf den Tisch";
      small.textContent = "Leuchtet er auf: irgendwo drücken!";
    }
    pad.classList.toggle("locked", v.locked && v.phase !== "result");
    ui.querySelector(".rea-table").innerHTML = v.table.map((r) =>
      `<li class="${r.me ? "me" : ""}"><span class="rea-c" style="background:${r.color}"></span>${esc(r.name)}<b>${r.points}</b></li>`).join("");
  });

  pb.layout.lockPortrait();
  pb.wakeLock();
  cleanup = [() => window.removeEventListener("keydown", keydown)];
}

export function unmount() {
  cleanup.forEach((fn) => fn());
  cleanup = [];
}
