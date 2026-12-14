// RigTheme: the PC owner's app. Pick a look, set brightness. Nothing else.
"use strict";

const H = { state: null, shown: null, size: "" };
const RAINBOW = "conic-gradient(#ff2a2a, #ffd400, #2bd437, #1ec8ff, #2a3cff, #d42aff, #ff2a2a)";
const DPR = Math.min(2, window.devicePixelRatio || 1);
const live = new LiveView($("#glass"));
const lights = new LightView($("#lights"));
const saveSettings = debounce(body => act(() => api("settings", body)), 120);

function applyLevels() {
  const s = H.state.settings;
  // The preview dims with the sliders so the app shows what the hardware is doing.
  $("#glass").style.filter = `brightness(${(0.3 + 0.7 * s.screen_brightness / 100).toFixed(2)})`;
  lights.dim = s.lights_on ? 0.15 + 0.85 * s.light_brightness / 100 : 0;
  $("#lights").style.opacity = s.lights_on ? 1 : 0.12;
  lights.draw();
  const p = $("#power");
  p.classList.toggle("on", s.lights_on);
  p.setAttribute("aria-checked", String(s.lights_on));
  $("#lb").disabled = !s.lights_on;
  const now = style(H.state.active);
  const ls = $("#ls");
  ls.disabled = !s.lights_on;
  if (+ls.value !== now.speed) { ls.value = now.speed; paintRange(ls); }
  $("#lcsw").style.setProperty("--c", now.color === "rainbow" ? RAINBOW : now.color);
  $("#lc").disabled = !s.lights_on;
  $$("#fx .ib").forEach(b => { const on = b.dataset.fx === now.effect; b.classList.toggle("on", on); b.setAttribute("aria-pressed", String(on)); b.disabled = !s.lights_on; });
  // Some of the board's own effects bring their own colours (a rainbow wave) or run at one speed.
  const m = (H.state.board_modes || []).find(x => "board:" + x.name === now.effect);
  if (m && !m.color) $("#lc").disabled = true;
  if (m && !m.speed) ls.disabled = true;
}

// A board that only runs its own effects: the style buttons are those effects, named as the board names them.
const STOCK_FX = $("#fx").innerHTML;
function boardIcon(name) {
  const n = name.toLowerCase();
  return { static: "strip", breathing: "breath", flashing: "pulse", "double flash": "pulse", random: "sparkle" }[n]
    || (n.startsWith("wave") ? "wave" : /cycle|spectrum|rainbow/.test(n) ? "refresh" : "sparkle");
}
function renderFx() {
  const modes = H.state.board_modes || [], box = $("#fx"), key = modes.map(m => m.name).join("|");
  if (box.dataset.key === key) return;
  box.dataset.key = key;
  box.innerHTML = modes.length ? "" : STOCK_FX;
  for (const m of modes) box.append(el("button", { class: "ib", "data-fx": "board:" + m.name, "data-i": boardIcon(m.name), "data-tip": `${m.name}, for this look`, "aria-label": m.name }));
  hydrateIcons(box);
}

// Every look keeps its own light style. Until the owner picks one, a look shows the style it came with.
function style(id) {
  const st = H.state, own = (st.styles || {})[id] || {}, base = (st.themes.find(x => x.id === id) || {}).light || {};
  return { effect: own.effect || base.effect || "", speed: own.speed ?? base.speed ?? 30, color: own.color || base.color || "#FFFFFF", own };
}
function lightsUrl(t) {
  const own = style(t.id).own;
  return `/api/lights/${t.id}?fans=36&strip=40&v=${t.stamp}&e=${own.effect || ""}&s=${own.speed ?? ""}&c=${encodeURIComponent(own.color || "")}`;
}
const saveStyle = debounce(body => act(() => api("style", body)), 150);
const showLights = debounce(() => { const t = H.state.themes.find(x => x.id === H.state.active); if (t) lights.show(lightsUrl(t)); }, 150);
function setStyle(patch) {
  const id = H.state.active, all = H.state.styles || (H.state.styles = {});
  all[id] = { ...(all[id] || {}), ...patch };
  applyLevels();
  showLights();                              // the preview follows at once; the PC within a second
  saveStyle({ theme: id, ...all[id] });
}

function show() {
  const st = H.state, t = st.themes.find(x => x.id === st.active);
  if (!t) return;
  const [sw, sh] = st.screen;
  fitScreen($("#screen"), $("#fit"), sw, sh, 100);
  const r = $("#glass").getBoundingClientRect();
  const w = Math.max(32, Math.round(r.width * DPR / 2) * 2), h = Math.max(32, Math.round(r.height * DPR / 2) * 2);
  $("#name").textContent = t.name;
  const del = $("#del");                                // only a theme the owner made can be taken away
  del.hidden = !t.custom;
  del.classList.remove("armed");
  del.dataset.tip = "Remove this theme (you made it)";
  setAccent(t.accent);
  if (st.lights_only) live.stop();                    // no screen on this PC: no picture to draw
  else {
    const still = `url(/api/frame/${t.id}?w=${Math.round(96 * sw / Math.max(sw, sh))}&h=${Math.round(96 * sh / Math.max(sw, sh))}&t=2&v=${t.stamp})`;
    $("#ambient").style.backgroundImage = still;
    $("#glass").style.backgroundImage = still;          // something to look at until the live picture arrives
    live.show(`/api/stream/${t.id}?w=${w}&h=${h}&fps=20&v=${t.stamp}`);
  }
  lights.show(lightsUrl(t));
  applyLevels();
  $$("#tray .card").forEach(c => { const on = c.dataset.id === t.id; c.classList.toggle("on", on); c.setAttribute("aria-selected", String(on)); });
  $$("#looks .look").forEach(b => { const on = b.dataset.themes.split(" ").includes(t.id); b.classList.toggle("on", on); b.setAttribute("aria-pressed", String(on)); });
}

function every(seconds) { return seconds % 60 ? `${seconds} seconds` : seconds === 60 ? "minute" : `${seconds / 60} minutes`; }

// The light-colour chooser: the colours the looks use, the RGB cycle, or any colour. Kept per look, like the style.
function renderColors() {
  const st = H.state, pop = $("#lcpop"), now = style(st.active), seen = new Set();
  pop.innerHTML = "";
  for (const k of st.looks || []) {
    const t = st.themes.find(x => x.id === k.theme), c = t && t.light && t.light.color;
    if (!c || seen.has(c)) continue;
    seen.add(c);
    const rainbow = c === "rainbow", label = `${k.name} lights`;
    const b = el("button", { class: "look", "data-tip": label, "aria-label": label,
      style: rainbow ? `--c:${RAINBOW};--ring:var(--ink)` : `--c:${k.color}` });
    b.classList.toggle("on", c === now.color);
    b.onclick = () => { setStyle({ color: c }); pop.hidden = true; };
    pop.append(b);
  }
  const any = el("input", { type: "color", "data-tip": "Any colour", "aria-label": "Any colour", value: /^#/.test(now.color) ? now.color.toLowerCase() : "#ffffff" });
  any.oninput = () => setStyle({ color: any.value.toUpperCase() });
  pop.append(any);
}

// The screens a colour steps through: the ones left in the rotation, or all of them if none is left.
function chosen(k) { const all = k.themes || [k.theme]; return k.rotating && k.rotating.length ? k.rotating : all; }

// Which screens belong to each colour's rotation: one row per colour, press a screen to take it out or put it back.
function renderScreens() {
  const st = H.state, pop = $("#rspop"), [w, h] = st.screen, shape = shapeOf(w, h);
  const pw = shape === "wide" ? 132 : shape === "square" ? 56 : 40;
  pop.style.setProperty("--ar", `${w} / ${h}`);
  pop.style.setProperty("--pw", pw + "px");
  pop.innerHTML = "";
  for (const k of st.looks || []) {
    const row = el("div", { class: "row" }), picks = el("div", { class: "picks" });
    row.append(el("span", { class: "look", "aria-hidden": "true", style: k.color === "rainbow" ? `--c:${RAINBOW}` : `--c:${k.color}` }));
    const name = el("span", { class: "lname" });      // the colour's name, in words: two greens look alike as dots
    name.textContent = k.name;
    row.append(name);
    for (const id of k.themes || [k.theme]) {
      const t = st.themes.find(x => x.id === id), on = (k.rotating || k.themes).includes(id);
      if (!t) continue;
      const b = el("button", { class: "pick" + (on ? "" : " off"), role: "switch", "aria-checked": String(on), "aria-label": t.name,
        "data-tip": `${t.name}: ${on ? "in the rotation" : "left out"}` },
        `<img alt="" src="/api/frame/${t.id}?w=${Math.round(pw * DPR)}&h=${Math.round(pw * DPR * h / w)}&t=2&v=${t.stamp}"><span class="badge">${icon("check")}</span>`);
      b.onclick = async () => {
        k.rotating = (k.themes || [k.theme]).filter(x => x === id ? !on : (k.rotating || k.themes).includes(x));
        renderScreens();
        renderLooks();
        await act(() => api("rotating", { theme: id, on: !on }));
      };
      picks.append(b);
    }
    row.append(picks);
    pop.append(row);
  }
}

function renderLooks() {
  const st = H.state, box = $("#looks");
  box.innerHTML = "";
  for (const k of st.looks || []) {
    const all = k.themes || [k.theme], own = chosen(k), many = own.length > 1 && !st.lights_only;
    const b = el("button", { class: "look", "data-themes": all.join(" "), "data-tip": many ? `${k.name}: ${own.length} screens, press again for the next` : k.name,
      "aria-label": k.name, style: k.color === "rainbow" ? `--c:${RAINBOW};--ring:var(--ink)` : `--c:${k.color}` });
    // With no screen a colour is one look: pressing it again would only swap pictures nobody can see.
    b.onclick = () => { const at = own.indexOf(H.state.active); if (st.lights_only && at >= 0) return; choose(own[at < 0 ? 0 : (at + 1) % own.length]); };
    b.classList.toggle("on", all.includes(st.active));
    b.setAttribute("aria-pressed", String(all.includes(st.active)));
    box.append(b);
  }
  const r = $("#rotate"), rot = st.rotate || { on: false, seconds: 60 };
  r.classList.toggle("on", rot.on);
  r.setAttribute("aria-checked", String(rot.on));
  const names = (st.looks || []).filter(k => !k.rotating || k.rotating.length).map(k => k.name.toLowerCase()).join(", ");
  r.dataset.tip = `Rotate: ${names}, a new one every ${every(rot.seconds)}. It keeps going with this window closed.`;
  r.setAttribute("aria-label", "Rotate the colour looks");
}

function render() {
  const st = H.state, [w, h] = st.screen, shape = shapeOf(w, h);
  document.body.classList.toggle("lightsonly", !!st.lights_only);
  renderFx();
  $("#screen").className = "screen " + shape;
  const tw = shape === "wide" ? 150 : shape === "square" ? 76 : 58;
  const tray = $("#tray");
  tray.style.setProperty("--ar", `${w} / ${h}`);
  tray.style.setProperty("--tw", tw + "px");
  tray.innerHTML = "";
  for (const t of st.lights_only ? [] : st.themes) {
    const c = el("button", { class: "card", "data-id": t.id, role: "option", "data-tip": t.name, "aria-label": t.name },
      `<div class="thumb"><img loading="lazy" alt="" src="/api/frame/${t.id}?w=${Math.round(tw * DPR)}&h=${Math.round(tw * DPR * h / w)}&t=2&v=${t.stamp}"></div>`);
    c.onclick = () => choose(t.id);
    tray.append(c);
  }
  if (!st.themes.length) $("#name").textContent = "No themes installed";
  for (const [id, key] of [["sb", "screen_brightness"], ["lb", "light_brightness"]]) { const i = $("#" + id); i.value = st.settings[key]; paintRange(i); }
  applyLevels();
  renderLooks();
  if (!$("#rspop").hidden) renderScreens();
  show();
  const on = $("#tray .card.on");
  if (on) on.scrollIntoView({ inline: "center", block: "nearest" });
  trayEnds();
}

async function choose(id) {
  if (id === H.state.active) return;
  H.state.active = id;                       // show it at once; the PC follows within a second
  show();
  await act(() => api("active", { id }));
}

// ---- the owner's own theme: one video (or picture), one light colour ----
const MK = { file: null, color: "", busy: false };
const MEDIA = /\.(mp4|webm|mov|mkv|gif|png|jpe?g|webp)$/i, PICTURE = /\.(png|jpe?g|webp)$/i;
function mkColor(color) {
  MK.color = color;
  $$("#mk-colors .look").forEach(b => { const on = b.dataset.color === color; b.classList.toggle("on", on); b.setAttribute("aria-checked", String(on)); });
  const any = $("#mk-colors input"), own = !$("#mk-colors .look.on");
  any.classList.toggle("on", own);
  if (own && /^#/.test(color)) any.value = color.toLowerCase();
}
function mkColors() {
  // Every colour this PC's looks use, the colour cycle, or any colour at all.
  const box = $("#mk-colors");
  box.innerHTML = "";
  for (const c of H.state.palette || []) {
    const b = el("button", { type: "button", class: "look", role: "radio", "data-tip": c.name, "aria-label": c.name,
      style: c.color === "rainbow" ? `--c:${RAINBOW};--ring:var(--ink)` : `--c:${c.color}` });
    b.dataset.color = c.color;
    b.onclick = () => mkColor(c.color);
    box.append(b);
  }
  const any = el("input", { type: "color", "data-tip": "Any colour", "aria-label": "Any colour", value: "#ffffff" });
  any.oninput = () => mkColor(any.value.toUpperCase());
  box.append(any);
  mkColor(style(H.state.active).color || "#FFFFFF");
}
function mkFile(file) {
  if (!file || MK.busy) return;
  const video = H.state.can_make;                      // no video tool on this PC: pictures only
  if (!(video ? MEDIA : PICTURE).test(file.name)) return toast(video ? "That file is not a video or a picture" : "This PC can take a picture, not a video", true);
  if (file.size > 2 * 1024 ** 3) return toast("That file is over 2 GB", true);
  MK.file = file;
  $("#mk-file").textContent = file.name;
  const n = $("#mk-name");
  if (!n.value.trim()) n.value = file.name.replace(/\.[^.]+$/, "").replace(/[_-]+/g, " ").trim().slice(0, 40);
  $("#mk-go").disabled = false;
}
function mkBusy(on, note = "") {
  MK.busy = on;
  $("#mk-busy").hidden = !on;
  $("#mk-note").textContent = note;
  $("#mk-pick").disabled = $("#mk-name").disabled = $("#mk-cancel").disabled = on;
  $("#mk-colors").inert = on;
  $("#mk-go").disabled = on || !MK.file;
}
async function mkGo() {
  if (!MK.file || MK.busy) return;
  mkBusy(true, "Sending it over...");
  try {
    const q = new URLSearchParams({ name: $("#mk-name").value.trim(), file: MK.file.name, color: MK.color });
    const r = await fetch("/api/theme/make?" + q, { method: "POST", headers: { "X-RigTheme-UI": TOKEN }, body: MK.file });
    const d = await r.json().catch(() => ({ errors: ["the file did not arrive"] }));
    if (!r.ok || d.ok === false) throw new Error((d.errors || ["the file did not arrive"]).join("; "));
    mkBusy(true, "Getting it ready for your screen...");
    let job;
    do { await new Promise(done => setTimeout(done, 600)); job = await api("job/" + d.job); } while (job.state === "running");
    if (job.state !== "done") throw new Error(job.log || "that did not work");
    await poll();                                      // the new theme joins the row
    mkBusy(false);
    $("#maker").close();
    await choose(job.result.id);                       // and goes on the screen and lights
    const c = $(`#tray .card[data-id="${job.result.id}"]`);
    if (c) c.scrollIntoView({ inline: "center", block: "nearest", behavior: "smooth" });
    toast("Your theme is on");
  } catch (e) { mkBusy(false); toast(e.message, true); }
}
$("#new").onclick = () => {
  const video = H.state.can_make;
  MK.file = null;
  $("#mk-file").textContent = video ? "Choose a video" : "Choose a picture";
  $("#mk-pick").dataset.tip = video ? "MP4, MOV, WebM or GIF, or a picture. A video loops on your screen; over a minute, its first minute is used."
    : "PNG, JPG or WebP";
  $("#mk-name").value = "";
  mkBusy(false);
  mkColors();
  $("#maker").showModal();
};
$("#mk-pick").onclick = () => {
  const f = el("input", { type: "file", accept: H.state.can_make ? ".mp4,.webm,.mov,.mkv,.gif,.png,.jpg,.jpeg,.webp" : ".png,.jpg,.jpeg,.webp" });
  f.onchange = () => mkFile(f.files[0]);
  f.click();
};
for (const ev of ["dragenter", "dragover"]) $("#maker").addEventListener(ev, e => { e.preventDefault(); $("#mk-pick").classList.add("over"); });
$("#maker").addEventListener("dragleave", () => $("#mk-pick").classList.remove("over"));
$("#maker").addEventListener("drop", e => { e.preventDefault(); $("#mk-pick").classList.remove("over"); mkFile(e.dataTransfer.files[0]); });
$("#maker").addEventListener("cancel", e => { if (MK.busy) e.preventDefault(); });      // Esc waits for a theme being made
$("#mk-cancel").onclick = () => $("#maker").close();
$("#mk-go").onclick = mkGo;
$("#mk-name").addEventListener("keydown", e => { if (e.key === "Enter") { e.preventDefault(); mkGo(); } });
// Removing it takes two presses; the theme goes to the PC's RigTheme trash folder, not straight to nothing.
let delTimer;
$("#del").onclick = async () => {
  const del = $("#del"), id = H.state.active, t = H.state.themes.find(x => x.id === id);
  if (!t || !t.custom) return;
  if (!del.classList.contains("armed")) {
    del.classList.add("armed");
    del.dataset.tip = "Press again to remove it";
    clearTimeout(delTimer);
    delTimer = setTimeout(() => { del.classList.remove("armed"); del.dataset.tip = "Remove this theme (you made it)"; }, 3500);
    return;
  }
  clearTimeout(delTimer);
  const ids = H.state.themes.map(x => x.id), at = ids.indexOf(id), other = ids[at + 1] || ids[at - 1];
  if (!other) return toast("This is the only theme on this PC", true);
  await choose(other);                                 // a theme in use cannot be removed: move off it first
  if (await act(() => api("theme/remove", { id }), "Theme removed")) await poll();
};

// ---- change a theme: its name, its video or picture and where that sits, the two readout colours ----
// Every change is drawn at once from the real renderer, and nothing is kept until Save.
const ED = { id: null, change: {}, busy: false };
function edNote(text = "") { $("#ed-note").textContent = text; }
const edPreview = debounce(async () => {
  try {
    const rev = (await api("theme/edit", { id: ED.id, change: ED.change, preview: true })).rev;
    const [w, h] = H.state.screen, k = Math.min(420 / w, 210 / h) * DPR;
    $("#ed-img").src = `/api/frame/~draft?w=${Math.round(w * k)}&h=${Math.round(h * k)}&t=2&rev=${rev}`;
    edNote();
  } catch (e) { edNote(e.message); }
}, 120);
function edSet(patch) { Object.assign(ED.change, patch); edPreview(); }
function edPlace(on, focus = [0.5, 0.5], zoom = 1) {
  $("#ed-place").hidden = !on;
  for (const [id, v] of [["ed-x", focus[0] * 100], ["ed-y", focus[1] * 100], ["ed-z", zoom * 100]]) { const i = $("#" + id); i.value = Math.round(v); paintRange(i); }
}
function edMatch(on) {
  const b = $("#ed-match");
  b.classList.toggle("on", on);
  b.setAttribute("aria-checked", String(on));
  $("#ed-text").disabled = $("#ed-dials").disabled = on;      // matched to the lights: there is no colour to pick
}
function edBusy(on, note = "") {
  ED.busy = on;
  $("#ed-busy").hidden = !on;
  edNote(note);
  for (const id of ["ed-pick", "ed-name", "ed-cancel", "ed-save", "ed-restore"]) $("#" + id).disabled = on;
}
$("#edit").onclick = () => {
  const t = H.state.themes.find(x => x.id === H.state.active);
  if (!t) return;
  const [w, h] = H.state.screen, e = t.edit;
  ED.id = t.id; ED.change = {};
  $("#ed-img").removeAttribute("src");
  $("#ed-img").style.setProperty("--ar", `${w} / ${h}`);
  $("#ed-name").value = t.name;
  $("#ed-file").textContent = "";
  $("#ed-pick").dataset.tip = H.state.can_make ? "Use your own video or picture on this theme" : "Use your own picture on this theme";
  edPlace(e.media, e.focus, e.zoom);
  $("#ed-cols").hidden = !e.text;                       // readouts placed by hand have no two colours to change
  if (e.text) { $("#ed-text").value = e.text.toLowerCase(); $("#ed-dials").value = (e.dials || e.text).toLowerCase(); edMatch(e.match); }
  $("#ed-restore").hidden = !t.edited;
  edBusy(false);
  edPreview();
  $("#editor").showModal();
};
$("#ed-name").oninput = e => edSet({ name: e.target.value });
$("#ed-x").oninput = $("#ed-y").oninput = () => edSet({ focus: [$("#ed-x").value / 100, $("#ed-y").value / 100] });
$("#ed-z").oninput = e => edSet({ zoom: e.target.value / 100 });
$("#ed-match").onclick = () => { const on = !$("#ed-match").classList.contains("on"); edMatch(on); edSet({ match: on }); };
$("#ed-text").oninput = e => edSet({ text: e.target.value.toUpperCase() });
$("#ed-dials").oninput = e => edSet({ dials: e.target.value.toUpperCase() });
async function edFile(file) {
  if (!file || ED.busy) return;
  const video = H.state.can_make;
  if (!(video ? MEDIA : PICTURE).test(file.name)) return toast(video ? "That file is not a video or a picture" : "This PC can take a picture, not a video", true);
  if (file.size > 2 * 1024 ** 3) return toast("That file is over 2 GB", true);
  edBusy(true, "Getting it ready for your screen...");
  try {
    const q = new URLSearchParams({ id: ED.id, file: file.name });
    const r = await fetch("/api/theme/media?" + q, { method: "POST", headers: { "X-RigTheme-UI": TOKEN }, body: file });
    const d = await r.json().catch(() => ({ errors: ["the file did not arrive"] }));
    if (!r.ok || d.ok === false) throw new Error((d.errors || ["the file did not arrive"]).join("; "));
    let job;
    do { await new Promise(done => setTimeout(done, 600)); job = await api("job/" + d.job); } while (job.state === "running");
    if (job.state !== "done") throw new Error(job.log || "that did not work");
    edBusy(false);
    $("#ed-file").textContent = file.name;
    edPlace(true);                                       // a new picture starts in the middle, not zoomed
    edSet({ background: job.result.background, focus: [0.5, 0.5], zoom: 1 });
  } catch (e) { edBusy(false); toast(e.message, true); }
}
$("#ed-pick").onclick = () => {
  const f = el("input", { type: "file", accept: H.state.can_make ? ".mp4,.webm,.mov,.mkv,.gif,.png,.jpg,.jpeg,.webp" : ".png,.jpg,.jpeg,.webp" });
  f.onchange = () => edFile(f.files[0]);
  f.click();
};
for (const ev of ["dragenter", "dragover"]) $("#editor").addEventListener(ev, e => e.preventDefault());
$("#editor").addEventListener("drop", e => { e.preventDefault(); edFile(e.dataTransfer.files[0]); });
$("#editor").addEventListener("cancel", e => { if (ED.busy) e.preventDefault(); });
$("#ed-cancel").onclick = () => $("#editor").close();
async function edSave() {
  if (ED.busy) return;
  if (!await act(() => api("theme/edit", { id: ED.id, change: ED.change }), "Saved")) return;
  $("#editor").close();
  await poll();                                        // the row, the name and the big picture redraw
}
$("#ed-save").onclick = edSave;
$("#ed-name").addEventListener("keydown", e => { if (e.key === "Enter") { e.preventDefault(); edSave(); } });
$("#ed-restore").onclick = async () => {
  if (!await act(() => api("theme/restore", { id: ED.id }), "Back to the original")) return;
  $("#editor").close();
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
  $("#up-file").textContent = name || "Choose the update file";
  if (info) {
    $("#up-ver").textContent = `RigTheme ${info.version}` + (info.made ? `, made ${info.made}` : "");
    $("#up-notes").textContent = info.notes || (info.parts ? `Brings: ${info.parts.join(", ").replace("app", "the program")}` : "");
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
  if (job.state !== "done") throw new Error(job.log || "that did not work");
  return job.result;
}
async function upCheck() {
  // Ask the builder's website now. What it names is shown; nothing is fetched until Install.
  if (UP.busy) return;
  upShow(null);
  upBusy(true, "Asking your builder's website...");
  try {
    const found = (await upJob("update/look")).available;
    upBusy(false);
    if (found) upShow(found, "From your builder's website", true);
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
  if (!/\.rtupdate$/i.test(file.name)) return toast("That is not a RigTheme update file", true);
  upShow(null);
  upBusy(true, "Checking it...");
  try {
    const r = await fetch("/api/update/file", { method: "POST", headers: { "X-RigTheme-UI": TOKEN }, body: file });
    const d = await r.json().catch(() => ({ errors: ["the file did not arrive"] }));
    if (!r.ok || d.ok === false) throw new Error((d.errors || ["the file did not arrive"]).join("; "));
    let job;
    do { await wait(500); job = await api("job/" + d.job); } while (job.state === "running");
    if (job.state !== "done") throw new Error(job.log || "that did not work");
    upBusy(false);
    upShow(job.result, file.name);
  } catch (e) { upBusy(false); upShow(null); upNote(e.message.replace(/^./, c => c.toUpperCase())); }
}
function upDone(last) {
  upBusy(false);
  upShow(null);
  upNote(last.ok ? `Installed: RigTheme ${last.version}.` : `Not installed: ${last.error}.`);
  toast(last.ok ? "RigTheme is updated" : "The update was not installed", !last.ok);
  if (last.ok) $("#upd").classList.remove("has");
  api("update/seen", {}).catch(() => {});
}
async function upGo() {
  if (UP.busy) return;
  const before = (H.state.update.last || {}).when || "";
  if (UP.online) {                                     // fetch it first; it is then checked like a file you chose
    upBusy(true, "Fetching the update...");
    try { await upJob("update/fetch"); UP.online = false; }
    catch (e) { upBusy(false); return upNote(e.message.replace(/^./, c => c.toUpperCase())); }
  }
  upBusy(true, "Installing. RigTheme closes and opens again by itself.");
  try {
    const how = (await api("update/install", {})).how;
    if (how === "asked") upNote("Windows is asking for permission: press Yes. RigTheme then closes and opens again by itself.");
  } catch (e) { upBusy(false); return upNote(e.message.replace(/^./, c => c.toUpperCase())); }
  for (let i = 0; i < 240; i++) {                      // normally this window is closed long before the answer
    await wait(1500);
    let st;
    try { st = await api("state"); } catch (e) { return; }      // the app is on its way out: it reopens by itself
    const last = st.update.last;
    if (last && (last.when || "") !== before) { H.state.update = st.update; return upDone(last); }
  }
  upBusy(false);
  upNote("This is taking longer than it should. Close RigTheme and open it again.");
}
function upFirst(u) {
  // Once, when the app opens: how the last update went, and the file the app was opened with.
  if (!u || UP.told) return;
  UP.told = true;
  const found = (u.online || {}).on && u.online.available;
  $("#upd").hidden = !u.can;
  $("#upd").classList.toggle("has", !!found);
  $("#upd").dataset.tip = (found ? `RigTheme ${found.version} is ready to install. ` : "Install an update from your builder. ") + `This is RigTheme ${u.version}.`;
  if (found && !(u.last && u.last.new)) toast(`An update is ready: RigTheme ${found.version}`);
  if (u.last && u.last.new) {
    toast(u.last.ok ? `RigTheme is updated to ${u.last.version}` : `The update was not installed: ${u.last.error}`, !u.last.ok);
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

$("#sb").oninput = e => { H.state.settings.screen_brightness = +e.target.value; applyLevels(); saveSettings({ screen_brightness: +e.target.value }); };
$("#lb").oninput = e => { H.state.settings.light_brightness = +e.target.value; applyLevels(); saveSettings({ light_brightness: +e.target.value }); };
$("#ls").oninput = e => setStyle({ speed: +e.target.value });
$("#fx").onclick = e => { const b = e.target.closest("[data-fx]"); if (b && !b.disabled) setStyle({ effect: b.dataset.fx }); };
$("#lc").onclick = e => { const pop = $("#lcpop"); if (pop.hidden) renderColors(); pop.hidden = !pop.hidden; $("#rdpop").hidden = true; e.stopPropagation(); };
$("#lcpop").onclick = e => e.stopPropagation();
$("#rs").onclick = e => { const pop = $("#rspop"); if (pop.hidden) renderScreens(); pop.hidden = !pop.hidden; $("#lcpop").hidden = $("#rdpop").hidden = true; e.stopPropagation(); };
$("#rspop").onclick = e => e.stopPropagation();
addEventListener("click", () => { $("#lcpop").hidden = true; $("#rspop").hidden = true; $("#rdpop").hidden = true; });

// ---- what the screen shows: time, weather, the GPU dial, the CPU dial. One choice for the PC, on every theme. ----
const READOUTS = [["time", "clock", "Time", "The clock and the date"], ["weather", "cloud", "Weather", "Today's weather"],
  ["gpu", "speed", "GPU", "The graphics card's dial, with temperature, memory and power"], ["cpu", "chip", "CPU", "The processor's dial"]];
function renderReadouts() {
  const pop = $("#rdpop"), rd = H.state.readouts;
  pop.innerHTML = "";
  for (const [key, ic, name, tip] of READOUTS) {
    const on = rd.shown.includes(key);
    const b = el("button", { class: "chip" + (on ? " on" : ""), "data-i": ic, "data-tip": tip, role: "switch", "aria-checked": String(on) }, name);
    b.onclick = () => setReadouts(READOUTS.map(r => r[0]).filter(k => (k === key) !== rd.shown.includes(k)));
    pop.append(b);
  }
  if (rd.own) pop.append(el("button", { class: "ib", "data-i": "rotate", "data-tip": "Back to what each theme shows by itself", onclick: () => setReadouts(null) }));
}
async function setReadouts(shown) {
  if (!await act(() => api("readouts", { shown }))) return;
  await poll();                                        // every picture changed: the preview and the row redraw
  renderReadouts();
}
$("#rd").onclick = e => { const pop = $("#rdpop"); if (pop.hidden) renderReadouts(); pop.hidden = !pop.hidden; $("#lcpop").hidden = $("#rspop").hidden = true; e.stopPropagation(); };
$("#rdpop").onclick = e => e.stopPropagation();

// The tray: the mouse wheel moves it sideways, and an arrow shows at each end that has more.
const tray = $("#tray");
function trayEnds() {
  const max = tray.scrollWidth - tray.clientWidth;
  $("#prev").hidden = tray.scrollLeft < 4;
  $("#next").hidden = tray.scrollLeft > max - 4;
}
tray.addEventListener("scroll", trayEnds, { passive: true });
tray.addEventListener("wheel", e => { if (e.deltaY && !e.deltaX) { tray.scrollBy({ left: e.deltaY * 1.6 }); e.preventDefault(); } }, { passive: false });
$("#prev").onclick = () => tray.scrollBy({ left: -tray.clientWidth * 0.8, behavior: "smooth" });
$("#next").onclick = () => tray.scrollBy({ left: tray.clientWidth * 0.8, behavior: "smooth" });
$("#rotate").onclick = async () => {
  const rot = H.state.rotate || (H.state.rotate = { on: false, seconds: 60 });
  rot.on = !rot.on;
  renderLooks();
  await act(() => api("rotate", { on: rot.on }));
};
$("#power").onclick = () => { const s = H.state.settings; s.lights_on = !s.lights_on; applyLevels(); saveSettings({ lights_on: s.lights_on }); };
addEventListener("keydown", e => {
  if (e.target.tagName === "INPUT" || !["ArrowLeft", "ArrowRight"].includes(e.key) || $("dialog[open]")) return;
  const ids = H.state.themes.map(t => t.id), i = ids.indexOf(H.state.active) + (e.key === "ArrowRight" ? 1 : -1);
  if (ids[i]) { choose(ids[i]); const c = $(`#tray .card[data-id="${ids[i]}"]`); if (c) c.scrollIntoView({ inline: "center", block: "nearest", behavior: "smooth" }); }
});
new ResizeObserver(debounce(() => { if (H.state) { show(); trayEnds(); } }, 250)).observe($(".hero"));

async function poll() {
  // Follow changes made elsewhere: a screen plugged in, a theme added, another window.
  try {
    const st = await api("state");
    const key = JSON.stringify([st.screen, st.themes.map(t => t.id + t.stamp), st.active, st.looks, st.rotate, st.styles, st.lights_only, st.board_modes, st.readouts]);
    const first = !H.state;
    if (first || key !== H.size) { H.size = key; if (!first) st.settings = H.state.settings; H.state = st; render(); }
    else H.state.update = st.update;
    upFirst(st.update);
  } catch (e) { /* the app is closing */ }
}
hydrateIcons();
poll();
setInterval(poll, 5000);
