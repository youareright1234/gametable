// Punktschrift wie auf der Statusanzeige: dotText("2") liefert ein SVG aus LED-Punkten.
import { FONT } from "/static/dotfont.js";

export function dotText(text, label = text) {
  const chars = [...String(text).toUpperCase()].map((c) => FONT[c] ?? FONT[" "]);
  const circles = [];
  let x = 0;
  for (const cols of chars) {
    for (const col of cols) {
      for (let y = 0; y < 7; y++) {
        if (col >> y & 1) circles.push(`<circle cx="${x * 2 + 1}" cy="${y * 2 + 1}" r=".82"/>`);
      }
      x++;
    }
    x++;
  }
  const safe = String(label).replace(/[&<>"]/g, "");
  return `<svg class="dots" viewBox="0 0 ${Math.max(0, x - 1) * 2} 14" role="img" aria-label="${safe}">${circles.join("")}</svg>`;
}
