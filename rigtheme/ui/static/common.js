// Shared helpers for Studio and Home: icons, tooltips, the API, live previews.
"use strict";

const TOKEN = document.querySelector('meta[name="rt-token"]').content;

const ICONS = {
  grid: "M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z",
  chip: "M7 7h10v10H7zM10 3v4M14 3v4M10 17v4M14 17v4M3 10h4M3 14h4M17 10h4M17 14h4",
  box: "M3.5 8 12 3.5 20.5 8v8L12 20.5 3.5 16zM3.5 8 12 12.5 20.5 8M12 12.5v8",
  cloud: "M7 18a4 4 0 0 1-.6-7.95A5.5 5.5 0 0 1 17 9.5a4.25 4.25 0 0 1 .5 8.5z",
  up: "M12 17V7M7.5 11.5 12 7l4.5 4.5",
  down: "M12 7v10M7.5 12.5 12 17l4.5-4.5",
  check: "M5 12.5 10 17.5 19 7.5",
  plus: "M12 5v14M5 12h14",
  copy: "M9 9h10v10H9zM5 15V5h10",
  trash: "M5 7h14M10 7V4.5h4V7M7 7l.8 12.5h8.4L17 7",
  save: "M5 4h11l3 3v13H5zM8 4v5h7V4M8 20v-6h8v6",
  monitor: "M4 5h16v11H4zM9 20h6M12 16v4",
  tall: "M8.5 3.5h7v17h-7z",
  square: "M5 5h14v14H5z",
  wide: "M2.5 9h19v6h-19z",
  sun: "M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM12 2.5V5M12 19v2.5M2.5 12H5M19 12h2.5M5.3 5.3l1.8 1.8M16.9 16.9l1.8 1.8M5.3 18.7l1.8-1.8M16.9 7.1l1.8-1.8",
  moon: "M19.5 14.5A8 8 0 0 1 9.5 4.5a8 8 0 1 0 10 10z",
  star: "M12 4l2.4 5 5.4.7-4 3.8 1 5.4L12 16.300 7.200 18.900l1-5.400-4-3.800 5.400-.700z",
  bulb: "M9 17h6M10 20h4M12 3.5a5.5 5.5 0 0 0-3.5 9.7c.6.5 1 1.2 1 2V16h5v-.8c0-.8.4-1.5 1-2A5.5 5.5 0 0 0 12 3.5z",
  power: "M12 3.5v8M7 6.3a7 7 0 1 0 10 0",
  help: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM9.6 9.4a2.5 2.5 0 1 1 3.6 2.3c-.8.4-1.2 1-1.2 1.8M12 16.6v.1",
  info: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 11v5.5M12 7.6v.1",
  upload: "M12 15V5M8 9l4-4 4 4M5 15v4h14v-4",
  refresh: "M19.5 12a7.5 7.5 0 1 1-2.2-5.3M19.5 4.5v4h-4",
  image: "M4 5h16v14H4zM4 16l4.5-4.5 3.5 3.5 2.5-2.5L20 17",
  sparkle: "M12 4v4M12 16v4M4 12h4M16 12h4M6.5 6.5 9 9M15 15l2.5 2.5M6.5 17.5 9 15M15 9l2.5-2.5",
  x: "M6 6l12 12M18 6 6 18",
  sliders: "M4 7h9M17 7h3M4 12h3M11 12h9M4 17h11M19 17h1M15 5v4M9 10v4M17 15v4",
  cooler: "M12 3.5a8.5 8.5 0 1 0 0 17a8.5 8.5 0 0 0 0-17M12 8.2a3.8 3.8 0 1 0 0 7.6a3.8 3.8 0 0 0 0-7.6M12 3.5v4.7M12 15.8v4.7M3.5 12h4.7M15.8 12h4.7",
  cable: "M6 3.5v4M10 3.5v4M4.5 7.5h7v3a3.5 3.5 0 0 1-7 0zM8 14v2.500a3.500 3.500 0 0 0 3.500 3.500h3a3.500 3.500 0 0 0 3.500-3.500V4",
  folder: "M3.5 6.5h6l2 2.5h9v10h-17z",
  palette: "M12 3.5a8.5 8.5 0 1 0 0 17c1.4 0 2-.9 2-1.8 0-1.6-1.2-1.7-1.2-2.9 0-1 .8-1.6 1.8-1.6h2A4 4 0 0 0 20.5 10c0-3.6-3.8-6.5-8.500-6.5zM7.500 12v.1M9.500 8v.1M14 7.500v.1",
  type: "M5 6V4.5h14V6M12 4.5v15M9 19.500h6",
  layout: "M4 4.500h16v15H4zM4 9.500h16M10 9.500v10",
  textsize: "M3 7V5h10v2M8 5v14M6 19h4M14 12v-1.5h7V12M17.5 10.5V19M16 19h3",
  speed: "M4.500 16a8 8 0 1 1 15 0M12 16l4-5",
  pulse: "M2.500 12h4.500l2-5.500 3.500 11 2.500-8 1.500 2.500h5",
  left: "M14.500 6l-6 6 6 6",
  right: "M9.500 6l6 6-6 6",
  breath: "M2.500 12c1.600-5.300 3.200-5.300 4.800 0s3.200 5.300 4.800 0 3.200-5.300 4.800 0 3.200 5.300 4.600 0",
  wave: "M2.500 15c2.300-6 4.700-6 7 0s4.700 6 7 0M16.500 9.500 20 12.500l-3.500 3",
  rotate: "M4.500 12a7.500 7.500 0 1 1 2.200 5.300M4.500 19.500v-4h4",
  flip: "M4 8h13M13.500 4.500 17 8l-3.500 3.500M20 16H7M10.500 12.500 7 16l3.500 3.500",
  fan: "M12 3.5a8.5 8.5 0 1 0 0 17 8.5 8.5 0 0 0 0-17zM12 10.4a1.6 1.6 0 1 0 0 3.2 1.6 1.6 0 0 0 0-3.2zM12 10.4V6.4M13.4 12.8l3.4 2M10.6 12.8l-3.4 2",
  strip: "M3 12h18M6 9.500v5M10 9.500v5M14 9.500v5M18 9.500v5",
  tag: "M4 4.500h7.500L20 13l-7 7-8.500-8.500zM8 8.500v.1",
  thermo: "M10 14.500V5a2 2 0 1 1 4 0v9.500a4 4 0 1 1-4 0z",
  clock: "M12 3.5a8.5 8.5 0 1 0 0 17 8.5 8.5 0 0 0 0-17zM12 7.5V12l3 2",
  pencil: "M4 20h4L19.5 8.5l-4-4L4 16zM13.5 6.5l4 4",
  zoom: "M10.5 4a6.5 6.5 0 1 0 0 13 6.5 6.5 0 0 0 0-13zM15.5 15.5 20 20M10.5 8v5M8 10.5h5",
  updown: "M12 4v16M8 8l4-4 4 4M8 16l4 4 4-4",
  leftright: "M4 12h16M8 8l-4 4 4 4M16 8l4 4-4 4",
  // Light effects. Each says what the lights do: a wave is a slow rise and fall, a ring of fading dots turns.
  "fx-steady": '<circle cx="12" cy="12" r="5.4" fill="currentColor" stroke="none"/><circle cx="12" cy="12" r="9"/>',
  "fx-breath": "M2.5 12c1.6-5.3 3.2-5.3 4.8 0s3.2 5.3 4.8 0 3.2-5.3 4.8 0 3.2 5.3 4.6 0",
  "fx-pulse": "M2.5 12h4.5l2-5.5 3.5 11 2.5-8 1.5 2.5h5",
  "fx-rotate": '<g fill="currentColor" stroke="none"><circle cx="12" cy="4" r="1.9"/><circle cx="17.7" cy="6.3" r="1.8" opacity=".86"/><circle cx="20" cy="12" r="1.7" opacity=".72"/>'
    + '<circle cx="17.7" cy="17.7" r="1.6" opacity=".58"/><circle cx="12" cy="20" r="1.5" opacity=".45"/><circle cx="6.3" cy="17.7" r="1.4" opacity=".34"/>'
    + '<circle cx="4" cy="12" r="1.3" opacity=".25"/><circle cx="6.3" cy="6.3" r="1.2" opacity=".17"/></g>',
  "fx-snow": "M12 3v18M4.2 7.5l15.6 9M4.2 16.5l15.6-9M9.6 4.8 12 6.9l2.4-2.1M9.6 19.2 12 17.1l2.4 2.1",
  "fx-meadow": "M3.5 20.5h17M7 20.500c0-4.600.9-7.700 2.800-9.800M12 20.500c.4-6 .3-10.500-.4-15M17 20.500c0-4.600-.9-7.700-2.800-9.800",
  "fx-wave": "M2.500 15c2.300-6 4.700-6 7 0s4.700 6 7 0M16.500 9.500 20 12.500l-3.500 3",
  "fx-chase": '<g fill="currentColor" stroke="none"><circle cx="18" cy="12" r="3"/><circle cx="11.2" cy="12" r="2.1" opacity=".68"/><circle cx="6" cy="12" r="1.5" opacity=".42"/><circle cx="2.4" cy="12" r="1" opacity=".24"/></g>',
  // two streaks taking turns: one head filled, one hollow (the second colour)
  "fx-stream2": '<g fill="currentColor" stroke="none"><circle cx="19" cy="12" r="2.7"/><circle cx="14.2" cy="12" r="1.6" opacity=".55"/></g><circle cx="8.2" cy="12" r="2.4"/><circle cx="3.4" cy="12" r="1.1"/>',
  // a streak inside, a steady frame round it (the outside of the case)
  "fx-streamout": '<rect x="1.8" y="5" width="20.4" height="14" rx="3"/><g fill="currentColor" stroke="none"><circle cx="15.6" cy="12" r="2.3"/><circle cx="10.8" cy="12" r="1.6" opacity=".6"/><circle cx="6.8" cy="12" r="1.1" opacity=".35"/></g>',
  "fx-sparkle": "M9.500 6.500c.6 3.900 2.100 5.400 6 6-3.900.6-5.400 2.100-6 6-.6-3.900-2.100-5.400-6-6 3.900-.6 5.400-2.100 6-6zM18 3.500c.3 1.800 1 2.500 2.800 2.800-1.800.3-2.500 1-2.800 2.800-.3-1.800-1-2.500-2.800-2.800 1.800-.3 2.500-1 2.800-2.800z",
  "fx-gradient": '<g stroke-width="2.6"><path d="M5 6.500v11"/><path d="M9.700 6.500v11" opacity=".7"/><path d="M14.300 6.500v11" opacity=".44"/><path d="M19 6.500v11" opacity=".22"/></g>',
  "fx-screen": "M5.500 5h13v9.500h-13zM9.500 19h5M12 14.500V19M2.500 7.500v4.500M21.500 7.500v4.500",
  "fx-rainbow": "M3.500 17.500a8.500 8.500 0 0 1 17 0M6.700 17.500a5.300 5.300 0 0 1 10.600 0M9.900 17.500a2.100 2.100 0 0 1 4.200 0",
  "fx-cycle": "M12 3.500a8.500 8.500 0 1 0 0 17 8.500 8.500 0 0 0 0-17zM12 12V3.500M12 12l7.360 4.250M12 12l-7.360 4.250",
  "fx-flash": "M13 3 6 13.500h5l-1 7.500 7-10.500h-5z",
  "fx-flash2": "M9 4.500 4.500 12h3.500l-1 6 5-7.500H8.500zM17.300 6.500 14 12h3l-.8 5 4.300-6.500h-3z",
  "fx-random": "M3.500 7h3c2 0 3.300 1 4.400 2.800l2.200 3.400c1.100 1.800 2.400 2.800 4.400 2.800h3M3.500 17h3c1.500 0 2.600-.6 3.500-1.700M14 8.700c.9-1.100 2-1.700 3.500-1.700h3M18.300 4.500 20.800 7l-2.500 2.500M18.300 14.500l2.500 2.500-2.500 2.500",
  "fx-music": "M5 14v5M9.700 8v11M14.300 11v8M19 5v14",
  link: "M10.200 13.800a4 4 0 0 0 5.650 0l2.850-2.850a4 4 0 0 0-5.650-5.650l-1.100 1.100M13.800 10.200a4 4 0 0 0-5.650 0L5.300 13.050a4 4 0 0 0 5.650 5.650l1.100-1.100",
  slides: "M8 4.5h12.5v9.5H8zM4 8.500v11h12.500M12.300 7.200v4.100l3.400-2.050z",
  wheel: "M12 3.500a8.500 8.500 0 1 0 0 17 8.500 8.500 0 0 0 0-17zM12 9.200a2.800 2.800 0 1 0 0 5.600 2.800 2.800 0 0 0 0-5.600z",
  pin: "M12 21s-6.500-6.200-6.500-11a6.500 6.500 0 0 1 13 0c0 4.800-6.500 11-6.500 11zM12 7.500a2.500 2.500 0 1 0 0 5 2.500 2.500 0 0 0 0-5z",
};

function icon(name) {
  const d = ICONS[name] || "";
  return `<svg class="i" viewBox="0 0 24 24" aria-hidden="true">${d[0] === "<" ? d : `<path d="${d}"/>`}</svg>`;
}
function hydrateIcons(root = document) {
  root.querySelectorAll("[data-i]").forEach(el => { if (!el.dataset.done) { el.insertAdjacentHTML("afterbegin", icon(el.dataset.i)); el.dataset.done = 1; } });
  root.querySelectorAll("[data-tip]").forEach(nameFromTip);
}
// An icon-only control is named by its tooltip; a control with visible words keeps them and gets the tip as a description.
function nameFromTip(n) {
  const tip = n.dataset.tip;
  if (!tip) return;
  if (n.textContent.trim() || n.getAttribute("aria-label")) { if (n.getAttribute("aria-label") !== tip) n.setAttribute("aria-description", tip); }
  else n.setAttribute("aria-label", tip);
}
const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
function el(tag, attrs = {}, html = "") {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") n.className = v; else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
    else if (v !== false && v != null) n.setAttribute(k, v === true ? "" : v);
  }
  n.innerHTML = html;
  hydrateIcons(n);
  if (n.dataset && n.dataset.i && !n.dataset.done) { n.insertAdjacentHTML("afterbegin", icon(n.dataset.i)); n.dataset.done = 1; }
  nameFromTip(n);
  return n;
}

// ---- API ----
async function api(path, body) {
  const opt = body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json", "X-RigTheme-UI": TOKEN }, body: JSON.stringify(body) };
  const r = await fetch("/api/" + path, opt);
  const data = await r.json().catch(() => ({ errors: ["no response. Restart RigTheme"] }));
  if (!r.ok || data.ok === false) throw new Error((data.errors || ["something went wrong. Try again"]).join("; "));
  return data;
}
const sentence = text => String(text).replace(/^[a-z]/, c => c.toUpperCase());      // what the server says starts small
let toastTimer;
function toast(text, bad = false, iconName = bad ? "x" : "check") {
  let t = $("#toast");
  // Like the tooltip it rides in the browser's top layer, so a message about a dialog shows over that dialog.
  if (!t) { t = el("div", { id: "toast", role: "status", popover: "manual" }); document.body.append(t); }
  try { if (t.matches(":popover-open")) t.hidePopover(); t.showPopover(); } catch (e) { /* no popovers here: it shows on the page */ }
  t.className = bad ? "on bad" : "on";
  t.innerHTML = icon(iconName) + `<span></span>`;
  t.lastChild.textContent = sentence(text);
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { t.classList.remove("on"); setTimeout(() => { try { if (!t.classList.contains("on")) t.hidePopover(); } catch (e) { /* as above */ } }, 250); }, bad ? 5200 : 2600);
}
async function act(fn, done) {
  try { const out = await fn(); if (done) toast(done); return out; } catch (e) { toast(e.message, true); return null; }
}
// The last call wins after `ms` of quiet. `.flush()` runs a waiting call now and gives back what it returns.
function debounce(fn, ms) {
  let t, waiting = null;
  const run = () => { clearTimeout(t); const a = waiting; waiting = null; return a ? fn(...a) : undefined; };
  const out = (...a) => { clearTimeout(t); waiting = a; t = setTimeout(run, ms); };
  out.flush = run;
  return out;
}

// ---- tooltips: help lives here and nowhere else ----
(function tooltips() {
  // The tip rides in the browser's top layer (a popover), so it also shows over an open dialog.
  const tip = el("div", { id: "tip", role: "tooltip", popover: "manual" });
  const lift = on => { try { if (tip.matches(":popover-open")) tip.hidePopover(); if (on) tip.showPopover(); } catch (e) { /* no popovers here: it shows on the page */ } };
  document.addEventListener("DOMContentLoaded", () => document.body.append(tip));
  let timer, current;
  function show(target) {
    const text = target.dataset.tip;
    if (!text) return;
    tip.textContent = text;
    const r = target.tipBox || target.getBoundingClientRect();      // tipBox: the part of a picture the tip is about
    lift(true);
    tip.classList.add("on");
    const tw = tip.offsetWidth, th = tip.offsetHeight, pad = 8;
    let x = r.left + r.width / 2 - tw / 2, y = r.bottom + pad;
    if (target.dataset.tipSide === "right") {             // beside it: right, or left where the window ends
      x = r.right + pad; y = r.top + r.height / 2 - th / 2;
      if (x + tw > innerWidth - 6) x = r.left - tw - pad;
    } else if (y + th > innerHeight - 4) y = r.top - th - pad;
    tip.style.left = Math.max(6, Math.min(innerWidth - tw - 6, x)) + "px";
    tip.style.top = Math.max(6, y) + "px";
  }
  function hide() { clearTimeout(timer); if (tip.classList.contains("on")) { tip.classList.remove("on"); lift(false); } current = null; }
  document.addEventListener("pointerover", e => {
    const t = e.target.closest("[data-tip]");
    if (t === current) return;
    hide();
    if (t) { current = t; timer = setTimeout(() => show(t), 380); }
  });
  // A picture with several things in it (the lights preview) changes its tip as the pointer moves over it.
  document.addEventListener("tipchange", e => {
    const t = e.target.closest("[data-tip]");
    if (!t || t !== current) return;
    clearTimeout(timer);
    if (tip.classList.contains("on")) show(t); else timer = setTimeout(() => show(t), 380);
  });
  document.addEventListener("pointerdown", hide);
  // tipNow(el): the tip at once, for a control whose press changes what its tip says ("Press again to remove it").
  window.tipNow = t => { hide(); if (t && t.dataset.tip) { current = t; show(t); } };
  // A control that is only its tip (the ? button) shows it on a press too, not only under a resting pointer.
  document.addEventListener("click", e => { const t = e.target.closest("[data-tip-press]"); if (t) window.tipNow(t); });
  document.addEventListener("focusin", e => { const t = e.target.closest("[data-tip]"); if (t && t.matches(":focus-visible")) { current = t; show(t); } });
  document.addEventListener("focusout", hide);
  document.addEventListener("scroll", hide, true);
})();

// ---- sliders show their filled part ----
function paintRange(input) {
  const pct = (input.value - input.min) / (input.max - input.min) * 100;
  input.style.setProperty("--fill", pct + "%");
}
document.addEventListener("input", e => { if (e.target.type === "range") paintRange(e.target); });

// ---- dark or light ----
// The app follows Windows until the owner chooses. The choice is kept by the local server (state.json) and put
// on the page before it is drawn (<html data-theme>), so the window never opens in the wrong one.
const SYSTEM_DARK = matchMedia("(prefers-color-scheme: dark)");
function isDark() { const own = document.documentElement.dataset.theme; return own ? own === "dark" : SYSTEM_DARK.matches; }
function setMode(dark) {
  // Choosing what Windows shows anyway means following Windows again.
  const own = dark === SYSTEM_DARK.matches ? "" : dark ? "dark" : "light";
  document.documentElement.dataset.theme = own;
  api("settings", { appearance: own }).catch(() => {});
  document.dispatchEvent(new Event("rt-mode"));
}
SYSTEM_DARK.addEventListener("change", () => document.dispatchEvent(new Event("rt-mode")));
function modeButton(btn) {
  const paint = () => {
    // The picture is what a press brings: the sun while it is dark, the moon while it is light.
    const dark = isDark(), svg = btn.querySelector("svg.i");
    btn.dataset.i = dark ? "sun" : "moon";
    if (svg) svg.outerHTML = icon(btn.dataset.i);
    btn.dataset.tip = (dark ? "Switch to light" : "Switch to dark") + "\nFollows Windows by default";
    btn.setAttribute("aria-label", "Dark mode");
    btn.setAttribute("aria-checked", String(dark));
    setAccent();
  };
  btn.onclick = () => setMode(!isDark());
  document.addEventListener("rt-mode", paint);
  paint();
}

// ---- colour helpers ----
function luminance(hex) {
  const n = parseInt(hex.slice(1, 7), 16), r = n >> 16 & 255, g = n >> 8 & 255, b = n & 255;
  return (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255;
}
// Contrast as the accessibility rules measure it (1 to 21); text needs 4.5, a control's outline 3.
function relLum(hex) {
  const n = parseInt(hex.slice(1, 7), 16);
  const [r, g, b] = [n >> 16 & 255, n >> 8 & 255, n & 255].map(v => { v /= 255; return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}
function contrast(a, b) { const x = relLum(a), y = relLum(b); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); }
function mixHex(a, b, k) {
  const x = parseInt(a.slice(1, 7), 16), y = parseInt(b.slice(1, 7), 16);
  const ch = s => Math.round((x >> s & 255) + ((y >> s & 255) - (x >> s & 255)) * k);
  return "#" + [16, 8, 0].map(s => ch(s).toString(16).padStart(2, "0")).join("").toUpperCase();
}
// The colour moved towards black (light app) or white (dark app) just far enough to stand out from the panel.
function readable(hex, against, least, toward) {
  if (toward === "#000000") {                              // deepened by its lightness alone, so a gold stays a gold
    const n = parseInt(hex.slice(1, 7), 16), r = (n >> 16 & 255) / 255, g = (n >> 8 & 255) / 255, b = (n & 255) / 255;
    const max = Math.max(r, g, b), min = Math.min(r, g, b), l = (max + min) / 2, d = max - min;
    const sat = d ? d / (1 - Math.abs(2 * l - 1)) : 0, hue = !d ? 0 : max === r ? ((g - b) / d + 6) % 6 : max === g ? (b - r) / d + 2 : (r - g) / d + 4;
    for (let k = l; k >= 0; k -= 0.02) {
      const c = (1 - Math.abs(2 * k - 1)) * Math.max(sat, Math.min(1, sat * 1.25)), x = c * (1 - Math.abs(hue % 2 - 1)), m = k - c / 2;
      const [r1, g1, b1] = [[c, x, 0], [x, c, 0], [0, c, x], [0, x, c], [x, 0, c], [c, 0, x]][Math.floor(hue) % 6];
      const out = "#" + [r1, g1, b1].map(v => Math.round(Math.max(0, Math.min(1, v + m)) * 255).toString(16).padStart(2, "0")).join("").toUpperCase();
      if (contrast(out, against) >= least) return out;
    }
    return toward;
  }
  for (let k = 0; k <= 1; k += 0.06) { const c = mixHex(hex, toward, k); if (contrast(c, against) >= least) return c; }
  return toward;
}
let ACCENT = "#2B6CFF";
function setAccent(hex) {
  // The app takes its accent from the selected theme: the same hue, deepened or lifted until it reads on the
  // panels. --accent fills and outlines (3:1), --accent-ink is for icons and words (5:1), --on-accent sits on it.
  if (hex) ACCENT = hex.slice(0, 7);
  const dark = isDark(), panel = dark ? "#161A21" : "#FFFFFF", toward = dark ? "#FFFFFF" : "#000000";
  // A white or grey theme has no hue to keep: its accent is the app's own ink, not a washed-out grey.
  const n = parseInt(ACCENT.slice(1, 7), 16), ch = [n >> 16 & 255, n >> 8 & 255, n & 255], plain = Math.max(...ch) - Math.min(...ch) < 36;
  const fill = plain ? (dark ? "#EDF0F4" : "#131720") : readable(ACCENT, panel, 3, toward), root = document.documentElement.style;
  root.setProperty("--accent", fill);
  root.setProperty("--accent-ink", plain ? fill : readable(ACCENT, panel, 5.2, toward));
  root.setProperty("--on-accent", contrast(fill, "#101318") >= contrast(fill, "#FFFFFF") ? "#101318" : "#FFFFFF");
}

// ---- live screen preview: swaps streams without a blank flash ----
// A browser allows only six connections to one address, and a stream holds one for as long as its
// <img> keeps the address. Taking an <img> off the page is not enough: the address must be replaced,
// or the old stream lives on and the app runs out of connections after a few edits.
const BLANK = "data:image/gif;base64,R0lGODlhAQABAAAAACH5BAEKAAEALAAAAAABAAEAAAICTAEAOw==";
class LiveView {
  constructor(glass) { this.glass = glass; this.img = null; this.pending = null; this.url = ""; this.held = ""; }
  static end(img) { if (!img || img.dataset.ended) return; img.dataset.ended = 1; img.onload = img.onerror = null; img.src = BLANK; img.remove(); }
  show(url) {
    if (document.hidden) { this.pause(); this.held = url; return; }              // no stream while hidden: shown when the page is back
    if (url === this.url) return;
    this.url = url;
    LiveView.end(this.pending);                    // a newer request replaces one that never got to show
    const next = new Image();
    next.alt = "";
    this.pending = next;
    // Swap on the first frame, so there is no blank flash and never more than two streams open.
    next.onload = () => { next.onload = null; if (this.pending !== next) return; LiveView.end(this.img); this.img = next; this.pending = null; };
    next.onerror = () => {                         // busy or restarting: try the same picture again shortly
      if (this.pending === next) this.pending = null;
      LiveView.end(next);
      if (this.url === url) { this.url = ""; setTimeout(() => { if (!this.url && !this.pending) this.show(url); }, 900); }
    };
    next.src = url;
    this.glass.append(next);
  }
  stop() { LiveView.end(this.img); LiveView.end(this.pending); this.img = this.pending = null; this.url = ""; this.held = ""; }
  // 2026-12-21 performance review: a minimized or hidden window kept its stream drawing (the window's Python, its
  // ffmpeg and WebView2 together over half a core). Hidden, the stream is closed (the server's loop ends with it)
  // and the picture it was showing is kept to come back to; anything shown meanwhile replaces it.
  pause() { const url = this.url || this.held; this.stop(); this.held = url; }
  resume() { const url = this.held; this.held = ""; if (url) this.show(url); }
}
addEventListener("pagehide", () => document.querySelectorAll(".glass img").forEach(LiveView.end));

// ---- lights preview: every lit thing this PC has, drawn from the real effect engine ----
// The server first says what there is: one row for each fan, light strip, strimer and part with lights of its
// own. Then it sends each one's colours, many times a second. A fan is a ring, a strimer is its light guides
// side by side between two plugs, a graphics card is a short bar in an outline, memory is upright sticks, and
// light strips lie along the bottom. Each has its name written by it (in a plate too small for words, a fan has
// its number in the middle), and resting the pointer on one says more about it.
const LV_FONT = '"Segoe UI Variable Text", "Segoe UI", system-ui, sans-serif';
class LightView {
  constructor(canvas) {
    this.c = canvas; this.es = null; this.url = ""; this.dim = 1; this.rig = null; this.data = null; this.raf = 0;
    this.boxes = []; this.over = -1; this.plan = null; this.base = canvas.dataset.tip || ""; this.example = false;
    canvas.addEventListener("pointermove", e => this.point(e));
    canvas.addEventListener("pointerleave", () => this.name(-1));
  }
  show(url) {
    if (document.hidden) { this.pause(); this.held = url; return; }              // no stream while hidden: see LiveView.pause
    if (url === this.url) return;
    this.url = url;
    if (this.es) this.es.close();
    this.es = new EventSource(url);
    this.es.onmessage = e => {
      const m = JSON.parse(e.data);
      if (m.rig) { this.rig = m.rig; this.data = null; this.plan = null; this.example = !!m.example; this.describe(m.example); return; }
      this.data = m.c;
      if (!this.raf) this.raf = requestAnimationFrame(() => this.draw());
    };
  }
  stop() { if (this.es) this.es.close(); this.es = null; this.url = ""; this.held = ""; }
  pause() { const url = this.url || this.held; this.stop(); this.held = url; }
  resume() { const url = this.held; this.held = ""; if (url) this.show(url); }
  // In words, for the tooltip and for a screen reader: "3 fans, a strimer, a light strip, a graphics card".
  describe(example) {
    const words = { fan: ["a fan", "fans"], cable: ["a strimer", "strimers"], strip: ["a light strip", "light strips"], card: ["a graphics card", "graphics cards"],
      stick: ["a memory stick", "memory sticks"], ring: ["a cooler", "coolers"], bar: ["another lit part", "other lit parts"] };
    const count = {};
    for (const p of this.rig) count[p.kind] = (count[p.kind] || 0) + 1;
    const list = Object.keys(words).filter(k => count[k]).map(k => count[k] === 1 ? words[k][0] : `${count[k]} ${words[k][1]}`).join(", ");
    this.base = example ? `Example lights: ${list}\nAdd your parts to see your own`
      : `Your lights: ${list}\nPoint at one for details`
        + (this.rig.some(p => p.self) ? "\nGray parts have their own controller" : "");
    this.c.setAttribute("aria-label", this.base.split("\n")[0]);
    // A PC with many lit things gets a larger plate (the page's style sheet decides how it uses these).
    const room = this.rig.reduce((n, p) => n + ({ strip: 0, cable: 2.9, card: 1.9, bar: 1.9, stick: 0.5 }[p.kind] ?? 1.3), 0);
    this.c.style.setProperty("--want", Math.round(Math.min(room, 16) * 62 + 40) + "px");
    this.c.style.setProperty("--more", room > 9 ? "30px" : "0px");
    this.c.dispatchEvent(new CustomEvent("rigchange", { bubbles: true }));
    this.over = -2; this.name(-1);
  }
  // Where each picture and its words go. Light strips lie along the bottom, each with its name before it;
  // everything else stands in rows above them, as large as the plate allows. One row while that keeps them big;
  // with many, two or three rows, and then each kind stays together in its row (the fans, the strimers...).
  layout(w, h, g) {
    const rig = this.rig, pad = Math.max(8, Math.min(16, h * 0.09)), sum = a => a.reduce((x, y) => x + y, 0);
    const strips = [], tiles = [];
    rig.forEach((p, i) => (p.kind === "strip" ? strips : tiles).push(i));
    // Words under the pictures once the plate is tall enough to carry them.
    const cap = h >= 84 ? Math.round(Math.max(10, Math.min(12, h * 0.075))) : 0, capH = cap ? cap + 7 : 0;
    g.font = `500 ${cap || 10}px ${LV_FONT}`;
    // A part that can't be set on its own ("quiet": it shares its lights with another part) is drawn but carries no
    // words: the picture names only the parts the Parts list offers (the owner, 2026-12-21)
    const wordsOf = i => rig[i].quiet ? "" : String(rig[i].label || rig[i].name || ""), wide0 = t => g.measureText(t).width;
    const barH = Math.max(3, Math.min(7, h * 0.04)), pitch = Math.max(barH + Math.max(5, h * 0.05), cap ? cap + 5 : 0);
    const each = strips.length > 2 || (strips.length > 1 && h < 130) ? 2 : 1, barRows = Math.ceil(strips.length / each);      // a low plate: two side by side
    const topH = Math.max(12, h - pad * 2 - barRows * pitch);
    const wide = { fan: 1, ring: 1, cable: 2.6, card: 1.5, stick: 0.34, bar: 1.5 };
    const kind = j => rig[tiles[j]].kind;
    const gap = (a, b) => a === b ? (a === "stick" ? 0.14 : 0.3) : 0.62;      // between neighbours, in tile heights
    const units = tiles.map(i => wide[rig[i].kind] || 1.5), total = sum(units), ROWGAP = 0.2;
    const width = line => sum(line.map((j, k) => units[j] + (k ? gap(kind(line[k - 1]), kind(j)) : 0)));
    // The ways to stand them: all in one row; each kind whole, dealt into two or three rows; and, for a PC with
    // very many of one kind, cut evenly wherever the row is full.
    const ways = tiles.length ? [{ lines: [tiles.map((_, j) => j)] }] : [];
    const groups = [];
    tiles.forEach((_, j) => { if (groups.length && kind(groups.at(-1)[0]) === kind(j)) groups.at(-1).push(j); else groups.push([j]); });
    for (let rows = 2; rows <= Math.min(3, groups.length) && groups.length <= 8; rows++) {
      for (let code = 0; code < rows ** groups.length; code++) {
        const lines = Array.from({ length: rows }, () => []);
        let c = code;
        for (const grp of groups) { lines[c % rows].push(...grp); c = Math.floor(c / rows); }
        if (lines.some((l, r) => !l.length || (r && l[0] < lines[r - 1][0]))) continue;      // each dealing once, first kinds on top
        ways.push({ lines });
      }
    }
    for (let rows = 2; rows <= Math.min(3, tiles.length); rows++) {
      const lines = [[]];
      let acc = 0;
      units.forEach((u, j) => {
        if (lines.length < rows && lines.at(-1).length && acc + u / 2 > total / rows * lines.length) lines.push([]);
        lines.at(-1).push(j); acc += u;
      });
      ways.push({ lines, cut: true });
    }
    let best = null;
    for (const way of ways) {
      const n = way.lines.length, widths = way.lines.map(width);
      const u = Math.min((topH - n * capH) / (n + (n - 1) * ROWGAP), (w - pad * 2) / Math.max(...widths), w / 6.5);
      const worth = u * (way.cut ? 0.8 : 1) * (1 - 0.04 * (n - 1));          // a kind cut in two, or one more row, must earn it
      if (u > 4 && (!best || worth > best.worth)) best = { u, worth, widths, lines: way.lines };
    }
    const boxes = [], words = [], many = { fan: "Fans", ring: "Coolers", cable: "Strimers", card: "Graphics cards", stick: "Memory", bar: "Lit parts" };
    let counted = !cap;                                    // fans carry their numbers where they have no names of their own under them
    if (best) {
      const { u, lines, widths } = best, step = u + capH + u * ROWGAP, high = lines.length * step - u * ROWGAP;
      lines.forEach((line, r) => {
        let x = (w - widths[r] * u) / 2;
        const y = pad + Math.max(0, (topH - high) / 2) + r * step;
        line.forEach((j, k) => {
          if (k) x += gap(kind(line[k - 1]), kind(j)) * u;
          boxes[tiles[j]] = { x, y, w: units[j] * u, h: u };
          x += units[j] * u;
        });
        if (!cap) return;
        // The words: each picture's own where they fit under it; else one for the run of its kind ("Memory").
        for (let k = 0; k < line.length;) {
          let end = k;
          while (end + 1 < line.length && kind(line[end + 1]) === kind(line[k]) && !rig[tiles[line[end + 1]]].quiet === !rig[tiles[line[k]]].quiet) end++;
          if (rig[tiles[line[k]]].quiet) { k = end + 1; continue; }            // no words for parts the list hides
          const spare = (a, b) => (a > 0 ? gap(kind(line[a - 1]), kind(line[a])) : 0.6) * u / 2 + (b < line.length - 1 ? gap(kind(line[b]), kind(line[b + 1])) : 0.6) * u / 2 - 3;
          const own = [];
          for (let m = k; m <= end; m++) { const b = boxes[tiles[line[m]]]; own.push(wide0(wordsOf(tiles[line[m]])) <= b.w + spare(m, m)); }
          const first = boxes[tiles[line[k]]], last = boxes[tiles[line[end]]], yy = first.y + u + 4;
          if (own.every(Boolean)) for (let m = k; m <= end; m++) { const b = boxes[tiles[line[m]]]; words.push({ t: wordsOf(tiles[line[m]]), x: b.x + b.w / 2, y: yy, align: "center" }); }
          else {
            // a run of one part's fans ("AIO fans 1" to "AIO fans 3") goes by that part's name, else by its kind
            const stems = new Set(line.slice(k, end + 1).map(m => wordsOf(tiles[m]).replace(/ \d+$/, "")));
            const one = stems.size === 1 && [...stems][0] && /\d$/.test(wordsOf(tiles[line[k]])) ? [...stems][0] : "";
            const run = end > k ? one || many[kind(line[k])] || "Lit parts" : wordsOf(tiles[line[k]]), room = last.x + last.w - first.x + spare(k, end);
            if (end > k && kind(line[k]) === "fan") counted = true;
            let t = run;
            while (t.length > 2 && wide0(t + "…") > room) t = t.slice(0, -1);
            words.push({ t: t === run ? run : t.trimEnd() + "…", x: (first.x + last.x + last.w) / 2, y: yy, align: "center" });
          }
          k = end + 1;
        }
      });
    }
    const named = cap ? Math.min(w * 0.3, Math.max(0, ...strips.map(i => wide0(wordsOf(i)))) + 10) : 0;      // room for a strip's name before it
    const span = Math.min(w - pad * 2, Math.max(w * 0.6, best ? Math.max(...best.widths) * best.u * 1.12 : w * 0.86));
    for (let r = 0; r < barRows; r++) {
      const row = strips.slice(r * each, r * each + each), bw = (span - (row.length - 1) * 14) / row.length - named;
      const y = tiles.length ? h - pad - barH - (barRows - 1 - r) * pitch : h / 2 + (r - (barRows - 1) / 2) * pitch - barH / 2;
      row.forEach((i, k) => {
        const x = (w - span) / 2 + k * (bw + named + 14) + named;
        boxes[i] = { x, y, w: bw, h: barH };
        if (!named || rig[i].quiet) return;
        let t = wordsOf(i);
        while (t.length > 2 && wide0(t) > named - 8) t = t.slice(0, -2).trimEnd() + "…";
        words.push({ t, x: x - 8, y: y + barH / 2, align: "right" });
      });
    }
    return { boxes, words, cap, counted };
  }
  draw() {
    this.raf = 0;
    const c = this.c, d = this.data, rig = this.rig;
    if (!d || !rig || d.length !== rig.length) return;
    const dpr = Math.min(3, devicePixelRatio || 1), w = c.clientWidth, h = c.clientHeight;
    if (!w || !h) return;
    if (c.width !== Math.round(w * dpr) || c.height !== Math.round(h * dpr)) { c.width = Math.round(w * dpr); c.height = Math.round(h * dpr); }
    const g = c.getContext("2d"), key = w + "x" + h;
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    if (!this.plan || this.plan.key !== key) this.plan = { key, ...this.layout(w, h, g) };
    const boxes = this.boxes = this.plan.boxes, off = this.dim <= 0, lit = off ? 0.07 : this.dim;      // off: only a trace of each
    g.clearRect(0, 0, w, h);
    g.globalAlpha = 1;
    const FAINT = "rgba(255, 255, 255, .16)", glow = (col, blur) => { g.fillStyle = col; g.shadowColor = col; g.shadowBlur = off ? 0 : blur; };
    const plain = () => { g.shadowBlur = 0; g.shadowColor = "transparent"; };
    // A part with fewer lights than its picture has places shows each light on several of them.
    const spread = (cs, least) => cs.length >= least ? cs : Array.from({ length: least }, (_, j) => cs[Math.floor(j * cs.length / least)]);
    const cells = (cs, x, y, cw, ch, upright) => {           // a run of lights as a row (or a column) of small lit bars
      const n = cs.length, step = (upright ? ch : cw) / n;
      for (let i = 0; i < n; i++) {
        g.beginPath();
        glow(off ? "#FFFFFF" : cs[i], Math.min(10, (upright ? cw : ch) * 1.4));
        if (upright) g.roundRect(x, y + i * step, cw, Math.max(1.5, step - 1.2), Math.min(cw, step) / 2);
        else g.roundRect(x + i * step, y, Math.max(1.5, step - Math.min(2, step * 0.2)), ch, Math.min(ch, step) / 2);
        g.fill();
      }
    };
    if (this.over >= 0 && boxes[this.over]) {                 // the one under the pointer stands on a faint plate
      const b = boxes[this.over], m = rig[this.over].kind === "strip" ? 5 : 3;
      plain(); g.fillStyle = "rgba(255, 255, 255, .07)";
      g.beginPath(); g.roundRect(b.x - m, b.y - m, b.w + m * 2, b.h + m * 2, 8); g.fill();
    }
    let fan = 0;
    const fans = rig.filter(p => p.kind === "fan").length;
    // A part lit by a controller of its own (a case hub with a button): its shape in gray outline, and never a
    // color, because RigTheme does not know what its lights show and cannot change them.
    const GRAY = "rgba(255, 255, 255, .30)", hollow = (n, x, y, cw, ch) => {
      const step = cw / n;
      for (let j = 0; j < n; j++) { g.beginPath(); g.roundRect(x + j * step + 0.5, y + 0.5, Math.max(1.5, step - Math.min(2, step * 0.2)) - 1, Math.max(1, ch - 1), Math.min(ch, step) / 2); g.stroke(); }
    };
    rig.forEach((p, i) => {
      const b = boxes[i], cs = d[i];
      if (!b || !cs || !cs.length) return;
      const cx = b.x + b.w / 2, cy = b.y + b.h / 2;
      if (p.self) {
        plain(); g.globalAlpha = 1; g.strokeStyle = GRAY; g.lineWidth = 1;
        if (p.kind === "fan" || p.kind === "ring") {
          const r = b.h * 0.39, n = Math.max(10, Math.min(cs.length, 24)), dr = Math.min(r * 0.17, Math.PI * r / n * 0.82);
          for (let j = 0; j < n; j++) {
            const a = j / n * Math.PI * 2 - Math.PI / 2;
            g.beginPath(); g.arc(cx + Math.cos(a) * r, cy + Math.sin(a) * r, Math.max(1, dr - 0.5), 0, Math.PI * 2); g.stroke();
          }
          if (p.kind === "fan") fan++;
        } else if (p.kind === "cable") {
          const lanes = Math.max(1, p.lanes || 1), n = Math.max(1, Math.floor(cs.length / lanes)), ch = lanes > 1 ? b.h * 0.78 : Math.max(4, b.h * 0.13), lh = ch / (lanes * 1.55 - 0.55);
          for (let k = 0; k < lanes; k++) hollow(n, b.x + 2, cy - ch / 2 + k * lh * 1.55, b.w - 4, lh);
        } else hollow(Math.max(12, cs.length), b.x, p.kind === "strip" ? b.y : cy - Math.max(4, b.h * 0.14) / 2, b.w, p.kind === "strip" ? b.h : Math.max(4, b.h * 0.14));
        return;
      }
      g.globalAlpha = lit;
      if (p.kind === "fan" || p.kind === "ring") {
        const r = b.h * 0.39, dots = spread(cs, 10), n = dots.length, dr = Math.min(r * 0.17, Math.PI * r / n * 0.82);
        for (let j = 0; j < n; j++) {
          const a = j / n * Math.PI * 2 - Math.PI / 2;
          g.beginPath();
          g.arc(cx + Math.cos(a) * r, cy + Math.sin(a) * r, dr, 0, Math.PI * 2);
          glow(off ? "#FFFFFF" : dots[j], r * 0.5);
          g.fill();
        }
        plain(); g.globalAlpha = 1;
        if (p.kind === "ring") { g.strokeStyle = FAINT; g.lineWidth = 1; g.beginPath(); g.arc(cx, cy, r * 0.5, 0, Math.PI * 2); g.stroke(); }
        else if (!p.quiet && ++fan && this.plan.counted && fans > 1 && r >= 9) {      // no room for each one's name: at least which fan this is
          g.fillStyle = "rgba(255, 255, 255, .6)"; g.textAlign = "center"; g.textBaseline = "middle";
          g.font = `600 ${Math.max(9, Math.round(r * 0.6))}px ${LV_FONT}`;
          g.fillText(String(fan), cx, cy + r * 0.04);
        }
      } else if (p.kind === "cable") {
        const lanes = Math.max(1, p.lanes || 1), n = Math.floor(cs.length / lanes), plug = Math.max(3, b.w * 0.045);
        const ch = lanes > 1 ? b.h * 0.78 : Math.max(4, b.h * 0.13), lh = ch / (lanes * 1.55 - 0.55), y0 = cy - ch / 2;
        for (let k = 0; k < lanes; k++) cells(cs.slice(k * n, k * n + n), b.x + plug + 2, y0 + k * lh * 1.55, b.w - plug * 2 - 4, lh);
        plain(); g.globalAlpha = 1; g.fillStyle = FAINT;       // its two plugs
        const ph = Math.min(b.h, ch + Math.max(6, b.h * 0.14));
        for (const x of [b.x, b.x + b.w - plug]) { g.beginPath(); g.roundRect(x, cy - ph / 2, plug, ph, 2); g.fill(); }
      } else if (p.kind === "stick") {
        const sw = Math.min(b.w * 0.62, 12), bh = b.h * 0.84;
        plain(); g.globalAlpha = 1; g.fillStyle = "rgba(255, 255, 255, .08)";
        g.beginPath(); g.roundRect(cx - sw / 2 - 2, cy - bh / 2 - 2, sw + 4, bh + 4, 3); g.fill();
        g.globalAlpha = lit;
        cells(spread(cs, 5), cx - sw / 2, cy - bh / 2, sw, bh, true);
      } else if (p.kind === "strip") {
        cells(spread(cs, 12), b.x, b.y, b.w, b.h);
      } else {                                              // a graphics card, or any other part: lights in its outline
        const bh = b.h * 0.56, row = spread(cs, 3), lw = Math.min(b.w * 0.78, row.length * b.h * 0.34), lh = Math.max(4, b.h * 0.14);
        plain(); g.globalAlpha = 1; g.strokeStyle = FAINT; g.lineWidth = 1;
        g.beginPath(); g.roundRect(b.x + 0.5, cy - bh / 2, b.w - 1, bh, Math.min(7, bh * 0.2)); g.stroke();
        g.globalAlpha = lit;
        cells(row, cx - lw / 2, cy - lh / 2, lw, lh);
      }
    });
    plain(); g.globalAlpha = 1;
    // The words: what each picture is, and on the plate itself that the lights are off or only an example.
    if (this.plan.cap) {
      g.font = `500 ${this.plan.cap}px ${LV_FONT}`; g.fillStyle = `rgba(255, 255, 255, ${off ? 0.5 : 0.74})`;
      for (const t of this.plan.words) { g.textAlign = t.align; g.textBaseline = t.align === "right" ? "middle" : "top"; g.fillText(t.t, t.x, t.y); }
    }
    if (off) {
      g.font = `600 ${Math.max(12, Math.min(16, h * 0.13))}px ${LV_FONT}`; g.textAlign = "center"; g.textBaseline = "middle";
      const tw = g.measureText("Lights off").width + 22, th = Math.max(22, h * 0.2);
      g.fillStyle = "rgba(0, 0, 0, .72)"; g.beginPath(); g.roundRect(w / 2 - tw / 2, h / 2 - th / 2, tw, th, th / 2); g.fill();
      g.fillStyle = "rgba(255, 255, 255, .86)"; g.fillText("Lights off", w / 2, h / 2 + 1);
    } else if (this.example && h >= 110) {               // only where it has a corner to itself
      g.font = `600 10px ${LV_FONT}`; g.textAlign = "left"; g.textBaseline = "top"; g.fillStyle = "rgba(255, 255, 255, .6)";
      g.fillText("EXAMPLE", 10, 8);
    } else if (h >= 110 && rig.some(p => p.self)) {      // what the gray ones are, said on the plate itself
      g.font = `600 10px ${LV_FONT}`; g.textAlign = "left"; g.textBaseline = "top"; g.fillStyle = "rgba(255, 255, 255, .6)";
      g.fillText("GRAY: OWN CONTROLLER", 10, 8);
    }
  }
  // The pointer rests on one of them: the tooltip names it.
  point(e) {
    const r = this.c.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top;
    let hit = -1;
    this.boxes.forEach((b, i) => {
      const m = b && this.rig[i] && this.rig[i].kind === "strip" ? 6 : 3;
      if (b && x >= b.x - m && x <= b.x + b.w + m && y >= b.y - m && y <= b.y + b.h + m) hit = i;
    });
    this.name(hit);
  }
  name(i) {
    if (i === this.over) return;
    this.over = i;
    const p = i >= 0 && this.rig ? this.rig[i] : null, b = p && this.boxes[i], r = this.c.getBoundingClientRect();
    const zoned = p && (p.what || ["fan", "cable", "strip"].includes(p.kind));       // a part leads with what it is ("Memory 2"), then its make
    this.c.dataset.tip = p ? `${zoned || !p.label ? p.name : `${p.label}: ${p.name}`}\n${p.note}` : this.base;
    this.c.tipBox = b ? { left: r.left + b.x, right: r.left + b.x + b.w, width: b.w, top: r.top, bottom: r.bottom, height: r.height } : null;
    this.c.dispatchEvent(new CustomEvent("tipchange", { bubbles: true }));
    if (this.data && !this.raf) this.raf = requestAnimationFrame(() => this.draw());
  }
}
// Size the preview to the largest rectangle of the screen's shape that fits inside its host.
// `reserve` is the height kept free under it for the lights; `beside` is width kept free next to it.
// `roomy` lets the picture grow past its usual size in a large window (the owner app, where it is the main thing).
function fitScreen(screen, host, w, h, reserve = 0, beside = 0, roomy = 1) {
  const cs = getComputedStyle(host), bezel = parseFloat(getComputedStyle(screen).paddingLeft) * 2;
  const availW = host.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight) - bezel - beside;
  const availH = host.clientHeight - parseFloat(cs.paddingTop) - parseFloat(cs.paddingBottom) - bezel - reserve;
  const cap = (w / h > 1.6 ? 1000 / w : w / h < 0.7 ? 9 : 620 / w) * roomy;
  const k = Math.max(0.01, Math.min(availW / w, availH / h, cap));
  const glass = screen.querySelector(".glass");
  glass.style.width = Math.floor(w * k) + "px";
  glass.style.height = Math.floor(h * k) + "px";
}
const SHAPES = { tall: [480, 960], square: [720, 720], wide: [1920, 462] };
function shapeOf(w, h) { return w / h > 1.6 ? "wide" : w / h < 0.7 ? "tall" : "square"; }
