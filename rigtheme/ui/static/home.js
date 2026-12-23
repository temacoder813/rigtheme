// RigTheme: the PC owner's app. Top to bottom: the screen and the lights as they run, what is running now
// (with Edit theme), the themes to pick from, the levers and colours, the row of effects.
"use strict";

const H = { state: null, size: "", layout: "" };
const RAINBOW = "conic-gradient(#ff2a2a, #ffd400, #2bd437, #1ec8ff, #2a3cff, #d42aff, #ff2a2a)";
const DPR = Math.min(2, window.devicePixelRatio || 1);
// The styles the owner can put on any theme, in the order they are shown. The lighting engine says which of
// them it can run (state.choices), so a style appears here the moment the engine has it and never before.
const STYLES = ["breathing", "pulse", "static", "rotate", "cycle", "rainbow", "stream", "stream2", "streamout"];
const TWO_COLORS = ["stream2", "streamout"];                     // these take the look's second colour too
const OWN_COLOURS = ["cycle", "rainbow"];                         // these bring their colours with them
const SELF_COLOURED = [...OWN_COLOURS, "screen"];                 // and so does one that copies the picture on the screen
const choices = () => STYLES.filter(c => (H.state.choices || STYLES.slice(0, 4)).includes(c));
const live = new LiveView($("#glass"));
const lights = new LightView($("#lights"));
// A hidden or minimized window stops both moving previews and starts them again when it is shown.
document.addEventListener("visibilitychange", () => {
  if (document.hidden) { live.pause(); lights.pause(); } else { live.resume(); lights.resume(); }
});
// In the tray (2026-12-21, the owner: "minimize to tray, where the app is accessible in the app tray but not actively
// open and does not need to be relaunched") the window tells the page outright, as a hidden window may still count
// as seen: both previews stop, the 5-second look at the PC's state stops, and a light test of "Add a lit part"
// hands the lights back. Shown again, all of it picks up at once.
window.rtTray = hidden => {
  H.tray = !!hidden;
  if (H.tray) { live.pause(); lights.pause(); ltStop(); } else { live.resume(); lights.resume(); poll(); }
};
// The levers and the lights switch share one saving: what each one changed waits together, so a quick second
// change never throws the first away.
const SET = { waiting: {} };
const sendSettings = debounce(() => { const body = SET.waiting; SET.waiting = {}; return act(() => api("settings", body)); }, 120);
function saveSettings(body) { Object.assign(SET.waiting, body); H.touched = Date.now(); sendSettings(); }
// Brightness is kept per theme. The page reads st.settings as ever; this fills it in for the theme it shows,
// which can be a theme the PC has not reached yet, or the one being edited while a rotation moved the PC on.
// While the themes rotate they all use the PC's one level, and the levers set that one: a rotation never
// changes the brightness.
const rotating = (st = H.state) => !!(st && st.rotate && st.rotate.on);
const levelTip = () => rotating() ? "Shared by all themes while rotating" : "Saved per theme";
function useLevels(st = H.state) {
  const lv = st.levels, own = lv && !rotating(st) && lv.themes[st.active] || {};
  if (!lv) return;
  st.settings.screen_brightness = own.screen ?? lv.screen;
  st.settings.light_brightness = own.light ?? lv.light;
}
function setLevel(part, value) {                                  // part: "screen" or "light", for the theme shown
  const st = H.state;
  st.settings[part + "_brightness"] = value;
  if (st.levels && rotating(st)) st.levels[part] = value;
  else if (st.levels) (st.levels.themes[st.active] || (st.levels.themes[st.active] = {}))[part] = value;
  applyLevels();
  saveSettings({ theme: st.active, [part + "_brightness"]: value });
}
const theme = (id = H.state.active) => H.state.themes.find(x => x.id === id);
const paint = color => color === "rainbow" ? `--c:${RAINBOW}` : `--c:${color}`;
const same = (a, b) => String(a).toUpperCase() === String(b).toUpperCase();

// ---- the light effects: an icon that shows what the lights do, the name, and what fans and strimers do ----
// The second line of each tooltip says what happens on the strimers (strimers): they are part of every effect.
const FX = {
  breathing: ["fx-breath", "Breathing", "Fades in and out"],
  pulse: ["fx-pulse", "Pulsing", "Beats like a heart"],
  static: ["fx-steady", "Steady", "One steady color"],
  rotate: ["fx-rotate", "Rotating", "Light spins around each fan"],
  cycle: ["fx-cycle", "Color cycle", "Fades through every color"],
  rainbow: ["fx-rainbow", "Rainbow", "A spinning rainbow"],
  stream: ["fx-chase", "Stream", "Light flows down strips and around fans in one color."],
  stream2: ["fx-stream2", "Two-color stream", "Two colors take turns flowing down strips and around fans."],
  streamout: ["fx-streamout", "Stream, outside steady", "Parts inside the case stream in two colors. Outside lights hold the second color."],
  snowfall: ["fx-snow", "Snowfall", "Light falls like snow"],
  meadow: ["fx-meadow", "Meadow", "Slow waves, like grass in the wind"],
  wave: ["fx-wave", "Wave", "Light rolls along in waves"],
  chase: ["fx-chase", "Chase", "A light with a tail runs around"],
  sparkle: ["fx-sparkle", "Sparkle", "Random twinkles"],
  gradient: ["fx-gradient", "Gradient", "Theme colors drift along"],
  screen: ["fx-screen", "Screen colors", "Colors follow the screen picture"],
  off: ["power", "Off", "Lights stay off"],
};
// An effect that a board or a part names itself (Gigabyte, ASRock, a graphics card): the nearest picture for its name.
const OWN_FX = [[/^off$/, "power", "Lights stay off."], [/double|strobe/, "fx-flash2", "Double blink."],
  [/flash|blink|lightning/, "fx-flash", "Blinks on and off."], [/breath|fad(e|ing)/, "fx-breath", "Fades in and out."],
  [/heart|pulse|beat/, "fx-pulse", "Beats like a heart."], [/wave|tide|flow|ripple|spring/, "fx-wave", "Colors roll along in waves."],
  [/rainbow|neon/, "fx-rainbow", "Every rainbow color at once."],
  [/chase|comet|meteor|marquee|scan|trail|racing|stack|cram|run/, "fx-chase", "A light runs around."],
  [/cycle|spectrum|shift/, "fx-cycle", "Fades through every color."], [/spin|rotat|swirl|vortex|radar/, "fx-rotate", "Light spins around."],
  [/random|chaos|mix/, "fx-random", "Random colors."], [/snow|rain/, "fx-snow", "Light falls like snow."],
  [/spark|star|twinkle|glitter/, "fx-sparkle", "Random twinkles."], [/music|audio|sound/, "fx-music", "Moves with your music."],
  [/temp|thermal|heat/, "thermo", "Color shows how warm the PC is."], [/static|steady|solid|fixed|always/, "fx-steady", "One steady color."]];
const ownFx = name => OWN_FX.find(([re]) => re.test(name.toLowerCase())) || [0, "fx-sparkle", ""];
const ownIcon = name => ownFx(name)[1];
const ownSays = name => ownFx(name)[2];
function fxInfo(effect) {
  if (effect.startsWith("board:")) {
    const raw = effect.slice(6), n = /^static$/i.test(raw) ? "Steady" : raw;      // the board's word for what every other PC calls Steady
    return { icon: ownIcon(raw), name: n, tip: `${n}\n${ownSays(raw)} Runs on all your lights.`.replace("\n ", "\n") };
  }
  const m = FX[effect] || ["fx-sparkle", effect ? effect[0].toUpperCase() + effect.slice(1) : "Steady", ""];
  return { icon: m[0], name: m[1], tip: m[2] ? `${m[1]}\n${m[2]}` : m[1] };
}
// A colour in words, never as a number. A theme still in the colour it came with carries the name of its colour
// group ("Light blue"); a colour the owner mixed on the wheel is "Custom color".
const lookOf = id => (H.state.looks || []).find(k => (k.themes || [k.theme]).includes(id));
const listedColor = color => (H.state.palette || []).find(c => same(c.color, color));
function colorName(color, id) {
  const hit = listedColor(color), t = id && theme(id), k = id && lookOf(id);
  if (hit) return hit.name;
  if (color === "rainbow") return "Color cycle";
  return t && k && same((t.light || {}).color, color) ? k.name : t && same((t.light || {}).color, color) ? "Theme color" : "Custom color";
}
// The dot beside that name: a theme still in the colour it came with wears its group's dot, the one above the
// ribbon (what is sent to the lights is tuned for LEDs and looks deeper on a monitor than the group's colour).
function dotOf(color, id) {
  const t = id && theme(id), k = id && lookOf(id);
  return !listedColor(color) && t && k && k.color && same((t.light || {}).color, color) ? k.color : color;
}
// The line about a theme's lights in its picture's tooltip.
function lightsLine(id) {
  const now = style(id), name = SELF_COLOURED.includes(now.effect) ? `${fxInfo(now.effect).name} colors` : colorName(now.color, id);
  return /colou?r/i.test(name) ? name : `${name} lights`;
}
// A tip that changes with what the control can do now; the control's spoken description follows it.
function setTip(n, text) { if (n && n.dataset.tip !== text) { n.dataset.tip = text; nameFromTip(n); } }

// Every look keeps its own light style. Until the owner picks one, a look shows the style it came with.
function style(id) {
  const st = H.state, own = (st.styles || {})[id] || {}, base = (st.themes.find(x => x.id === id) || {}).light || {};
  return { effect: own.effect || base.effect || "", speed: own.speed ?? base.speed ?? 30, color: own.color || base.color || "#FFFFFF",
           color2: own.color2 || base.color2 || "", own, base };
}
const hash = s => { let h = 0; for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) | 0; return (h >>> 0).toString(36); };
function lightsUrl(t) {
  const own = style(t.id).own;
  // The parts with lights of their own are in the picture too: a new part, or a new style for one, starts it afresh.
  const parts = hash(JSON.stringify([(H.state.devices || []).map(d => [d.key, d.lights]), H.state.device_styles || {}]));
  return `/api/lights/${t.id}?v=${t.stamp}&e=${own.effect || ""}&s=${own.speed ?? ""}&c=${encodeURIComponent(own.color || "")}&c2=${encodeURIComponent(own.color2 || "")}&d=${parts}&o=${(H.state.lit || {}).stamp || ""}`;
}
const saveStyle = debounce(body => act(() => api("style", body)), 150);
// The clock and dials of a theme that matches its lights follow the owner's light colour, so the colour is part
// of each picture's address: a new colour brings a new picture.
const tone = t => { const c = style(t.id).own.color; return c ? "&k=" + encodeURIComponent(c) : ""; };
// A picture in the ribbon shows a set time and sample readings (`p=1`): it is drawn once and kept, so the PC
// never draws every theme again for the clock. The time and the readings are live in the preview only.
const tile = t => { const [w, h] = H.state.screen; return `/api/frame/${t.id}?w=${Math.round(H.tw * DPR)}&h=${Math.round(H.tw * DPR * h / w)}&t=2&v=${t.stamp}${tone(t)}&p=1${H.state.weather_ready ? "&wr=1" : ""}`; };
// The theme's name and details sit right under the preview, inside its box: the room they take there.
const nowRoom = () => { const h = $(".now").offsetHeight; return h ? h + 10 : 0; };
const recolor = debounce(() => {
  if (ED.open) return edPreview();
  const t = theme(), img = $("#tray .card.on img");
  if (img && t) img.src = tile(t);
  show();
}, 450);
const showLights = debounce(() => { const t = theme(); if (t) lights.show(lightsUrl(t)); }, 150);
function setStyle(patch) {
  const id = H.state.active, all = H.state.styles || (H.state.styles = {});
  all[id] = { ...(all[id] || {}), ...patch };       // "" hands that part back to the theme
  H.touched = Date.now();
  applyLevels();
  showLights();                                     // the preview follows at once; the PC within a second
  saveStyle({ theme: id, ...all[id] });
  if ("color" in patch && !H.state.lights_only) recolor();
}

// Everything on the page that follows the levers, the colour and the effect: called on every change.
const LIGHTS_OFF = "Turn the lights on first";
function applyLevels() {
  const st = H.state, s = st.settings, now = style(st.active), on = s.lights_on;
  // The preview dims with the sliders so the app shows what the hardware is doing.
  $("#glass").style.filter = `brightness(${(0.3 + 0.7 * s.screen_brightness / 100).toFixed(2)})`;
  lights.dim = on ? 0.15 + 0.85 * s.light_brightness / 100 : 0;      // off: the plate says so in words
  lights.draw();
  const p = $("#power");
  p.classList.toggle("on", on);
  p.setAttribute("aria-checked", String(on));
  setTip(p, on ? "Lights on. Click to turn off." : "Lights off. Click to turn on.");
  // Some of the board's own effects bring their own colours (a rainbow wave) or run at one speed.
  const m = (st.board_modes || []).find(x => "board:" + x.name === now.effect), fxName = fxInfo(now.effect || "static").name;
  const noColor = !!(m && !m.color) || SELF_COLOURED.includes(now.effect), noSpeed = !!(m && !m.speed) || now.effect === "off";
  const whyColor = !on ? LIGHTS_OFF : noColor ? `${fxName} sets its own colors` : "";
  const whySpeed = !on ? LIGHTS_OFF : noSpeed ? `${fxName} has one speed` : "";
  for (const [id, key] of [["sb", "screen_brightness"], ["lb", "light_brightness"]]) { const i = $("#" + id); if (+i.value !== s[key] && !i.matches(":active")) { i.value = s[key]; paintRange(i); } }
  $("#lb").disabled = !on;
  setTip($("#lb").closest(".lever"), "Light brightness\n" + (on ? levelTip() : LIGHTS_OFF));
  setTip($("#sbwrap"), "Screen brightness\n" + levelTip());
  edWords();
  const ls = $("#ls");
  ls.disabled = !on || noSpeed;
  setTip(ls.closest(".lever"), "Effect speed\n" + (whySpeed || "How fast the effect runs"));
  if (+ls.value !== now.speed) { ls.value = now.speed; paintRange(ls); }
  $("#sb-n").textContent = s.screen_brightness;
  $("#lb-n").textContent = s.light_brightness;
  $("#ls-n").textContent = now.speed;
  // The colours. The one that is on: the listed colour itself; for a theme still in the colour it came with, its
  // colour group's; else the wheel button, wearing the owner's own colour.
  const group = lookOf(st.active), kept = !now.own.color;
  const lit = listedColor(now.color) ? now.color : kept && group && listedColor(group.color) ? group.color : null;
  $$("#colors .look").forEach(b => {
    const hit = !!lit && same(b.dataset.color, lit);
    b.classList.toggle("on", hit);
    b.setAttribute("aria-checked", String(hit));
    b.disabled = !on || noColor;
    setTip(b, whyColor ? `${b.dataset.name}\n${whyColor}` : b.dataset.says);
  });
  H.whyColor = whyColor;
  const two = TWO_COLORS.includes(now.effect), c2 = now.color2;
  $("#row2").hidden = !two;
  let hit2 = false;
  $$("#colors2 .look").forEach(b => {
    const hit = !!c2 && same(b.dataset.color, c2);
    hit2 = hit2 || hit;
    b.classList.toggle("on", hit);
    b.setAttribute("aria-checked", String(hit));
    b.disabled = !on;
  });
  const any2 = $("#anyc2");
  if (any2) {
    const mine = !!c2 && !hit2;
    any2.classList.toggle("on", mine);
    any2.setAttribute("aria-checked", String(mine));
    any2.style.cssText = mine ? paint(c2) : "";
    any2.disabled = !on;
  }
  markLooks();
  const any = $("#anyc");
  if (any) {
    any.classList.toggle("on", !lit);
    any.setAttribute("aria-checked", String(!lit));
    any.style.cssText = lit ? "" : paint(now.color);
    any.disabled = !on || noColor;
    setTip(any, whyColor ? `Any color\n${whyColor}` : lit ? "Any color\nPick from the color wheel"
      : `${colorName(now.color, st.active)}${/^#/.test(now.color) ? ", " + now.color.toUpperCase() : ""}\nClick to change`);
  }
  // the effects
  $$("#fx .fx").forEach(b => {
    const hit = b.dataset.fx ? b.dataset.fx === now.effect : !now.own.effect;
    b.classList.toggle("on", hit);
    b.setAttribute("aria-pressed", String(hit));
    b.disabled = !on;
    setTip(b, on ? b.dataset.says : `${b.dataset.name}\n${LIGHTS_OFF}`);
  });
  // what is running now: colour, effect, speed
  const info = on ? fxInfo(now.effect || "static") : { icon: "power", name: "Lights off" };
  $("#f-fx .fi").innerHTML = icon(info.icon);
  $("#f-fx b").textContent = info.name;
  $("#f-color .sw").style.cssText = paint(noColor ? "rainbow" : dotOf(now.color, st.active));
  $("#f-color b").textContent = noColor ? "Effect colors" : colorName(now.color, st.active);
  // With no screen the name above is the colour look: the colour is said once.
  $("#f-color").hidden = !on || now.effect === "off" || (!!st.lights_only && $("#f-color b").textContent === $("#name").textContent);
  setTip($("#f-color"), "Light color" + (noColor || !/^#/.test(now.color) ? "" : `, ${now.color.toUpperCase()}`) + "\nClick to change");
  $("#f-speed").hidden = !on || noSpeed;
  $("#f-speed b").textContent = "Speed " + now.speed;
  // the picture in the ribbon carries the colour too
  const card = $("#tray .card.on"), t = theme();
  if (card && t) { $(".tint", card).style.cssText = paint(noColor ? "rainbow" : dotOf(now.color, t.id)); card.dataset.tip = `${t.name}\n${lightsLine(t.id)}`; }
  // The glow behind the app, and round the picture of the theme in use, is the colour of this theme's lights
  // (every colour for an effect that brings its own). With no screen it goes out with the lights.
  const glow = noColor || now.color === "rainbow" ? "rainbow" : dotOf(now.color, st.active);
  $("#ambient").style.backgroundImage = st.lights_only && !on ? "none" : glow === "rainbow" ? RAINBOW
    : `radial-gradient(ellipse 90% 75% at 50% 24%, ${glow}, transparent 76%), linear-gradient(color-mix(in srgb, ${glow} 40%, transparent), color-mix(in srgb, ${glow} 40%, transparent))`;
  document.documentElement.style.setProperty("--glow", glow === "rainbow" ? "#FFFFFF" : glow);
  if (ED.open) edOriginal();
}

// The effect row. With a theme of its own effect (snowfall, a wave...) that effect comes first, so the owner
// can always go back to it; on a board that only runs its own effects the row is those, named as the board names them.
// A board RigTheme draws on light by light (the Trofeo PC) has RigTheme's own, then the board's extra ones.
const FX_NO = "Your lights can only show one color at a time.";
function renderFx() {
  const st = H.state, box = $("#fx"), t = theme(), base = (t && t.light.effect) || "static", modes = st.board_modes || [];
  const only = st.board_only ?? modes.length > 0;
  // Lights that change all at once (no colour per light) run the board's own effects. The effects that move along the
  // lights are still listed, grayed, with the reason: a board's limit, never hidden for want of a screen.
  const items = only ? [...modes.map(m => ({ fx: "board:" + m.name, m })), ...(st.along || []).map(c => ({ fx: c, no: true }))]
    : [...(choices().includes(base) || base.startsWith("board:") ? [] : [{ fx: "", own: base }]), ...choices().map(c => ({ fx: c })),
       ...modes.map(m => ({ fx: "board:" + m.name, m }))];
  const key = items.map(i => i.fx + "|" + (i.own || "") + (i.no ? "|no" : "")).join(",") + "|" + base;
  if (box.dataset.key === key) return;
  box.dataset.key = key;
  box.innerHTML = "";
  for (const it of items) {
    const info = fxInfo(it.own || it.fx), mine = !!it.own || it.fx === base;      // the effect this theme came with wears a dot
    let tip = info.tip;
    if (it.own) tip = `${info.name}\nTheme default. ${(FX[it.own] || ["", "", ""])[2]}`.trim();
    else if (mine) tip += " (theme default)";
    if (it.m && !it.m.color) tip += " Sets its own colors.";
    box.append(el("button", { class: "fx" + (mine ? " own" : "") + (it.no ? " no" : ""), "aria-disabled": it.no ? "true" : null, "data-fx": it.fx, "data-i": info.icon, "data-tip": tip, "data-says": tip, "data-name": info.name, "aria-label": info.name }));
  }
}

// The light colours: every colour this PC's looks use, then the wheel for any other. Kept per look, like the effect.
function renderColors() {
  const box = $("#colors");
  box.innerHTML = "";
  for (const c of H.state.palette || []) {
    const says = c.color === "rainbow" ? `${c.name}\nFades through every color` : c.name;
    const b = el("button", { class: "look", role: "radio", "data-color": c.color, "data-name": c.name, "data-says": says, "data-tip": says, "aria-label": c.name, style: paint(c.color) });
    b.onclick = () => setStyle({ color: c.color });
    box.append(b);
  }
  const any = el("button", { class: "pickc", id: "anyc", role: "radio", "aria-haspopup": "dialog", "aria-label": "Any color",
    "data-tip": "Any color\nPick from the color wheel" });
  any.onclick = () => pickAny(any);
  box.append(any);
  // The second colour, for Two-color stream and Stream, outside steady: the same colours, kept per look.
  const box2 = $("#colors2");
  box2.textContent = "";
  for (const c of (H.state.palette || []).filter(c => c.color !== "rainbow")) {
    const b = el("button", { class: "look", role: "radio", "data-color": c.color, "data-name": c.name, "data-says": c.name, "data-tip": c.name, "aria-label": c.name, style: paint(c.color) });
    b.onclick = () => setStyle({ color2: c.color });
    box2.append(b);
  }
  const any2 = el("button", { class: "pickc", id: "anyc2", role: "radio", "aria-haspopup": "dialog", "aria-label": "Any color", "data-tip": "Pick any color" });
  any2.onclick = () => {
    const now = style(H.state.active), was = now.own.color2 || "";
    openWheel(any2, /^#/.test(now.color2) ? now.color2 : "#FFFFFF", c => setStyle({ color2: c }),
      { title: "Second color", reset: () => setStyle({ color2: "" }), changed: !!now.own.color2, undo: () => setStyle({ color2: was }) });
  };
  box2.append(any2);
}
// The wheel for the lights' colour, opened by its button in the Lights panel or, with no screen, by Any color in the row of looks.
function pickAny(anchor) {
  const now = style(H.state.active), was = now.own.color || "";
  openWheel(anchor, /^#/.test(now.color) ? now.color : "#FFFFFF", c => setStyle({ color: c }),
    { title: "Light color", reset: () => setStyle({ color: "" }), changed: !!now.own.color, undo: () => setStyle({ color: was }) });
}

// ---- the colour wheel: press or drag in the wheel, or type the colour's number. One wheel for every colour choice. ----
const WH = { h: 0, s: 0, v: 1, on: null, reset: null, was: "", undo: null, anchor: null, under: false };
function hsv2hex(h, s, v) {
  const f = n => { const k = (n + h * 6) % 6; return Math.round(255 * (v - v * s * Math.max(0, Math.min(k, 4 - k, 1)))); };
  return "#" + [f(5), f(3), f(1)].map(x => x.toString(16).padStart(2, "0")).join("").toUpperCase();
}
function hex2hsv(hex) {
  const n = parseInt(hex.slice(1, 7), 16), r = (n >> 16 & 255) / 255, g = (n >> 8 & 255) / 255, b = (n & 255) / 255;
  const v = Math.max(r, g, b), d = v - Math.min(r, g, b);
  const h = !d ? 0 : v === r ? ((g - b) / d + 6) % 6 : v === g ? (b - r) / d + 2 : (r - g) / d + 4;
  return [h / 6, v ? d / v : 0, v];
}
function whPaint(from) {
  const hex = hsv2hex(WH.h, WH.s, WH.v), disc = $("#wh-disc"), R = disc.clientWidth / 2, a = WH.h * 2 * Math.PI, mark = $("#wh-mark");
  mark.style.left = R + Math.sin(a) * WH.s * R + "px";            // the wheel starts with red at the top and runs clockwise
  mark.style.top = R - Math.cos(a) * WH.s * R + "px";
  mark.style.setProperty("--c", hex);
  disc.style.setProperty("--shade", (1 - WH.v).toFixed(3));
  $("#wh-sw").style.setProperty("--c", hex);
  if (from !== "hex") $("#wh-hex").value = hex;
  if (from !== "v") { $("#wh-v").value = Math.round(WH.v * 100); paintRange($("#wh-v")); }
  if (from && WH.on) {
    WH.on(hex);
    if (WH.reset) $("#wh-reset").hidden = false;
    $("#wh-undo").hidden = same(hex, WH.was);
  }
}
function whPlace() {
  const dlg = $("#wheel"), anchor = WH.anchor;
  if (!dlg.open || !anchor || !anchor.isConnected) return;
  const w = dlg.offsetWidth, h = dlg.offsetHeight, a = anchor.getBoundingClientRect();
  if (WH.under && a.bottom + 10 + h <= innerHeight - 8) {      // under what it colours, where its neighbours stay in view
    dlg.style.left = Math.max(8, Math.min(innerWidth - w - 8, a.left + a.width / 2 - w / 2)) + "px";
    dlg.style.top = a.bottom + 10 + "px";
    return;
  }
  // Beside what it colours (right of it, else left), and low: the preview above stays in view while a colour is tried.
  const r = WH.under ? (anchor.closest(".prow") || anchor).getBoundingClientRect() : a;
  let x = r.right + 14;
  if (x + w > innerWidth - 8) x = r.left - w - 14;
  if (x < 8) x = Math.max(8, Math.min(innerWidth - w - 8, a.left + a.width / 2 - w / 2));
  dlg.style.left = x + "px";
  dlg.style.top = Math.max(8, Math.min(innerHeight - h - 8, a.top - h * 0.62)) + "px";
}
// opt.title says what is being coloured; opt.reset hands the colour back to its owner (the theme) and its button
// shows once there is a colour to hand back; opt.undo puts back the colour as it was when the wheel opened
// (without one, that colour is simply sent again); opt.under opens the wheel under the button, not beside it.
function openWheel(anchor, hex, onInput, opt = {}) {
  const dlg = $("#wheel");
  hex = /^#[0-9a-f]{6}$/i.test(hex) ? hex.toUpperCase() : "#FFFFFF";
  [WH.h, WH.s, WH.v] = hex2hsv(hex);
  WH.on = null;
  WH.reset = opt.reset || null;
  WH.was = hex; WH.undo = opt.undo || null; WH.anchor = anchor; WH.under = !!opt.under;
  $("#wh-title").textContent = opt.title || "Color";
  $("#wh-note").textContent = "";
  $("#wh-undo").hidden = true;
  $("#wh-reset").hidden = !opt.reset || opt.changed === false;
  if (!dlg.open) dlg.showModal();
  whPlace();
  whPaint();
  WH.on = onInput;
  $("#wh-hex").focus();
  $("#wh-hex").select();
}
addEventListener("resize", whPlace);                       // the window changed size: the wheel stays by its button
(function wheel() {
  const dlg = $("#wheel"), disc = $("#wh-disc"), hexIn = $("#wh-hex");
  const at = e => {
    const r = disc.getBoundingClientRect(), R = r.width / 2, dx = e.clientX - r.left - R, dy = e.clientY - r.top - R;
    WH.s = Math.min(1, Math.hypot(dx, dy) / R);
    if (WH.s < 0.03) WH.s = 0; else WH.h = (Math.atan2(dx, -dy) / (2 * Math.PI) + 1) % 1;
    whPaint("disc");
  };
  disc.addEventListener("pointerdown", e => { disc.setPointerCapture(e.pointerId); at(e); });
  disc.addEventListener("pointermove", e => { if (disc.hasPointerCapture(e.pointerId)) at(e); });
  disc.addEventListener("keydown", e => {
    const step = { ArrowRight: [1 / 72, 0], ArrowLeft: [-1 / 72, 0], ArrowUp: [0, 0.05], ArrowDown: [0, -0.05] }[e.key];
    if (!step) return;
    e.preventDefault();
    WH.h = (WH.h + step[0] + 1) % 1;
    WH.s = Math.max(0, Math.min(1, WH.s + step[1]));
    whPaint("disc");
  });
  $("#wh-v").addEventListener("input", e => { WH.v = e.target.value / 100; whPaint("v"); });
  const typed = () => {
    let t = hexIn.value.trim().replace(/^#/, "");
    if (/^[0-9a-f]{3}$/i.test(t)) t = t.replace(/./g, "$&$&");
    return /^[0-9a-f]{6}$/i.test(t) ? "#" + t.toUpperCase() : null;
  };
  const note = text => { $("#wh-note").textContent = text; };
  hexIn.addEventListener("input", () => {
    const hex = typed(), raw = hexIn.value.trim().replace(/^#/, "");
    note(hex || (raw.length < 6 && /^[0-9a-f]*$/i.test(raw)) ? "" : "Use 6 characters: 0-9 and A-F");
    if (hex) { [WH.h, WH.s, WH.v] = hex2hsv(hex); whPaint("hex"); }
  });
  // A half-typed or wrong number goes back to the colour shown, and the wheel says so.
  hexIn.addEventListener("blur", () => { if (!typed() && hexIn.value.trim()) note("Not a color code. Color unchanged."); whPaint(); });
  $("#wh-undo").onclick = () => {
    const back = WH.undo, was = WH.was;
    [WH.h, WH.s, WH.v] = hex2hsv(was);
    if (back) { const on = WH.on; WH.on = null; whPaint("undo"); WH.on = on; back(); } else whPaint("undo");
    $("#wh-undo").hidden = true;
    note("");
  };
  hexIn.addEventListener("keydown", e => { if (e.key === "Enter") { e.preventDefault(); dlg.close(); } });
  $("#wh-done").onclick = () => dlg.close();
  $("#wh-reset").onclick = () => { const back = WH.reset; WH.on = null; dlg.close(); if (back) back(); };
  dlg.addEventListener("close", () => { WH.on = null; });
  dlg.addEventListener("pointerdown", e => {                           // a press beside the wheel closes it
    const r = dlg.getBoundingClientRect();
    if (e.target === dlg && (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom)) dlg.close();
  });
})();

// The themes in the ribbon: colour by colour, in the order of the colour looks, then any that belong to none.
function ordered() {
  const st = H.state, by = new Map(st.themes.map(t => [t.id, t])), out = [], seen = new Set();
  for (const k of st.looks || []) for (const id of k.themes || [k.theme]) if (by.has(id) && !seen.has(id)) { seen.add(id); out.push(by.get(id)); }
  for (const t of st.themes) if (!seen.has(t.id)) out.push(t);
  return out;
}
// The ribbon shows whole pictures and moves a page of them at a time, so none is ever cut at the window's edge.
const TRAY_PAD = 18, TRAY_GAP = 18;                        // the tray's own padding and the gap between its columns (app.css)
function trayPage() {
  const tray = $("#tray"), col = (H.tw || 68) + TRAY_GAP;
  return Math.max(1, Math.floor((tray.clientWidth - 2 * TRAY_PAD + TRAY_GAP) / col)) * col;
}
// Bring a theme's picture into view, whole. One already in view stays where it is.
function revealCard(id, smooth = false) {
  const tray = $("#tray"), c = $(`#tray .card[data-id="${id}"]`);
  if (!c) return;
  const left = c.getBoundingClientRect().left - tray.getBoundingClientRect().left + tray.scrollLeft - TRAY_PAD, right = left + c.offsetWidth;
  if (left >= tray.scrollLeft - 1 && right <= tray.scrollLeft + tray.clientWidth - 2 * TRAY_PAD + 1) return;
  const page = trayPage();
  tray.scrollTo({ left: Math.floor((left + 1) / page) * page, behavior: smooth ? "smooth" : "auto" });
}
// How the ribbon is laid out for this screen shape and window: [picture width, rows].
// The preview's size comes from the window's width and the panel has its own height, so the pictures get the
// height that is left: as many rows of good size as fit, and one small row while the panel is open in a small window.
const BESIDE_MIN = 1100;                                    // window width from which a wide screen has its lights beside it
const heroMin = shape => H.state.lights_only ? 190 : shape === "wide" ? (innerHeight < 640 ? 192 : 214) : innerHeight < 700 ? 184 : shape === "square" ? 236 : 258;
const trayPad = () => innerHeight < 640 ? 22 : 34;                         // the tray's own padding with the bar under it
const rowLeast = shape => shape === "wide" ? 50 : (shape === "square" ? 104 : 136) * (innerHeight < 700 ? 0.72 : 1);
const pagePad = () => { const cs = getComputedStyle($("#home")); return [parseFloat(cs.paddingTop) + parseFloat(cs.paddingBottom), parseFloat(cs.rowGap) || 12]; };
// The themes' box without its pictures: its row of colours and its own edges. Measured while it shows, kept for
// while it does not (a theme being edited takes its place).
function themesChrome() {
  const box = $(".themes"), head = $(".thead").offsetHeight;
  if (head) { const cs = getComputedStyle(box); H.chrome = head + parseFloat(cs.paddingTop) + parseFloat(cs.paddingBottom) + 2 + (H.state.lights_only ? 0 : parseFloat(cs.rowGap) || 6); }
  return H.chrome || 68;
}
function ribbon(shape, count) {
  if (H.state.lights_only) return [232, 1];
  const [sw, sh] = H.state.screen, ar = sw / sh, PAD = trayPad(), GAP = 10, [padV, gap] = pagePad();
  const room = innerHeight - padV - $(".hero").offsetHeight - gap - (PANEL.open ? PANEL.height() + gap : 0) - themesChrome();
  const across = ($("#tray").clientWidth || innerWidth * 0.9 - 2) - 2 * TRAY_PAD, per = n => (room - PAD - (n - 1) * GAP) / n;
  let rows = 1, most;
  const least = rowLeast(shape);
  if (shape === "wide") {
    const wide2 = across / 1.75 / ar;                                     // several rows: a whole picture and most of the next across
    if (count > 4 && per(2) >= 72) rows = 2;
    // A tall window: more rows take the band that would stay empty, once each can have its full size.
    for (let n = 6; n > 2 && rows === 2; n--) if (count > 4 * (n - 1) && per(n) >= wide2 * 0.92) rows = n;
    most = rows > 1 ? wide2 : across / 3.1 / ar;
  } else {
    const base = shape === "square" ? 104 : 136;
    if (count > 6 && per(2) >= base) rows = 2;
    most = shape === "square" ? 230 : 300;
  }
  const high = Math.max(least, Math.min(most, per(rows)));
  let tw = Math.floor(high * ar / 4) * 4;
  if (shape === "wide") {
    // Whole pictures across the box: the number of columns nearest to that size, each as wide as fits.
    let cols = Math.max(1, Math.round((across + TRAY_GAP) / (tw + TRAY_GAP)));
    const fit = n => Math.floor((across - (n - 1) * TRAY_GAP) / n);
    if (fit(cols) / ar > high + 0.5) cols++;                 // never taller than its share: the boxes round it do not give
    if (fit(cols) / ar >= least * 0.9) tw = fit(cols);
  }
  return [tw, rows];
}

// The preview's size. A wide screen fills its box from side to side, and the box is nine tenths of the window at
// every size: the height follows from the screen's shape. The screen only gives way where the window is so
// short that not one row of themes would be left under it (the box keeps its width). A tall or square screen,
// and the lights of a PC with no screen, are sized by height: a little under half the window. Nothing here looks at the
// panel, so opening it never changes the preview.
function sizePreview(sw, sh, shape, side) {
  const st = H.state, home = $("#home"), lc = $("#lights"), screen = $("#screen"), box = getComputedStyle($(".hero"));
  const [padV, gap] = pagePad(), under = nowRoom();
  const least = themesChrome() + (st.lights_only ? 0 : rowLeast(shape) + trayPad());
  const most = innerHeight - padV - gap - least - parseFloat(box.paddingTop) - parseFloat(box.paddingBottom) - 2 - under;      // the stage's height at most
  if (st.lights_only) return home.style.setProperty("--stage-h", Math.round(Math.max(150, Math.min(420, innerHeight * 0.42, most))) + "px");
  const bezel = parseFloat(getComputedStyle(screen).paddingLeft) * 2 || 16, glass = $("#glass"), ar = sw / sh, wide = $("#fit").clientWidth;
  let w, h;
  if (side && shape === "wide") {
    // A wide screen in a wide window: the screen on the left, the lights on the right in the rest of the row.
    w = Math.max(420, wide * 0.5); h = w / ar;
    const room = most - bezel;
    if (h > room) { h = Math.max(room, 96); w = h * ar; }
  } else if (side) {
    const stage = Math.max(heroMin(shape), Math.min(innerHeight * 0.46, most));
    home.style.setProperty("--stage-h", Math.round(stage) + "px");
    h = stage - bezel; w = h * ar;
    const room = wide - bezel - lc.offsetWidth - 22;                       // the lights stand beside it
    if (w > room) { w = room; h = w / ar; }
  } else {
    w = wide - bezel; h = w / ar;
    const room = most - lc.offsetHeight - 12 - bezel;                      // the lights lie under it
    if (h > room) { h = Math.max(room, 96); w = h * ar; }
  }
  // Never larger than the screen itself: a 1280x480 screen is drawn at most 1280x480, and the themes get the rest
  // (2026-12-20: on a Trofeo the preview was drawn 1681x630 and the theme pictures shrank to 171x64).
  if (w > sw) { w = sw; h = sh; }
  if (h > sh) { h = sh; w = sw; }
  // And on a wide screen at most half the window across, so the preview is never far bigger than a theme picture
  // (2026-12-20, 1280x480 at its own size was still about five theme pictures wide: "there has to be a lower ratio").
  if (shape === "wide" && w > Math.max(420, wide * 0.5)) { w = Math.max(420, wide * 0.5); h = w / ar; }
  glass.style.width = Math.floor(w) + "px";
  glass.style.height = Math.floor(h) + "px";
  if (side && shape === "wide") home.style.setProperty("--stage-h", Math.floor(h) + bezel + "px");      // the lights beside it are as tall as it
  lc.style.maxWidth = side ? "" : Math.max(470, screen.offsetWidth) + "px";      // under the screen, never wider than it
}

// ---- the panel that changes the lights and the screen on the fly ----
// Shut, it is not on the page: the preview is on top and the themes fill the rest. Lights and screen opens it at
// the bottom: the themes give it the room first (fewer rows, smaller pictures), then it slides open. The preview
// is the same in both. A theme being edited keeps it open: what it holds is then that theme's.
const PANEL = { open: false, timer: 0, height: () => $("#console .cin").scrollHeight + 2 };
function panel(open, then) {
  const box = $("#console"), b = $("#adjust"), wait = matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : 260;
  if (PANEL.open === open) { if (then) then(); return; }
  PANEL.open = open;
  clearTimeout(PANEL.timer);
  b.setAttribute("aria-expanded", String(open));
  if (open) {
    box.hidden = false;
    box.classList.add("shut");
    relayout.now();
    void box.offsetHeight;                               // from shut to open is what slides
    box.classList.remove("shut");
    PANEL.timer = setTimeout(() => { box.scrollIntoView({ block: "nearest", behavior: "smooth" }); if (then) then(); }, wait);
  } else {
    dvClose();
    box.classList.add("shut");
    PANEL.timer = setTimeout(() => { box.hidden = true; relayout.now(); }, wait);
  }
}

function show() {
  const st = H.state, t = theme();
  if (!t) return;
  // A tall or square screen has the lights beside it; so does a wide screen once the window is wide enough
  // (BESIDE_MIN) that the screen, kept to half the box, would leave empty room at its sides.
  const [sw, sh] = st.screen, shape = shapeOf(sw, sh), side = !st.lights_only && (shape !== "wide" || innerWidth >= BESIDE_MIN);
  $("#fit").classList.toggle("side", side);
  $("#fit").classList.toggle("beside", side && shape === "wide");
  sizePreview(sw, sh, shape, side);
  const r = $("#glass").getBoundingClientRect();
  const w = Math.max(32, Math.round(r.width * DPR / 2) * 2), h = Math.max(32, Math.round(r.height * DPR / 2) * 2);
  // With no screen a theme is its colour look: the look's name says more than the name of a picture nobody sees.
  const look = st.lights_only && !t.custom && (st.looks || []).find(k => (k.themes || [k.theme]).includes(t.id));
  $("#name").textContent = look ? look.name : ED.open && String(ED.change.name || "").trim() || t.name;      // being edited: the name as it is typed
  const del = $("#del");                                // only a theme the owner made can be taken away
  del.hidden = !t.custom;
  del.classList.remove("armed");
  del.dataset.tip = "Delete";
  del.setAttribute("aria-label", del.dataset.tip);
  setAccent(t.accent);
  if (st.lights_only) live.stop();                    // no screen on this PC: no picture to draw
  else {
    if (ED.open) edShow(w, h);                          // being edited: the change, not the theme as it was kept
    else {
      // something to look at until the live picture arrives: small, and without the clock, so it is never stale
      $("#glass").style.backgroundImage = `url(/api/frame/${t.id}?w=${Math.round(96 * sw / Math.max(sw, sh))}&h=${Math.round(96 * sh / Math.max(sw, sh))}&t=2&v=${t.stamp}${tone(t)}&p=1)`;
      live.show(`/api/stream/${t.id}?w=${w}&h=${h}&fps=20&v=${t.stamp}${tone(t)}`);
    }
  }
  lights.show(lightsUrl(t));
  $$("#tray .card").forEach(c => { const on = c.dataset.id === t.id; c.classList.toggle("on", on); c.setAttribute("aria-selected", String(on)); c.tabIndex = on ? 0 : -1; });
  markLooks();
  renderFx();                                        // a theme with an effect of its own brings it to the row
  applyLevels();
}

function every(seconds) { return seconds % 60 ? `${seconds} seconds` : seconds === 60 ? "minute" : `${seconds / 60} minutes`; }

// The screens a colour steps through: the ones left in the rotation, or all of them if none is left.
function chosen(k) { const all = k.themes || [k.theme]; return k.rotating && k.rotating.length ? k.rotating : all; }

// A small panel that opens under (or over) the button it belongs to.
function placePop(pop, anchor) {
  const a = anchor.getBoundingClientRect(), under = innerHeight - a.bottom - 16, over = a.top - 16;
  // Under its button, or over it where there is more room; never on top of it: a small window gets a shorter panel that scrolls.
  pop.style.maxHeight = "";
  const below = pop.offsetHeight <= under || under >= over;
  pop.style.maxHeight = Math.max(120, below ? under : over) + "px";
  const w = pop.offsetWidth, h = pop.offsetHeight;
  pop.style.left = Math.max(8, Math.min(innerWidth - w - 8, a.left + a.width / 2 - w / 2)) + "px";
  pop.style.top = (below ? a.bottom + 8 : Math.max(8, a.top - h - 8)) + "px";
}

// ---- themes that rotate ----
// While the colours rotate, every step goes to the next colour and that colour shows ONE of its themes: the one
// after the theme it showed last time. Here the owner says which themes take part: one row for each colour, each
// of its themes in or out. A colour with no theme left in is passed over. Every press is kept at once.
const RO_TIMES = [10, 12, 15, 20, 30, 60, 120, 300, 600];
const roTime = s => s % 60 ? `${s} sec` : `${s / 60} min`;
function roOpen() { roRender(); $("#rotor").showModal(); }
function roRender() {
  const st = H.state, [w, h] = st.screen, shape = shapeOf(w, h), rot = st.rotate || { on: false, seconds: 60 };
  const list = $("#ro-list"), pw = shape === "wide" ? 172 : shape === "square" ? 86 : 64, was = list.scrollTop;
  list.style.setProperty("--ar", `${w} / ${h}`);
  list.style.setProperty("--pw", pw + "px");
  setTip($("#ro-title"), "Each turn shows the next color's theme");
  const sw = $("#ro-on");
  sw.classList.toggle("on", rot.on);
  sw.setAttribute("aria-checked", String(rot.on));
  const times = $("#ro-time");
  times.innerHTML = "";
  times.append(el("span", { class: "lab" }, "Change every"));
  for (const s of RO_TIMES.includes(rot.seconds) ? RO_TIMES : [...RO_TIMES, rot.seconds].sort((x, y) => x - y)) {
    const b = el("button", { type: "button", class: "chip" + (s === rot.seconds ? " on" : ""), role: "radio", "aria-checked": String(s === rot.seconds), "data-tip": `Change color every ${every(s)}` }, roTime(s));
    b.onclick = async () => { rot.seconds = s; st.rotate = rot; roRender(); renderLooks(); await act(() => api("rotate", { seconds: s })); };
    times.append(b);
  }
  list.innerHTML = "";
  let turns = 0;
  for (const k of st.looks || []) {
    const all = (k.themes || [k.theme]).filter(id => st.themes.some(t => t.id === id)), inn = all.filter(id => (k.rotating || all).includes(id));
    if (!all.length) continue;
    if (inn.length) turns++;
    const set = async (ids, on) => {
      k.rotating = all.filter(id => ids.includes(id) ? on : inn.includes(id));
      roRender();
      renderLooks();
      await act(() => api("rotating", { themes: ids, on }));
    };
    const row = el("div", { class: "rorow" + (inn.length ? "" : " none"), role: "group", "aria-label": k.name }), who = el("div", { class: "rowho" }), picks = el("div", { class: "ropicks" });
    const head = el("div", { class: "who" }, `<span class="look" aria-hidden="true" style="${paint(k.color)}"></span><span></span>`);
    head.lastChild.textContent = k.name;
    const count = el("span", { class: "count" });
    count.textContent = !inn.length ? "Skipped" : all.length === 1 ? "Included" : inn.length === all.length ? `All ${all.length} included` : `${inn.length} of ${all.length} included`;
    const both = el("div", { class: "both" });
    both.append(
      el("button", { type: "button", class: "btn small", disabled: inn.length === all.length, "data-tip": `Include all ${k.name} themes`, onclick: () => set(all.filter(id => !inn.includes(id)), true) }, "All"),
      el("button", { type: "button", class: "btn small", disabled: !inn.length, "data-tip": `Skip all ${k.name} themes`, onclick: () => set(inn, false) }, "None"));
    who.append(head, count, both);
    for (const id of all) {
      const t = st.themes.find(x => x.id === id), on = inn.includes(id);
      const b = el("button", { type: "button", class: "pick" + (on ? "" : " off"), role: "switch", "aria-checked": String(on), "aria-label": t.name,
        "data-tip": `${t.name}\n${on ? "Included. Click to skip." : "Skipped. Click to include."}` },
        `<img alt="" src="/api/frame/${t.id}?w=${Math.round(pw * DPR)}&h=${Math.round(pw * DPR * h / w)}&t=2&v=${t.stamp}"><span class="badge">${icon("check")}</span><span class="badge out">${icon("x")}</span><span class="pname"></span>`);
      b.lastChild.textContent = t.name;
      b.onclick = () => set([id], !on);
      picks.append(b);
    }
    row.append(who, picks);
    list.append(row);
  }
  list.scrollTop = was;
  $("#ro-sum").textContent = turns ? `${turns} color${turns === 1 ? "" : "s"} rotating` : "No colors selected. The theme won't change.";
}

// Which colour look is marked as on: the one the theme in use belongs to. With no screen, a color of the owner's
// own belongs to none of them: the Any color item at the end of the row is on then, wearing that color and its number.
function markLooks() {
  const st = H.state, now = style(st.active), any = $("#anyl");
  const mine = !!any && !theme(st.active)?.custom && !!now.own.color && !listedColor(now.color);
  $$("#looks .look").forEach(b => {
    const on = b === any ? mine : !mine && b.dataset.themes.split(" ").includes(st.active);
    b.classList.toggle("on", on);
    b.setAttribute("aria-pressed", String(on));
  });
  if (!any) return;
  const why = H.whyColor || "", hex = /^#/.test(now.color) ? now.color.toUpperCase() : "";
  any.style.cssText = mine ? paint(now.color) : "";
  any.firstChild.textContent = mine && hex ? hex : "Any color";
  any.disabled = !!why;
  setTip(any, why ? `Any color\n${why}` : mine ? `Custom color${hex ? ", " + hex : ""}\nClick to change`
    : "Any color\nPick from the color wheel");
}

// The colour looks: one press puts a colour's theme on. Dots beside the ribbon; on a PC with no screen they are
// the choices themselves, each with its name.
const ownThemes = () => (H.state.themes || []).filter(t => t.custom);
function renderLooks() {
  const st = H.state, box = $("#looks");
  box.innerHTML = "";
  for (const k of st.looks || []) {
    const all = k.themes || [k.theme], own = chosen(k), many = own.length > 1 && !st.lights_only;
    const b = el("button", { class: "look", "data-themes": all.join(" "), "data-tip": st.lights_only ? k.name : many ? `${k.name}: ${own.length} themes\nClick again for the next` : `${k.name}: 1 theme`,
      "aria-label": k.name, style: paint(k.color) }, `<span class="lname" aria-hidden="true"></span>`);
    b.firstChild.textContent = k.name;
    // A click only selects (the owner, 2026-12-22: "clicking a theme only selects it"). With a screen, pressing a
    // color again shows its next theme; with no screen that would only swap pictures nobody can see.
    b.onclick = () => {
      const at = own.indexOf(H.state.active);
      // The color in use pressed again gives that color back after Any color (the owner, 2026-12-20; on every PC
      // since 2026-12-22). With no screen it otherwise does nothing.
      if (at >= 0 && style(H.state.active).own.color) return setStyle({ color: "" });
      if (st.lights_only && at >= 0) return;
      choose(own[at < 0 ? 0 : (at + 1) % own.length]);
    };
    box.append(b);
  }
  // With no screen this row is where the colors are chosen, so a color of the owner's own is made here too:
  // the wheel in the Lights panel below is out of sight until that panel is opened.
  // With no screen the themes have no pictures to show, so the owner's own (New theme) are named here, after the colors.
  if (st.lights_only) for (const t of ownThemes()) {
    const b = el("button", { class: "look", "data-themes": t.id, "aria-label": t.name, "data-tip": t.name, style: paint(t.accent || "#FFFFFF") },
      `<span class="lname" aria-hidden="true"></span>`);
    b.firstChild.textContent = t.name;                 // the owner's words: text, never markup
    b.onclick = () => { if (H.state.active !== t.id) choose(t.id); };
    box.append(b);
  }
  if ((st.looks || []).length) {                      // Any color on every PC (the owner, 2026-12-22: "On every PC")
    const any = el("button", { class: "look anyl", id: "anyl", "data-themes": "", "aria-haspopup": "dialog", "aria-label": "Any color" }, `<span class="lname" aria-hidden="true">Any color</span>`);
    any.onclick = () => pickAny(any);
    box.append(any);
  }
  markLooks();
  const r = $("#rotate"), rot = st.rotate || { on: false, seconds: 60 };
  r.classList.toggle("on", rot.on);
  r.setAttribute("aria-checked", String(rot.on));
  const names = (st.looks || []).filter(k => !k.rotating || k.rotating.length).map(k => k.name).join(", "), each = every(rot.seconds);
  $("#rotate-t").textContent = `Change color every ${each}`;
  r.setAttribute("aria-label", "Rotate colors");
  setTip(r, rot.on ? `On: ${names}\nClick to stop`
    : `Off\nClick to change color every ${each}`);
}

// ---- parts with light effects of their own: a graphics card, memory, a strip controller. ----
// Each keeps one style for each theme: one of its own effects (with as many colours as that effect takes), or one
// of RigTheme's own drawn on its lights when it takes a colour per light. "Same as others" hands it back.
// Under the rig's effects there is one button for each part, saying what the part runs. Pressing it opens the
// part's choices in a panel over the page, so nothing under the preview moves and the lights picture at the top,
// which shows the part running its style, stays in view.
const DV = { open: "" };
const saveDev = debounce(body => act(() => api("device", body)).then(showLights), 150);
function setDev(key, patch, redraw = true) {
  const all = H.state.device_styles || (H.state.device_styles = {});
  all[key] = { ...(all[key] || {}), ...patch };
  H.touched = Date.now();
  if (redraw) renderDevices();
  saveDev({ device: key, effect: all[key].effect || "", speed: all[key].speed ?? null, colors: all[key].colors || [], brightness: all[key].brightness ?? null });
}
// A part can be added where the agent reports light headers; one that was added can be taken out again.
function canAdd() { const lit = H.state.lit || {}; return !!(lit.hand || (lit.headers || []).length || (lit.parts || []).length); }
function addChip() {
  const b = el("button", { class: "chip dvadd", "data-i": "plus", "aria-haspopup": "dialog", "aria-label": "Add a part", "data-tip": (H.state.lit || {}).hand ? "List the lit parts in this PC"
    : "Add a fan, cooler, strimer or light strip" + (((H.state.lit || {}).parts || []).length ? ", or edit your parts" : "") }, "");
  // Where the parts are a list the owner keeps (a board that runs its lights itself), the chip also opens that list.
  const lit = H.state.lit || {}, word = lit.hand && (lit.parts || []).length ? "Edit parts" : "Add a part";
  b.setAttribute("aria-label", word);
  b.append(word);
  b.onclick = e => { e.stopPropagation(); ltOpen(); };
  return b;
}
function dvClose() { if (!DV.open) return; DV.open = ""; $("#dvpanel").hidden = true; $$("#dvpop .dvchip").forEach(c => c.setAttribute("aria-expanded", "false")); }
// What each part is called here and in the lights picture: its kind, numbered where the PC has several ("Memory 2").
// A part added on a light header ("Bottom fans") goes by the name it was given.
function devLabels() {
  const kinds = (H.state.devices || []).map(d => d.kind || "lit part");
  return kinds.map((k, i) => (H.state.devices[i].label) || (k[0].toUpperCase() + k.slice(1) + (kinds.filter(x => x === k).length > 1 ? " " + kinds.slice(0, i + 1).filter(x => x === k).length : "")));
}
function renderDevices() {
  const st = H.state, list = $("#dvpop"), panel = $("#dvpanel"), look = style(st.active), on = st.settings.lights_on, labels = devLabels();
  if ($("#dvpanel input:active") || $("#wheel").open) return;       // a lever being dragged, or a colour being picked, is left alone
  list.innerHTML = "";
  list.inert = !!H.devStale;                                  // another theme was just chosen: its part styles are on their way
  list.append(el("span", { class: "lab", "data-tip": "Parts with their own lights" }, "Parts"));
  // Last in the row: what turned up since the owner last looked, and the way to add a fan, cable or strip.
  const tail = [], lit = st.lit || {};
  for (const n of lit.news || []) {
    const part = n.what === "part", at = (st.devices || []).findIndex(d => d.key === n.key), word = !part ? n.zone : at >= 0 ? labels[at] : n.kind[0].toUpperCase() + n.kind.slice(1);
    const b = el("button", { class: "chip dvnew", "data-i": "sparkle", "data-tip": part ? `New part: ${n.name}\nClick to pick its effect`
      : `New lights on ${n.zone}\nClick to set up` }, "");
    b.append(part ? `New: ${word}` : `Set up ${word}`);
    b.onclick = e => {
      e.stopPropagation();
      api("lit/seen", {}).then(poll).catch(() => {});
      lit.news = [];
      if (!part) return ltOpen((lit.headers || []).find(h => h.device === n.device && h.zone === n.zone) || null);
      DV.open = n.key;
      renderDevices();
    };
    tail.push(b);
  }
  if (st.parts_warning) {                                    // a part's lights are not on its header as it was kept
    const w = el("span", { class: "chip dvwarn", "data-i": "help", "data-tip": st.parts_warning }, "");
    w.append("Check parts");
    tail.push(w);
  }
  if (canAdd()) tail.push(addChip());
  if (!(st.devices || []).some(d => d.key === DV.open)) { DV.open = ""; panel.hidden = true; }
  (st.devices || []).forEach((d, i) => {
    const now = (st.device_styles || {})[d.key] || {}, fx = now.effect || "", modes = d.modes || [], kind = d.kind || "part";
    const runs = !fx ? "Same as others" : fx.startsWith("own:") ? fx.slice(4) : (FX[fx.slice(5)] || [0, fx.slice(5)])[1];
    const chip = el("button", { class: "chip dvchip", "aria-expanded": String(DV.open === d.key), "aria-haspopup": "true", disabled: !on,
      "data-tip": on ? `${labels[i]}: ${d.name}\n${fx ? "Effect: " + runs : "Same as other lights"}` : `${labels[i]}: ${d.name}\n${LIGHTS_OFF}` },
      `<b></b><span></span>${icon("down")}`);
    chip.firstChild.textContent = labels[i];
    chip.children[1].textContent = runs;
    chip.onclick = e => {
      e.stopPropagation();
      if (DV.open === d.key) return dvClose();
      DV.open = d.key;
      renderDevices();
    };
    list.append(chip);
    if (DV.open !== d.key) return;
    if (!on) return dvClose();
    // The part's panel: what it can run, in words, in three groups; then the colours and the speed of what it runs.
    const m = modes.find(x => "own:" + x.name === fx), drawn = d.direct && fx.startsWith("draw:");
    panel.innerHTML = "";
    panel.setAttribute("aria-label", `${labels[i]} lights`);
    const head = el("h3", { "data-tip": d.name }, ""), rows = el("div", { class: "dvrows" });
    head.textContent = `${labels[i]} lights`;
    const group = (word, tip) => { const row = el("div", { class: "dvrow" }), lab = el("span", { class: "lab", "data-tip": tip }), box = el("div", { class: "chips" }); lab.textContent = word; row.append(lab, box); rows.append(row); return box; };
    const add = (box, value, label, tip, ic) => {
      const b = el("button", { class: "chip" + (fx === value ? " on" : ""), "aria-pressed": String(fx === value), "data-tip": `${label}\n${tip}`, "data-i": ic }, "");
      b.append(label);
      // Handing the part back to the rest also drops the colours picked for its own effect.
      b.onclick = () => setDev(d.key, value ? { effect: value } : { effect: "", colors: [] });
      box.append(b);
    };
    add(group("Same as others", `Same as your other lights`), "", "Same as others", `Same as your other lights`, "link");
    if (modes.length) {
      const box = group(`Built-in`, `Effects built into the ${kind}`);
      modes.forEach(x => add(box, "own:" + x.name, x.name, `${ownSays(x.name)} Built into the ${kind}${x.color ? "" : ". Sets its own colors"}.`.trim(), ownIcon(x.name)));
    }
    // RigTheme's own pattern is left out where the part has an effect of that name itself (unless it is the one in use).
    const has = new Set(modes.map(x => String(x.name).toLowerCase()));
    const ours = d.direct ? choices().filter(c => fx === "draw:" + c || !(has.has(c) || has.has(FX[c][1].toLowerCase()))) : [];
    if (ours.length) {
      const box = group("RigTheme's", `RigTheme effects`);
      ours.forEach(c => add(box, "draw:" + c, FX[c][1], `${FX[c][2]}`.replace(/([^.]) Drawn/, "$1. Drawn"), FX[c][0]));
    }
    const most = drawn ? 1 : m ? m.colors : 0, picked = now.colors || [], wheel = picked[0] === "rainbow", mine = wheel ? [] : [...picked];
    const paced = (m && m.speed) || (drawn && fx !== "draw:static");
    if (most) {
      const row = el("div", { class: "dvrow" }), line = el("div", { class: "line" });
      row.append(el("span", { class: "lab", "data-tip": most > 1 ? `Up to ${most} colors` : "Effect color" }, most > 1 ? "Colors" : "Color"), line);
      const auto = el("button", { class: "look" + (!mine.length && !wheel ? " on" : ""), "data-tip": "Theme color\nSame as other lights", "aria-label": "Theme color",
        style: paint(SELF_COLOURED.includes(look.effect) ? "rainbow" : look.color) });
      auto.onclick = () => setDev(d.key, { colors: [] });
      line.append(auto);
      if (most > 1 || drawn) {
        const all = el("button", { class: "look" + (wheel ? " on" : ""), "data-tip": "All colors", "aria-label": "All colors", style: paint("rainbow") });
        all.onclick = () => setDev(d.key, { colors: ["rainbow"] });
        line.append(all);
      }
      mine.forEach((c, n) => {
        const tip = most > 1 ? `Color ${n + 1} of ${mine.length}\nClick to change` : "Custom color\nClick to change";
        const one = el("button", { class: "pickc on", style: paint(c), "data-tip": tip, "aria-label": `Color ${n + 1}`, "aria-haspopup": "dialog" });
        one.onclick = () => openWheel(one, mine[n], v => { mine[n] = v; one.style.cssText = paint(v); setDev(d.key, { colors: [...mine] }, false); },
          { title: `${labels[i]}: color${most > 1 ? " " + (n + 1) : ""}` });
        line.append(one);
      });
      if (mine.length < most) {
        const more = el("button", { class: "btn small", "data-i": "plus", "data-tip": mine.length ? "Add a color" : "Pick a custom color" }, mine.length ? "Add a color" : "Custom color");
        more.onclick = () => {                                // the new colour opens on the wheel at once
          setDev(d.key, { colors: [...mine, mine[mine.length - 1] || (/^#/.test(look.color) ? look.color : "#FFFFFF")] });
          const made = $$("#dvpanel .pickc").at(-1);
          if (made) made.click();
        };
        line.append(more);
      }
      if (mine.length > 1) {
        const less = el("button", { class: "btn small", "data-i": "x", "data-tip": "Remove the last color" }, "Remove one");
        less.onclick = () => setDev(d.key, { colors: mine.slice(0, -1) });
        line.append(less);
      }
      rows.append(row);
    }
    if (paced) {
      const row = el("div", { class: "dvrow" }), wrap = el("label", { class: "lever", "data-tip": `Effect speed` }), out = el("output");
      const sp = el("input", { type: "range", min: 0, max: 100, step: 1, "aria-label": `${labels[i]}: effect speed` });
      sp.value = now.speed ?? look.speed;
      out.textContent = sp.value;
      sp.oninput = () => { out.textContent = sp.value; setDev(d.key, { speed: +sp.value }, false); };
      wrap.append(sp, out);
      row.append(el("span", { class: "lab" }, "Speed"), wrap);
      rows.append(row);
      paintRange(sp);
    }
    if (d.group) {                                             // a part on a header: its own brightness, nothing else dims
      const row = el("div", { class: "dvrow" }), wrap = el("label", { class: "lever", "data-tip": "Brightness of these lights" }), out = el("output");
      const br = el("input", { type: "range", min: 0, max: 100, step: 1, "aria-label": `${labels[i]}: brightness` });
      br.value = now.brightness ?? 100;
      out.textContent = br.value;
      br.oninput = () => { out.textContent = br.value; setDev(d.key, { brightness: +br.value }, false); };
      wrap.append(br, out);
      row.append(el("span", { class: "lab" }, "Brightness"), wrap);
      rows.append(row);
      paintRange(br);
    }
    panel.append(head, rows);
    panel.hidden = false;
    placePop(panel, chip);
  });
  list.append(...tail);
  // The Add chip never takes a line for itself: where it would, it gives up its words (they stay in its tooltip and its name).
  const add = $(".dvadd", list);
  if (add) { add.classList.toggle("tight", add.offsetTop > add.previousElementSibling.offsetTop + 12); }
}
$("#dvpanel").onclick = e => e.stopPropagation();

// ---- what the screen shows: time, weather, the GPU dial, the CPU dial. One choice for the PC, on every theme. ----
const READOUTS = [["time", "clock", "Time", "Clock and date"], ["weather", "cloud", "Weather", "Today's weather"],
  ["gpu", "speed", "GPU", "Graphics card temperature, memory and power"], ["cpu", "chip", "CPU", "Processor dial"]];
function renderReadouts() {
  const box = $("#readouts"), rd = H.state.readouts;
  box.innerHTML = "";
  box.append(el("span", { class: "lab", "data-tip": "What the screen shows, on every theme" }, "Shows"));
  for (const [key, ic, name, tip] of READOUTS) {
    const on = rd.shown.includes(key);
    // The weather only shows once a first report has arrived: until then its switch says why nothing is drawn.
    // ...and once it has, which place it is for, in full ("Springfield, IL"): the screen shows the town alone.
    const where = key === "weather" && H.state.weather_place ? H.state.weather_place : "";
    const more = key === "weather" && on && H.state.weather_ready === false ? "\nWaiting for weather"
      : where ? `\nFor ${where}` : "";
    const b = el("button", { class: "chip" + (on ? " on" : ""), "data-i": ic, "data-tip": `${tip}\n${on ? "On. Click to hide." : "Off. Click to show."}${more}`, role: "switch", "aria-checked": String(on) }, name);
    b.onclick = () => setReadouts(READOUTS.map(r => r[0]).filter(k => (k === key) !== rd.shown.includes(k)));
    box.append(b);
    // Beside the Weather switch: the place it is for, and the way to change it (the town or ZIP card).
    const wx = H.state.weather;
    if (key === "weather" && wx && !H.state.lights_only) {
      const label = wx.set ? (wx.place || where || "This PC") : "Set town";
      box.append(el("button", { class: "btn small wxplace", "data-i": "pin", "data-tip": wx.set ? "Change town" : "Choose a town for the weather", "aria-haspopup": "dialog", onclick: () => wxOpen(wx.set ? "type" : "find") }, `<span></span>`));
      box.lastChild.lastChild.textContent = label;
    }
  }
  if (rd.own) box.append(el("button", { class: "btn small", "data-i": "rotate", "data-tip": "Use each theme's default", onclick: () => setReadouts(null) }, "<span>Theme default</span>"));
  // How solid the panels behind the readouts are, from solid to clear glass (state.json "panel_opacity").
  const po = H.state.panel_opacity;
  if (po && po.steps) {
    // Shown as transparency: 100 - fill ("panel_opacity" is the fill). The owner: "just call it that".
    const name = v => `${100 - v}%`;
    const lever = el("label", { class: "lever", id: "panels", "data-tip": "How much of the video shows through the boxes. At 100% the boxes disappear." },
      `<span data-i="layout"></span><span class="lab">Transparency</span>`);
    const out = el("output", {}, name(po.value));
    const inp = el("input", { type: "range", min: 0, max: po.steps.length - 1, step: 1, value: Math.max(0, po.steps.indexOf(po.value)), "aria-label": "Transparency" });
    inp.oninput = () => { out.textContent = name(po.steps[+inp.value]); };
    inp.onchange = () => setPanels(po.steps[+inp.value]);
    lever.append(inp, out);
    box.append(lever);
    paintRange(inp);                                   // its filled part, as the page's other sliders show theirs
  }
}
async function setReadouts(shown) {
  if (!await act(() => api("readouts", { shown }))) return;
  await poll();                                        // every picture changed: the preview, the ribbon and these switches redraw
}
// How large the CPU and GPU boxes are drawn on the screen, text and all (state.json "text_size"), beside Screen
// brightness. The owner, 2026-12-22: "the ability to increase and decrease the font/boxes". Only on a screen whose
// readouts sit in boxes; redrawn only when its value or steps change, so a poll never jumps it under the pointer.
function renderTextSize() {
  const ts = H.state.text_size, old = $("#textsize");
  const sig = ts && ts.steps ? `${ts.value}|${ts.steps}` : "";
  if (old && old.dataset.sig === sig) return;
  if (old) old.remove();
  if (!sig) return;
  const name = v => `${v}%`;
  const lever = el("label", { class: "lever", id: "textsize", "data-tip": "Text size\nMakes the CPU and GPU boxes bigger or smaller" },
    `<span data-i="textsize"></span><span class="lab">Text size</span>`);
  lever.dataset.sig = sig;
  const out = el("output", {}, name(ts.value));
  const inp = el("input", { type: "range", min: 0, max: ts.steps.length - 1, step: 1, value: Math.max(0, ts.steps.indexOf(ts.value)), "aria-label": "Text size" });
  inp.oninput = () => { out.textContent = name(ts.steps[+inp.value]); paintRange(inp); };
  inp.onchange = () => setTextSize(ts.steps[+inp.value]);
  lever.append(inp, out);
  $("#sbwrap").after(lever);
  paintRange(inp);
}
async function setTextSize(value) {
  if (!await act(() => api("text_size", { value }))) return;
  await poll();                                        // every picture changed
}
async function setPanels(value) {
  if (!await act(() => api("panel_opacity", { value }))) return;
  await poll();                                        // as for the readouts: every picture changed
}

// ---- where the weather is for. A new PC asks once: Windows location first, a typed town or ZIP if that fails. ----
// The owner, 2026-12-21, approving the design: a card "Weather for <town>?" with Yes, Change and No weather; a ZIP
// (or town) from a list on the PC itself; a typed place always wins. Nothing here goes on the internet: Windows
// finds the PC, the list is RigTheme's own, and only the forecast is fetched (by the agent, from api.weather.gov).
const WX = { asked: false, pick: null, found: null, seq: 0 };
function wxShow(mode) {
  // "find": asking Windows; "found": the card's question; "type": the town or ZIP box.
  const st = H.state.weather || {}, typing = mode === "type";
  WX.mode = mode;
  $("#wx-busy").hidden = mode !== "find";
  $("#wx-typel").hidden = !typing;
  $("#wx-list").hidden = !typing || !$("#wx-list").children.length;
  $("#wx-change").hidden = mode !== "found";
  $("#wx-yes").hidden = mode === "find";
  $("#wx-yes").textContent = typing ? "Save" : "Yes";
  $("#wx-yes").disabled = typing && !WX.pick;
  $("#wx-here").hidden = !typing;
  $("#wx-cancel").hidden = !typing || !st.set;          // a new PC answers the card; Esc still closes it
  $("#wx-off").textContent = st.set ? "Turn off weather" : "No thanks";
  $("#wx-off").dataset.tip = st.set ? "Hide the weather" : "Skip for now; add it later";
  nameFromTip($("#wx-off"));
}
async function wxOpen(mode) {
  if (!$("#wx").open) $("#wx").showModal();
  $("#wx-note").textContent = "";
  if (mode === "type") return wxType("", "");
  wxShow("find");
  $("#wx-q").textContent = "Finding your town…";
  const seq = ++WX.seq;
  const out = await act(() => api("weather/here", {}));
  if (seq !== WX.seq || !$("#wx").open) return;        // closed, or asked again, meanwhile
  const h = (out && out.here) || { ok: false, why: "none" };
  if (h.ok) {
    WX.found = { lat: h.lat, lon: h.lon, place: h.place, from: "windows" };
    $("#wx-q").textContent = h.place ? `Show the weather for ${h.place}?` : "Show local weather?";
    return wxShow("found");
  }
  const lost = "Windows couldn't find your town. Type it instead.";
  const why = { off: "Windows Location is off. Type your town instead.", rough: "This is a guess. Check the town.",
    abroad: "Weather works for US towns only.", none: lost }[h.why] || lost;
  wxType(h.why === "rough" && h.place ? h.place : "", why);
}
async function wxType(text, note) {
  WX.pick = null;
  $("#wx-q").textContent = "";
  $("#wx-note").textContent = note || "";
  $("#wx-text").value = text;
  $("#wx-list").innerHTML = "";
  wxShow("type");
  $("#wx-text").focus();
  if (text) await wxFind();
}
async function wxFind() {
  const text = $("#wx-text").value.trim(), seq = ++WX.seq;
  if (text.length < 2) { $("#wx-list").innerHTML = ""; WX.pick = null; return wxShow("type"); }
  let out;
  try { out = await api("weather/find", { text }); } catch (e) { return; }
  if (seq !== WX.seq) return;                            // a later key press is on its way
  const list = $("#wx-list");
  list.innerHTML = "";
  for (const p of out.places) {
    const b = el("button", { type: "button", role: "option", "data-i": "pin", "aria-selected": "false" }, `<span></span>`);
    b.lastChild.textContent = p.place;
    b.onclick = () => { WX.pick = { ...p, from: "typed" }; for (const o of list.children) o.setAttribute("aria-selected", String(o === b)); wxShow("type"); };
    b.ondblclick = () => wxSave(WX.pick);
    list.append(b);
  }
  if (list.firstChild) list.firstChild.click();          // the best match is chosen; another is a click away
  else WX.pick = null;
  $("#wx-note").textContent = out.places.length ? "" : !out.lookup ? "Town search isn't available. Use Find my town."
    : /^\d+$/.test(text) ? (text.length >= 5 ? "ZIP code not found." : "") : "Town not found. Try the ZIP.";
  wxShow("type");
}
const wxFindSoon = debounce(wxFind, 250);
$("#wx-text").oninput = () => wxFindSoon();
$("#wx-text").onkeydown = e => { if (e.key === "Enter") { e.preventDefault(); wxFindSoon.flush(); if (WX.pick) wxSave(WX.pick); } };
async function wxSave(place) {
  if (!place) return;
  if (!await act(() => api("weather/set", place), `Weather set to ${place.place || "your town"}`)) return;
  $("#wx").close();
  await poll();
}
$("#wx-yes").onclick = () => wxSave(WX.mode === "type" ? WX.pick : WX.found);
$("#wx-change").onclick = () => wxType("", "");
$("#wx-here").onclick = () => wxOpen("find");
$("#wx-cancel").onclick = () => $("#wx").close();
$("#wx-off").onclick = async () => {
  if (!await act(() => api("weather/set", { off: true }), "Weather off")) return;
  $("#wx").close();
  await poll();
};
$("#wx").addEventListener("close", () => { WX.seq++; });
function wxFirst(w) {
  // Once, when the app opens on a PC whose weather has never been set up: the card, unless another one is open.
  if (!w || WX.asked || !w.ask) return;
  WX.asked = true;
  if (document.querySelector("dialog[open]")) return;
  wxOpen("find");
}

const NEW_TIP = "Make a theme", EDIT_TIP = "Edit name and lights";
function render() {
  const st = H.state, [w, h] = st.screen, shape = shapeOf(w, h), list = st.lights_only ? [] : ordered();
  document.body.classList.toggle("lightsonly", !!st.lights_only);
  for (const id of ["adjust-t", "co-title"]) $("#" + id).textContent = st.lights_only ? "Lights" : "Lights and screen";
  // Which RigTheme this is: the version only (the owner, 2026-12-22: the build number taken out).
  const u = st.update || {};
  setTip($("#about"), `About\nRigTheme ${u.version || ""}`);
  // One flow on every PC (the owner, 2026-12-22: "its one flow. adding a screen simply lets you upload a video,
  // thats the only difference"): the words differ only where a screen's picture is meant.
  setTip($("#new"), st.lights_only ? NEW_TIP : NEW_TIP + " from your video or picture");
  setTip($("#edit"), st.lights_only ? EDIT_TIP : "Edit name, picture and colors");
  $("#screen").className = "screen " + shape;
  renderColors();
  renderOwn();
  renderReadouts();
  renderTextSize();
  // The Parts row is for parts with lights of their own (and for what is new). A PC without any keeps the row
  // away, and the way to add a fan, cable or strip sits at the end of the Effects line.
  $("#dvwrap").hidden = !((st.devices || []).length || ((st.lit || {}).news || []).length || st.parts_warning);
  for (const old of $$(".fxline > .dvadd")) old.replaceWith();
  if ($("#dvwrap").hidden && canAdd()) $(".fxline").append(addChip());
  if (!$("#dvwrap").hidden) renderDevices();
  // The name and the effects are part of what the ribbon's size is measured from: they go in before it.
  if (!ED.open && !st.lights_only && theme()) { $("#name").textContent = theme().name; renderFx(); }
  const [tw, rows] = ED.open ? [H.tw, H.rows] : ribbon(shape, list.length);      // hidden while editing: it keeps its sizes
  H.tw = tw; H.rows = rows;
  H.layout = `${shape}|${tw}|${rows}`;
  const tray = $("#tray"), was = tray.scrollLeft, same_ = tray.dataset.key === `${tw}|${rows}|${list.length}`;
  tray.dataset.key = `${tw}|${rows}|${list.length}`;
  tray.style.setProperty("--ar", `${w} / ${h}`);
  tray.style.setProperty("--tw", tw + "px");
  tray.classList.toggle("slim", tw < 130);            // a narrow picture: its name wraps under it rather than being cut
  tray.style.setProperty("--rows", rows);
  tray.innerHTML = "";
  for (const t of list) {
    const now = style(t.id);
    // Each picture carries its theme's name and light colour, so no theme has to be pointed at to be told apart.
    const c = el("button", { class: "card", "data-id": t.id, role: "option", "data-tip": `${t.name}\n${lightsLine(t.id)}`, "aria-label": t.name },
      `<div class="thumb"><img loading="lazy" alt="" src="${tile(t)}"></div><span class="cap"><i class="tint"></i><b></b></span>`);
    $(".tint", c).style.cssText = paint(SELF_COLOURED.includes(now.effect) ? "rainbow" : dotOf(now.color, t.id));
    $(".cap b", c).textContent = t.name;
    c.onclick = () => choose(t.id);
    tray.append(c);
  }
  if (same_) tray.scrollLeft = was;                     // drawn again as it was: the ribbon stays where the owner left it
  if (!st.themes.length) $("#name").textContent = "No themes";
  for (const [id, key] of [["sb", "screen_brightness"], ["lb", "light_brightness"]]) { const i = $("#" + id); i.value = st.settings[key]; paintRange(i); }
  renderLooks();
  if ($("#rotor").open) roRender();
  show();
  if (!same_ || H.reveal) revealCard(st.active);       // a new ribbon, or a theme chosen elsewhere: bring it into view
  H.reveal = false;
  trayEnds();
  // The first measure can still be off by what only shows once the page is drawn: with all in place, measure once more.
  if (!ED.open && !st.lights_only && !H.again) {
    const [tw2, rows2] = ribbon(shape, list.length);
    if (tw2 !== tw || rows2 !== rows) { H.again = true; try { render(); } finally { H.again = false; } return; }
  }
  // What the screen shows changed while editing: the draft is drawn again with it.
  if (ED.open && ED.shown !== JSON.stringify(st.readouts)) { ED.shown = JSON.stringify(st.readouts); edPreview(); }
}

async function choose(id) {
  if (id === H.state.active) return;
  // A part's style is filed under the theme that is on when it arrives: one still waiting goes out first, for
  // the theme it was made on.
  const sent = saveDev.flush();
  sendSettings.flush();                      // and so does a lever moved a moment ago: it names its theme
  H.state.active = id;                       // show it at once; the PC follows within a second
  useLevels();                               // the levers go to this theme's own brightness
  H.devStale = true;                         // the parts' styles shown are the last theme's until the new ones arrive
  dvClose();
  show();
  revealCard(id, true);
  if (!$("#dvwrap").hidden) renderDevices();
  if (sent) await sent;
  await act(() => api("active", { id }));
  if (H.state.active !== id) return;         // another theme was chosen meanwhile: that choice does the rest
  try { const st = await api("state"); if (H.state.active === id && st.active === id) { H.state.device_styles = st.device_styles; H.state.devices = st.devices; } } catch (e) { /* the next poll brings them */ }
  H.devStale = false;
  if (!$("#dvwrap").hidden) renderDevices();
  showLights();
}

// ---- the owner's own theme: one video (or picture), one light colour ----
// A new theme is made from the owner's own file (`file`) or from a video or picture already on this PC (`from`:
// a row of the "backgrounds" list). `auto` is the name the app put in the name box, so a second choice can replace it.
const MK = { file: null, from: null, auto: "", color: "", busy: false };
// Every kind of file a theme's video or picture can be made from (the app turns it into what the screen plays).
const MEDIA = /\.(mp4|webm|mov|mkv|gif|avi|m4v|wmv|mpe?g|flv|png|jpe?g|webp|bmp|tiff?)$/i, PICTURE = /\.(png|jpe?g|webp|bmp|tiff?)$/i;
const MEDIA_ACCEPT = ".mp4,.webm,.mov,.mkv,.gif,.avi,.m4v,.wmv,.mpg,.mpeg,.flv,.png,.jpg,.jpeg,.webp,.bmp,.tif,.tiff";
const PICTURE_ACCEPT = ".png,.jpg,.jpeg,.webp,.bmp,.tif,.tiff";
function mkColor(color) {
  MK.color = color;
  let listed = false;
  $$("#mk-colors .look").forEach(b => { const on = b.dataset.color === color; listed = listed || on; b.classList.toggle("on", on); b.setAttribute("aria-checked", String(on)); });
  const any = $("#mk-colors .pickc");
  any.classList.toggle("on", !listed);
  any.setAttribute("aria-checked", String(!listed));
  any.style.cssText = listed ? "" : paint(color);
}
function mkColors() {
  // Every colour this PC's looks use, the colour cycle, or any colour at all from the wheel.
  const box = $("#mk-colors");
  box.innerHTML = "";
  for (const c of H.state.palette || []) {
    const b = el("button", { type: "button", class: "look", role: "radio", "data-tip": c.name, "aria-label": c.name, style: paint(c.color) });
    b.dataset.color = c.color;
    b.onclick = () => mkColor(c.color);
    box.append(b);
  }
  const any = el("button", { type: "button", class: "pickc", role: "radio", "aria-haspopup": "dialog", "aria-label": "Any color",
    "data-tip": "Any color\nPick from the color wheel" });
  any.onclick = () => openWheel(any, /^#/.test(MK.color) ? MK.color : "#FFFFFF", c => mkColor(c), { title: "Light color" });
  box.append(any);
  mkColor(style(H.state.active).color || "#FFFFFF");
}
// Something is wrong with the file: said in the dialog itself, where the owner is looking, and as a message.
function mkSay(text) { $("#mk-note").textContent = sentence(text); toast(text, true); }
function mkFile(file) {
  if (!file || MK.busy) return;
  const video = H.state.can_make;                      // no video tool on this PC: pictures only
  if (!(video ? MEDIA : PICTURE).test(file.name)) return mkSay(video ? "Not a video or picture. Pick another file." : "This PC can't use videos. Pick a picture.");
  if (file.size > 2 * 1024 ** 3) return mkSay("File is over 2 GB. Pick a smaller one.");
  mkSource(file, null);
}
function mkSource(file, from) {
  MK.file = file; MK.from = from;
  $("#mk-file").textContent = file ? file.name : (from.type === "video" ? "\u25B6 " : "") + from.name;
  $("#mk-note").textContent = "";
  // The theme takes the file's name (or the other theme's) unless the owner types another: the name box shows it either way.
  const n = $("#mk-name"), named = (file ? file.name.replace(/\.[^.]+$/, "").replace(/[_-]+/g, " ") : from.name).trim().slice(0, 40);
  n.placeholder = named || "My theme";
  if (!n.value.trim() || n.value === MK.auto) { n.value = named; MK.auto = named; }
  mkBusy(false);
}
// A video or picture already on this PC: nothing is copied until the theme is made.
function mkBorrow(r, dlg) { if (MK.busy) return; dlg.close(); mkSource(null, r); }
function mkPickOwn() {
  const f = el("input", { type: "file", accept: H.state.can_make ? MEDIA_ACCEPT : PICTURE_ACCEPT });
  f.onchange = () => mkFile(f.files[0]);
  f.click();
}
function mkBusy(on, note = "") {
  MK.busy = on;
  $("#mk-busy").hidden = !on;
  $("#mk-note").textContent = note;
  $("#mk-pick").disabled = $("#mk-name").disabled = $("#mk-cancel").disabled = on;
  $("#mk-colors").inert = on;
  const chosen = !!(MK.file || MK.from);
  $("#mk-go").disabled = on || !chosen;
  setTip($("#mk-go"), chosen ? "Make it and use it now" : "Choose a video or picture first");
}
async function mkGo() {
  if (!(MK.file || MK.from) || MK.busy) return;
  const name = $("#mk-name").value.trim() || $("#mk-name").placeholder;
  mkBusy(true, MK.file ? "Loading..." : "Preparing...");
  try {
    let d;
    if (MK.from) d = await api("theme/make_from", { name, from: MK.from.from, color: MK.color });      // copied on this PC
    else {
      const q = new URLSearchParams({ name, file: MK.file.name, color: MK.color });
      const r = await fetch("/api/theme/make?" + q, { method: "POST", headers: { "X-RigTheme-UI": TOKEN }, body: MK.file });
      d = await r.json().catch(() => ({ errors: ["file didn't load. Try again"] }));
      if (!r.ok || d.ok === false) throw new Error((d.errors || ["file didn't load. Try again"]).join("; "));
      mkBusy(true, "Preparing...");
    }
    let job;
    do { await new Promise(done => setTimeout(done, 600)); job = await api("job/" + d.job); } while (job.state === "running");
    if (job.state !== "done") throw new Error(job.log || "something went wrong. Try again");
    await poll();                                      // the new theme joins the row
    mkBusy(false);
    $("#maker").close();
    await choose(job.result.id);                       // and goes on the screen and lights
    toast("Your theme is on");
  } catch (e) { mkBusy(false, sentence(e.message)); toast(e.message, true); }
}
$("#new").onclick = () => {
  const video = H.state.can_make;
  // With no screen there is nothing to show a picture on: the new theme keeps the one of the theme showing.
  MK.file = null; MK.from = H.state.lights_only ? { from: H.state.active } : null; MK.auto = "";
  $("#mk-name").placeholder = "My theme";
  $("#mk-file").textContent = video ? "Choose a video or picture" : "Choose a picture";
  $("#mk-pick").dataset.tip = video ? "A video or picture from your themes, or your own file" :"A picture from your themes, or your own file";
  $("#mk-name").value = "";
  mkBusy(false);
  mkColors();
  $("#maker").showModal();
};
// The videos and pictures already on this PC first, as Edit theme offers them; "Your own file..." picks a file.
$("#mk-pick").onclick = () => { if (!MK.busy) bgPick(mkBorrow, mkPickOwn); };
for (const ev of ["dragenter", "dragover"]) $("#maker").addEventListener(ev, e => { e.preventDefault(); $("#mk-pick").classList.add("over"); });
$("#maker").addEventListener("dragleave", () => $("#mk-pick").classList.remove("over"));
$("#maker").addEventListener("drop", e => { e.preventDefault(); $("#mk-pick").classList.remove("over"); mkFile(e.dataTransfer.files[0]); });
$("#maker").addEventListener("cancel", e => { if (MK.busy) e.preventDefault(); });      // Esc waits for a theme being made
$("#mk-cancel").onclick = () => $("#maker").close();
$("#mk-go").onclick = mkGo;

// ---- Add a lit part: a fan, cooler, strimer or light strip the owner plugged into a light header ----
// A motherboard cannot tell what hangs on a light header, so the owner says: what it is, which header, how many
// lights, which way they run, and its name. At every step the PC's own lights answer (the server keeps them up
// only while this window says it is still here, so a closed window never leaves the PC dark). A phone film of the
// light test can do the counting instead: code on this PC reads it. Nothing here asks an AI anything, and nothing
// leaves the PC.
const LT = { step: 0, kind: "", head: null, chain: true, start: 0, leds: 12, lanes: 1, fans: 1, reverse: false, serpentine: true, name: "", count: 1,
  busy: false, film: null, timer: 0, live: false };
const LT_STEPS = ["What", "Where", "How many", "Direction", "Name"];
// A board that runs its lights itself has no header RigTheme can light and no part it can light alone, so there
// the owner only says what the PC has: what, how many of them, and a name. The picture then shows that list.
const LT_BY_HAND = ["What", "How many", "Name"];
const LT_IDS = ["what", "where", "count", "dir", "name"], LT_HAND_IDS = ["what", "many", "name"];
const ltHand = () => !!(H.state.lit || {}).hand;
const ltPlan = () => ltHand() ? LT_BY_HAND : LT_STEPS;
const ltIs = id => (ltHand() ? LT_HAND_IDS : LT_IDS)[LT.step] === id;
const LT_KINDS = {
  fan: { word: "Fan", many: "fans", icon: "fan", tip: "Case fan with lights", leds: 12, lanes: 1, film: "fan", counts: [8, 12, 16, 18, 24], names: ["Top fan", "Rear fan", "Front fan", "Side fan", "Bottom fan"] },
  cooler: { word: "Cooler", many: "coolers", icon: "cooler", tip: "CPU cooler ring or pump lights", leds: 16, lanes: 1, film: "fan",
    counts: [8, 12, 16, 24], names: ["CPU cooler", "Cooler ring", "Pump"] },
  gpu_strimer: { word: "GPU Strimer", many: "GPU Strimers", icon: "cable", guides: true, tip: "Strimer on the graphics card cable", leds: 108, lanes: 4, film: "cable",
    counts: [], names: ["Graphics card Strimer", "GPU cable"] },
  board_strimer: { word: "Motherboard Strimer", many: "motherboard Strimers", icon: "cable", guides: true, tip: "Strimer on the 24-pin motherboard cable", leds: 120, lanes: 6, film: "cable",
    counts: [], names: ["24-pin Strimer", "Motherboard cable"] },
  strip: { word: "Light strip", many: "light strips", icon: "strip", lanes: 1, film: "strip", tip: "Strip of lights", leds: 20, counts: [10, 20, 30, 60], names: ["Case strip", "Desk strip", "Monitor strip"] },
};
// What the owner's parts list holds. A kind this page does not know (a newer list) is shown as a light strip.
const ltKind = id => LT_KINDS[id] || LT_KINDS.strip;
const ltGuides = id => !!ltKind(id).guides;             // a strimer: light guides side by side
// The film reader tells a ring from a run from side-by-side guides, not what the thing is: the owner's choice
// stands where it fits what the film shows, and else becomes the plainest kind of that shape.
const ltFromFilm = shape => ltKind(LT.kind).film === shape ? LT.kind : shape === "cable" ? "gpu_strimer" : shape;
const LT_FILM_MOST = 120;                               // lights the filmed test steps through at most: under half a minute
const nLights = n => `${n} light${n === 1 ? "" : "s"}`;
const ltRoom = () => Math.max(1, ((LT.head || {}).max || 1) - LT.start);       // the most lights the part can have here
const ltOne = () => ((LT.head || {}).max || 0) <= 1;                           // a header with one colour for everything on it
function ltSay(text, bad = false) { const n = $("#lt-note"); n.textContent = text ? sentence(text) : ""; n.classList.toggle("bad", bad); }
function ltBusy(on) {
  LT.busy = on;
  $("#lt-busy").hidden = !on;
  $("#lt-back").disabled = $("#lt-next").disabled = on;
  $("#lt-body").inert = on;
}
// What the PC's lights show at this step: the header white, the part with its last light red, or the running dot.
async function ltWalk(mode, more = {}) {
  if (!LT.head) return null;
  try {
    const r = await api("lit/walk", { device: LT.head.device, zone: LT.head.zone, mode, start: LT.start, leds: LT.leds, lanes: LT.lanes,
      reverse: LT.reverse, serpentine: ltGuides(LT.kind) && LT.serpentine && LT.lanes > 1, ...more });
    LT.live = true;
    return r;
  } catch (e) { ltSay(e.message, true); return null; }
}
function ltStop() { if (LT.live) { LT.live = false; api("lit/stop", {}).catch(() => {}); } }
const ltLights = debounce(() => {
  if (!$("#lit").open) return;
  if (ltIs("where") && LT.head) return ltWalk("header", { start: 0, leds: Math.min(LT.head.max, 300) });
  if (ltIs("count") && !LT.film && !ltOne()) return ltWalk("count");
  if (ltIs("dir")) return ltWalk("dot");
  if (!(LT.film && LT.film.running)) ltStop();
}, 160);
// A number with a button on each side, and the usual counts as one-press choices.
function ltStepper(label, tip, value, least, most, set, picks = []) {
  const row = el("div", { class: "ltrow" }), lab = el("span", { class: "lab", "data-tip": tip }), box = el("span", { class: "ltnum" });
  lab.textContent = label;
  const inp = el("input", { type: "number", min: least, max: most, value, "aria-label": label, "data-tip": tip });
  const put = v => { v = Math.max(least, Math.min(most, Math.round(Number(v)) || least)); inp.value = v; set(v); };
  const less = el("button", { type: "button", class: "ib", "data-tip": "One less", "data-i": "left" }), more = el("button", { type: "button", class: "ib", "data-tip": "One more", "data-i": "right" });
  less.onclick = () => put(Number(inp.value) - 1);
  more.onclick = () => put(Number(inp.value) + 1);
  inp.onchange = () => put(inp.value);
  box.append(less, inp, more);
  row.append(lab, box);
  if (picks.length) {
    const chips = el("span", { class: "chips" });
    for (const n of picks.filter(n => n >= least && n <= most)) {
      const c = el("button", { type: "button", class: "chip" + (n === value ? " on" : ""), "data-tip": `${nLights(n)}` }, String(n));
      c.onclick = () => { put(n); ltRender(); };
      chips.append(c);
    }
    row.append(chips);
  }
  return row;
}
// The part as its lights should look on the PC right now: white, the last one red; a cable guide by guide.
function ltDots() {
  const box = el("div", { class: "ltdots", role: "img", "aria-label": `${nLights(LT.leds)}, last one red` }), lanes = ltGuides(LT.kind) ? Math.min(LT.lanes, LT.leds) : 1;
  const per = Math.floor(LT.leds / lanes), extra = LT.leds % lanes;
  let left = 150;
  for (let k = 0; k < lanes && left > 0; k++) {
    const lane = el("span", {}), n = Math.min(left, per + (k < extra ? 1 : 0));
    for (let i = 0; i < n; i++) lane.append(el("i", {}));
    left -= n;
    box.append(lane);
  }
  if (LT.leds <= 150) box.lastChild.lastChild.className = "end";
  return box;
}
function ltChoice(group, on, title, small, tip, press, ic = "") {
  const b = el("button", { type: "button", class: "ltopt" + (on ? " on" : ""), role: "radio", "aria-checked": String(on), "data-tip": tip }, `${ic ? icon(ic) : ""}<span><b></b><small></small></span>`);
  b.querySelector("b").textContent = title;
  b.querySelector("small").textContent = small;
  b.onclick = press;
  group.append(b);
  return b;
}
function ltRender() {
  const body = $("#lt-body"), lit = H.state.lit || {}, k = LT_KINDS[LT.kind], steps = $("#lt-steps");
  body.innerHTML = steps.innerHTML = "";
  const hand = ltHand();
  ltPlan().forEach((word, i) => {
    const li = el("li", { class: i === LT.step ? "on" : i < LT.step ? "done" : "", "aria-current": i === LT.step ? "step" : false });
    li.textContent = word;
    steps.append(li);
  });
  const ask = (text, tip) => { const h = el("h3", { "data-tip": tip }); h.textContent = text; body.append(h); };
  const note = text => { const n = el("div", { class: "lthelp" }); n.textContent = text; body.append(n); return n; };
  let next = "Next", ready = true, nextTip = "";
  if (LT.step === 0) {
    ask(hand ? "What does this PC have?" : "What did you add?", (hand ? "" : "")
      + "Graphics cards, memory and some coolers appear on their own");
    const group = el("div", { class: "ltopts kinds", role: "radiogroup", "aria-label": hand ? "What does this PC have?" : "What did you add?" });
    for (const [id, kind] of Object.entries(LT_KINDS)) {
      ltChoice(group, LT.kind === id, kind.word, "", kind.tip, () => {
        if (LT.kind !== id) { LT.kind = id; LT.leds = kind.leds; LT.lanes = kind.lanes; LT.fans = 1; LT.reverse = false; LT.serpentine = true; LT.name = ""; LT.count = 1; }
        ltGo(1);
      }, kind.icon);
    }
    body.append(group);
    if ((lit.parts || []).length) {
      const lab = el("div", { class: "lab", "data-tip": hand ? "Parts shown in the lights preview"
        : "Parts you added" });
      lab.textContent = hand ? "Your parts" : "Your parts";
      const list = el("div", { class: "ltown" }), plain = kind => lit.parts.filter(q => q.kind === kind && !q.name);
      for (const p of lit.parts) {
        const kind = ltKind(p.kind);
        const row = el("div", { class: "ltpart" }, `${icon(kind.icon)}<b></b><small></small>`), del = el("button", { type: "button", class: "btn small", "data-tip": "Remove this part", "data-i": "trash" }, "Remove");
        const ren = el("button", { type: "button", class: "btn small", "data-tip": "Rename this part", "data-i": "pencil" }, "Rename");
        // One with no name is numbered as in the picture: Fan 1, Fan 2.
        const word = kind.word + (plain(p.kind).length > 1 ? ` ${plain(p.kind).indexOf(p) + 1}` : "");
        row.querySelector("b").textContent = p.name || word;
        row.querySelector("small").textContent = p.zone ? `${p.fans > 1 ? p.fans + " fans, " : ""}${nLights(p.leds)} on ${p.zone}` : [p.name ? kind.word : "", p.self_lit && !hand ? "own controller" : ""].filter(Boolean).join(", ");
        // On a board that runs its lights itself a listed part either follows the board or has a controller of
        // its own (a case hub with a button, a remote): the owner says which, and the picture draws those gray.
        const own = hand && !p.zone ? el("button", { type: "button", class: "chip small ltself" + (p.self_lit ? " on" : ""), role: "switch", "aria-checked": String(!!p.self_lit),
          "data-tip": p.self_lit ? "On: its own remote or button runs it. Shown in gray."
            : "Off: RigTheme runs it. Click if a remote or button runs it." }, "Own controller") : null;
        if (own) own.onclick = async () => { if (await act(() => api("lit/self", { id: p.id, on: !p.self_lit }))) { await poll(); ltRender(); } };
        const out = p.zone ? el("button", { type: "button", class: "chip small" + (p.outside ? " on" : ""), role: "switch", "aria-checked": String(!!p.outside),
          "data-tip": "On if this part's lights face outward. They stay steady with Stream, outside steady." }, "Outside the case") : null;
        if (out) out.onclick = async () => { if (await act(() => api("lit/outside", { id: p.id, on: !p.outside }))) { await poll(); ltRender(); } };
        ren.onclick = () => {
          const inp = el("input", { type: "text", maxlength: 40, placeholder: word, autocomplete: "off", "aria-label": `Name of ${p.name || word}`, "data-tip": "Type a name and press Enter\nLeave blank for " + kind.word });
          let done = false;
          const save = async keep => {
            if (done) return;
            done = true;
            const name = inp.value.trim().replace(/\s+/g, " ");
            if (keep && name !== p.name && await act(() => api("lit/rename", { id: p.id, name }), "Renamed")) await poll();
            ltRender();
          };
          inp.value = p.name;
          inp.onkeydown = e => {
            if (e.key === "Enter") { e.preventDefault(); save(true); }
            else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); save(false); }
          };
          inp.onblur = () => save(true);
          row.querySelector("b").replaceWith(inp);
          row.querySelector("small").hidden = ren.hidden = true;
          inp.focus();
          inp.select();
        };
        del.onclick = async () => {
          if (!del.classList.contains("armed")) { del.classList.add("armed"); del.lastChild.textContent = "Remove?"; setTip(del, "Click again to remove"); return; }
          if (await act(() => api("lit/remove", { id: p.id }), "Removed")) { await poll(); ltRender(); }
        };
        row.append(...(own ? [own] : []), ...(out ? [out] : []), ren, del);
        list.append(row);
      }
      body.append(lab, list);
    } else if (hand) note("Pick a part to start");
    ready = !!LT.kind;
    nextTip = ready ? "" : "Pick a part first";
  } else if (ltIs("many")) {
    const room = Math.max(1, Math.min(8, (lit.most || 24) - (lit.parts || []).length));
    LT.count = Math.min(LT.count, room);
    ask(`How many ${k.many} does the PC have?`, "You can change this later");
    body.append(ltStepper("How many", `Number of ${k.many}`, LT.count, 1, room, v => { LT.count = v; }));
    const sw = el("div", { class: "ltrow" }), swb = el("button", { type: "button", class: "chip" + (LT.self ? " on" : ""), role: "switch", "aria-checked": String(!!LT.self),
      "data-tip": "Turn on if a remote or button runs them" }, "They have their own controller");
    swb.onclick = () => { LT.self = !LT.self; ltRender(); };
    sw.append(swb);
    body.append(sw);
    note(LT.self ? "They show in gray. RigTheme can't change them."
      : "Every part shows the same effect.");
  } else if (ltIs("where")) {
    ask(`Which light header is the ${k.word.toLowerCase()} on?`, "Click one to light it white");
    const group = el("div", { class: "ltopts", role: "radiogroup", "aria-label": "Light header" });
    for (const h of lit.headers || []) {
      const on = !!LT.head && LT.head.device === h.device && LT.head.zone === h.zone;
      const small = h.max <= 1 ? "one color only" : h.mapped ? `${nLights(h.mapped)} in use` : "not in use";
      ltChoice(group, on, h.zone, small, `${h.zone}\nClick to light it white`, () => { ltHead(h); ltRender(); ltLights(); });
    }
    // Not on the motherboard at all: a hub in the case with a button, a remote. It goes into the picture in gray.
    ltChoice(group, false, "None of these", "has its own controller", "Not on a header. Shown in gray.", ltAddOwn);
    body.append(group);
    if (LT.head && !ltOne() && LT.head.mapped > 0 && lit.map) {
      const full = LT.head.mapped >= LT.head.max, row = el("div", { class: "ltrow" }), lab = el("span", { class: "lab", "data-tip": "How it connects" }), chips = el("span", { class: "chips", role: "radiogroup", "aria-label": "How is it plugged in?" });
      lab.textContent = "Plugged in";
      const way = (chain, word, tip, off) => {
        const c = el("button", { type: "button", class: "chip" + (LT.chain === chain ? " on" : ""), role: "radio", "aria-checked": String(LT.chain === chain), disabled: off, "data-tip": tip }, word);
        c.onclick = () => { LT.chain = chain; ltHead(LT.head, true); ltRender(); };
        chips.append(c);
      };
      way(true, "After other parts", full ? "This header is full" : "Chained after the parts already here", full);
      way(false, "On its own plug", "On a hub or splitter. Same lights as the others.");
      row.append(lab, chips);
      body.append(row);
    }
    note(!(lit.headers || []).length ? "Can't reach the light headers. Try again in a moment."
      : LT.head ? "Is your part white now? If not, try another." : "Click a header to light it white.");
    ready = !!LT.head;
    nextTip = ready ? "My new part is lit" : "Pick a header first";
  } else if (ltIs("count") && LT.film) {
    ltFilm(body, ask, note);
    ready = !!LT.film.pick;
    nextTip = ready ? "" : "Pick the video first, or count by hand";
  } else if (ltIs("count")) {
    ask("How many lights does it have?", "Change it until only the last light is red");
    body.append(ltStepper(ltGuides(LT.kind) ? "Total lights" : "Lights", "Number of lights", LT.leds, 1, ltRoom(), v => { LT.leds = v; LT.lanes = Math.min(LT.lanes, v); ltLights(); $(".ltdots").replaceWith(ltDots()); }, k.counts));
    body.append(ltStepper("First light", "Raise until only your part is white", LT.start + 1, 1, LT.head.max,
      v => { LT.start = v - 1; if (LT.leds > ltRoom()) { LT.leds = ltRoom(); ltRender(); } ltLights(); }));
    if (ltGuides(LT.kind)) body.append(ltStepper("Rows", "Rows of lights on the Strimer", LT.lanes, 1, Math.min(12, LT.leds), v => { LT.lanes = v; $(".ltdots").replaceWith(ltDots()); }));
    // Several fans in one place on one run of lights (the 3 bottom fans): one part, one style, a ring for each.
    if (k.film === "fan") body.append(ltStepper("Fans", "Fans on these lights, in a row", LT.fans, 1, Math.min(12, LT.leds), v => { LT.fans = v; }));
    body.append(ltDots());
    note("No red light? Lower the number. Dark lights after the red one? Raise it.");
    if (lit.film) {
      const b = el("button", { type: "button", class: "btn small", "data-i": "upload", "data-tip": "Film the lights with your phone to count them" }, "Count from a phone video");
      b.onclick = () => { LT.film = { n: Math.min(ltRoom(), LT_FILM_MOST) }; ltRender(); ltLights(); };
      body.append(b);
    }
  } else if (ltIs("dir")) {
    ask("Which way do the lights run?", "Watch the moving dot on your PC");
    const row = el("div", { class: "ltrow" }), flip = el("button", { type: "button", class: "chip" + (LT.reverse ? " on" : ""), "aria-pressed": String(LT.reverse), "data-i": "flip", "data-tip": "Reverse the direction" }, "Flip direction");
    flip.onclick = () => { LT.reverse = !LT.reverse; ltRender(); ltLights(); };
    row.append(flip);
    if (ltGuides(LT.kind) && LT.lanes > 1) {
      const fold = el("button", { type: "button", class: "chip" + (LT.serpentine ? " on" : ""), "aria-pressed": String(LT.serpentine), "data-tip": "On: rows zigzag\nOff: every row starts at the same end" }, "Zigzag rows");
      fold.onclick = () => { LT.serpentine = !LT.serpentine; ltRender(); ltLights(); };
      row.append(fold);
    }
    body.append(row);
    note(k.film === "fan" ? `Flip to spin the other way.`
      : ltGuides(LT.kind) ? "The dot should run smoothly from the start of the Strimer."
      : "Flip if the dot starts at the wrong end.");
  } else {
    ask(hand && LT.count > 1 ? "Name them" : "Name it", "Shown in the lights preview");
    const inp = el("input", { type: "text", id: "lt-name", maxlength: 40, placeholder: k.word, autocomplete: "off", "aria-label": "Name", "data-tip": "Up to 40 letters. Leave blank for " + k.word });
    inp.value = LT.name;
    inp.oninput = () => { LT.name = inp.value; };
    const chips = el("div", { class: "chips" });
    for (const n of k.names) {
      const c = el("button", { type: "button", class: "chip", "data-tip": `Use ${n}` }, n);
      c.onclick = () => { LT.name = inp.value = n; inp.focus(); };
      chips.append(c);
    }
    body.append(inp, chips);
    if (!hand) {
      const sw = el("div", { class: "ltrow" }), swb = el("button", { type: "button", class: "chip" + (LT.outside ? " on" : ""), role: "switch", "aria-checked": String(!!LT.outside),
        "data-tip": "On if this part's lights face outward. They stay steady with Stream, outside steady." }, "Outside the case");
      swb.onclick = () => { LT.outside = !LT.outside; ltRender(); };
      sw.append(swb);
      body.append(sw);
    }
    note(hand ? (LT.count > 1 ? `Names get numbers: ${k.word} 1, ${k.word} 2.`
        : `Adds one ${k.word.toLowerCase()}.`)
      : ltOne() ? `${k.word} on ${LT.head.zone}, one color.`
      : `${k.word}, ${k.film === "fan" && LT.fans > 1 ? LT.fans + " fans, " : ""}${nLights(LT.leds)}${ltGuides(LT.kind) && LT.lanes > 1 ? ` in ${LT.lanes} rows` : ""}, on ${LT.head.zone}.`);
    next = hand && LT.count > 1 ? "Add them" : "Add it";
    nextTip = hand && LT.count > 1 ? "Add these parts" : "Add this part";
  }
  $("#lt-back").hidden = LT.step === 0;
  // By hand, each "Add" is kept at once and the window stays for the next kind: at the list it closes, it does not cancel.
  $("#lt-title").textContent = hand ? "Your lit parts" : "Add a lit part";
  $("#lt-cancel").textContent = hand && LT.step === 0 ? "Close" : "Cancel";
  setTip($("#lt-cancel"), hand ? (LT.step === 0 ? "Close this list" : "Close without adding") : "Close without adding");
  $("#lt-next").textContent = next;
  $("#lt-next").disabled = !ready || LT.busy;
  setTip($("#lt-next"), nextTip);
  hydrateIcons(body);
}
// The header the part hangs on, and where on it the part's lights begin.
function ltHead(h, keep = false) {
  if (!keep) LT.chain = !!(H.state.lit || {}).map && h.mapped > 0 && h.mapped < h.max;
  LT.head = h;
  LT.start = LT.chain ? Math.min(h.mapped, Math.max(0, h.max - 1)) : 0;
  LT.leds = Math.min(LT.leds, ltRoom());
  ltLights();
}
// The filmed test, in the "How many" step: start it, film it, hand the film over, choose what it found.
function ltFilm(body, ask, note) {
  const F = LT.film, kinds = { fan: "A ring", cable: "Strimer", strip: "Light strip" };     // the shapes the film reader tells apart
  if (F.found) {
    ask("Found in the video", "Read from your video");
    const group = el("div", { class: "ltopts", role: "radiogroup", "aria-label": "Parts in the video" });
    F.found.parts.forEach(p => {
      const first = LT.filmStart + p.start + 1, small = `lights ${first} to ${first + p.leds - 1}` + (p.kind === "cable" ? `, ${p.lanes} rows` : "") + (p.together > 1 ? `, same lights as ${p.together - 1} more` : "");
      ltChoice(group, F.pick === p, `${kinds[p.kind]}, ${nLights(p.leds)}`, small,
        p.together > 1 ? "These always light the same. Add one; the rest follow." : "Use this for your part",
        () => { F.pick = p; ltRender(); }, ltKind(ltFromFilm(p.kind)).icon);
    });
    body.append(group);
    note(F.found.parts.length ? [...F.found.notes, F.found.parts.length > 1 ? "Pick your part." : ""].join(" ").trim() || "Is that your part? Click Next."
      : "No part found. Film closer and hold still, or count by hand.");
  } else {
    ask("Count lights from a video", "Your video stays on this PC");
    const how = el("ol", { class: "lthow" });
    for (const line of ["Prop your phone so it sees the part. A dark room helps.", "Start filming, then click Start test.", "Stop filming after the second flash.", "Copy the video to this PC and pick it here."]) how.append(el("li", {}, line));
    const go = el("button", { type: "button", class: "btn", "data-i": "sparkle", disabled: !!F.running, "data-tip": `About ${Math.round(8 + F.n * 0.2)} seconds` }, F.ran ? "Run again" : "Start test");
    go.onclick = ltFilmRun;
    const pick = el("button", { type: "button", class: "btn", "data-i": "upload", disabled: !!F.running, "data-tip": "MP4, MOV or WebM" }, "Pick video");
    pick.onclick = () => { const f = el("input", { type: "file", accept: ".mp4,.mov,.webm,.mkv" }); f.onchange = () => ltFilmRead(f.files[0]); f.click(); };
    const row = el("div", { class: "ltrow" });
    row.append(go, pick);
    body.append(how, row);
  }
  const hand = el("button", { type: "button", class: "btn small", "data-tip": "Set the number yourself" }, "Count by hand");
  hand.onclick = () => { LT.film = null; ltRender(); ltLights(); };
  body.append(hand);
}
async function ltFilmRun() {
  const F = LT.film;
  LT.filmStart = LT.start;
  const r = await ltWalk("film", { leds: F.n });
  if (!r) return;
  F.running = true; F.ran = true;
  ltRender();
  $("#lt-busy").hidden = false;
  const end = Date.now() + (r.lead + r.seconds) * 1000;
  const tick = () => {
    if (LT.film !== F || !$("#lit").open) return;
    const left = Math.ceil((end - Date.now()) / 1000);
    if (left > 0) { ltSay(`Testing: ${left} second${left === 1 ? "" : "s"} left. Keep filming.`); return setTimeout(tick, 250); }
    F.running = false;
    $("#lt-busy").hidden = true;
    ltRender();
    ltSay("Done. Stop filming and pick the video.");
  };
  tick();
}
async function ltFilmRead(file) {
  const F = LT.film;
  if (!file || !F || LT.busy) return;
  if (!/\.(mp4|mov|webm|mkv)$/i.test(file.name)) return ltSay("Not a video. Pick a video file.", true);
  if (file.size > 2 * 1024 ** 3) return ltSay("File is over 2 GB. Pick a smaller one.", true);
  ltBusy(true);
  ltSay("Reading the video...");
  try {
    const q = new URLSearchParams({ file: file.name, leds: F.n });
    const r = await fetch("/api/lit/film?" + q, { method: "POST", headers: { "X-RigTheme-UI": TOKEN }, body: file });
    const d = await r.json().catch(() => ({ errors: ["video didn't load. Try again"] }));
    if (!r.ok || d.ok === false) throw new Error((d.errors || ["video didn't load. Try again"]).join("; "));
    let job;
    do { await new Promise(done => setTimeout(done, 500)); job = await api("job/" + d.job); } while (job.state === "running");
    if (job.state !== "done") throw new Error(job.log || "couldn't read the video. Film it again");
    if (LT.film !== F) return ltBusy(false);
    F.found = job.result;
    F.pick = job.result.parts.length === 1 ? job.result.parts[0] : job.result.parts.find(p => p.kind === LT.kind && p.together === 1) || null;
    ltBusy(false);
    ltSay("");
    ltRender();
  } catch (e) { ltBusy(false); ltSay(e.message, true); }
}
async function ltGo(step) {
  if (LT.busy) return;
  if (step > LT.step && ltIs("count") && LT.film) {              // what the film found becomes the part
    const p = LT.film.pick;
    if (!p) return;
    if (ltFromFilm(p.kind) !== LT.kind) { LT.kind = ltFromFilm(p.kind); LT.name = ""; }
    LT.start = LT.filmStart + p.start; LT.leds = p.leds; LT.lanes = p.kind === "cable" ? p.lanes : 1; LT.serpentine = p.kind === "cable" ? p.serpentine : true;
    LT.film = null;
  }
  if (!ltHand() && ltOne() && LT.head && (step === 2 || step === 3)) {         // one colour for everything: nothing to count or turn
    LT.start = 0; LT.leds = 1; LT.lanes = 1;
    step = step > LT.step ? 4 : 1;
  }
  if (step >= ltPlan().length) return ltAdd();
  LT.step = Math.max(0, step);
  if (!ltIs("count")) LT.film = null;
  ltSay("");
  ltRender();
  ltLights();
  const first = $("#lt-name") || $("#lt-body .on") || $("#lt-body button, #lt-body input");
  if (first) first.focus();
}
async function ltAdd() {
  ltBusy(true);
  const name = LT.name.trim(), word = name || LT_KINDS[LT.kind].word;
  try {
    if (ltHand()) {
      await api("lit/add", { kind: LT.kind, count: LT.count, name, self_lit: !!LT.self });
      ltBusy(false);
      await poll();
      toast(LT.count > 1 ? `${LT.count} ${LT_KINDS[LT.kind].many} added` : `${word} added`);
      Object.assign(LT, { step: 0, kind: "", name: "", count: 1, self: false });      // back to the list: a PC has more than one kind of part
      ltRender();
      return;
    }
    const { shares = [] } = await api("lit/add", { kind: LT.kind, device: LT.head.device, zone: LT.head.zone, start: LT.start, leds: LT.leds, lanes: LT.lanes,
      fans: ltKind(LT.kind).film === "fan" ? LT.fans : 1, reverse: LT.reverse, serpentine: ltGuides(LT.kind) && LT.serpentine && LT.lanes > 1, name, outside: !!LT.outside });
    LT.live = false;                                      // the server gave the lights back with the part
    ltBusy(false);
    $("#lit").close();
    await poll();
    // lights another part has too: kept for the picture, never offered as a part to set on its own
    toast(shares.length ? `${word} added. It shares lights with ${shares.join(" and ")}, so they change together` : `${word} added`);
  } catch (e) { ltBusy(false); ltSay(e.message, true); }
}
// A part on no header of this PC, lit by a controller of its own: listed at once, with no lights to count.
async function ltAddOwn() {
  if (LT.busy) return;
  ltStop();
  ltBusy(true);
  try {
    await api("lit/add", { kind: LT.kind, count: 1, name: "", self_lit: true });
    ltBusy(false);
    await poll();
    toast(`${LT_KINDS[LT.kind].word} added`);
    Object.assign(LT, { step: 0, kind: "", head: null, name: "", count: 1, self: false });
    ltRender();
  } catch (e) { ltBusy(false); ltSay(e.message, true); }
}
function ltOpen(head = null) {
  dvClose();
  Object.assign(LT, { step: 0, kind: "", head: null, chain: true, start: 0, leds: 12, lanes: 1, fans: 1, reverse: false, serpentine: true, name: "", count: 1, film: null, self: false, outside: false });
  if (head) ltHead(head);
  ltBusy(false);
  ltSay("");
  ltRender();
  $("#lit").showModal();
  clearInterval(LT.timer);
  LT.timer = setInterval(() => { if (LT.live) api("lit/walk", { keep: true }).catch(() => {}); }, 4000);
}
$("#lt-back").onclick = () => ltGo(LT.step - 1);
$("#lt-next").onclick = () => ltGo(LT.step + 1);
$("#lt-cancel").onclick = () => $("#lit").close();
$("#lit").addEventListener("cancel", e => { if (LT.busy) e.preventDefault(); });
$("#lit").addEventListener("close", () => { clearInterval(LT.timer); LT.film = null; ltStop(); });
for (const ev of ["dragenter", "dragover"]) $("#lit").addEventListener(ev, e => { if (LT.film && !LT.film.found) e.preventDefault(); });
$("#lit").addEventListener("drop", e => { if (LT.film && !LT.film.found) { e.preventDefault(); ltFilmRead(e.dataTransfer.files[0]); } });
addEventListener("pagehide", ltStop);
$("#mk-name").addEventListener("keydown", e => { if (e.key === "Enter") { e.preventDefault(); mkGo(); } });
// Removing it takes two presses; the theme goes to the PC's RigTheme trash folder, not straight to nothing.
let delTimer;
$("#del").onclick = async () => {
  const del = $("#del"), id = H.state.active, t = H.state.themes.find(x => x.id === id);
  if (!t || !t.custom) return;
  if (!del.classList.contains("armed")) {
    del.classList.add("armed");
    del.dataset.tip = "Click again to delete";
    del.setAttribute("aria-label", del.dataset.tip);
    tipNow(del);
    clearTimeout(delTimer);
    delTimer = setTimeout(() => { del.classList.remove("armed"); del.dataset.tip = "Delete"; del.setAttribute("aria-label", del.dataset.tip); }, 3500);
    return;
  }
  clearTimeout(delTimer);
  const ids = H.state.themes.map(x => x.id), at = ids.indexOf(id), other = ids[at + 1] || ids[at - 1];
  if (!other) return toast("Can't delete the only theme", true);
  await choose(other);                                 // a theme in use cannot be removed: move off it first
  if (await act(() => api("theme/remove", { id }), "Theme deleted")) await poll();
};

// ---- change a theme: its name, its video or picture and where that sits, the readout colours, its lights ----
// Edit theme turns the page into the editor: the ribbon makes room for the theme's own settings, the lights,
// levers and effects stay where they are, and the preview at the top shows every change as it is made. The
// picture and the name are kept on Save; Cancel puts back everything that was changed, the lights included.
const ED = { open: false, id: null, change: {}, rev: 0, still: "", was: null, busy: false };
function edNote(text = "") { const n = $("#ed-note"); n.textContent = sentence(text); n.dataset.tip = n.textContent; }
const edPreview = debounce(async () => {
  if (!ED.open || H.state.lights_only) return;       // the draft is a picture: with no screen there is none to draw
  // A name being typed may be empty for a moment: the picture and the levers still follow every other change.
  const change = { ...ED.change }, unnamed = "name" in change && !String(change.name).trim();
  if (unnamed) delete change.name;
  try {
    const r = await api("theme/edit", { id: ED.id, change, preview: true, color: style(ED.id).own.color || "" });
    if (!ED.open) return;
    ED.rev = r.rev;
    edRoom(r.room || [true, true]);
    if (!ARM.cancel && !ARM.restore) edNote(unnamed ? "Name the theme to save" : "");
    show();
  } catch (e) { edNote(e.message); }
}, 120);
// What Cancel puts back, and what tells whether anything was changed: this theme's lights, the levers, the
// parts' own lights and what the screen shows.
function edSnap() {
  const st = H.state, s = st.settings;
  return JSON.stringify({ style: (st.styles || {})[ED.id] || {}, settings: { light_brightness: s.light_brightness, screen_brightness: s.screen_brightness, lights_on: s.lights_on },
    devices: st.device_styles || {}, readouts: st.readouts });
}
const edDirty = () => Object.keys(ED.change).length > 0 || edSnap() !== ED.was;
// Cancel with changes made, and Original, throw work away: each takes two presses, and says so after the first.
const ARM = { cancel: 0, restore: 0, timer: 0 };
function edDisarm() {
  clearTimeout(ARM.timer);
  ARM.cancel = ARM.restore = 0;
  for (const [id, words] of [["ed-cancel", "Cancel"], ["ed-restore", "Reset"]]) { const b = $("#" + id); b.classList.remove("armed"); b.lastChild.textContent = words; }
}
function edArm(which, id, words, note) {
  edDisarm();
  ARM[which] = Date.now() + 4000;
  const b = $("#" + id);
  b.classList.add("armed");
  b.lastChild.textContent = words;
  edNote(note);
  ARM.timer = setTimeout(() => { edDisarm(); edNote(); }, 4000);
}
// Original shows once there is something to go back from: a changed name or picture, or lights of the owner's own.
function edOriginal() {
  const t = theme(ED.id), own = style(ED.id).own;
  if (t) $("#ed-restore").hidden = !(t.edited || own.effect || own.color || (own.speed != null && own.speed !== (t.light || {}).speed));
}
// The preview while editing: a still of the change at once, then the moving picture when the hand rests.
const edLive = debounce((w, h) => { if (ED.open && ED.rev) live.show(`/api/stream/~draft?w=${w}&h=${h}&fps=20&rev=${ED.rev}`); }, 650);
function edShow(w, h) {
  if (!ED.rev) return;                                  // the first preview is on its way: the theme itself shows until then
  const still = `/api/frame/~draft?w=${Math.round(w / DPR)}&h=${Math.round(h / DPR)}&t=2&rev=${ED.rev}`;
  if (still !== ED.still) {
    ED.still = still;
    const im = new Image();
    im.onload = () => { if (ED.still === still && ED.open) { $("#glass").style.backgroundImage = `url(${still})`; live.stop(); edLive(w, h); } };
    im.src = still;
  } else edLive(w, h);
}
function edSet(patch) { Object.assign(ED.change, patch); edPreview(); }
// A picture can only slide where it is larger than the screen: a lever with nowhere to go says so.
function edRoom([x, y] = ED.room) {
  ED.room = [x, y];
  for (const [id, free, tip, none] of [["ed-x", x, "Left / right\nMove the picture sideways", "Left / right\nZoom in first"],
    ["ed-y", y, "Up / down\nMove the picture up or down", "Up / down\nZoom in first"]]) {
    $("#" + id).disabled = !free || ED.busy;
    paintRange($("#" + id));
    $("#" + id + "l").dataset.tip = free ? tip : none;
  }
}
function edLevers() {
  $("#ed-x-n").textContent = $("#ed-x").value;
  $("#ed-y-n").textContent = $("#ed-y").value;
  $("#ed-z-n").textContent = ($("#ed-z").value / 100).toFixed(1) + "\u00d7";
}
function edPlace(on, focus = [0.5, 0.5], zoom = 1) {
  $("#ed-place").hidden = !on;
  for (const [id, v] of [["ed-x", focus[0] * 100], ["ed-y", focus[1] * 100], ["ed-z", zoom * 100]]) { const i = $("#" + id); i.value = Math.round(v); paintRange(i); }
  edLevers();
}
function edColor(id, hex) { const b = $("#" + id); b.value = hex.toUpperCase(); b.style.cssText = paint(b.value); }
function edMatch(on) {
  const b = $("#ed-match");
  b.classList.toggle("on", on);
  b.setAttribute("aria-checked", String(on));
  $("#ed-text").disabled = $("#ed-dials").disabled = on;      // matched to the lights: there is no colour to pick
  const why = on ? "\nTurn off Match the lights first" : "";
  setTip($("#ed-textl"), "Text color" + why);
  setTip($("#ed-dialsl"), "Dial color" + why);
}
function edBusy(on, note = "") {
  ED.busy = on;
  $("#ed-busy").hidden = !on;
  edNote(note);
  for (const id of ["ed-pick", "ed-name", "ed-cancel", "ed-save", "ed-restore", "ed-z"]) $("#" + id).disabled = on;
  edRoom();
}
// The panes' labels while a theme is edited: the plain word only. Until 2026-12-21 they said whose they were
// ("Lights this theme", "all themes" while rotating); the owner: "remove all the 'this theme' wordings from the
// rightheme UI", "for example, lights this theme, should just be lights". The levers' own tip still says whether a
// level is saved per theme or shared while rotating (levelTip).
const ED_WORDS = { "lab-lights": "Lights", "lab-fx": "Effects", "lab-lb": "Brightness", "lab-sb": "Screen brightness" };
function edWords() {
  for (const [id, word] of Object.entries(ED_WORDS)) {
    const el = $("#" + id);
    if (el.innerHTML !== word) el.innerHTML = word;
  }
}
function edOpen(on) {
  ED.open = on;
  document.body.classList.toggle("editing", on);
  $("#editor").hidden = !on;
  edWords();
  edDisarm();
  dvClose();
  const movable = on && !$("#ed-place").hidden;         // its own picture: it can be dragged and zoomed in the preview
  $("#screen").classList.toggle("movable", movable);
  if (movable) $("#screen").dataset.tip = "Drag to move, scroll to zoom";
  else delete $("#screen").dataset.tip;
  if (!on) { ED.rev = 0; ED.still = ""; }
  if (on) { ED.panel = PANEL.open; panel(true); } else if (!ED.panel) panel(false);      // the lights and levers are this theme's while it is edited
  relayout.now();                                       // the ribbon left or came back: the preview takes the room there is
}
$("#edit").onclick = () => {
  const t = theme(), st = H.state;
  if (!t || ED.open) return;
  // The same editor on every PC (the owner, 2026-12-22: "clicking edit theme opens up the lights control panel so you
  // can edit it. just like if you had a screen"). With no screen its picture and clock panes are not shown, and a
  // theme of RigTheme's own goes by its color there, so only a theme the owner made has a name to change.
  const e = t.edit;
  ED.id = t.id; ED.change = {}; ED.rev = 0; ED.still = ""; ED.room = [true, true]; ED.shown = JSON.stringify(st.readouts);
  ED.was = edSnap();
  ED.levels = { ...((st.levels || {}).themes || {})[t.id] };     // the theme's own brightness, where it has one
  $("#ed-name").value = t.name;
  $("#ed-name").hidden = false;                        // every PC, every theme (the owner, 2026-12-22: "Show it everywhere")
  $("#ed-file").textContent = "";
  $("#ed-pick").dataset.tip = st.can_make ? "Use your own video or picture" : "Use your own picture";
  edPlace(e.media, e.focus, e.zoom);
  $("#ed-cols").hidden = !e.text;                       // readouts placed by hand have no two colours to change
  $(".edpanes").classList.toggle("one", !e.text);
  if (e.text) { edColor("ed-text", e.text); edColor("ed-dials", e.dials || e.text); edMatch(e.match); }
  edOriginal();
  edBusy(false);
  edOpen(true);
  edPreview();
  $("#ed-name").focus({ preventScroll: true });
};
$("#ed-name").oninput = e => { edSet({ name: e.target.value }); $("#name").textContent = e.target.value.trim() || theme().name; };
$("#ed-x").oninput = $("#ed-y").oninput = () => { edLevers(); edSet({ focus: [$("#ed-x").value / 100, $("#ed-y").value / 100] }); };
$("#ed-z").oninput = e => { edLevers(); edSet({ zoom: e.target.value / 100 }); };
$("#ed-match").onclick = () => { const on = !$("#ed-match").classList.contains("on"); edMatch(on); edSet({ match: on }); };
$("#ed-text").onclick = () => openWheel($("#ed-text"), $("#ed-text").value, c => { edColor("ed-text", c); edSet({ text: c }); }, { title: "Text", under: true });
$("#ed-dials").onclick = () => openWheel($("#ed-dials"), $("#ed-dials").value, c => { edColor("ed-dials", c); edSet({ dials: c }); }, { title: "Dials", under: true });
// The picture itself can be moved in the preview: dragged where it has room to slide, zoomed with the mouse wheel.
(function movePicture() {
  const sc = $("#screen"), ok = () => ED.open && !ED.busy && sc.classList.contains("movable");
  const set = (id, v) => { const i = $("#" + id); i.value = Math.round(Math.max(+i.min, Math.min(+i.max, v))); paintRange(i); };
  let from = null;
  sc.addEventListener("pointerdown", e => {
    if (!ok() || e.button) return;
    from = { x: e.clientX, y: e.clientY, fx: +$("#ed-x").value, fy: +$("#ed-y").value };
    try { sc.setPointerCapture(e.pointerId); } catch { /* a pen or touch that is already gone */ }
    sc.classList.add("moving");
  });
  sc.addEventListener("pointermove", e => {
    if (!from || !ok()) return;
    // Dragging the picture right shows more of its left side. How far a drag takes it depends on how much of the
    // picture is outside the screen: the more it is zoomed, the further it has to travel.
    const r = $("#glass").getBoundingClientRect(), out = Math.max(0.3, $("#ed-z").value / 100 - 0.7), [rx, ry] = ED.room;
    if (rx) set("ed-x", from.fx - (e.clientX - from.x) / r.width / out * 100);
    if (ry) set("ed-y", from.fy - (e.clientY - from.y) / r.height / out * 100);
    if (rx || ry) { edLevers(); edSet({ focus: [$("#ed-x").value / 100, $("#ed-y").value / 100] }); }
  });
  for (const ev of ["pointerup", "pointercancel"]) sc.addEventListener(ev, () => { from = null; sc.classList.remove("moving"); });
  sc.addEventListener("wheel", e => {
    if (!ok() || !e.deltaY) return;
    e.preventDefault();
    set("ed-z", +$("#ed-z").value - Math.sign(e.deltaY) * 8);
    edLevers();
    edSet({ zoom: $("#ed-z").value / 100 });
  }, { passive: false });
})();
async function edFile(file) {
  if (!file || ED.busy || !ED.open) return;
  const video = H.state.can_make;
  if (!(video ? MEDIA : PICTURE).test(file.name)) return toast(video ? "Not a video or picture. Pick another file." : "This PC can't use videos. Pick a picture.", true);
  if (file.size > 2 * 1024 ** 3) return toast("File is over 2 GB. Pick a smaller one.", true);
  edBusy(true, "Preparing...");
  try {
    const q = new URLSearchParams({ id: ED.id, file: file.name });
    const r = await fetch("/api/theme/media?" + q, { method: "POST", headers: { "X-RigTheme-UI": TOKEN }, body: file });
    const d = await r.json().catch(() => ({ errors: ["file didn't load. Try again"] }));
    if (!r.ok || d.ok === false) throw new Error((d.errors || ["file didn't load. Try again"]).join("; "));
    let job;
    do { await new Promise(done => setTimeout(done, 600)); job = await api("job/" + d.job); } while (job.state === "running");
    if (job.state !== "done") throw new Error(job.log || "something went wrong. Try again");
    edBusy(false);
    $("#ed-file").textContent = file.name;
    edPlace(true);                                       // a new picture starts in the middle, not zoomed
    edSet({ background: job.result.background, focus: [0.5, 0.5], zoom: 1 });
  } catch (e) { edBusy(false); toast(e.message, true); }
}
function edPickOwn() {
  const f = el("input", { type: "file", accept: H.state.can_make ? MEDIA_ACCEPT : PICTURE_ACCEPT });
  f.onchange = () => edFile(f.files[0]);
  f.click();
}
$("#ed-pick").onclick = edPickOwn;
// The videos and pictures of the themes on this PC, to take one for a theme: the one being changed, or a new one.
// The tile shows the background alone, without readouts; the chosen one is copied into that theme, so it stays when
// the other goes. The server leaves out a video too heavy for this PC's screen. `pick(row, dialog)` takes a tile,
// `own()` the owner's own file instead.
const BP = { own: null };
async function bgPick(pick, own) {
  BP.own = own;
  const dlg = $("#bgpick"), grid = $("#bp-grid"), [sw, sh] = H.state.screen || [480, 480];
  const tw = 150, th = Math.max(40, Math.min(200, Math.round(tw * sh / sw)));
  grid.innerHTML = ""; $("#bp-note").textContent = ""; $("#bp-busy").hidden = false;
  if (!dlg.open) dlg.showModal();
  const d = await act(() => api("backgrounds"));
  $("#bp-busy").hidden = true;
  const rows = ((d && d.backgrounds) || []).filter(r => r.type === "image" || H.state.can_make);
  if (!rows.length) { $("#bp-note").textContent = "No theme has a video or picture yet"; return; }
  for (const r of rows) {
    const b = el("button", { type: "button", class: "bpcard", role: "option", "data-tip": r.type === "video" ? "Video" : "Picture" });
    b.append(el("img", { src: `/api/bgstill/${r.from}?w=${Math.round(tw * DPR)}&h=${Math.round(th * DPR)}`, alt: "", loading: "lazy", style: `aspect-ratio:${sw}/${sh}` }),
             el("span", {}, (r.type === "video" ? "\u25B6 " : "") + r.name));
    b.onclick = () => pick(r, dlg);
    grid.append(b);
  }
}
function edFrom() { if (!ED.busy && ED.open) bgPick(edBorrow, edPickOwn); }
async function edBorrow(r, dlg) {
  if (ED.busy) return;
  $("#bp-busy").hidden = false;
  for (const b of $("#bp-grid").children) b.disabled = true;
  try {
    const d = await api("theme/borrow", { id: ED.id, from: r.from });
    if (!d || d.ok === false) throw new Error(((d && d.errors) || ["something went wrong. Try again"]).join("; "));
    dlg.close();
    $("#ed-file").textContent = r.name;
    edPlace(true);                                       // a new picture starts in the middle, not zoomed
    edSet({ background: d.background, focus: [0.5, 0.5], zoom: 1 });
  } catch (e) { $("#bp-note").textContent = e.message; for (const b of $("#bp-grid").children) b.disabled = false; }
  finally { $("#bp-busy").hidden = true; }
}
$("#ed-from").onclick = edFrom;
$("#bp-cancel").onclick = () => $("#bgpick").close();
$("#bp-own").onclick = () => { $("#bgpick").close(); if (BP.own) BP.own(); };
for (const ev of ["dragenter", "dragover"]) $("#home").addEventListener(ev, e => { if (ED.open) e.preventDefault(); });
$("#home").addEventListener("drop", e => { if (ED.open) { e.preventDefault(); edFile(e.dataTransfer.files[0]); } });
// Cancel: the lights, the levers, the parts and the readouts go back to what they were; the picture was never kept.
async function edCancel() {
  if (ED.busy || !ED.open) return;
  if (edDirty() && Date.now() > ARM.cancel) return edArm("cancel", "ed-cancel", "Discard changes", "Click again to discard");
  edDisarm();
  await saveStyle.flush();                             // a change still on its way out goes first, so it cannot land after the undo
  await saveDev.flush();
  await sendSettings.flush();
  const st = H.state, was = JSON.parse(ED.was), id = ED.id;
  const todo = [];
  if (JSON.stringify((st.styles || {})[id] || {}) !== JSON.stringify(was.style)) {
    (st.styles || (st.styles = {}))[id] = was.style;
    // "" hands each part back to the theme: a theme with no style of the owner's has none afterwards either.
    todo.push(api("style", { theme: id, effect: was.style.effect || "", speed: was.style.speed ?? "", color: was.style.color || "", color2: was.style.color2 || "" }));
  }
  // The levers: a theme that had no brightness of its own has none afterwards either ("" hands it back).
  const lev = {}, own = ED.levels || {};
  for (const part of ["light", "screen"]) {
    const k = part + "_brightness";
    if (st.settings[k] === was.settings[k]) continue;
    st.settings[k] = was.settings[k];
    if (rotating(st)) { lev[k] = was.settings[k]; if (st.levels) st.levels[part] = was.settings[k]; }    // the PC's one level goes back
    else lev[k] = part in own ? own[part] : "";
  }
  if (st.levels && !rotating(st)) { if (Object.keys(own).length) st.levels.themes[id] = { ...own }; else delete st.levels.themes[id]; }
  if (st.settings.lights_on !== was.settings.lights_on) lev.lights_on = st.settings.lights_on = was.settings.lights_on;
  if (Object.keys(lev).length) todo.push(api("settings", { theme: id, ...lev }));
  for (const key of new Set([...Object.keys(st.device_styles || {}), ...Object.keys(was.devices)])) {
    const then = was.devices[key] || {};
    if (JSON.stringify((st.device_styles || {})[key] || {}) !== JSON.stringify(then)) todo.push(api("device", { device: key, effect: then.effect || "", speed: then.speed ?? null, colors: then.colors || [], brightness: then.brightness ?? "" }));
  }
  if (JSON.stringify(st.readouts) !== JSON.stringify(was.readouts)) todo.push(api("readouts", { shown: was.readouts.own ? was.readouts.shown : null }));
  st.device_styles = was.devices;
  H.touched = 0;
  edOpen(false);
  if (todo.length) await act(() => Promise.all(todo));
  H.size = "";                                         // draw it all again from what the PC now has
  await poll();
}
$("#ed-cancel").onclick = edCancel;
async function edSave() {
  if (ED.busy || !ED.open) return;
  if ("name" in ED.change && !String(ED.change.name).trim()) { edDisarm(); edNote("Name the theme to save"); return $("#ed-name").focus(); }
  if (!await act(() => api("theme/edit", { id: ED.id, change: ED.change }), "Saved")) return;
  edOpen(false);
  H.touched = 0; H.size = "";
  await poll();                                        // the row, the name and the big picture redraw
}
$("#ed-save").onclick = edSave;
$("#ed-name").addEventListener("keydown", e => { if (e.key === "Enter") { e.preventDefault(); edSave(); } });
// Escape closes what is open, innermost first: a panel, then the name box, then the editor (as Cancel does).
addEventListener("keydown", e => {
  if (e.key !== "Escape" || $("dialog[open]")) return;
  if (DV.open) return dvClose();
  if (!ED.open) return panel(false);
  if (e.target === $("#ed-name")) return $("#ed-name").blur();
  edCancel();
});
// Original: the theme as it came with the PC, its lights included. The editor closes on the theme as it now is.
$("#ed-restore").onclick = async () => {
  if (ED.busy || !ED.open) return;
  if (Date.now() > ARM.restore) return edArm("restore", "ed-restore", "Click again", "Click again to reset");
  edDisarm();
  await saveStyle.flush();
  await sendSettings.flush();
  const id = ED.id, t = theme(id);
  const done = await act(async () => {
    if (t && t.edited) await api("theme/restore", { id });
    await api("style", { theme: id, effect: "", speed: "", color: "", color2: "" });
    await api("settings", { theme: id, screen_brightness: "", light_brightness: "" });
    return true;
  }, "Theme reset");
  if (!done) return;
  if (H.state.styles) delete H.state.styles[id];
  if (H.state.levels) delete H.state.levels.themes[id];
  edOpen(false);
  H.touched = 0; H.size = "";
  await poll();
};

// ---- updates: a file the builder sends. RigTheme never looks for one itself. ----
const UP = { busy: false, told: false, online: false };   // online: the update shown is on the website, not fetched yet
const wait = ms => new Promise(done => setTimeout(done, ms));
function upNote(text = "") { $("#up-note").textContent = text; }
function upBusy(on, note = "") {
  UP.busy = on;
  $("#up-busy").hidden = !on;
  upNote(note);
  $("#up-pick").disabled = $("#up-cancel").disabled = $("#up-now").disabled = $("#up-look").disabled = on;
  $("#up-go").disabled = on || $("#up-info").hidden;
}
function upShow(info, name = "", online = false) {
  UP.online = !!info && online;
  $("#up-info").hidden = !info;
  $("#up-file").textContent = name || "Pick the update file";
  if (info) {
    $("#up-ver").textContent = `RigTheme ${info.version}` + (info.made ? `, made ${info.made}` : "");
    $("#up-notes").textContent = info.notes || (info.parts ? `Includes: ${info.parts.join(", ").replace("app", "the app")}` : "");
  }
  $("#up-go").disabled = !info || UP.busy;
}
function upLook(on) {
  const b = $("#up-look");
  b.classList.toggle("on", on);
  b.setAttribute("aria-checked", String(on));
}
async function upJob(route) {
  const d = await api(route, {});
  let job;
  do { await wait(500); job = await api("job/" + d.job); } while (job.state === "running");
  if (job.state !== "done") throw new Error(job.log || "something went wrong. Try again");
  return job.result;
}
async function upCheck() {
  // Ask the builder's website now. What it names is shown; nothing is fetched until Install.
  if (UP.busy) return;
  upShow(null);
  upBusy(true, "Checking...");
  try {
    const found = (await upJob("update/look")).available;
    upBusy(false);
    if (found) upShow(found, "Online update", true);
    else upNote("RigTheme is up to date.");
    $("#upd").classList.toggle("has", !!found);
  } catch (e) { upBusy(false); upNote(e.message.replace(/^./, c => c.toUpperCase())); }
}
function upOpen(u = {}) {
  const on = (H.state.update.online || {}).on;
  upBusy(false);
  upShow(u.pending || null, u.pending ? "The file you opened" : "");
  upNote(u.error || "");
  $("#up-online").hidden = !on;
  if (on) upLook(H.state.update.online.look);
  if (!$("#updater").open) $("#updater").showModal();
  if (on && !u.pending && !u.error) upCheck();
}
async function upFile(file) {
  if (!file || UP.busy) return;
  if (!/\.rtupdate$/i.test(file.name)) { upNote("Not an update file. Pick a .rtupdate file."); return toast("Not an update file. Pick a .rtupdate file.", true); }
  upShow(null);
  upBusy(true, "Checking...");
  try {
    const r = await fetch("/api/update/file", { method: "POST", headers: { "X-RigTheme-UI": TOKEN }, body: file });
    const d = await r.json().catch(() => ({ errors: ["file didn't load. Try again"] }));
    if (!r.ok || d.ok === false) throw new Error((d.errors || ["file didn't load. Try again"]).join("; "));
    let job;
    do { await wait(500); job = await api("job/" + d.job); } while (job.state === "running");
    if (job.state !== "done") throw new Error(job.log || "something went wrong. Try again");
    upBusy(false);
    upShow(job.result, file.name);
  } catch (e) { upBusy(false); upShow(null); upNote(e.message.replace(/^./, c => c.toUpperCase())); }
}
function upDone(last) {
  upBusy(false);
  upShow(null);
  upNote(last.ok ? `Installed: RigTheme ${last.version}.` : `Not installed: ${last.error}.`);
  toast(last.ok ? "RigTheme updated" : "Update failed", !last.ok);
  if (last.ok) $("#upd").classList.remove("has");
  api("update/seen", {}).catch(() => {});
}
async function upGo() {
  if (UP.busy) return;
  const before = (H.state.update.last || {}).when || "";
  if (UP.online) {                                     // fetch it first; it is then checked like a file you chose
    upBusy(true, "Downloading...");
    try { await upJob("update/fetch"); UP.online = false; }
    catch (e) { upBusy(false); return upNote(e.message.replace(/^./, c => c.toUpperCase())); }
  }
  upBusy(true, "Installing. RigTheme will restart.");
  try {
    const how = (await api("update/install", {})).how;
    if (how === "asked") upNote("Click Yes in the Windows prompt. RigTheme will restart.");
  } catch (e) { upBusy(false); return upNote(e.message.replace(/^./, c => c.toUpperCase())); }
  for (let i = 0; i < 240; i++) {                      // normally this window is closed long before the answer
    await wait(1500);
    let st;
    try { st = await api("state"); } catch (e) { return; }      // the app is on its way out: it reopens by itself
    const last = st.update.last;
    if (last && (last.when || "") !== before) { H.state.update = st.update; return upDone(last); }
  }
  upBusy(false);
  upNote("Taking too long. Restart RigTheme.");
}
function upFirst(u) {
  // Once, when the app opens: how the last update went, and the file the app was opened with.
  if (!u || UP.told) return;
  UP.told = true;
  const found = (u.online || {}).on && u.online.available;
  $("#upd").hidden = !u.can;
  $("#upd").classList.toggle("has", !!found);
  $("#upd").dataset.tip = (found ? `Update ready: RigTheme ${found.version}. ` : "Install an update. ") + `Version ${u.version}`;
  if (found && !(u.last && u.last.new)) toast(`Update ready: RigTheme ${found.version}`);
  if (u.last && u.last.new) {
    toast(u.last.ok ? `Updated to RigTheme ${u.last.version}` : `Update failed: ${u.last.error}`, !u.last.ok);
    api("update/seen", {}).catch(() => {});
  }
  if (u.open) { upOpen(u); api("update/seen", { opened: true }).catch(() => {}); }
}
$("#upd").onclick = () => upOpen();
$("#up-pick").onclick = () => {
  const f = el("input", { type: "file", accept: ".rtupdate" });
  f.onchange = () => upFile(f.files[0]);
  f.click();
};

// ---- My looks: light settings saved under a name, on a PC with a screen or without (owner, 2026-12-22: "we need to
// make sure all the features we add work with a screen or without"). Using one puts it on the theme showing. ----
const OL = { id: null, sure: 0 };
function renderOwn() {
  const st = H.state, box = $("#ownlooks");
  box.textContent = "";
  for (const k of st.own_looks || []) {
    const on = k.id === st.own_look;
    const b = el("button", { type: "button", class: "chip" + (on ? " on" : ""), "aria-pressed": String(on), style: paint(k.color || "#FFFFFF"),
      "data-tip": on ? `${k.name}\nClick to edit` : `${k.name}\nClick to use` });
    b.textContent = k.name;                             // the owner's words: text, never markup
    b.onclick = () => on ? ownOpen(k) : ownUse(k);
    box.append(b);
  }
}
async function ownFresh() { H.touched = 0; H.size = ""; await poll(); }
async function ownUse(k) {
  try { await api("look/use", { id: k.id, theme: H.state.active }); await ownFresh(); toast(`${k.name} is on`); }
  catch (e) { toast(sentence(e.message), true); }
}
function ownSay(text) { const n = $("#ol-note"); n.textContent = text ? sentence(text) : ""; n.classList.toggle("bad", !!text); }
function ownOpen(k) {
  OL.id = k ? k.id : null; OL.sure = 0;
  $("#ol-title").textContent = k ? "Edit look" : "Save look";
  $("#ol-name").value = k ? k.name : "";
  $("#ol-del").hidden = !k;
  $("#ol-del").textContent = "Delete";
  ownSay("");
  if (k) $("#ol-note").textContent = "Saves the lights as they are now.";
  $("#ownlk").showModal();
  $("#ol-name").focus();
}
async function ownSave() {
  try {
    await api("look/save", { id: OL.id, name: $("#ol-name").value, theme: H.state.active });
    $("#ownlk").close(); await ownFresh(); toast("Look saved");
  } catch (e) { ownSay(e.message); }
}
async function ownDelete() {
  if (!OL.id) return;
  if (Date.now() - OL.sure > 4000) { OL.sure = Date.now(); $("#ol-del").textContent = "Click again to delete"; return; }
  try { await api("look/delete", { id: OL.id }); $("#ownlk").close(); await ownFresh(); toast("Look deleted"); }
  catch (e) { ownSay(e.message); }
}
$("#own-new").addEventListener("click", () => ownOpen(null));
$("#ol-save").addEventListener("click", ownSave);
$("#ol-del").addEventListener("click", ownDelete);
$("#ol-cancel").addEventListener("click", () => $("#ownlk").close());
$("#ol-name").addEventListener("keydown", e => { if (e.key === "Enter") { e.preventDefault(); ownSave(); } });     // the bench fixes for lights that ignore the app
for (const ev of ["dragenter", "dragover"]) $("#updater").addEventListener(ev, e => { e.preventDefault(); $("#up-pick").classList.add("over"); });
$("#updater").addEventListener("dragleave", () => $("#up-pick").classList.remove("over"));
$("#updater").addEventListener("drop", e => { e.preventDefault(); $("#up-pick").classList.remove("over"); upFile(e.dataTransfer.files[0]); });
$("#updater").addEventListener("cancel", e => { if (UP.busy) e.preventDefault(); });
$("#up-cancel").onclick = () => $("#updater").close();
$("#up-go").onclick = upGo;
$("#up-now").onclick = upCheck;
$("#up-look").onclick = () => {
  const on = !$("#up-look").classList.contains("on");
  upLook(on);
  H.state.update.online.look = on;
  api("update/online", { on }).catch(() => {});
};

// ---- the levers ----
$("#sb").oninput = e => setLevel("screen", +e.target.value);
$("#lb").oninput = e => setLevel("light", +e.target.value);
$("#ls").oninput = e => setStyle({ speed: +e.target.value });
$("#fx").onclick = e => {
  const b = e.target.closest("[data-fx]");
  if (b && b.getAttribute("aria-disabled") === "true") return toast(`${b.dataset.name}: ${FX_NO.toLowerCase()}`, true);
  if (b && !b.disabled) setStyle({ effect: b.dataset.fx });
};
$("#power").onclick = () => { const s = H.state.settings; s.lights_on = !s.lights_on; applyLevels(); if (!$("#dvwrap").hidden) renderDevices(); saveSettings({ lights_on: s.lights_on }); };
// What is running now, pressed: the page goes to where that is changed and shows it.
$("#facts").onclick = e => {
  const f = e.target.closest("[data-go]");
  if (!f) return;
  const to = $("#" + f.dataset.go), box = to.closest(".lever, .prow, .fxline") || to;
  panel(true, () => {                                  // it is in the panel: that opens first
    box.scrollIntoView({ block: "nearest", behavior: "smooth" });
    box.classList.remove("flash");
    void box.offsetWidth;                              // the highlight plays again on a second press
    box.classList.add("flash");
    const first = to.matches("input") ? to : $("button.on:not(:disabled)", to) || $("button:not(:disabled)", to);
    if (first) first.focus({ preventScroll: true });
  });
};
$("#rs").onclick = roOpen;
$("#ro-done").onclick = () => $("#rotor").close();
$("#ro-on").onclick = async () => { await turnRotation(); };
$("#adjust").onclick = () => panel(!PANEL.open);
$("#adjust-x").onclick = () => panel(false);
addEventListener("click", e => { if (!e.target.closest || !e.target.closest("#wheel")) dvClose(); });
$("#home").addEventListener("scroll", dvClose, { passive: true });
addEventListener("resize", dvClose);
$("#rotate").onclick = () => turnRotation();
async function turnRotation() {
  const rot = H.state.rotate || (H.state.rotate = { on: false, seconds: 60 });
  // Switched on, the brightness showing becomes the PC's one level (the PC does the same); off, each theme's own counts again.
  if (rot.on === false && H.state.levels) { H.state.levels.screen = H.state.settings.screen_brightness; H.state.levels.light = H.state.settings.light_brightness; }
  rot.on = !rot.on;
  useLevels();
  applyLevels();
  renderLooks();
  if ($("#rotor").open) roRender();
  await act(() => api("rotate", { on: rot.on }));
}
modeButton($("#mode"));

// The ribbon: the mouse wheel moves it sideways, and an arrow shows at each end that has more.
const tray = $("#tray");
const trackbar = $("#trackbar");
function trayEnds() {
  const max = tray.scrollWidth - tray.clientWidth;
  $("#prev").hidden = tray.scrollLeft < 4;
  $("#next").hidden = tray.scrollLeft > max - 4;
  // Under the ribbon: how much of it is in view, and where.
  trackbar.hidden = max < 4;
  if (!trackbar.hidden) { const i = trackbar.firstElementChild; i.style.width = tray.clientWidth / tray.scrollWidth * 100 + "%"; i.style.left = tray.scrollLeft / tray.scrollWidth * 100 + "%"; }
}
const seek = e => {
  const r = trackbar.getBoundingClientRect(), page = trayPage();
  tray.scrollTo({ left: Math.round(((e.clientX - r.left) / r.width * tray.scrollWidth - tray.clientWidth / 2) / page) * page, behavior: "smooth" });
};
trackbar.addEventListener("pointerdown", e => { trackbar.setPointerCapture(e.pointerId); seek(e); });
trackbar.addEventListener("pointermove", e => { if (trackbar.hasPointerCapture(e.pointerId)) seek(e); });
tray.addEventListener("scroll", trayEnds, { passive: true });
tray.addEventListener("wheel", e => { if (e.deltaY && !e.deltaX) { tray.scrollBy({ left: e.deltaY * 1.6 }); e.preventDefault(); } }, { passive: false });
const turn = by => { const page = trayPage(); tray.scrollTo({ left: Math.round(tray.scrollLeft / page + by) * page, behavior: "smooth" }); };
$("#prev").onclick = () => turn(-1);
$("#next").onclick = () => turn(1);
// The arrow keys. In a row of colours, effects or switches they walk along the row. With the ribbon in hand, or
// nothing in hand at all, they move through the themes the way the ribbon lays them out: left and right across,
// and with two rows up and down as well. A control of its own (a lever, a name being typed) keeps its keys.
const KEY_ROWS = "#colors, #fx, #looks, #readouts, #dvpop, #dvpanel .chips, #dvpanel .line, #mk-colors, .edhead";
addEventListener("keydown", e => {
  const k = e.key, at = e.target;
  if (!["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"].includes(k) || e.altKey || e.ctrlKey || e.metaKey || !at.closest) return;
  if (["INPUT", "TEXTAREA"].includes(at.tagName) || at.closest("#wh-disc")) return;
  const row = at.closest(KEY_ROWS);
  if (row) {
    if (k === "ArrowUp" || k === "ArrowDown") return;
    const all = $$("button:not(:disabled)", row).filter(b => b.offsetParent), next = all[all.indexOf(at.closest("button")) + (k === "ArrowRight" ? 1 : -1)];
    if (next && all.includes(at.closest("button"))) { next.focus(); e.preventDefault(); }
    return;
  }
  const held = !!at.closest("#tray");
  if ((!held && at !== document.body && at !== document.documentElement) || $("dialog[open]") || ED.open || DV.open) return;
  const st = H.state, looks = st.looks || [];
  // With no screen the choices are the colour looks, in the order they stand on the page.
  const ids = st.lights_only ? looks.map(x => (x.themes || [x.theme]).includes(st.active) ? st.active : chosen(x)[0]).filter(id => theme(id))
    .concat(ownThemes().map(t => t.id)) : ordered().map(t => t.id);
  const rows = st.lights_only ? 1 : H.rows || 1, n = ids.length, i = ids.indexOf(st.active), col = x => Math.floor(x / rows);
  if (i < 0 || (rows === 1 && (k === "ArrowUp" || k === "ArrowDown"))) return;
  const j = k === "ArrowRight" ? (i + rows < n ? i + rows : col(n - 1) > col(i) ? n - 1 : i) : k === "ArrowLeft" ? i - rows
    : k === "ArrowDown" ? (i % rows < rows - 1 && i + 1 < n ? i + 1 : i) : i % rows ? i - 1 : i;
  if (j < 0 || j === i) return;
  e.preventDefault();
  choose(ids[j]);
  const c = held && $(`#tray .card[data-id="${ids[j]}"]`);
  if (c) c.focus({ preventScroll: true });
});
new ResizeObserver(debounce(() => { if (H.state) { show(); trayEnds(); } }, 200)).observe($(".hero"));
// The window changed size: a taller one gives a wide screen's ribbon its second row, a larger one larger pictures.
function fitRibbon() {
  if (!H.state || H.state.lights_only || ED.open) return;
  const [w, h] = H.state.screen, shape = shapeOf(w, h), [tw, rows] = ribbon(shape, H.state.themes.length);
  if (`${shape}|${tw}|${rows}` !== H.layout) render();
}
const relayout = debounce(fitRibbon, 250);
relayout.now = () => { if (H.state) { fitRibbon(); show(); trayEnds(); } };
addEventListener("resize", relayout);
$("#lights").addEventListener("rigchange", relayout);  // the lights plate grew or shrank with what this PC has
new ResizeObserver(relayout).observe(document.documentElement);

async function poll() {
  // Follow changes made elsewhere: a screen plugged in, a theme added, another window. Not while in the tray.
  if (H.tray) return;
  try {
    const st = await api("state");
    // A change made here a moment ago may not be saved yet: what was read then is older than what is shown.
    if (H.state && Date.now() - (H.touched || 0) < 1500) return;
    if (ED.open) st.active = ED.id;                    // a rotation may have moved the PC on: the editor stays on its theme
    useLevels(st);                                     // the levers show the brightness of the theme the page shows
    const key = JSON.stringify([st.screen, st.themes.map(t => t.id + t.stamp), st.active, st.looks, st.rotate, st.styles, st.lights_only, st.board_modes, st.readouts, st.devices, st.device_styles, st.parts_warning, st.palette, st.weather_ready, st.weather_place, st.weather, (st.lit || {}).stamp, (st.lit || {}).news, ((st.lit || {}).headers || []).map(h => h.device + h.zone), st.own_looks, st.own_look, st.board_only]);
    const first = !H.state;
    if (first || key !== H.size) {
      H.size = key;
      if (!first && st.active !== H.state.active) H.reveal = true;      // the theme changed elsewhere: its picture comes into view
      H.devStale = false;
      H.state = st;
      render();
    } else {
      H.state.update = st.update;
      H.state.levels = st.levels;
      H.state.lit = st.lit;                              // a header's length moves while the wizard has its lights
      // The levers and the lights switch, changed in another window or by the PC: the page shows what is true.
      if (JSON.stringify(st.settings) !== JSON.stringify(H.state.settings)) { H.state.settings = st.settings; applyLevels(); if (!$("#dvwrap").hidden) renderDevices(); }
    }
    upFirst(st.update);
    wxFirst(st.weather);
  } catch (e) { /* the app is closing */ }
}
hydrateIcons();
poll();
setInterval(poll, 5000);
