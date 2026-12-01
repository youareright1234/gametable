// Erkennt das Anmeldefenster von Android (Captive-Portal-WebView) und bietet den Wechsel in den Browser an.
// Dort fehlen Vibration, und das Wischen nach unten lädt die Seite neu („Ziehen zum Aktualisieren“),
// statt bei der Steuerung anzukommen. Spielen soll man deshalb im richtigen Browser.

export function inAppWebView(ua = navigator.userAgent) {
  if (!/Android/.test(ua)) return false;
  // WebView meldet sich mit „; wv)“, ältere Fassungen nur mit „Version/4.0 … Chrome/“
  return /; wv\)/.test(ua) || /Version\/4\.0 .*Chrome\//.test(ua);
}

// Android-Intent: öffnet dieselbe Seite im Standardbrowser
export function browserLink(path = "/") {
  return `intent://${location.host}${path}#Intent;scheme=http;action=android.intent.action.VIEW;end`;
}

// Füllt ein (verstecktes) Element mit Hinweis und Knopf, wenn wir im Anmeldefenster sind
export function showWebViewHint(el, path = "/") {
  if (!el || !inAppWebView()) return false;
  el.innerHTML = `
    <p><strong>Du bist im Anmeldefenster des WLANs.</strong> Hier vibriert das Handy nicht, und Wischen nach unten
      lädt die Seite neu. Spiel lieber im Browser.</p>
    <a class="btn big primary" href="${browserLink(path)}">Im Browser öffnen</a>
    <p class="hint">Klappt der Knopf nicht: dieses Fenster schließen, Chrome öffnen und
      <strong>${location.host}</strong> eingeben.</p>`;
  el.hidden = false;
  return true;
}
