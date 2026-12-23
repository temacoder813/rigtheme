// RigTheme Studio: the builder's tool. Themes (edit), Build (this PC's screens and lights), Ship.
"use strict";

ICONS.minus = "M5 12h14";
const S = { state: null, sel: null, T: null, saved: "", installed: false, shape: "tall", tone: "all",
            lib: { reachable: false, themes: {} }, rev: 0, nonce: 0, view: "themes", ship: { theme: null, all: true, job: null } };
const DPR = Math.min(2, window.devicePixelRatio || 1);
const THUMB = { tall: [150, 300], square: [150, 150], wide: [260, 62] };
const live = new LiveView($("#glass"));
const lights = new LightView($("#lights"));
const dirty = () => !!S.T && JSON.stringify(S.T) !== S.saved;
const off = (btn, isOff) => btn.setAttribute("aria-disabled", String(!!isOff));

// A greyed-out button keeps its tooltip (it says why) but does nothing.
document.addEventListener("click", e => { if (e.target.closest('[aria-disabled="true"]')) { e.stopPropagation(); e.preventDefault(); } }, true);

// ---------------------------------------------------------------- shelf
function thumbUrl(t, shape) {
  const [w, h] = THUMB[shape].map(v => Math.round(v * DPR));
  return `/api/frame/${t.id}?w=${w}&h=${h}&t=2&v=${t.stamp}`;
}
function badge(ic, tip, cls = "") { return el("span", { class: "badge " + cls, "data-tip": tip, "data-i": ic }); }

function renderShelf() {
  const grid = $("#shelf");
  grid.style.setProperty("--cols", S.shape === "wide" ? 1 : 2);
  grid.style.setProperty("--ar", SHAPES[S.shape].join(" / "));
  grid.innerHTML = "";
  const lib = S.lib.themes || {};
  for (const t of S.state.themes) {
    if (S.tone !== "all" && t.tone !== S.tone) continue;
    const c = el("button", { class: "card" + (t.id === S.sel ? " on" : ""), "data-id": t.id, "aria-label": t.name },
      `<div class="thumb"><img loading="lazy" alt="" src="${thumbUrl(t, S.shape)}"></div><div class="name"></div>`);
    c.lastChild.textContent = t.name;
    const sync = (lib[t.id] || {}).sync;
    if (t.id === S.state.active) c.append(badge("check", "On this PC now", "live"));
    else if (sync === "behind") c.append(badge("down", "A newer version is in the library"));
    else if (sync === "ahead" || sync === "local-only") c.append(badge("up", "Not in the library yet"));
    c.onclick = () => select(t.id);
    grid.append(c);
  }
  if (S.tone !== "all") return;
  for (const [id, info] of Object.entries(lib)) {
    if (info.sync !== "library-only") continue;
    const c = el("button", { class: "card ghost", "data-tip": "In the library. Click to copy it to this PC." },
      `<div class="thumb">${icon("down")}</div><div class="name"></div>`);
    c.lastChild.textContent = info.name;
    c.onclick = async () => { if (await act(() => api("library/pull", { id }), "Copied")) { await refresh(); loadLibrary(); } };
    grid.append(c);
  }
}

async function refresh() {
  S.state = await api("state");
  renderShelf();
}

async function select(id) {
  if (id === S.sel) return;
  if (dirty()) return toast("Save or discard your changes first", true, "save");
  await load(id);
}

async function load(id) {
  const d = await act(() => api("theme/" + id));
  if (!d) return;
  S.sel = id; S.T = d.theme; S.saved = JSON.stringify(d.theme); S.installed = d.installed;
  const meta = S.state.themes.find(t => t.id === id);
  if (meta) setAccent(meta.accent);
  $$("#shelf .card").forEach(c => c.classList.toggle("on", c.dataset.id === id));
  $("#name").value = S.T.name;
  renderInspector(); syncBar(); preview();
}

// ---------------------------------------------------------------- preview
function preview() {
  if (!S.T || S.view !== "themes") return;
  const d = dirty();
  if (d && S.pushed !== JSON.stringify(S.T)) return pushDraft();     // the server must hold this draft before we ask for it
  fitScreen($("#screen"), $("#canvas"), ...SHAPES[S.shape], 100);
  const r = $("#glass").getBoundingClientRect();
  const w = Math.max(32, Math.round(r.width * DPR / 2) * 2), h = Math.max(32, Math.round(r.height * DPR / 2) * 2);
  const id = d ? "~draft" : S.sel, tag = d ? `rev=${S.rev}` : `v=${S.nonce}`;
  live.show(`/api/stream/${id}?w=${w}&h=${h}&fps=20&${tag}`);
  lights.show(`/api/lights/${id}?${tag}`);
}
const pushDraft = debounce(async () => {
  if (!dirty()) return preview();
  const json = JSON.stringify(S.T);
  try { S.rev = (await api("draft", { theme: S.T })).rev; S.pushed = json; preview(); } catch (e) { toast(e.message, true); }
}, 140);
function changed() { syncBar(); pushDraft(); }
new ResizeObserver(debounce(preview, 250)).observe($("#canvas"));

function syncBar() {
  const d = dirty(), active = S.sel === S.state.active;
  $("#save").classList.toggle("hidden", !d);
  $("#discard").classList.toggle("hidden", !d);
  $("#use").classList.toggle("on", active);
  $("#use").dataset.tip = active ? "On this PC now" : "Use on this PC";
  const lib = S.lib;
  off($("#push"), !lib.reachable || !lib.has_token || d);
  $("#push").dataset.tip = !lib.reachable ? "The theme library is not reachable" : !lib.has_token ? "Add the library key first"
    : d ? "Save first" : "Send to the theme library";
  off($("#del"), !S.installed || active);
  $("#del").dataset.tip = active ? "In use on this PC" : S.installed ? "Remove from this PC" : "Starter themes stay";
}

// ---------------------------------------------------------------- inspector controls
function group(title) { return el("section", { class: "group" }, `<h3>${title}</h3>`); }
function row(ic, tip, ...controls) {
  const r = el("div", { class: "row" });
  const box = el("div", { class: "ctl" });
  box.append(...controls);
  r.append(el("span", { class: "lead", "data-tip": tip, "data-i": ic }), box);
  return r;
}
function inline(...nodes) { const d = el("div", { class: "inline" }); d.append(...nodes); return d; }
function chips(options, value, pick) {
  const c = el("div", { class: "chips", role: "radiogroup" });
  for (const [v, label, tip] of options) {
    const b = el("button", { class: "chip" + (v === value ? " on" : ""), role: "radio", "aria-checked": String(v === value), "data-tip": tip || null }, label);
    b.onclick = () => pick(v);
    c.append(b);
  }
  return c;
}
function swatch(value, tip, set) {
  const i = el("input", { type: "color", class: "swatch", value: value.slice(0, 7), "data-tip": tip, "aria-label": tip });
  i.oninput = () => { set(i.value.toUpperCase() + value.slice(7)); changed(); };   // keeps any transparency the colour had
  return i;
}
function swatchList(list, tip, min, max) {
  const box = el("div", { class: "swatches" });
  list.forEach((c, i) => box.append(swatch(c, tip, v => { list[i] = v; })));
  if (list.length > min) box.append(el("button", { class: "ib", "data-i": "minus", "data-tip": "Remove a colour", onclick: () => { list.pop(); changed(); renderInspector(); } }));
  if (list.length < max) box.append(el("button", { class: "ib", "data-i": "plus", "data-tip": "Add a colour", onclick: () => { list.push(list[list.length - 1] || "#FFFFFF"); changed(); renderInspector(); } }));
  return box;
}
function slider(min, max, step, value, set, tip) {
  const i = el("input", { type: "range", min, max, step, value, "data-tip": tip, "aria-label": tip });
  paintRange(i);
  i.oninput = () => { set(parseFloat(i.value)); changed(); };
  return i;
}
function toggle(on, set, tip) {
  return el("button", { class: "switch" + (on ? " on" : ""), role: "switch", "aria-checked": String(!!on), "data-tip": tip,
                        onclick: () => { set(!on); changed(); renderInspector(); } });
}

// ---------------------------------------------------------------- inspector
function bgColours(gen, p) {
  if (gen === "solid") return inline(swatch(p.color || "#101418", "Colour", v => { p.color = v; }));
  if (gen === "grid") return inline(swatch(p.color || "#F5FAFC", "Paper", v => { p.color = v; }), swatch(p.line || "#DCEFF5", "Lines", v => { p.line = v; }),
                                    swatch(p.scan || "#00B8D9", "Scan line", v => { p.scan = v; }));
  if (!Array.isArray(p.colors) || !p.colors.length) p.colors = ["#E8FBFF", "#9FEAFF"];
  if (gen === "aurora") return inline(swatch(p.base || "#0B1020", "Base", v => { p.base = v; }), el("span", { class: "vsep" }), swatchList(p.colors, "Ribbon", 1, 4));
  if (gen === "sheen" || gen === "snow") {
    const snow = gen === "snow";
    while (p.colors.length < 2) p.colors.push(p.colors[0]);
    return inline(swatch(p.colors[0], snow ? "Sky, top" : "From", v => { p.colors[0] = v; }),
                  swatch(p.colors[p.colors.length - 1], snow ? "Sky, bottom" : "To", v => { p.colors[p.colors.length - 1] = v; }),
                  el("span", { class: "vsep" }), swatch(p.highlight || "#FFFFFF", snow ? "Mist" : "Shine", v => { p.highlight = v; }));
  }
  while (p.colors.length < 2) p.colors.push(p.colors[0]);
  return swatchList(p.colors, "Colour", 2, 5);
}

function setBackground(kind) {
  const scr = S.T.screen, bg = scr.background || {};
  if (kind === "media") return pickMedia();
  const p = bg.type === "generated" ? (bg.params || {}) : (S.keepParams || { colors: ["#F7F8FA", "#E9EDF2", "#FFFFFF"], loop_seconds: 30 });
  if (kind === "solid" && !p.color) p.color = (p.colors || [])[0] || p.base || "#101418";
  if (kind === "snow" && !(p.particles || {}).fall_seconds) p.particles = { count: 90, color: "#FFFFFFF0", size: 0.012, sway: 0.015, fall_seconds: [7, 3.5] };
  scr.background = { type: "generated", generator: kind, params: p };
  changed(); renderInspector();
}

function pickMedia() {
  const f = el("input", { type: "file", accept: ".mp4,.webm,.mov,.mkv,.gif,.png,.jpg,.jpeg,.webp" });
  f.onchange = async () => {
    const file = f.files[0];
    if (!file) return;
    toast(file.name, false, "upload");
    const r = await fetch(`/api/theme/asset?id=${encodeURIComponent(S.sel)}&name=${encodeURIComponent(file.name)}`,
                          { method: "POST", headers: { "X-RigTheme-UI": TOKEN }, body: file });
    const d = await r.json().catch(() => ({ errors: ["upload failed"] }));
    if (!d.ok) return toast((d.errors || ["upload failed"]).join("; "), true);
    const bg = S.T.screen.background || {};
    if (bg.type === "generated") S.keepParams = bg.params;
    S.T.screen.background = { type: d.type, file: d.file };
    S.installed = true;
    changed(); renderInspector();
  };
  f.click();
}

function setLayout(v) {
  const scr = S.T.screen;
  if (v === "custom") return;
  delete scr.widgets; delete scr.layouts;
  scr.overlay = { text: "#FFFFFF", label: "#FFFFFFAA", accent: "#FFFFFF", track: "#FFFFFF33", font: "light", ...(scr.overlay || {}), layout: v };
  changed(); renderInspector();
}

function renderInspector() {
  const T = S.T, box = $("#inspector"), keep = box.scrollTop;
  box.innerHTML = "";
  const scr = T.screen, bg = scr.background || (scr.background = { type: "generated", generator: "solid", params: {} });

  const g1 = group("Screen");
  const kind = bg.type === "generated" ? bg.generator : "media";
  g1.append(row("image", "Background", chips([["solid", "Solid"], ["gradient", "Gradient"], ["aurora", "Aurora"], ["sheen", "Sheen"], ["grid", "Grid"],
    ["snow", "Snow", "Falling snow. Pair it with the Snowfall light effect: both run on one clock"], ["media", "Video", "Your own video, GIF or picture"]], kind, setBackground)));
  if (bg.type === "generated") {
    const p = bg.params || (bg.params = {});
    g1.append(row("palette", "Colours", bgColours(bg.generator, p)));
    if (bg.generator !== "solid") g1.append(row("speed", "Motion", slider(0, 100, 1, Math.round((62 - (p.loop_seconds ?? 20)) / 0.54), v => { p.loop_seconds = Math.round(62 - v * 0.54); }, "Motion")));
    const part = p.particles;
    const line = inline(toggle(!!part, on => { if (on) p.particles = S.keepParticles || { count: 28, color: "#FFFFFFCC", size: 0.008, sway: 0.03 }; else { S.keepParticles = p.particles; delete p.particles; } }, "Floating particles"));
    if (part) line.append(slider(4, 160, 1, part.count ?? 40, v => { part.count = v; }, "How many"), swatch(part.color || "#FFFFFFCC", "Particle colour", v => { part.color = v; }));
    g1.append(row("sparkle", "Particles", line));
  } else {
    const name = el("span", { class: "file" });
    name.textContent = (bg.file || "").split("/").pop();
    g1.append(row("folder", "Your file", inline(name, el("button", { class: "ib", "data-i": "upload", "data-tip": "Replace", onclick: pickMedia }))));
  }
  g1.append(row("sun", "Screen brightness", slider(10, 100, 1, scr.brightness ?? 85, v => { scr.brightness = v; }, "Screen brightness")));

  const g2 = group("Overlay");
  const custom = !!(scr.widgets && scr.widgets.length) || !!(scr.layouts && Object.keys(scr.layouts).length);
  const ov = scr.overlay, layout = custom ? "custom" : ov ? (ov.layout || "gauges") : "none";
  const opts = [["gauges", "Gauges", "Clock, CPU and GPU temperature rings, load bars"], ["minimal", "Minimal", "Clock and two temperatures"],
                ["gpu", "Clock + GPU", "Clock, date and weather on one side, GPU dial and stats on the other. For builds whose cooler shows the CPU."],
                ["clock", "Clock"], ["none", "None", "Background only"]];
  if (custom) opts.unshift(["custom", "Custom", "Hand-placed in theme.json. Picking another layout replaces it."]);
  g2.append(row("layout", "Layout", chips(opts, layout, setLayout)));
  if (!custom && ov && layout !== "none") {
    const cols = inline(swatch(ov.text || "#FFFFFF", "Numbers and clock", v => { ov.text = v; ov.track = v.slice(0, 7) + "26"; }));
    if (layout !== "clock") cols.append(swatch(ov.label || "#FFFFFFAA", "Labels", v => { ov.label = v; }));
    if (layout === "gauges" || layout === "gpu") cols.append(swatch(ov.accent || "#FFFFFF", "Gauges", v => { ov.accent = v; }));
    g2.append(row("palette", "Colours", cols));
    g2.append(row("type", "Typeface", chips([["light", "Light"], ["sans", "Regular"], ["semibold", "Medium"], ["bold", "Bold"], ["display", "Display"], ["mono", "Mono"]],
      ov.font || "light", v => { ov.font = v; changed(); renderInspector(); })));
    g2.append(row("square", "Panel", toggle(!!ov.card, on => { if (on) ov.card = luminance(ov.text || "#FFFFFF") > 0.5 ? "#0B0E1466" : "#FFFFFFB3"; else delete ov.card; },
      "Soft panel behind the readings, for busy backgrounds")));
  }

  const g3 = group("Lights");
  const L = T.lighting || (T.lighting = { effect: "static", colors: ["#FFFFFF"] });
  const fx = L.effect || "static";
  g3.append(row("fan", "Effect", chips([["static", "Still"], ["breathing", "Breathe"], ["pulse", "Pulse"], ["rotate", "Rotate"], ["gradient", "Flow"], ["wave", "Wave"], ["meadow", "Meadow"], ["chase", "Chase"], ["sparkle", "Sparkle"],
    ["snowfall", "Snowfall", "White streaks fall down strips and strimers; fans pulse on the same beat as the Snow background"],
    ["screen", "Match screen", "Fans and strip follow the colours on the screen"], ["off", "Off"]], fx, v => { L.effect = v; changed(); renderInspector(); })));
  if (fx !== "off" && fx !== "screen") {
    if (!Array.isArray(L.colors) || !L.colors.length) L.colors = ["#FFFFFF"];
    g3.append(row("palette", "Colours", swatchList(L.colors, "Colour", 1, 6)));
  }
  if (["static", "breathing", "pulse", "rotate", "gradient", "wave", "meadow", "chase", "sparkle", "snowfall"].includes(fx)) g3.append(row("speed", "Speed", slider(0, 1, 0.01, L.speed ?? 0.3, v => { L.speed = v; }, "Speed")));
  if (fx !== "off") g3.append(row("bulb", "Light brightness", slider(0.1, 1, 0.01, L.brightness ?? 1, v => { L.brightness = v; }, "Light brightness")));

  box.append(g1, g2, g3);
  box.scrollTop = keep;
}

// ---------------------------------------------------------------- bar actions
$("#name").oninput = e => { S.T.name = e.target.value; changed(); };
$("#shapes").onclick = e => {
  const b = e.target.closest("[data-shape]");
  if (!b) return;
  S.shape = b.dataset.shape;
  $$("#shapes .ib").forEach(x => x.classList.toggle("on", x === b));
  $("#screen").className = "screen " + S.shape;
  renderShelf();
  preview();
};
$("#tone").onclick = e => {
  const b = e.target.closest("[data-tone]");
  if (!b) return;
  S.tone = b.dataset.tone;
  $$("#tone .ib").forEach(x => x.classList.toggle("on", x === b));
  renderShelf();
};
$("#save").onclick = async () => {
  if (!S.T.name.trim()) return toast("Give the theme a name", true);
  const r = await act(() => api("theme/save", { theme: S.T }), "Saved");
  if (!r) return;
  S.T.version = r.version; S.saved = JSON.stringify(S.T); S.installed = true; S.nonce++;
  await refresh(); syncBar(); preview(); loadLibrary();
};
$("#discard").onclick = () => { S.T = JSON.parse(S.saved); $("#name").value = S.T.name; renderInspector(); syncBar(); preview(); };
$("#use").onclick = async () => {
  if (dirty()) return toast("Save first", true, "save");
  if (await act(() => api("active", { id: S.sel }), "On this PC now")) { S.installed = true; await refresh(); syncBar(); }
};
$("#push").onclick = async () => { if (await act(() => api("library/push", { id: S.sel }), "Sent to the library")) loadLibrary(); };
$("#new").onclick = async () => {
  if (dirty()) return toast("Save or discard your changes first", true, "save");
  const r = await act(() => api("theme/duplicate", { id: S.sel, name: S.T.name + " copy" }));
  if (!r) return;
  await refresh(); await load(r.id);
  $("#name").focus(); $("#name").select();
};
let armed = 0;
$("#del").onclick = async () => {
  const b = $("#del");
  if (Date.now() - armed > 3000) {            // first click arms, second click removes: no dialog needed
    armed = Date.now(); b.classList.add("armed"); b.dataset.tip = "Click again to remove";
    setTimeout(() => { b.classList.remove("armed"); syncBar(); }, 3000);
    return;
  }
  armed = 0; b.classList.remove("armed");
  if (!await act(() => api("theme/delete", { id: S.sel }), "Removed")) return;
  S.T = null; S.sel = null;
  await refresh();
  if (S.state.themes.length) load(S.state.active && S.state.themes.some(t => t.id === S.state.active) ? S.state.active : S.state.themes[0].id);
};
addEventListener("keydown", e => { if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") { e.preventDefault(); if (dirty()) $("#save").click(); } });

// ---------------------------------------------------------------- library
async function loadLibrary() {
  try { S.lib = await api("library"); } catch (e) { S.lib = { reachable: false, themes: {}, url: "" }; }
  const lib = S.lib, cls = lib.reachable ? (lib.has_token ? "ok" : "warn") : "";
  $("#libdot").className = $("#libdot2").className = "dot " + cls;
  const n = Object.values(lib.themes).filter(t => t.sync !== "local-only").length;
  $("#libstate").textContent = lib.reachable ? `${n} theme${n === 1 ? "" : "s"}` : "Not reachable";
  $("#lib").dataset.tip = lib.reachable ? (lib.has_token ? "Theme library: connected" : "Theme library: connected, no key to send") : "Theme library: not reachable";
  if (document.activeElement !== $("#liburl")) $("#liburl").value = lib.url || "";
  off($("#pullall"), !lib.reachable); off($("#pushall"), !lib.reachable || !lib.has_token);
  if (S.state) { renderShelf(); if (S.T) syncBar(); }
}
$("#lib").onclick = e => { e.stopPropagation(); $("#libpop").classList.toggle("hidden"); };
document.addEventListener("pointerdown", e => { if (!e.target.closest("#libpop") && !e.target.closest("#lib")) $("#libpop").classList.add("hidden"); });
$("#libsave").onclick = async () => {
  const body = { hub_url: $("#liburl").value };
  if ($("#libtoken").value) body.hub_token = $("#libtoken").value;
  if (await act(() => api("config", body))) { $("#libtoken").value = ""; await loadLibrary(); toast(S.lib.reachable ? "Connected" : "Not reachable", !S.lib.reachable); }
};
async function syncAll(kinds, route, done) {
  const ids = Object.entries(S.lib.themes).filter(([, t]) => kinds.includes(t.sync)).map(([id]) => id);
  if (!ids.length) return toast("Nothing to do");
  for (const id of ids) if (!await act(() => api(route, { id }))) return;
  toast(`${done} ${ids.length}`);
  await refresh(); loadLibrary();
}
$("#pullall").onclick = () => syncAll(["library-only", "behind"], "library/pull", "Copied");
$("#pushall").onclick = () => syncAll(["local-only", "ahead"], "library/push", "Sent");

// ---------------------------------------------------------------- build
const saveProfile = debounce(() => act(() => api("build/profile", { lighting: S.prof.lighting, screens: S.prof.screens })), 300);

async function renderBuild() {
  const page = $("#v-build");
  if (!page.children.length) page.innerHTML = `<section class="panel"><div class="progress"><i></i></div></section>`;
  const b = await act(() => api("build"));
  if (!b || S.view !== "build") return;
  S.prof = { lighting: { zones: [], white_balance: [1, 1, 1], ...(b.profile.lighting || {}) }, screens: { ...(b.profile.screens || {}) } };
  page.innerHTML = "";

  const p1 = el("section", { class: "panel" }, `<h2><span data-i="monitor"></span>Screens<span class="grow"></span></h2>`);
  $("h2", p1).append(el("button", { class: "ib", "data-i": "refresh", "data-tip": "Look again", onclick: renderBuild }));
  if (!b.screens.length) p1.append(el("div", { class: "empty" }, `${icon("monitor")}<span>No screen plugged in</span>`));
  for (const s of b.screens) {
    const rot = (S.prof.screens[s.key] || {}).rotate || 0;
    const it = el("div", { class: "item" });
    const what = el("div", { class: "what" }, `<b></b><span></span>`);
    what.firstChild.textContent = s.name;
    what.lastChild.textContent = s.usb + (s.width ? ` · ${s.width}×${s.height}` : "");
    const acts = el("div", { class: "acts" });
    const chips = {
      hongtai: [["terminator", "End mark", "Send an end mark after each picture. Try this if the screen stays black."],
                ["keepalive_each", "Keep-alive", "Send a keep-alive with every picture. Try this if the picture freezes."]],
      thermalright: [["turned", "Turned picture", "Send the picture turned a quarter. Some Trofeo screens need this: try it if the picture comes out sideways or cut off."]],
    }[s.driver];
    if (chips) {
      for (const [q, label, tip] of chips) {
        acts.append(el("button", { class: "chip" + (s.quirks[q] ? " on" : ""), "data-tip": tip, onclick: async () => {
          s.quirks[q] = !s.quirks[q];
          if (await act(() => api("build/quirks", { usb: s.usb, driver: s.driver, name: s.name, quirks: s.quirks }))) renderBuild();
        } }, label));
      }
    }
    acts.append(el("button", { class: "ib", "data-i": "rotate", "data-tip": `Turn the picture: ${rot}°`, onclick: () => {
      S.prof.screens[s.key] = { ...(S.prof.screens[s.key] || {}), rotate: (rot + 90) % 360 };
      saveProfile(); setTimeout(renderBuild, 400);
    } }));
    acts.append(el("button", { class: "ib", "data-i": "sparkle", "data-tip": s.running ? "Showing your theme now" : "Show a test card for 4 seconds", onclick: async e => {
      const btn = e.currentTarget; off(btn, true);
      const r = await act(() => api("build/test", { address: s.address, quirks: s.quirks }));
      off(btn, false);
      if (r) toast(`${r.info.width}×${r.info.height}`);
    } }));
    it.append(el("span", { class: "lead", "data-i": s.width ? shapeOf(s.width, s.height) : "monitor" }), what, acts);
    p1.append(it);
  }

  const lit = b.lighting;
  const p2 = el("section", { class: "panel" }, `<h2><span data-i="bulb"></span>Lights<span class="dot ${lit.reachable ? "ok" : ""}" data-tip="${lit.reachable ? "OpenRGB is connected" : "OpenRGB is not running"}"></span><span class="grow"></span></h2>`);
  $("h2", p2).append(el("button", { class: "ib", "data-i": "refresh", "data-tip": "Look again", onclick: renderBuild }));
  if (!lit.zones.length) p2.append(el("div", { class: "empty" }, `${icon("bulb")}<span>${lit.reachable ? "No lighting zones found" : "OpenRGB is not running"}</span>`));
  const saved = new Map(S.prof.lighting.zones.map(z => [z.device + "\n" + z.zone, z]));
  const zones = lit.zones.map(z => ({ role: "fans", reverse: false, lanes: 1, ...z, ...(saved.get(z.device + "\n" + z.zone) || {}) }));
  const keep = () => { S.prof.lighting.zones = zones.map(z => ({ device: z.device, zone: z.zone, role: z.role, leds: z.leds, reverse: z.reverse, lanes: z.lanes || 1 })); saveProfile(); };
  for (const z of zones) {
    const it = el("div", { class: "item" });
    const what = el("div", { class: "what" }, `<b></b><span></span>`);
    what.firstChild.textContent = z.zone; what.lastChild.textContent = z.device;
    const lead = el("span", { class: "lead", "data-i": z.role === "strip" ? "strip" : z.role === "skip" ? "power" : "fan" });
    const seg = el("div", { class: "seg" });
    for (const [role, ic, tip] of [["fans", "fan", "Fans"], ["strip", "strip", "Strip or strimer"], ["skip", "power", "Leave this one alone"]]) {
      seg.append(el("button", { class: "ib" + (z.role === role ? " on" : ""), "data-i": ic, "data-tip": tip, onclick: () => { z.role = role; keep(); renderBuildSoon(); } }));
    }
    const count = el("input", { type: "number", min: 1, max: 600, value: z.leds, "data-tip": "Number of LEDs on this header", "aria-label": "Number of LEDs" });
    count.onchange = () => { z.leds = Math.max(1, Math.min(600, parseInt(count.value) || 1)); keep(); };
    const flip = el("button", { class: "ib" + (z.reverse ? " on" : ""), "data-i": "flip", "data-tip": "Run the effect the other way", onclick: () => { z.reverse = !z.reverse; flip.classList.toggle("on", z.reverse); keep(); } });
    const acts = el("div", { class: "acts" });
    acts.append(seg, count);
    if (z.role === "strip") {
      const lanes = el("input", { type: "number", min: 1, max: 24, value: z.lanes || 1, "data-tip": "Light guides side by side (a strimer has several; a plain strip has 1)", "aria-label": "Light guides side by side" });
      lanes.onchange = () => { z.lanes = Math.max(1, Math.min(24, parseInt(lanes.value) || 1)); keep(); };
      acts.append(lanes);
    }
    acts.append(flip);
    it.append(lead, what, acts);
    p2.append(it);
  }
  const wb = S.prof.lighting.white_balance;
  const bal = el("div", { class: "item" });
  const sl = el("div", { class: "inline" });
  ["#E5484D", "#30A46C", "#3E63DD"].forEach((col, i) => {
    const s = el("input", { type: "range", min: 0.5, max: 1, step: 0.01, value: wb[i], style: `--accent:${col}`, "aria-label": ["Red", "Green", "Blue"][i], "data-tip": ["Red", "Green", "Blue"][i] });
    paintRange(s);
    s.oninput = () => { wb[i] = parseFloat(s.value); saveProfile(); };
    sl.append(s);
  });
  bal.append(el("span", { class: "lead", "data-i": "palette", "data-tip": "White balance. Pull blue down if white looks icy in a white case." }), sl, el("span"));
  if (zones.length) p2.append(bal);
  page.append(p1, p2);
}
const renderBuildSoon = debounce(renderBuild, 450);

// ---------------------------------------------------------------- ship
function renderShip() {
  const page = $("#v-ship"), ship = S.ship;
  if (!ship.theme || !S.state.themes.some(t => t.id === ship.theme)) ship.theme = S.state.active || (S.state.themes[0] || {}).id;
  page.innerHTML = "";
  const p1 = el("section", { class: "panel" }, `<h2><span data-i="star"></span>Customer's theme<span class="grow"></span></h2><div class="minis"></div>`);
  for (const t of S.state.themes) {
    const c = el("button", { class: "card" + (t.id === ship.theme ? " on" : ""), "data-tip": t.name, "aria-label": t.name },
      `<div class="thumb" style="--ar:1/2"><img loading="lazy" alt="" src="${thumbUrl(t, "tall")}"></div>`);
    c.onclick = () => { ship.theme = t.id; renderShip(); };
    $(".minis", p1).append(c);
  }
  const all = el("div", { class: "item" }, `<span class="lead" data-i="grid"></span><div class="what"><b>Include the others</b></div>`);
  all.append(el("button", { class: "switch" + (ship.all ? " on" : ""), role: "switch", "aria-checked": String(ship.all), "aria-label": "Include the others",
                            "data-tip": "Also install your other themes so the owner can switch", onclick: () => { ship.all = !ship.all; renderShip(); } }));
  p1.append(all);

  const lib = S.lib, job = ship.job;
  const p2 = el("section", { class: "panel" }, `<h2><span data-i="box"></span>Ship<span class="grow"></span></h2>`);
  const rec = el("div", { class: "item" }, `<span class="lead" data-i="tag"></span>`);
  const serial = el("input", { type: "text", placeholder: "Serial or order number", spellcheck: "false", value: ship.serial || "", "aria-label": "Serial or order number" });
  serial.oninput = () => { ship.serial = serial.value; };
  const recBtn = el("button", { class: "btn", "data-i": "cloud", "data-tip": lib.reachable && lib.has_token ? "Save this build's theme and hardware in the library"
    : "Needs the theme library and its key" }, "Record");
  off(recBtn, !(lib.reachable && lib.has_token));
  recBtn.onclick = () => act(() => api("library/record", { serial: serial.value, theme: ship.theme, extras: ship.all ? S.state.themes.map(t => t.id).filter(i => i !== ship.theme) : [] }), "Recorded");
  rec.append(serial, recBtn);
  const inst = el("div", { class: "item" }, `<span class="lead" data-i="down"></span><div class="what"><b>Installer</b><span></span></div>`);
  $(".what span", inst).textContent = !job ? "" : job.state === "running" ? "Building…" : job.state === "done" ? "Ready" : "Failed";
  const acts = el("div", { class: "acts" });
  if (job && job.state === "done") acts.append(el("button", { class: "ib", "data-i": "folder", "data-tip": "Open the installer folder", onclick: () => act(() => api("open", { what: "payload" })) }));
  const go = el("button", { class: "btn primary", "data-i": "box", "data-tip": "Package the app, the themes and this build's settings for the Windows image" }, "Build");
  off(go, job && job.state === "running");
  go.onclick = async () => {
    const extras = ship.all ? S.state.themes.map(t => t.id).filter(i => i !== ship.theme) : [];
    const r = await act(() => api("payload", { theme: ship.theme, extras }));
    if (!r) return;
    ship.job = { id: r.job, state: "running" };
    renderShip(); pollJob();
  };
  acts.append(go);
  inst.append(acts);
  p2.append(rec, inst);
  if (job && job.state === "running") p2.append(el("div", { class: "progress" }, "<i></i>"));
  if (job && job.state === "error") { const pre = el("pre", { class: "log" }); pre.textContent = job.log || ""; p2.append(pre); }
  page.append(p1, p2);
}
async function pollJob() {
  const job = S.ship.job;
  if (!job || job.state !== "running") return;
  try { Object.assign(job, await api("job/" + job.id)); } catch (e) { job.state = "error"; job.log = e.message; }
  if (job.state === "running") return setTimeout(pollJob, 1500);
  if (S.view === "ship") renderShip();
  toast(job.state === "done" ? "Installer ready" : "Installer failed", job.state !== "done");
}

// ---------------------------------------------------------------- views
function show(view) {
  S.view = view;
  for (const v of ["themes", "build", "ship"]) $("#v-" + v).classList.toggle("hidden", v !== view);
  $$(".rail [data-view]").forEach(b => b.classList.toggle("on", b.dataset.view === view));
  if (view === "themes") preview(); else { live.stop(); lights.stop(); }
  if (view === "build") renderBuild();
  if (view === "ship") renderShip();
}
$$(".rail [data-view]").forEach(b => { b.onclick = () => show(b.dataset.view); });

(async function boot() {
  hydrateIcons();
  modeButton($("#mode"));                                // dark or light: Windows decides until it is chosen here
  await refresh();
  const first = S.state.themes.find(t => t.id === S.state.active) || S.state.themes[0];
  if (first) await load(first.id);
  loadLibrary();
  setInterval(loadLibrary, 30000);
})();
