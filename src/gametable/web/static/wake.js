// Bildschirm wach halten, solange man am Tisch angemeldet ist (Beta-Test 14.11., Punkt B2).
//
// Die Screen-Wake-Lock-API gibt es nur auf sicheren Seiten (HTTPS oder localhost). Der Tisch läuft über
// http://gametable.local, dort fehlt navigator.wakeLock – das Handy sperrte sich mitten im Spiel. Ersatz:
// ein winziges, stummes Video in Dauerschleife (keepawake.mp4, 2 s schwarz). Solange ein Video läuft,
// lassen Android und iOS den Bildschirm an. Das Video muss sichtbar im Dokument hängen (1 px reicht),
// sonst pausieren manche Browser es, und der erste Start braucht eine Berührung.
// Ungetestet am echten Gerät über HTTP: am Tisch mit Android und iPhone prüfen.

let wanted = false;
let lock = null;
let video = null;

const nativeLock = () => Boolean(navigator.wakeLock && window.isSecureContext);

function makeVideo() {
  const v = document.createElement("video");
  v.src = "/static/keepawake.mp4";
  v.muted = true;
  v.loop = true;
  v.playsInline = true;
  v.setAttribute("muted", "");
  v.setAttribute("playsinline", "");
  v.setAttribute("webkit-playsinline", "");
  v.setAttribute("aria-hidden", "true");
  v.style.cssText = "position:fixed;left:0;bottom:0;width:1px;height:1px;opacity:0.01;pointer-events:none;z-index:-1";
  document.body.append(v);
  return v;
}

async function acquire() {
  if (!wanted || document.visibilityState !== "visible") return;
  if (nativeLock()) {
    if (lock && !lock.released) return;
    try {
      lock = await navigator.wakeLock.request("screen");
      return;
    } catch { /* z. B. Energiesparmodus: weiter mit dem Video */ }
  }
  video ??= makeVideo();
  if (video.paused) video.play().catch(() => { /* braucht eine Berührung: nächster Tipp versucht es neu */ });
}

/** Ab jetzt wach halten. Am besten direkt aus einem Tipp heraus aufrufen. */
export function keepAwake() {
  wanted = true;
  acquire();
}

/** Wieder schlafen lassen (Tisch verlassen). */
export function letSleep() {
  wanted = false;
  lock?.release?.().catch(() => {});
  lock = null;
  video?.pause();
}

// Nach dem Zurückkehren in den Tab ist die Sperre weg bzw. das Video pausiert; jeder Tipp darf neu starten.
document.addEventListener("visibilitychange", acquire);
for (const ev of ["pointerup", "touchend", "click"]) {
  document.addEventListener(ev, acquire, { capture: true, passive: true });
}
