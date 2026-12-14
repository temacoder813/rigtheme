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
  upload: "M12 15V5M8 9l4-4 4 4M5 15v4h14v-4",
  refresh: "M19.5 12a7.5 7.5 0 1 1-2.2-5.3M19.5 4.5v4h-4",
  image: "M4 5h16v14H4zM4 16l4.5-4.5 3.5 3.5 2.5-2.5L20 17",
  sparkle: "M12 4v4M12 16v4M4 12h4M16 12h4M6.5 6.5 9 9M15 15l2.5 2.5M6.5 17.5 9 15M15 9l2.5-2.5",
  x: "M6 6l12 12M18 6 6 18",
  folder: "M3.5 6.5h6l2 2.5h9v10h-17z",
  palette: "M12 3.5a8.5 8.5 0 1 0 0 17c1.4 0 2-.9 2-1.8 0-1.6-1.2-1.7-1.2-2.9 0-1 .8-1.6 1.8-1.6h2A4 4 0 0 0 20.5 10c0-3.6-3.8-6.5-8.500-6.5zM7.500 12v.1M9.500 8v.1M14 7.500v.1",
  type: "M5 6V4.5h14V6M12 4.5v15M9 19.500h6",
  layout: "M4 4.500h16v15H4zM4 9.500h16M10 9.500v10",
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
};

function icon(name) {
  return `<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="${ICONS[name] || ""}"/></svg>`;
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
  const data = await r.json().catch(() => ({ errors: ["no answer"] }));
  if (!r.ok || data.ok === false) throw new Error((data.errors || ["something went wrong"]).join("; "));
  return data;
}
let toastTimer;
function toast(text, bad = false, iconName = bad ? "x" : "check") {
  let t = $("#toast");
  if (!t) { t = el("div", { id: "toast", role: "status" }); document.body.append(t); }
  t.className = bad ? "on bad" : "on";
  t.innerHTML = icon(iconName) + `<span></span>`;
  t.lastChild.textContent = text;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.remove("on"), bad ? 4200 : 1800);
}
async function act(fn, done) {
  try { const out = await fn(); if (done) toast(done); return out; } catch (e) { toast(e.message, true); return null; }
}
function debounce(fn, ms) { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; }

// ---- tooltips: help lives here and nowhere else ----
(function tooltips() {
  const tip = el("div", { id: "tip", role: "tooltip" });
  document.addEventListener("DOMContentLoaded", () => document.body.append(tip));
  let timer, current;
  function show(target) {
    const text = target.dataset.tip;
    if (!text) return;
    tip.textContent = text;
    const r = target.getBoundingClientRect();
    tip.classList.add("on");
    const tw = tip.offsetWidth, th = tip.offsetHeight, pad = 8;
    let x = r.left + r.width / 2 - tw / 2, y = r.bottom + pad;
    if (target.dataset.tipSide === "right") { x = r.right + pad; y = r.top + r.height / 2 - th / 2; }
    else if (y + th > innerHeight - 4) y = r.top - th - pad;
    tip.style.left = Math.max(6, Math.min(innerWidth - tw - 6, x)) + "px";
    tip.style.top = Math.max(6, y) + "px";
  }
  function hide() { clearTimeout(timer); tip.classList.remove("on"); current = null; }
  document.addEventListener("pointerover", e => {
    const t = e.target.closest("[data-tip]");
    if (t === current) return;
    hide();
    if (t) { current = t; timer = setTimeout(() => show(t), 380); }
  });
  document.addEventListener("pointerdown", hide);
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

// ---- colour helpers ----
function luminance(hex) {
  const n = parseInt(hex.slice(1, 7), 16), r = n >> 16 & 255, g = n >> 8 & 255, b = n & 255;
  return (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255;
}
function setAccent(hex) {
  // The app takes its accent from the selected theme, kept readable on both light and dark chrome.
  const dark = matchMedia("(prefers-color-scheme: dark)").matches;
  const lum = luminance(hex);
  let use = hex.slice(0, 7);
  if (!dark && lum > 0.72) use = "#2B6CFF";
  if (dark && lum < 0.22) use = "#7FB2FF";
  document.documentElement.style.setProperty("--accent", use);
  document.documentElement.style.setProperty("--on-accent", luminance(use) > 0.6 ? "#101318" : "#FFFFFF");
}

// ---- live screen preview: swaps streams without a blank flash ----
// A browser allows only six connections to one address, and a stream holds one for as long as its
// <img> keeps the address. Taking an <img> off the page is not enough: the address must be replaced,
// or the old stream lives on and the app runs out of connections after a few edits.
const BLANK = "data:image/gif;base64,R0lGODlhAQABAAAAACH5BAEKAAEALAAAAAABAAEAAAICTAEAOw==";
class LiveView {
  constructor(glass) { this.glass = glass; this.img = null; this.pending = null; this.url = ""; }
  static end(img) { if (!img || img.dataset.ended) return; img.dataset.ended = 1; img.onload = img.onerror = null; img.src = BLANK; img.remove(); }
  show(url) {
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
  stop() { LiveView.end(this.img); LiveView.end(this.pending); this.img = this.pending = null; this.url = ""; }
}
addEventListener("pagehide", () => document.querySelectorAll(".glass img").forEach(LiveView.end));

// ---- lights preview: three fans and a strip, drawn from the real effect engine ----
class LightView {
  constructor(canvas) { this.c = canvas; this.es = null; this.url = ""; this.dim = 1; this.data = null; this.raf = 0; }
  show(url) {
    if (url === this.url) return;
    this.url = url;
    if (this.es) this.es.close();
    this.es = new EventSource(url);
    this.es.onmessage = e => { this.data = JSON.parse(e.data); if (!this.raf) this.raf = requestAnimationFrame(() => this.draw()); };
  }
  stop() { if (this.es) this.es.close(); this.es = null; this.url = ""; }
  draw() {
    this.raf = 0;
    const c = this.c, d = this.data;
    if (!d) return;
    const dpr = Math.min(3, devicePixelRatio || 1), w = c.clientWidth, h = c.clientHeight;
    if (c.width !== Math.round(w * dpr)) { c.width = Math.round(w * dpr); c.height = Math.round(h * dpr); }
    const g = c.getContext("2d");
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.clearRect(0, 0, w, h);
    g.globalAlpha = this.dim;
    const per = Math.floor(d.fans.length / 3), r = Math.min(h * 0.3, w / 14), cy = h * 0.4, gap = r * 3.1;
    for (let f = 0; f < 3; f++) {
      const cx = w / 2 + (f - 1) * gap;
      for (let i = 0; i < per; i++) {
        const a = i / per * Math.PI * 2 - Math.PI / 2, col = d.fans[f * per + i];
        g.beginPath();
        g.arc(cx + Math.cos(a) * r, cy + Math.sin(a) * r, r * 0.17, 0, Math.PI * 2);
        g.fillStyle = col; g.shadowColor = col; g.shadowBlur = r * 0.55;
        g.fill();
      }
    }
    const n = d.strip.length, sw = Math.min(w * 0.82, gap * 2 + r * 2.6), x0 = (w - sw) / 2, y = h - 9;
    for (let i = 0; i < n; i++) {
      g.beginPath();
      g.fillStyle = d.strip[i]; g.shadowColor = d.strip[i]; g.shadowBlur = 8;
      g.roundRect(x0 + i * sw / n, y, Math.max(2, sw / n - 2), 3.5, 2);
      g.fill();
    }
    g.shadowBlur = 0;
  }
}
// Size the preview to the largest rectangle of the screen's shape that fits inside its host.
// `reserve` is the height kept free under it for the lights.
function fitScreen(screen, host, w, h, reserve = 0) {
  const cs = getComputedStyle(host), bezel = parseFloat(getComputedStyle(screen).paddingLeft) * 2;
  const availW = host.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight) - bezel;
  const availH = host.clientHeight - parseFloat(cs.paddingTop) - parseFloat(cs.paddingBottom) - bezel - reserve;
  const cap = w / h > 1.6 ? 1000 / w : w / h < 0.7 ? 9 : 620 / w;
  const k = Math.max(0.01, Math.min(availW / w, availH / h, cap));
  const glass = screen.querySelector(".glass");
  glass.style.width = Math.floor(w * k) + "px";
  glass.style.height = Math.floor(h * k) + "px";
}
const SHAPES = { tall: [480, 960], square: [720, 720], wide: [1920, 462] };
function shapeOf(w, h) { return w / h > 1.6 ? "wide" : w / h < 0.7 ? "tall" : "square"; }
