"use strict";
/* Traslado's interface: five screens (setup, library, processing, review, export) drawn with plain DOM calls.
   All data comes from the local server in the same process; nothing is loaded from the network. */
const T = window.TRASLADO_TOKEN;
const S = { app: null, cleanup: null, filter: "all", search: "" };
const root = document.getElementById("app");

// ---------------------------------------------------------------------------------------------- helpers
const BOOL = ["checked", "disabled", "selected", "hidden", "open"];
function listen(e, type) {
  /* one listener per event type, which calls whatever handler the element holds now */
  (e.__ev = e.__ev || {})[type] = true;
  const capture = type.endsWith("capture");                // "clickcapture": hear the click before the element's children do
  e.addEventListener(capture ? type.slice(0, -7) : type, ev => { const f = e.__on && e.__on[type]; if (f) return f.call(e, ev); }, capture);
}
function svgEl(tag, attrs, ...kids) {
  /* like h(), for the elements of a drawing */
  const e = document.createElementNS("http://www.w3.org/2000/svg", tag);
  e.__on = {}; e.__props = {};
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === false || v == null) continue;
    if (k.startsWith("on")) { e.__on[k.slice(2)] = v; listen(e, k.slice(2)); } else e.setAttribute(k, v);
  }
  for (const kid of kids.flat(Infinity)) if (kid) e.append(kid);
  return e;
}
function pageRuns(list) {
  /* [1, 2, 3, 7, 9, 10] -> "1–3, 7, 9–10" */
  const out = []; let a = null, b = null;
  for (const k of [...list].sort((x, y) => x - y)) { if (b != null && k === b + 1) { b = k; continue; } if (a != null) out.push(a === b ? `${a}` : `${a}–${b}`); a = b = k; }
  if (a != null) out.push(a === b ? `${a}` : `${a}–${b}`);
  return out.join(", ");
}
/* A text box marked data-fit is always tall enough for all of its hint text (and for what is typed in it, up to a
   limit): the text is laid out in a hidden copy of the box's width and type, and the box given that height. */
function fitAreas() {
  const boxes = document.querySelectorAll("textarea[data-fit]");
  if (!boxes.length) return;
  let m = document.getElementById("fitmirror");
  if (!m) { m = document.createElement("div"); m.id = "fitmirror"; m.setAttribute("aria-hidden", "true");
    m.style.cssText = "position:absolute;left:-9999px;top:0;visibility:hidden;white-space:pre-wrap;overflow-wrap:break-word;pointer-events:none"; document.body.append(m); }
  boxes.forEach(t => { if (!t.clientWidth) return;
    const c = getComputedStyle(t);
    for (const k of ["fontFamily", "fontSize", "fontWeight", "lineHeight", "letterSpacing", "paddingTop", "paddingRight", "paddingBottom", "paddingLeft", "borderTopWidth", "borderRightWidth", "borderBottomWidth", "borderLeftWidth", "boxSizing"]) m.style[k] = c[k];
    m.style.width = t.getBoundingClientRect().width + "px";
    const tall = text => { m.textContent = text + "\u200b"; return m.getBoundingClientRect().height; };
    const need = Math.ceil(Math.max(tall(t.placeholder || ""), Math.min(tall(t.value || ""), 240))) + 4;
    if (Math.abs((parseFloat(t.style.minHeight) || 0) - need) > 1) t.style.minHeight = need + "px"; });
}
/* The page of notes in Transcription controls is as tall as lets the page's row of actions under it end a comfortable
   margin above the bottom of the panel (never shorter than a few lines). */
function fitSheet() {
  const sh = document.querySelector(".nbsheet"), row = document.querySelector(".tcbox .airow.big"), sc = sh && sh.closest(".cfgpanel");
  if (!sh || !row || !sc || !sc.clientHeight) return;
  const end = row.getBoundingClientRect().bottom - sc.getBoundingClientRect().top + sc.scrollTop;
  const want = Math.round(Math.max(120, Math.min(900, sh.offsetHeight + sc.clientHeight - 22 - end)));
  if (Math.abs(want - (window.__sheetH || 0)) > 1 || Math.abs(sh.offsetHeight - want) > 1) { window.__sheetH = want; sh.style.height = want + "px"; }
}
if (!window.__fitWatch) { window.__fitWatch = true;
  let due = false; const soon = () => { if (!due) { due = true; requestAnimationFrame(() => { due = false; fitAreas(); fitSheet(); fitCaps(); fitRings(); }); } };
  new MutationObserver(soon).observe(document.documentElement, { childList: true, subtree: true, attributes: true, attributeFilter: ["style", "class"] });
  window.addEventListener("resize", soon); document.addEventListener("input", soon, true); }

function h(tag, attrs, ...kids) {
  const e = document.createElement(tag);
  e.__on = {}; e.__props = {};
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === false || v == null) continue;
    if (k.startsWith("on")) { e.__on[k.slice(2)] = v; listen(e, k.slice(2)); }
    else if (k === "class") e.className = v;
    else if (k === "style") e.setAttribute("style", v);
    else if (k === "value") { e.value = v; e.__props.value = String(v); }
    else if (BOOL.includes(k)) { e[k] = !!v; e.__props[k] = !!v; }
    else e.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat(Infinity)) {
    if (kid == null || kid === false) continue;
    e.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  }
  return e;
}
const svg = (path, size = 16) => {
  const s = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  s.setAttribute("viewBox", "0 0 16 16"); s.setAttribute("width", size); s.setAttribute("height", size);
  s.setAttribute("fill", "none"); s.setAttribute("stroke", "currentColor"); s.setAttribute("stroke-width", "1.5");
  s.setAttribute("stroke-linecap", "round"); s.setAttribute("stroke-linejoin", "round"); s.setAttribute("aria-hidden", "true");
  const p = document.createElementNS("http://www.w3.org/2000/svg", "path"); p.setAttribute("d", path); s.append(p);
  return s;
};
const ICON = { back: "M10 3 5 8l5 5", ok: "M3 8.5l3.2 3.2L13 4.5", bad: "M4 4l8 8M12 4l-8 8", up: "M8 11V3M4.5 6.5 8 3l3.5 3.5M2.5 11v2h11v-2" };

async function api(method, path, body) {
  const opt = { method, headers: { "X-Traslado-Token": T } };
  if (body instanceof FormData) opt.body = body;
  else if (body !== undefined) { opt.headers["Content-Type"] = "application/json"; opt.body = JSON.stringify(body); }
  const r = await fetch(path, opt);
  if ((r.headers.get("content-type") || "").includes("application/json")) {
    const j = await r.json();
    if (!r.ok) throw new Error(j.error || "The request failed.");
    return j;
  }
  if (!r.ok) throw new Error("The request failed (" + r.status + ").");
  return r;
}
const coverUrl = d => `/api/docs/${d.id}/cover?t=${encodeURIComponent(T)}&v=${(d.cover && d.cover.v) || 0}`;
/* A page's picture can be turned (by hand, or upright when it is first transcribed): its address carries how far,
   so the window fetches the turned picture instead of showing the one it already has. */
const IMGV = {};
const img = (id, n, thumb) => `/api/docs/${id}/pages/${n}/image?t=${encodeURIComponent(T)}${thumb ? "&thumb=1" : ""}${IMGV[id + ":" + n] ? "&v=" + IMGV[id + ":" + n] : ""}`;
// a page's picture is fetched again whenever it was turned (its counter "img" goes up with every turn)
function noteTurns(doc) { for (const p of doc.pages || []) if (p.img) IMGV[doc.id + ":" + p.n] = String(p.img); }
const plural = (n, one, many) => `${n} ${n === 1 ? one : (many || one + "s")}`;

let toastTimer = null;
function toast(text, action) {
  const t = document.getElementById("toast");
  t.replaceChildren(text, action ? h("button", { onclick: action.run }, action.label) : "");
  t.className = "show";
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { t.className = ""; }, action ? 9000 : 4000);
}
/* Redrawing. A screen is described again in full on every change, but the page is not rebuilt from it: the new
   description is compared with what is on screen and only the differences are applied (morph). Elements that
   stay keep their scroll position, focus, typed text and loaded images, so nothing jumps or flashes when a
   screen updates itself. A different screen (S.fresh, set on navigation) is put in whole. */
function alike(a, b) {
  if (a.nodeType !== b.nodeType) return false;
  if (a.nodeType !== 1) return true;
  return a.tagName === b.tagName && a.id === b.id && (a.getAttribute("data-k") || "") === (b.getAttribute("data-k") || "")
    && (a.classList[0] || "") === (b.classList[0] || "") && (a.getAttribute("type") || "") === (b.getAttribute("type") || "");
}
function morph(o, n) {
  if (o.nodeType !== 1) { if (o.data !== n.data) o.data = n.data; return; }
  for (const a of [...o.attributes]) if (!n.hasAttribute(a.name)) o.removeAttribute(a.name);
  for (const a of [...n.attributes]) if (o.getAttribute(a.name) !== a.value) o.setAttribute(a.name, a.value);
  if (n.__on) { o.__on = n.__on; for (const t of Object.keys(n.__on)) if (!(o.__ev && o.__ev[t])) listen(o, t); }
  const was = o.__props || {}, now = n.__props || {};
  for (const k of BOOL) if (k in now || k in was) { const v = !!now[k]; if (o[k] !== v) o[k] = v; }
  if ("value" in now) {
    // text being typed is left alone unless the program itself now says something different
    const typing = document.activeElement === o;
    if (o.value !== now.value && (!typing || now.value !== was.value)) o.value = now.value;
  }
  o.__props = now;
  if (o.tagName === "TEXTAREA") { if (document.activeElement !== o && !("value" in now) && o.value !== n.value) o.value = n.value; return; }
  if (document.activeElement === o && o.isContentEditable) return;      // being typed in: its text is the user's until they leave it
  morphKids(o, n);
}
function morphKids(o, n) {
  let cur = o.firstChild;
  for (const kid of [...n.childNodes]) {
    if (kid.__persist) { if (cur !== kid) o.insertBefore(kid, cur); else cur = cur.nextSibling; continue; }   // an element kept across redraws
    while (cur && cur.__persist) cur = cur.nextSibling;
    if (!cur) { o.append(kid); continue; }
    if (alike(cur, kid)) { morph(cur, kid); cur = cur.nextSibling; continue; }
    const after = cur.nextSibling, nextNew = kid.nextSibling;
    if (after && !after.__persist && alike(after, kid) && !(nextNew && alike(cur, nextNew))) { cur.remove(); morph(after, kid); cur = after.nextSibling; }   // one went
    else if (nextNew && alike(cur, nextNew)) o.insertBefore(kid, cur);                                                              // one came
    else { const next = cur.nextSibling; cur.replaceWith(kid); cur = next; }
  }
  while (cur) { const next = cur.nextSibling; if (!cur.__persist || !n.contains(cur)) cur.remove(); cur = next; }
}
/* How work in progress is marked (the ring round a page, a section, the scan): its style, colour, speed and weight are
   the user's (Settings), kept on the root element as an attribute and variables the style sheet draws from. */
const ANIM_BASE = { beads: 0.5, dashes: 0.6, comet: 2.2, glow: 1.3, still: 1 };
const ANIM_NAMES = { beads: ["Beads", "Small dots travel round a thin line"], dashes: ["Dashes", "A dashed line marches round"], comet: ["Comet", "One bright streak circles the edge"], glow: ["Glow", "A ring that breathes in and out"], still: ["Still", "A plain ring, no movement"] };
/* The moving styles are drawn as a picture: a rounded rectangle whose stroke is dotted or dashed and slides along its
   own length, so the marks follow the corners and never pile up there (strips of dots along four straight sides did).
   The picture is made here in the chosen colour, weight and speed, once for each corner radius the app's boxes have,
   and handed to the style sheet as variables (--an-img-4 ... for the app's setting, --an-s-<style> for the samples). */
const ANIM_RADII = [4, 8, 9, 11, 14];
function animImage(style, color, k, t, r, n) {
  const still = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const d = +(3 * k).toFixed(2), h = Math.ceil((d + 2) / 2) + 0.5, rr = Math.max(1, r);
  const geo = `rect{fill:none;x:${h}px;y:${h}px;width:calc(100% - ${2 * h}px);height:calc(100% - ${2 * h}px);rx:${rr}px;ry:${rr}px}`;
  const move = (len, name) => still ? "" : `.m{animation:${name} ${t}s linear infinite}@keyframes ${name}{to{stroke-dashoffset:-${len}}}`;
  let body = "", css = "";
  /* (n: how many marks go round this box. The outline is told it is n x 12 long, so the marks divide it exactly:
     where it begins and ends is then no different from anywhere else, and nothing jumps or runs backwards there.) */
  const pl = n ? ` pathLength='${n * 12}'` : "";
  if (style === "beads") { css = move(12, "b");
    body = `<rect class='m'${pl} stroke='white' stroke-width='${d + 2}' stroke-linecap='round' stroke-dasharray='0.01 11.99'/><rect class='m'${pl} stroke='${color}' stroke-width='${d}' stroke-linecap='round' stroke-dasharray='0.01 11.99'/>`; }
  else if (style === "dashes") { css = move(12, "b");
    body = `<rect class='m'${pl} stroke='${color}' stroke-width='${+(1.8 * k).toFixed(2)}' stroke-dasharray='7 5'/>`; }
  else if (style === "comet") { css = move(100, "c"); const w = +(2.4 * k).toFixed(2);
    body = [[34, 0.18, 0], [22, 0.4, -12], [10, 1, -24]].map(([len, op, off]) => `<g transform='translate(0 0)'><rect class='m' pathLength='100' stroke='${color}' stroke-opacity='${op}' stroke-width='${w}' stroke-linecap='round' stroke-dasharray='${len} ${100 - len}' style='animation-delay:${(off / 100 * t).toFixed(3)}s'/></g>`).join(""); }
  else body = `<rect stroke='${color}' stroke-width='${+(1.8 * k).toFixed(2)}'/>`;      // glow, still: the plain ring (the glow is breathed on it by the style sheet)
  const svgText = `<svg xmlns='http://www.w3.org/2000/svg' width='100%' height='100%'><style>${geo}${css}</style>${body}</svg>`;
  return `url("data:image/svg+xml,${encodeURIComponent(svgText)}")`;
}
function applyAnim(a) {
  a = a || {}; const el = document.documentElement, style = ANIM_BASE[a.style] ? a.style : "glow", sp = Math.max(0.25, Math.min(4, +a.speed || 0.5));
  const k = { thin: 0.7, medium: 1, bold: 1.5 }[a.weight] || 1, color = /^#[0-9a-f]{6}$/i.test(a.color || "") ? a.color : "#7C3AED", sig = [style, color, sp, k].join("|");
  if (el.__anim === sig) return; el.__anim = sig;
  const t = +(ANIM_BASE[style] / sp).toFixed(3);
  window.__an = { style, color, k, sp, cache: new Map() };
  el.setAttribute("data-anim", style);
  el.style.setProperty("--an-c", color); el.style.setProperty("--an-t", t + "s"); el.style.setProperty("--an-k", String(k));
  el.style.setProperty("--an-o", (Math.ceil((3 * k + 2) / 2)) + "px");      // how far in from its edge the ring's line is drawn (animImage)
  ANIM_RADII.forEach(r => el.style.setProperty("--an-img-" + r, animImage(style, color, k, t, r)));
  Object.keys(ANIM_BASE).forEach(st => el.style.setProperty("--an-s-" + st, animImage(st, color, k, +(ANIM_BASE[st] / sp).toFixed(3), 4)));
}
/* Each box that wears the ring gets the picture made for its own size and corners (after every drawing, before it is
   shown): the number of marks is its outline's length over 12, so they are about 12px apart on any box and meet exactly. */
function fitRings() {
  const an = window.__an; if (!an) return;
  const todo = [];
  document.querySelectorAll(".orbit").forEach(el => {
    const cs = getComputedStyle(el, "::after"), w = parseFloat(cs.width), h = parseFloat(cs.height); if (!(w > 8 && h > 8)) return;
    const style = el.getAttribute("data-anim") || an.style, r = Math.max(1, Math.min(parseFloat(cs.borderTopLeftRadius) || 4, w / 2 - 4, h / 2 - 4));
    const d = 3 * an.k, hh = Math.ceil((d + 2) / 2) + 0.5, len = 2 * (w - 2 * hh + h - 2 * hh) - 8 * r + 2 * Math.PI * r;
    const n = style === "beads" || style === "dashes" ? Math.max(4, Math.round(len / 12)) : 0, key = [style, Math.round(r), n].join("|");
    let url = an.cache.get(key); if (!url) { url = animImage(style, an.color, an.k, +(ANIM_BASE[style] / an.sp).toFixed(3), Math.round(r), n); an.cache.set(key, url); }
    if (el.__ring !== url || !el.style.getPropertyValue("--an-el")) todo.push([el, url]);
  });
  for (const [el, url] of todo) { el.__ring = url; el.style.setProperty("--an-el", url); }
}
/* A button whose wording changes when it asks to be clicked again: both wordings are laid in the same place and only one
   shows, so the button keeps the width of the longer and nothing beside it moves. */
function swapLabel(shown, other) { return h("span", { class: "swaplbl" }, h("span", {}, shown), h("span", { class: "ghost", "aria-hidden": "true" }, other)); }
function mount(...nodes) {
  applyAnim(typeof S !== "undefined" && S.app ? S.app.anim : null);
  const list = nodes.flat(Infinity).filter(x => x != null && x !== false);
  if (S.fresh || !root.firstChild) { S.fresh = false; root.replaceChildren(...list); return; }
  const next = document.createElement("div");
  next.append(...list);
  morphKids(root, next);
}
/* The queue: what is in line for the model, as the requests that were made ("Transcribe 12 pages" is one entry).
   The newest request is worked on first; each entry can be done first, done last, or called off. It opens from
   the progress bar of a document, or from the Queue button, and is asked for again every second and a half while open. */
const Q = { open: false, items: null, timer: null, redraw: null };
function queueWord(it) {
  if (it.kind === "transcribe") return it.left >= it.of && it.of > 1 ? `Transcribe all ${it.of} pages` : (it.left === 1 ? `Transcribe page ${it.first}` : `Transcribe ${it.left} pages`);
  if (it.kind === "check") return it.left === 1 ? `Check page ${it.first} again` : `Check ${it.left} pages again`;
  return { vocab: "Find the entities", types: "Choose the categories", tag: "Tag the pages", search: `Ask the model: “${it.query || ""}”`, title: "Suggest a title", outline: it.scenes ? "Summarise the chapters" : "Work out the index", survey: "Look over the document", figures: "Find the figures", compare: "Compare models" }[it.kind] || it.kind;
}
async function queueLoad() {
  try { const r = await api("GET", "/api/queue"); Q.items = r.items; } catch (e) { /* the next try may do better */ }
  clearTimeout(Q.timer);
  if (Q.open) { if (Q.redraw) Q.redraw(); Q.timer = setTimeout(queueLoad, 1500); }
}
function queueToggle(redraw, on) {
  Q.open = on == null ? !Q.open : on; Q.redraw = redraw; clearTimeout(Q.timer);
  if (Q.open) queueLoad();
  redraw();
}
// A click anywhere else closes the queue (moving the pointer off it does not); the control that opens it toggles it itself.
document.addEventListener("pointerdown", e => {
  if (!Q.open || !(e.target instanceof Element) || e.target.closest(".qpop, .tprog, .mqq, [aria-expanded][title*='in line for the model']")) return;
  queueToggle(Q.redraw || (() => {}), false);
}, true);
async function queueDo(it, action) {
  try { const r = await api("POST", "/api/queue", { doc: it.doc, q: it.q, action }); Q.items = r.items; } catch (e) { toast(e.message); await queueLoad(); }
  if (Q.redraw) Q.redraw();
}
function queueBox(here) {
  if (!Q.open) return null;
  const items = Q.items;
  return h("div", { class: "qpop", role: "dialog", "aria-label": "What is in line for the model", onpointerdown: e => e.stopPropagation() },
    h("div", { class: "qhd" }, h("b", {}, "In line for the model"), h("span", { class: "hint grow" }, items && items.length > 1 ? "The newest request is done first." : ""),
      h("button", { class: "btn link small", onclick: () => queueToggle(Q.redraw, false) }, "Close")),
    !items ? h("div", { class: "hint", style: "padding:14px" }, "Looking…")
      : !items.length ? h("div", { class: "hint", style: "padding:14px" }, "Nothing is in line.")
      : h("div", { class: "qlist" }, items.map((it, i) => { const pct = Math.round(100 * (it.frac || 0)), live = items.filter(x => !x.paused);
          // each request: a bar of how far it has come with the count in it, then how long it needs and when it will be done
          const count = it.kind === "transcribe" || it.kind === "check" ? `${Math.max(0, (it.total || it.left) - it.left)} of ${it.total || it.left} pages`
            : it.kind === "outline" ? (it.parts ? `part ${Math.min(it.parts, Math.max(1, it.part))} of ${it.parts}` : "") : (it.of ? `step ${Math.min(it.of, (it.done || 0) + 1)} of ${it.of}` : "");
          const qk = `${it.doc || ""}|${it.kind}|${it.id || it.name || ""}`, ls = steady("ql:" + qk, it.left_s, it.frac), es = steady("qe:" + qk, it.eta_s);
          const need = ls == null ? null : queueDur(ls), by = es == null ? null : queueClock(es);
          return h("div", { class: "qrow" + (it.now ? " now" : "") + (it.paused ? " held" : ""), "data-q": it.doc + ":" + it.q },
          h("span", { class: "qn" }, it.now ? h("span", { class: "spinner" }) : String(i + 1)),
          h("div", { class: "grow qmain" },
            h("div", { class: "qtop" }, h("b", {}, queueWord(it)),
              h("span", { class: "qdoc" }, it.doc === here ? "this document" : h("a", { href: `#/review/${it.doc}/${it.first || 1}`, onclick: () => queueToggle(Q.redraw, false) }, it.name))),
            h("div", { class: "qbar", role: "progressbar", "aria-valuemin": "0", "aria-valuemax": "100", "aria-valuenow": String(pct), "aria-label": `${queueWord(it)}: ${pct}% done` },
              h("span", { class: "fill", style: `width:${Math.max(it.now ? 3 : 0, pct)}%` }), h("span", { class: "qin" }, [count, pct ? `${pct}%` : ""].filter(Boolean).join(" · "))),
            h("div", { class: "qeta" }, it.paused ? "Paused" : need == null ? (it.now ? "Working · time not known yet" : "Waiting · time not known yet")
              : [it.now ? `${need} left` : `needs ${need}`, by ? h("b", {}, ` · done about ${by}`) : " · after what is before it"])),
          h("span", { class: "qacts" },
            i > 0 && !it.paused ? h("button", { class: "btn small", "aria-label": "Do this next, before the others", title: "Do this next, before the others", onclick: () => queueDo(it, "first") }, "↑") : null,
            live.indexOf(it) > -1 && live.indexOf(it) < live.length - 1 ? h("button", { class: "btn small", "aria-label": "Do this after everything else", title: "Do this after everything else", onclick: () => queueDo(it, "last") }, "↓") : null,
            h("button", { class: "btn small danger", "aria-label": "Cancel this request", title: it.kind === "transcribe" ? "Take these pages out of line. Pages not yet transcribed stay untranscribed." : "Call this off", onclick: () => queueDo(it, "cancel") }, "Cancel"))); })));
}
/* A time left that does not jump about. Every estimate shown goes through here, by a key for the work it is of.
   The raw figure (time gone / steps done x steps left) swings: it climbs while a step runs and drops when the step
   ends, and one slow or fast step moves it a lot. So the end time is kept, not the time left: between two steps
   the clock simply runs down; when a step ends (`done` changed) the end time moves half way to the new figure;
   where no step count is given, it follows the new figures slowly (about ten seconds to take one in). Work that
   runs past its end time shows a second or two left until the next step tells more. */
const etaMem = new Map();
function steady(key, left, done) {
  if (left == null || !isFinite(left)) { etaMem.delete(key); return null; }
  const now = Date.now(), raw = now + left * 1000, m = etaMem.get(key);
  if (!m || now - m.seen > 120000) { etaMem.set(key, { end: raw, done, seen: now }); return left; }
  if (done !== undefined) { if (done !== m.done) { m.end += (raw - m.end) * (m.steps ? 0.5 : 0.8); m.done = done; m.steps = (m.steps || 0) + 1; } }
  else m.end += (raw - m.end) * (1 - Math.exp(-(now - m.seen) / 10000));
  m.seen = now;
  if (etaMem.size > 200) etaMem.delete(etaMem.keys().next().value);
  return Math.max(1, (m.end - now) / 1000);
}
function queueDur(sec) { return sec < 50 ? `${Math.max(1, Math.round(sec))} s` : sec < 3300 ? `${Math.max(1, Math.round(sec / 60))} min` : `${Math.floor(sec / 3600)} h ${String(Math.round(sec % 3600 / 60)).padStart(2, "0")} min`; }
function queueClock(sec) { const d = new Date(Date.now() + sec * 1000), t = d.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" }); return d.toDateString() === new Date().toDateString() ? t : `${d.toLocaleDateString(undefined, { weekday: "short" })} ${t}`; }

function guard() {
  /* Each screen asks for one of these when it opens. alive() turns false the moment another screen is opened,
     so an answer that arrives late (a slow search for model servers, a temperature reading) cannot draw the
     old screen over the new one. Its timers are registered through alive.cleanup: a screen that was left before
     it finished opening has them stopped at once. */
  const my = S.gen;
  const alive = () => my === S.gen;
  Object.defineProperty(alive, "cleanup", { set(fn) { if (my === S.gen) S.cleanup = fn; else { try { fn(); } catch (e) { /* ignore */ } } } });
  return alive;
}
function nav(hash) { if (location.hash === hash) go(); else location.hash = hash; }

function fmtDur(sec) {
  if (sec == null) return "";
  if (sec < 50) return "under a minute";
  const m = Math.round(sec / 60);
  if (m < 60) return `about ${m} min`;
  return `about ${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")} min`;
}
const fmtWhen = t => new Date(t * 1000).toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });

/* The whole queue paused or let go, from any screen: beside the model in the top bar. Paused, the model finishes the
   call it is on (a page, one part of an index, one step of other work) and starts nothing new, in any document. */
function holdBtn(engine, redraw) {
  const held = S.heldAt && Date.now() - S.heldAt < 4000 ? S.held : !!(engine && engine.held);
  return h("button", { class: "btn holdbtn" + (held ? " on" : ""), "aria-pressed": String(held), "aria-label": held ? "The queue is paused. Let it go on" : "Pause the queue",
    title: held ? "The queue is paused: nothing new is started, in any document. Click to let it go on." : "Pause the queue: the model finishes what it is on and starts nothing new, in any document, until you let it go on.",
    onclick: async () => { try { await api("POST", "/api/queue/hold", { on: !held }); S.held = !held; S.heldAt = Date.now(); } catch (e) { toast(e.message); } if (redraw) redraw(); } },
    svg(held ? "M5 3.2v9.6l8-4.8z" : "M5 3v10M11 3v10", 14), h("span", {}, held ? "Resume queue" : "Pause queue"));
}
function engineChip(engine) {
  /* The model, in the toolbar: a small button that reads "Model", with an animated mark for what it is doing and a
     gear that turns when the pointer is on it, since it opens the model settings. It always takes the same space,
     so a state that comes and goes (cooling, starting) moves nothing on the page.
       off      the model Traslado runs is not loaded: a hollow ring
       ready    loaded, or a server that answers, and nothing to do: a steady green dot
       starting a ring with a turning arc          working   three bars moving like a level meter
       cooling  three bars sinking slowly, blue    warn      no model, or it cannot be reached: amber, with words */
  const st = engine ? engine.state : "idle", be = (S.app && S.app.backend) || {};
  const ms = engine && engine.managed ? engine.managed.state : "";
  const kind = { nomodel: "warn", waiting: "warn", cooling: "cool", starting: "spin", connecting: "spin", working: "busy" }[st]
    || (be.mode === "managed" && ms !== "running" ? "off" : "ready");
  const heldNow = S.heldAt && Date.now() - S.heldAt < 4000 ? S.held : !!(engine && engine.held);
  const word = heldNow && (kind === "ready" || kind === "busy") ? (kind === "busy" ? "Finishing" : "Paused") : { warn: st === "nomodel" ? "No model yet" : "Not reachable", cool: "Cooling", spin: "Starting", busy: "Working", off: "Off", ready: "Ready" }[kind];
  const say = { nomodel: (engine && engine.message) || "No model is set up yet. Pages wait until one is.",
    waiting: "The model cannot be reached. " + ((engine && engine.message) || "") + " Pages continue as soon as it answers.",
    cooling: (engine && engine.message) || "Paused to cool.", starting: (engine && engine.message) || "Starting the model.",
    connecting: (engine && engine.message) || "Starting the model.", working: (engine && engine.message) || "The model is working." }[st]
    || (kind === "off" ? "The model is not loaded. It starts by itself when there is something to transcribe." : "The model is ready.");
  const name = be.model_label || be.model || "";
  return h("a", { class: "echip " + kind, href: "#/settings", title: `${name ? name + ": " : ""}${say}\nClick for the settings: the model, and everything else.`, "aria-label": `Model: ${word}. Open the settings` },
    h("span", { class: "ei", "aria-hidden": "true" }, kind === "busy" || kind === "cool" ? [h("i", {}), h("i", {}), h("i", {})] : null),
    h("span", { class: "el" }, h("b", {}, "Model"), h("span", { class: "es" }, word)),
    h("span", { class: "eg", "aria-hidden": "true" }, svg("M8 5.6a2.4 2.4 0 1 0 0 4.8 2.4 2.4 0 0 0 0-4.8zM8 1.5v1.6M8 12.9v1.6M1.5 8h1.6M12.9 8h1.6M3.4 3.4l1.1 1.1M11.5 11.5l1.1 1.1M3.4 12.6l1.1-1.1M11.5 4.5l1.1-1.1", 13)));
}

/* The model and its queue as one piece of the toolbar, always there (with the model off and nothing in line too):
   the model's state (opens the settings), what is in line with its progress (opens the queue), Pause, and Follow.
   q: { text, eta, pct, n (requests in line), tone } for the queue's part; fol: { on, can, set, tip } for Follow, or null. */
function modelQueue(engine, redraw, q, fol) {
  const held = S.heldAt && Date.now() - S.heldAt < 4000 ? S.held : !!(engine && engine.held);
  const idle = !q || !q.text;
  return h("div", { class: "mq" },
    engineChip(engine),
    h("div", { class: "mqq" + (Q.open ? " open" : "") + (idle ? " idle" : "") + (q && q.tone ? " " + q.tone : ""), role: "button", tabindex: 0, "aria-expanded": String(Q.open),
               title: "What is in line for the model: change the order, or call something off",
               onclick: () => queueToggle(redraw), onkeydown: e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); queueToggle(redraw); } } },
      h("div", { class: "mq1" }, h("b", {}, idle ? "Queue empty" : q.text), h("span", { class: "mqeta" }, (q && q.eta) || ""),
        h("span", { class: "mqn" }, "Queue", q && q.n > 1 ? h("i", {}, String(q.n)) : null, h("em", {}, Q.open ? "▴" : "▾"))),
      h("div", { class: "mqbar", role: "img", "aria-label": idle ? "Nothing in line" : `${Math.round((q && q.pct) || 0)}% done` }, h("span", { style: `width:${Math.max(0, Math.min(100, (q && q.pct) || 0)).toFixed(2)}%` }))),
    h("button", { class: "mqa hold" + (held ? " on" : ""), "aria-pressed": String(held), "aria-label": held ? "The queue is paused. Let it go on" : "Pause the queue",
      title: held ? "The queue is paused: nothing new is started, in any document. Click to let it go on." : "Pause the queue: the model finishes what it is on and starts nothing new, in any document, until you let it go on.",
      onclick: async () => { try { await api("POST", "/api/queue/hold", { on: !held }); S.held = !held; S.heldAt = Date.now(); } catch (e) { toast(e.message); } if (redraw) redraw(); } },
      svg(held ? "M5 3.2v9.6l8-4.8z" : "M5 3v10M11 3v10", 16), swapLabel(held ? "Resume" : "Pause", held ? "Pause" : "Resume")),
    fol ? h("button", { class: "mqa fol", "data-k": "fol", "aria-pressed": String(!!fol.on), disabled: !fol.can, title: fol.can ? fol.tip : "Follow keeps in view what the model is working on. There is nothing to follow while the model is not working on this document.", onclick: () => fol.set(!fol.on) },
      svg("M1.5 8s2.5-4.500 6.500-4.500S14.500 8 14.500 8 12 12.500 8 12.500 1.500 8 1.500 8zM8 6.200a1.800 1.800 0 1 0 0 3.600 1.800 1.800 0 0 0 0-3.600z", 16), h("span", {}, "Follow")) : null);
}

// ---------------------------------------------------------------------------------------------- routing
async function go() {
  if (S.cleanup) { try { S.cleanup(); } catch (e) { /* ignore */ } S.cleanup = null; }
  Q.open = false; clearTimeout(Q.timer);                   // the queue pop-over belongs to the screen it was opened on
  S.gen = (S.gen || 0) + 1;
  const where = location.hash.replace(/^#\/?/, "").split("/").slice(0, 2).join("/");
  if (where !== S.where) S.fresh = true;                   // another screen or document: draw it whole
  S.where = where;
  try {
    if (!S.app) S.app = await api("GET", "/api/state");
  } catch (e) {
    mount(h("div", { class: "note" }, h("b", {}, "Traslado could not start."), e.message));
    return;
  }
  const [name, a, b, c] = location.hash.replace(/^#\/?/, "").split("/");
  const view = { settings: viewSettings, setup: viewSettings, library: viewLibrary, doc: viewDoc, review: viewReview, export: viewExport }[name || "library"] || viewLibrary;
  const my = S.gen;
  try { await view(a, b, c); } catch (e) {
    if (my !== S.gen) return;
    mount(h("div", { class: "toolbar" }, h("a", { class: "back", href: "#/library" }, svg(ICON.back), "Library")),
      h("div", { class: "note" }, h("b", {}, "This could not be opened."), e.message));
  }
}
/* Settings is reached from the library and from inside a document (the model's dot in the toolbar). Its back link
   leads to where you came from. */
window.addEventListener("hashchange", e => {
  const was = (e.oldURL || "").split("#")[1] || "", now = location.hash.replace(/^#/, "");
  if (/^\/?settings/.test(now) && !/^\/?(settings|setup)/.test(was)) S.cameFrom = /^\/?(review|export|doc)\//.test(was) ? "#" + was : "";
  go();
});

// ---------------------------------------------------------------------------------------------- settings
async function viewSettings() {
  const alive = guard();
  const be = S.app.backend || {};
  const st = { mode: be.mode || "", found: null, url: be.mode === "remote" ? be.url : "", key: "", model: be.model || "",
               modelPath: be.model_path || "", mmproj: be.mmproj_path || "", modelLabel: be.model_label || "",
               localUrl: be.mode === "local" ? be.url : "", models: null, modelsError: "", testing: false, result: null, temps: null };
  if (S.app.caps && S.app.caps.mode) st.result = { ok: true, message: "Connected when last tested.", caps: S.app.caps, saved: true };
  async function readTemps() { try { st.temps = await api("GET", "/api/thermal"); } catch (e) { st.temps = null; } }
  /* The models Traslado can fetch, how each would run on this computer, and the model in use. Asked again while a
     download runs, so its progress shows. */
  let cat = null, catTimer = null;
  async function readCat() {
    try { cat = await api("GET", "/api/models/catalog"); } catch (e) { cat = null; }
    if (!alive()) return;
    clearTimeout(catTimer);
    if (cat && cat.download && cat.download.state === "working") catTimer = setTimeout(async () => { await readCat(); if (alive()) draw(); }, 1500);
  }
  async function fetchModel(mid) {
    try { const r = await api("POST", "/api/model/download", { id: mid }); if (r.state) { S.app = r.state; const b = S.app.backend || {}; st.mode = b.mode || st.mode; st.modelPath = b.model_path || ""; st.mmproj = b.mmproj_path || ""; st.modelLabel = b.model_label || ""; } }
    catch (e) { toast(e.message); }
    await readCat(); draw();
  }
  async function stopFetch() { try { await api("DELETE", "/api/model/download"); } catch (e) { toast(e.message); } await readCat(); draw(); }
  /* Compare models on your checked pages: each chosen model transcribes a few pages you have already corrected,
     and is scored against your text. */
  const cmp = { docs: null, doc: "", picked: new Set(), count: 3, job: null, result: null, timer: null, busy: false };
  async function cmpDocs() { try { const r = await api("GET", "/api/docs"); cmp.docs = r.docs.filter(d => d.checked > 0); if (!cmp.doc && cmp.docs.length) cmp.doc = cmp.docs[0].id; } catch (e) { cmp.docs = []; } if (cmp.doc) await cmpPoll(true); }
  async function cmpPoll(once) {
    clearTimeout(cmp.timer);
    if (!cmp.doc) return;
    try { const r = await api("GET", `/api/docs/${cmp.doc}`); cmp.job = (r.doc.jobs || {}).compare || null; cmp.result = r.doc.compare || null; } catch (e) { cmp.job = null; }
    if (!alive()) return;
    const going = cmp.job && ["queued", "working"].includes(cmp.job.state);
    if (going) cmp.timer = setTimeout(() => cmpPoll().then(() => { if (alive()) draw(); }), 1500);
    if (!once) draw();
  }
  async function cmpStart() {
    cmp.busy = true; draw();
    try { await api("POST", `/api/docs/${cmp.doc}/jobs`, { kind: "compare", models: [...cmp.picked], count: cmp.count }); } catch (e) { toast(e.message); }
    cmp.busy = false; await cmpPoll();
  }
  function compareCard(inner) {
    if (!st.found) return h("div", { class: "row hint" }, h("span", { class: "spinner" }), "Looking for models…");
    const disk = (st.found.disk || []).filter(m => m.mmproj), going = cmp.job && ["queued", "working"].includes(cmp.job.state), res = cmp.result;
    const best = res ? res.rows.filter(r => r.cer != null).sort((a, b) => a.cer - b.cer)[0] : null;
    return h("div", { class: (inner ? "" : "card ") + "mcmp" },
      h("div", {}, h("b", {}, "Compare models on your checked pages"),
        h("div", { class: "hint" }, "Each model transcribes a few pages you have already checked, from the scan alone, and is scored against your text. It shows which model reads your documents best on this computer, and how long each takes.")),
      !cmp.docs ? h("div", { class: "hint" }, "Looking for checked pages…")
        : !cmp.docs.length ? h("div", { class: "hint" }, "No document has a page marked as checked yet. Review a few pages and press Mark page checked: those pages become the measure.")
        : disk.length < 1 ? h("div", { class: "hint" }, "No model with an image projector was found on this computer yet. Download one from the list above.")
        : [h("div", { class: "field" }, h("label", { for: "cmpdoc" }, "Document"),
             h("select", { id: "cmpdoc", disabled: going, onchange: e => { cmp.doc = e.target.value; cmpPoll(); } },
               cmp.docs.map(d => h("option", { value: d.id, selected: d.id === cmp.doc }, `${d.name} (${plural(d.checked, "checked page")})`)))),
           h("div", { class: "field" }, h("div", { class: "label" }, "Models"),
             disk.map(m => h("label", { class: "check" }, h("input", { type: "checkbox", disabled: going, checked: cmp.picked.has(m.path), onchange: e => { if (e.target.checked) cmp.picked.add(m.path); else cmp.picked.delete(m.path); draw(); } }),
               h("span", {}, h("b", {}, m.name), h("span", { class: "hint" }, ` ${m.size_gb} GB`))))),
           h("div", { class: "row" },
             h("label", { for: "cmpn", style: "font-size:13px;color:var(--ink2)" }, "Pages"),
             h("select", { id: "cmpn", disabled: going, style: "width:auto", onchange: e => { cmp.count = +e.target.value; } }, [1, 3, 5, 10].map(v => h("option", { value: v, selected: v === cmp.count }, String(v)))),
             h("button", { class: "btn primary", disabled: going || cmp.busy || !cmp.picked.size, onclick: cmpStart }, going ? "Comparing…" : "Compare"),
             going ? h("span", { class: "hint" }, cmp.job.total ? `${cmp.job.done} of ${cmp.job.total} transcriptions done. Each model is loaded in turn; this takes a while.` : "In line.") : null),
           cmp.job && cmp.job.state === "error" ? h("div", { class: "hint", style: "color:var(--red-ink)" }, cmp.job.error) : null],
      res && !going ? h("div", { class: "cmpres" },
        h("table", { class: "cmpt" }, h("thead", {}, h("tr", {}, h("th", {}, "Model"), h("th", {}, "Characters right"), h("th", {}, "Seconds a page"), h("th", {}, "Ran"))),
          h("tbody", {}, res.rows.map(r => h("tr", { class: r === best ? "best" : "" }, h("td", {}, h("b", {}, r.label)),
            r.error ? h("td", { colspan: 3, style: "color:var(--red-ink)" }, r.error)
              : [h("td", {}, r.accuracy == null ? "" : `${r.accuracy}%`), h("td", {}, r.seconds == null ? "" : String(r.seconds)), h("td", {}, r.how || "")])))),
        h("div", { class: "hint" }, `Measured on ${plural(res.pages.length, "checked page")} (${res.pages.join(", ")}), first transcription only, without the checking pass. `
          + "The pages were corrected from one model's transcription, so that model has a small advantage: its mistakes that nobody noticed count as right. A few pages are a rough measure.")) : null);
  }
  const MODE_WORD = { gpu: "On the graphics card", shared: "Shared with memory", cpu: "Processor only", no: "Probably too big" };
  /* The model, in one card: the model in use and how it runs here, and under it a browser of every model there is to
     choose (on this computer, to download, on a model server). Choosing one in the browser tests it with a sample image
     and, when it reads it, switches to it: there is no separate test step. */
  function where(be) {
    if (!be || !be.mode) return "";
    if (be.mode === "managed") return "Run by Traslado on this computer";
    if (be.mode === "local") return "On a model server on this computer" + (be.url ? ` (${be.url.replace(/^https?:\/\//, "").replace(/\/v1$/, "")})` : "");
    return "On another computer" + (be.url ? ` (${be.url.replace(/^https?:\/\//, "").replace(/\/v1$/, "")})` : "");
  }
  function hwLine() {
    if (!cat) return "";
    const m = cat.machine, also = (m.others || []).length ? ` The ${m.others.join(", ")} built into the processor is not used: it borrows ordinary memory.` : "";
    if (m.kind === "mac") return `This Mac: ${m.ram} GB of memory, shared with the graphics.`;
    if (m.kind === "gpu") return `This computer: ${m.ram} GB of memory · ${m.gpu_name || "graphics card"}, ${m.gpu} GB.` + also;
    return `This computer: ${m.ram} GB of memory, and no graphics card that llama.cpp can use.` + also;
  }
  async function useModel(key, body) {
    /* test this model with a sample image; when it reads it, it becomes the model in use */
    st.using = key; st.rowSay = {}; draw();
    let r;
    try { r = await api("POST", "/api/backend/test", body); } catch (e) { r = { ok: false, message: e.message }; }
    st.using = "";
    if (r.state) S.app = r.state;
    if (r.ok) { st.result = r; st.mode = body.mode; st.modelPath = body.model_path || ""; st.mmproj = body.mmproj_path || ""; st.modelLabel = body.model_label || ""; st.stepAt = "";
      if (r.steps && r.steps.some(x => x.grade === "poor")) st.browse = false; }
    else st.rowSay[key] = r.message || "It did not work.";
    await readCat(); drawCard();
  }
  async function testNow() {
    const be = S.app.backend || {};
    if (!be.mode) return;
    st.testing = true; drawCard();
    const body = { mode: be.mode, url: be.url, model: be.model, model_path: be.model_path, mmproj_path: be.mmproj_path, model_label: be.model_label, more: !!st.more };
    try { const r = await api("POST", "/api/backend/test", body); st.result = r; st.stepAt = ""; if (r.state) S.app = r.state; } catch (e) { st.result = { ok: false, message: e.message }; }
    st.testing = false; await readCat(); drawCard();
  }
  function drawCard() {
    /* only the model card changes: the rest of the page stays as it is (open sections, typing, where it is scrolled) */
    if (!alive()) return;
    const old = root.querySelector(".mcard");
    if (old) old.replaceWith(modelCard()); else draw();
  }
  const GRADE = { good: ["ok", "Good"], fair: ["warn", "Fair"], poor: ["bad", "Poor"] };
  function gradeIcon(g) {
    const k = (GRADE[g] || ["none"])[0];
    return h("span", { class: "gicon " + k, "aria-hidden": "true" }, k === "ok" ? svg(ICON.ok, 14) : k === "bad" ? svg(ICON.bad, 14) : k === "warn" ? "!" : "–");
  }
  async function setTask(task, on) {
    try { const r = await api("POST", "/api/model/tasks", { task, on }); S.app = r.state; } catch (e) { toast(e.message); }
    drawCard();
  }
  function taskList() {
    /* what the model in use is trusted with: graded by its test; a task it did poorly at is off until turned on */
    const ts = S.app.tasks || {}, rd = st.result && st.result.steps ? st.result.steps.find(x => x.key === "read") : null;
    const rows = [["read", { label: "Transcribe", grade: rd ? rd.grade : null, on: true, fixed: true }]].concat(["revise", "ask", "keywords"].filter(k => ts[k]).map(k => [k, ts[k]]));
    return h("div", { class: "tasks" }, h("div", { class: "caps" }, "What this model is used for"),
      rows.map(([k, t]) => h("div", { class: "taskrow" + (t.on ? "" : " off") },
        gradeIcon(t.grade),
        h("div", { class: "grow" }, h("b", {}, t.label),
          h("div", { class: "hint" }, !t.grade ? (t.fixed ? "Tested when you press Test." : k === "revise" ? "Not tested yet." : "Not tested yet: tick “Also test asking and keywords” and press Test.")
            : `${GRADE[t.grade][1]} in the test.` + (t.fixed ? "" : !t.on ? (t.by === "you" ? " Turned off by you." : " Turned off: it did poorly at this.")
              : t.grade === "poor" ? " On, as you chose." : t.by === "you" ? " On, as you chose." : ""))),
        t.fixed ? null : h("label", { class: "switch", title: t.on ? "Turn this off for this model" : "Turn this on for this model" },
          h("input", { type: "checkbox", checked: !!t.on, onchange: e => setTask(k, e.target.checked) }),
          h("span", {}, t.on ? "On" : (t.grade === "poor" ? "Off · turn on anyway" : "Off"))))));
  }
  function testView(steps) {
    /* the test's tasks, each with what was sent and what came back */
    const at = steps.find(x => x.key === st.stepAt) || steps[0];
    return h("div", { class: "tview" },
      h("div", { class: "ttabs", role: "tablist" }, steps.map(x => h("button", { role: "tab", "aria-selected": String(x === at), class: x === at ? "on" : "",
        onclick: () => { st.stepAt = x.key; drawCard(); } }, gradeIcon(x.grade), x.label, x.seconds != null ? h("small", {}, `${x.seconds}s`) : null))),
      h("div", { class: "tbody" },
        h("div", { class: "tcol" }, h("div", { class: "caps" }, "Sent"),
          at.image ? h("img", { src: at.image, alt: "The sample page sent to the model" }) : null,
          h("pre", {}, at.sent || "")),
        h("div", { class: "tcol" }, h("div", { class: "caps" }, "Answer"),
          at.error ? h("div", { class: "result bad" }, at.error) : h("pre", { class: "got" }, at.got || ""),
          at.want ? h("div", { class: "hint" }, "Expected: ", h("b", {}, at.want)) : null,
          at.say ? h("div", { class: "tsay " + (GRADE[at.grade] || ["none"])[0] }, at.say) : null,
          h("div", { class: "hint" }, [at.tokens != null ? `${at.tokens} tokens` : null, at.seconds != null ? `${at.seconds} s` : null, at.mode ? `${at.mode} output` : null].filter(Boolean).join(" · ")),
          at.raw ? h("details", {}, h("summary", {}, "The model's JSON"), h("pre", {}, at.raw)) : null)));
  }
  async function deleteModel(m) {
    if (st.confirmDel !== m.path) { st.confirmDel = m.path; draw(); return; }
    st.confirmDel = "";
    try { const r = await api("POST", "/api/models/delete", { path: m.path }); cat = r.catalog; toast(`Deleted ${m.label}: ${r.freed_gb} GB freed.`); discover(); }
    catch (e) { toast(e.message); }
    draw();
  }
  function ctxField() {
    /* the context size: steps from the least a page needs to the most this computer has room for with this model.
       The suggested size is a dashed line down through the track and a word under its tick, nothing that can overlap. */
    const now = cat.now, steps = cat.steps, top = now && now.max_ctx >= cat.min_ctx ? now.max_ctx : steps[steps.length - 1];
    const usable = steps.filter(v => v <= Math.max(top, cat.ctx));
    const at = Math.max(0, usable.indexOf(usable.reduce((b, v) => Math.abs(v - cat.ctx) < Math.abs(b - cat.ctx) ? v : b, usable[0])));
    const good = now ? now.good_ctx : 16384, gi = usable.indexOf(good), k = v => (v / 1024) + "k";
    const pos = i => usable.length > 1 ? (i / (usable.length - 1)) * 100 : 0;
    return h("div", { class: "field" }, h("label", { for: "ctx" }, "Context size ", h("b", { id: "ctxv" }, `${cat.ctx.toLocaleString()} tokens`)),
      h("div", { class: "ctxs", style: `--good:${gi >= 0 ? pos(gi) : -100}%` },
        h("div", { class: "track" }, gi >= 0 ? h("span", { class: "ghost", "aria-hidden": "true" }) : null,
        h("input", { id: "ctx", type: "range", min: 0, max: Math.max(1, usable.length - 1), step: 1, value: at, disabled: usable.length < 2, "aria-valuetext": `${usable[at]} tokens`,
                     oninput: e => { const v = root.querySelector("#ctxv"); if (v) v.textContent = `${usable[+e.target.value].toLocaleString()} tokens`; },
                     onchange: async e => { await saveAdv({ ctx: usable[+e.target.value] }); await readCat(); draw(); } })),
        h("div", { class: "ticks", "aria-hidden": "true" }, usable.map((v, i) => h("span", { class: "tk" + (i === gi ? " sug" : "") + (i === 0 ? " first" : i === usable.length - 1 ? " last" : ""), style: `left:${pos(i)}%` },
          k(v), i === gi ? h("small", {}, "suggested") : null)))),
      h("div", { class: "hint" }, `A page needs about 6,000 tokens and a dense one up to 10,000: ${cat.min_ctx.toLocaleString()} is the least Traslado allows. More context takes more memory`
        + (now && now.max_ctx >= cat.min_ctx && now.max_ctx < steps[steps.length - 1] ? `; this computer has room for about ${now.max_ctx.toLocaleString()} with this model.` : ".")));
  }
  function modelCard() {
    const be = S.app.backend || {}, now = cat && cat.now, managed = be.mode === "managed";
    const name = be.model_label || be.model || (be.model_path ? be.model_path.split(/[\\/]/).pop() : "");
    const said = managed && cat ? (cat.placed && cat.placed.text ? cat.placed.text : now ? now.text : "") : "";
    const open = st.browse || !name;
    return h("div", { class: "card mcard" },
      h("div", { class: "mhead" },
        h("div", { class: "mnow grow" },
          h("div", { class: "caps" }, "Model in use"),
          h("div", { class: "mtitle" }, name ? h("b", {}, name) : h("b", { class: "soft" }, "No model chosen yet"),
            name && st.result ? h("span", { class: "tagx " + (st.result.ok ? "ok" : "bad") }, st.result.ok ? "Reads page images" : "Last test failed") : null),
          name ? h("div", { class: "hint" }, where(be)) : h("div", { class: "hint" }, "Choose one below: one already on this computer, one to download, or a model server.")),
        name ? h("label", { class: "check small", title: "Two more short tasks, without an image" }, h("input", { type: "checkbox", checked: !!st.more, onchange: e => { st.more = e.target.checked; } }), h("span", {}, "Also test asking and keywords")) : null,
        name ? h("button", { class: "btn small", disabled: st.testing, title: "Give the model a few small tasks: transcribe a sample, revise a draft (and, ticked, ask and keywords)", onclick: testNow }, st.testing ? "Testing…" : "Test") : null,
        h("button", { class: "btn" + (open ? " on" : " primary"), "aria-expanded": String(open), onclick: () => { st.browse = !open; draw(); } }, open ? "Close the list" : "Change model")),
      st.testing ? h("div", { class: "row hint", style: "gap:8px" }, h("span", { class: "spinner" }), managed ? "Starting the model and reading a sample. A large model takes a minute or two." : "Sending a sample image…") : null,
      st.result && !st.testing ? h("div", { class: "result " + (st.result.ok ? "ok" : "bad") }, svg(st.result.ok ? ICON.ok : ICON.bad, 18), h("div", {}, st.result.message, st.result.ok ? facts(st.result.caps) : null)) : null,
      st.result && st.result.steps && st.result.steps.length && !st.testing ? testView(st.result.steps) : null,
      name && st.result && st.result.ok ? taskList() : null,
      managed && said ? h("div", { class: "fit " + (now && !now.fits ? "no" : now ? now.mode : "") }, now && now.fits ? h("b", {}, (MODE_WORD[now.mode] || "") + ". ") : null, said) : null,
      cat ? h("div", { class: "hint" }, hwLine()) : null,
      S.app.engine && S.app.engine.speed ? h("div", { class: "hint" }, `Measured with ${S.app.engine.speed.model}: ${S.app.engine.speed.sec_per_page} s a page, over ${plural(S.app.engine.speed.pages, "page")}.`) : null,
      managed && cat ? ctxField() : null,
      managed && cat && cat.machine.kind === "gpu" ? h("div", { class: "field" }, h("label", { for: "gpuuse" }, "Graphics card"),
        h("select", { id: "gpuuse", onchange: async e => { await saveAdv({ gpu: e.target.value }); await readCat(); draw(); } },
          h("option", { value: "auto", selected: cat.gpu !== "cpu" }, "Use it as far as the model fits (default)"),
          h("option", { value: "cpu", selected: cat.gpu === "cpu" }, "Do not use it: processor only")),
        h("div", { class: "hint" }, "A model bigger than the card is shared between the card and ordinary memory: it runs, more slowly.")) : null,
      open ? browser() : null);
  }
  function browser() {
    const tabs = [["disk", "On this computer"], ["get", "Download"], ["servers", "Remote hosts"], ["compare", "Compare"]];
    const tab = st.tab || "disk";
    return h("div", { class: "mbrowse" },
      h("div", { class: "seg mtabs", role: "tablist" }, tabs.map(([k, w]) => h("button", { role: "tab", "aria-selected": String(tab === k), class: tab === k ? "on" : "", onclick: () => { st.tab = k; draw(); } }, w))),
      tab === "disk" ? diskTab() : tab === "get" ? getTab() : tab === "servers" ? serversTab() : compareCard(true));
  }
  function modelRow(o) {
    /* one model in the browser: o = {key, label, size, where, about, fit, tags, action, extra, say} */
    return h("div", { class: "mrow" + (o.on ? " on" : "") + (o.rec ? " rec" : ""), "data-key": o.key },
      h("div", { class: "grow" },
        h("div", { class: "mname" }, h("b", {}, o.label), o.size ? h("span", { class: "msize" }, o.size) : null, o.tags),
        o.where ? h("div", { class: "hint" }, o.where) : null,
        o.about ? h("div", { class: "hint" }, o.about) : null,
        o.fit ? h("div", { class: "fit " + (o.fit.fits ? o.fit.mode : "no") }, o.fit.fits ? h("b", {}, (MODE_WORD[o.fit.mode] || "") + ". ") : null, o.fit.text) : null,
        o.extra, o.say ? h("div", { class: "hint", style: "color:var(--red-ink)" }, o.say) : null,
        st.using === o.key ? h("div", { class: "row hint", style: "gap:8px;margin-top:6px" }, h("span", { class: "spinner" }), "Starting it and reading a sample image…") : null),
      h("div", { class: "macts" }, o.action));
  }
  function diskTab() {
    if (!cat || !st.found) return h("div", { class: "row hint" }, h("span", { class: "spinner" }), "Looking for models on this computer…");
    if (!st.found.bundled.available) return h("div", { class: "hint" }, "The llama.cpp engine is missing from this copy of the app, so it cannot run a model itself. Use a model server instead.");
    const vision = cat.disk.filter(m => m.kind === "vision"), other = cat.disk.filter(m => m.kind !== "vision" && m.own);
    const busy = !!st.using;
    const delBtn = m => m.own && !m.in_use ? h("button", { class: "btn small" + (st.confirmDel === m.path ? " danger" : " ghostb"), title: "Delete this model's files from this computer", onclick: () => deleteModel(m) },
      st.confirmDel === m.path ? `Delete ${m.gb} GB?` : "Delete") : null;
    return h("div", { class: "mlist" },
      !vision.length ? h("div", { class: "hint" }, "No model that reads images was found on this computer. Download one, or choose a file.") : null,
      vision.map(m => modelRow({ key: m.path, label: m.label, size: `${m.gb} GB`, where: m.where, fit: m.plan, on: m.in_use, say: st.rowSay && st.rowSay[m.path],
        tags: m.in_use ? h("span", { class: "tagx" }, "In use") : null,
        action: [m.in_use ? null : h("button", { class: "btn small primary", disabled: busy, onclick: () => useModel(m.path, { mode: "managed", model_path: m.path, mmproj_path: m.mmproj, model_label: m.label }) }, "Use"), delBtn(m)] })),
      other.length ? [h("div", { class: "caps", style: "margin-top:6px" }, "Other files Traslado downloaded"),
        other.map(m => modelRow({ key: m.path, label: m.label, size: `${m.gb} GB`, where: m.kind === "search" ? "Used for search by meaning. Downloaded again on the next such search." : m.where, action: delBtn(m) }))] : null,
      h("div", { class: "row", style: "gap:8px" }, S.app.native ? h("button", { class: "btn small", onclick: chooseFile }, "Choose a model file…")
        : [h("input", { id: "mpath", type: "text", placeholder: "Or the path of a .gguf file", style: "flex:1", onchange: e => { const v = e.target.value.trim(); if (v) useModel(v, { mode: "managed", model_path: v, mmproj_path: "", model_label: v.split(/[\\/]/).pop() }); } })],
        h("span", { class: "hint" }, "Models from LM Studio and Ollama are found by themselves. Only models Traslado downloaded can be deleted here.")));
  }
  function getTab() {
    if (!cat) return h("div", { class: "row hint" }, h("span", { class: "spinner" }), "Reading the list…");
    const dl = cat.download || {}, busy = dl.state === "working";
    return h("div", { class: "mlist" },
      h("div", { class: "hint" }, "Recommended models, from Hugging Face. A download carries on where it stopped. " + hwLine()),
      cat.items.map(it => {
        const mine = busy && dl.id === it.id, pct = mine && dl.total ? Math.min(100, 100 * dl.got / dl.total) : 0;
        const elsewhere = !it.present ? cat.disk.find(m => m.catalog === it.id) : null;     // the same file already here, from LM Studio say
        return modelRow({ key: "get:" + it.id, label: it.label, size: `${it.gb} GB`, about: it.about, fit: it.plan, on: it.in_use, rec: it.recommended,
          tags: [it.recommended ? h("span", { class: "tagx rec" }, "Suits this computer") : null, it.present ? h("span", { class: "tagx" }, it.in_use ? "In use" : "Downloaded") : null,
                 elsewhere ? h("span", { class: "tagx" }, elsewhere.in_use ? "In use" : "Already on this computer (" + elsewhere.where + ")") : null],
          extra: [mine ? [h("div", { class: "bar", role: "img", "aria-label": `${Math.round(pct)}% downloaded` }, h("span", { style: `width:${pct.toFixed(1)}%` })),
                          h("div", { class: "hint" }, `${(dl.got / 1e9).toFixed(1)} of ${(dl.total / 1e9).toFixed(1)} GB · ${dl.file}`)] : null,
                  dl.id === it.id && dl.state === "error" ? h("div", { class: "hint", style: "color:var(--red-ink)" }, dl.error) : null],
          action: mine ? h("button", { class: "btn small", onclick: stopFetch }, "Stop")
            : it.in_use || (elsewhere && elsewhere.in_use) ? null
            : elsewhere ? h("button", { class: "btn small primary", disabled: !!st.using, onclick: () => useModel("get:" + it.id, { mode: "managed", model_path: elsewhere.path, mmproj_path: elsewhere.mmproj, model_label: it.label }) }, "Use")
            : h("button", { class: "btn small" + (it.recommended || it.present ? " primary" : ""), disabled: busy || !!st.using, onclick: () => fetchModel(it.id) },
                it.present ? "Use" : (dl.id === it.id && ["stopped", "error"].includes(dl.state) ? "Carry on" : "Download")) });
      }));
  }
  function serversTab() {
    const f = st.found, be = S.app.backend || {};
    if (!f) return h("div", { class: "row hint" }, h("span", { class: "spinner" }), "Looking for model servers…");
    const busy = !!st.using;
    return h("div", { class: "mlist" },
      h("div", { class: "caps" }, "On this computer"),
      !f.local.length ? h("div", { class: "row hint", style: "gap:10px" }, "No Ollama or LM Studio server is running on this computer.", h("button", { class: "btn small", onclick: discover }, "Look again"))
        : f.local.map(srv => srv.models.map(mid => { const key = srv.url + "|" + mid, on = be.mode === "local" && be.url === srv.url && be.model === mid;
            return modelRow({ key, label: mid, where: srv.name, on, say: st.rowSay && st.rowSay[key], tags: on ? h("span", { class: "tagx" }, "In use") : null,
              action: on ? null : h("button", { class: "btn small", disabled: busy, onclick: () => useModel(key, { mode: "local", url: srv.url, model: mid, model_label: mid + " on " + srv.name }) }, "Use") }); })),
      h("div", { class: "caps", style: "margin-top:8px" }, "On another computer"),
      h("div", { class: "mrow col" },
        h("div", { class: "field" }, h("label", { for: "addr" }, "Server address"),
          h("input", { id: "addr", type: "url", value: st.url, placeholder: "http://your-pc.local:8080/v1", oninput: e => { st.url = e.target.value; }, onchange: listRemote }),
          st.modelsError ? h("div", { class: "hint", style: "color:var(--red-ink)" }, st.modelsError) : null),
        h("div", { class: "field" }, h("label", { for: "key" }, "Access key ", h("span", { class: "soft" }, "(only if your server asks for one)")),
          h("input", { id: "key", type: "password", value: st.key, autocomplete: "off", placeholder: S.app.has_key ? "A key is saved" : "Kept in the system's key store",
                       oninput: e => { st.key = e.target.value; }, onchange: listRemote })),
        h("div", { class: "field" }, h("label", { for: "rmodel" }, "Model"),
          st.models && st.models.length
            ? h("select", { id: "rmodel", onchange: e => { st.model = e.target.value; } }, st.models.map(m => h("option", { value: m, selected: m === st.model }, m)))
            : h("input", { id: "rmodel", type: "text", value: st.model, placeholder: "Filled in from the server's list, or type a name", oninput: e => { st.model = e.target.value; } })),
        st.rowSay && st.rowSay.remote ? h("div", { class: "hint", style: "color:var(--red-ink)" }, st.rowSay.remote) : null,
        st.using === "remote" ? h("div", { class: "row hint", style: "gap:8px" }, h("span", { class: "spinner" }), "Sending a sample image…") : null,
        h("div", {}, h("button", { class: "btn small primary", disabled: busy || !st.url.trim(), onclick: () => useModel("remote", { mode: "remote", url: st.url, key: st.key, model: st.model, model_label: st.model }) }, "Connect and use"))));
  }
  async function discover() {
    st.found = null; draw();
    try { st.found = await api("GET", "/api/backend/discover"); } catch (e) { st.found = { local: [], disk: [], bundled: { available: false } }; }
    if (!st.mode) st.mode = st.found.bundled.available && S.app.arch === "arm64" ? "managed" : (st.found.local.length ? "local" : "remote");
    draw();
  }
  async function listRemote() {
    if (!st.url.trim()) return;
    st.modelsError = ""; st.models = null;
    try { st.models = (await api("POST", "/api/backend/models", { url: st.url, key: st.key, mode: "remote" })).models;
          if (st.models.length && !st.models.includes(st.model)) st.model = st.models[0]; }
    catch (e) { st.modelsError = e.message; }
    draw();
  }
  async function chooseFile() {
    try { const r = await api("POST", "/api/pick-model"); if (r.path) useModel(r.path, { mode: "managed", model_path: r.path, mmproj_path: r.mmproj || "", model_label: r.name }); }
    catch (e) { toast(e.message); }
  }
  async function saveAdv(patch, redraw) { try { S.app = await api("POST", "/api/settings", { advanced: patch }); } catch (e) { toast(e.message); } if (redraw) draw(); }
  async function upSet(path, body) { try { const r = await api("POST", path, body); if (r.update) S.app.update = r.update; else S.app = r; } catch (e) { toast(e.message); } draw(); }
  function updatesCard() {
    const u = S.app.update;
    if (!u || !u.repo) return null;                       // this copy was built without a repository: nothing to look at
    const when = u.checked ? new Date(u.checked * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "short" }) : "";
    const said = u.busy ? "Looking…" : u.error ? u.error : u.found ? `Version ${u.found.version} is available.` : when ? `This is the newest version (looked ${when}).` : "Not looked yet.";
    return h("div", { class: "card" },
      h("label", { class: "check" }, h("input", { type: "checkbox", checked: u.on, onchange: e => upSet("/api/settings", { check_updates: e.target.checked }) }),
        h("span", {}, h("b", {}, "Look for a newer version when Traslado starts"),
          h("div", { class: "hint" }, `One request to GitHub (${u.repo}). Nothing about you or your documents is sent. Traslado ${u.current}. ${said}`))),
      h("div", { style: "display:flex;gap:8px;margin-top:10px" },
        h("button", { class: "btn", disabled: u.busy, onclick: () => upSet("/api/update/check") }, "Look now"),
        u.found ? h("button", { class: "btn primary", onclick: () => upSet("/api/update/open", { what: u.found.asset ? "asset" : "page" }) }, u.found.asset ? "Download " + u.found.version : "Open its page") : null));
  }
  /* The marking of work in progress: chosen here, shown at once on a sample page, a sample section and a line of the
     scan (the samples wear the very class the app uses), and kept a moment after the last change. */
  let animSave = null;
  function setAnim(patch) {
    S.app.anim = Object.assign({}, S.app.anim, patch); applyAnim(S.app.anim); draw();
    clearTimeout(animSave); animSave = setTimeout(async () => { try { const r = await api("POST", "/api/settings", { anim: S.app.anim }); S.app.anim = r.anim; } catch (e) { toast(e.message); } }, 400);
  }
  function animCard() {
    const a = S.app.anim || {}, COLORS = [["#7C3AED", "Violet"], ["#1F5FD1", "Blue"], ["#0F766E", "Teal"], ["#15803D", "Green"], ["#B45309", "Amber"], ["#C81E1E", "Red"], ["#BE185D", "Pink"], ["#334155", "Slate"]];
    const still = a.style === "still", sp = +a.speed || 1;
    return h("div", { class: "card ancard" },
      h("div", { class: "caps" }, "AI Animation"),
      h("div", { class: "hint keep" }, "The ring drawn round a page, a section or the scan while the model is working on it."),
      h("div", { class: "anbody" },
        h("div", { class: "anform" },
          h("div", { class: "anlab", id: "anst" }, "Style"),
          h("div", { class: "anstyles", role: "radiogroup", "aria-labelledby": "anst" }, (S.app.anim_styles || Object.keys(ANIM_NAMES)).map(k =>
            h("button", { class: "anstyle" + (a.style === k ? " on" : ""), role: "radio", "aria-checked": String(a.style === k), "data-k": k, title: ANIM_NAMES[k][1], onclick: () => setAnim({ style: k }) },
              h("span", { class: "anchip orbit", "data-anim": k }), h("span", {}, ANIM_NAMES[k][0])))),
          h("div", { class: "anlab", id: "anco" }, "Colour"),
          h("div", { class: "ancolors", role: "radiogroup", "aria-labelledby": "anco" },
            COLORS.map(([c, nm]) => h("button", { class: "answ" + ((a.color || "").toUpperCase() === c ? " on" : ""), role: "radio", "aria-checked": String((a.color || "").toUpperCase() === c), "aria-label": nm, title: nm, "data-k": c, style: `--c:${c}`, onclick: () => setAnim({ color: c }) })),
            h("label", { class: "anpick", title: "Any other colour" }, h("input", { type: "color", value: a.color || "#7C3AED", "aria-label": "Any other colour", oninput: e => setAnim({ color: e.target.value.toUpperCase() }) }), "Other…")),
          h("label", { class: "anlab", for: "ansp" }, "Speed"),
          h("div", { class: "anrange" }, h("span", { class: "hint keep" }, "Slow"),
            h("input", { id: "ansp", type: "range", min: -2, max: 2, step: 0.25, disabled: still, value: Math.log2(sp), "aria-valuetext": sp.toFixed(2) + " times", oninput: e => setAnim({ speed: +Math.pow(2, +e.target.value).toFixed(2) }) }),
            h("span", { class: "hint keep" }, "Fast"), h("b", { class: "anval" }, still ? "–" : "×" + (sp >= 1 ? sp.toFixed(sp % 1 ? 1 : 0) : sp.toFixed(2)))),
          h("div", { class: "anlab", id: "anwt" }, "Weight"),
          h("div", { class: "seg anwt", role: "radiogroup", "aria-labelledby": "anwt" }, [["thin", "Thin"], ["medium", "Medium"], ["bold", "Bold"]].map(([k, nm]) =>
            h("button", { class: a.weight === k || (!a.weight && k === "medium") ? "on" : "", role: "radio", "aria-checked": String(a.weight === k), onclick: () => setAnim({ weight: k }) }, nm))),
          h("div", {}), h("div", {}, h("button", { class: "btn link small", onclick: () => setAnim({ style: "glow", color: "#7C3AED", speed: 0.5, weight: "medium" }) }, "Back to the default"))),
        h("div", { class: "anstage", "aria-label": "Preview", role: "img" },
          h("div", { class: "anlab" }, "Preview"),
          h("div", { class: "ansec orbit" }, h("b", {}, "Chapter 2"), h("div", { class: "anpages" }, [1, 2, 3].map(k => h("span", { class: "anpg", "data-k": k }, h("i", {}), h("i", {}), h("i", { class: "s" }))))),
          h("div", { class: "anrow" }, h("span", { class: "anpg big orbit" }, h("i", {}), h("i", {}), h("i", {}), h("i", { class: "s" })), h("span", { class: "anpg big dark orbit" }, h("i", {}), h("i", {}), h("i", { class: "s" }))),
          h("div", { class: "hint keep" }, "A section, a page, and a page photographed dark."))));
  }
  async function saveName(v) { try { S.app = await api("POST", "/api/settings", { user_name: v }); } catch (e) { toast(e.message); } }

  function facts(caps) {
    if (!caps || !caps.mode) return null;
    const out = [];
    if (caps.mode === "grammar") out.push("Fast structured output is on: the compact grammar, with thinking switched off.");
    else if (caps.mode === "json_schema") out.push("This server takes no grammar, so its ordinary JSON mode is used. It works, but writes more tokens per page than a llama.cpp server.");
    else out.push("This server has no structured output mode, so answers are checked after the fact. Expect it to be slower and to fail more often.");
    if (caps.mtp === true) out.push("The model's own drafts (MTP) are on: faster writing, identical output.");
    else if (caps.mtp === false) out.push("This model has no MTP drafts, so it runs without them.");
    else if (caps.mode === "grammar") out.push("For the drafts speed-up, start that server with --spec-type draft-mtp.");
    return h("div", { class: "facts" }, out.map(x => h("div", {}, x)));
  }

  /* Uninstall: what to delete of what Traslado keeps outside its program (downloaded models: yes by default;
     settings, logs and working files: yes; documents: no), then the program itself. */
  const un = { open: false, inv: null, models: true, other: true, documents: false, busy: false, done: null };
  async function unOpen() { un.open = !un.open; draw(); if (un.open && !un.inv) { try { un.inv = await api("GET", "/api/uninstall"); } catch (e) { toast(e.message); } draw(); } }
  async function unGo() {
    un.busy = true; draw();
    try { un.done = await api("POST", "/api/uninstall", { confirm: "uninstall", models: un.models, other: un.other, documents: un.documents }); }
    catch (e) { toast(e.message); un.busy = false; draw(); return; }
    const how = un.done.how;
    mount(h("div", { class: "note gone" }, h("b", {}, "Traslado has been uninstalled."),
      h("div", {}, how === "trash" ? "The app goes to the Trash as this window closes." : how === "uninstaller" ? "The window closes, and Windows' uninstaller removes the program a few seconds later."
        : "This copy runs from a project folder, which is yours to keep or delete: nothing in it was touched."),
      un.done.left && un.done.left.length ? h("div", { class: "hint" }, "These could not be deleted, and can be removed by hand: " + un.done.left.join(", ")) : null));
  }
  function uninstallCard() {
    const inv = un.inv, gb = b => b >= 1e9 ? `${(b / 1e9).toFixed(1)} GB` : b >= 1e6 ? `${Math.round(b / 1e6)} MB` : b > 0 ? "under 1 MB" : "nothing yet";
    const opt = (key, title, size, note, warn) => h("label", { class: "check" + (warn && un[key] ? " warn" : "") },
      h("input", { type: "checkbox", checked: un[key], disabled: un.busy, onchange: e => { un[key] = e.target.checked; draw(); } }),
      h("span", {}, h("b", {}, title), h("span", { class: "msize" }, " " + size), h("div", { class: "hint" }, note)));
    return h("div", { class: "card unin" },
      h("div", { class: "row" }, h("div", { class: "grow" }, h("b", {}, "Uninstall Traslado"), h("div", { class: "hint" }, "Remove the program from this computer, and choose what to delete of what it saved.")),
        h("button", { class: "btn" + (un.open ? " on" : ""), onclick: unOpen }, un.open ? "Cancel" : "Uninstall…")),
      un.open ? (!inv ? h("div", { class: "row hint" }, h("span", { class: "spinner" }), "Adding up what Traslado has saved…") : [
        opt("models", "The models Traslado downloaded", gb(inv.models.bytes), "Models from LM Studio, Ollama or a file you chose are not touched."),
        opt("other", "Settings, logs and working files", gb(inv.other.bytes), "Including the access key kept for a model server."),
        opt("documents", "Your documents", (inv.documents.count ? `${plural(inv.documents.count, "document")}, ` : "") + gb(inv.documents.bytes),
            un.documents ? "Scans, transcriptions and their history are deleted for good. Export anything you want to keep first." : "Kept: installing Traslado again finds them where they were.", true),
        h("div", { class: "hint" }, inv.app.how === "trash" ? "Then Traslado quits and the app is moved to the Trash."
          : inv.app.how === "uninstaller" ? "Then Traslado quits and Windows' uninstaller removes the program."
          : "This copy runs from a project folder: the program files there are left for you to delete."),
        h("div", { class: "row" }, h("button", { class: "btn dangerfill", disabled: un.busy, onclick: unGo }, un.busy ? "Uninstalling…" : "Uninstall Traslado"),
          h("span", { class: "hint" }, `Data folder: ${inv.folders.join(", ")}`))]) : null);
  }
  function tempCard() {
    const adv = S.app.advanced, t = st.temps;
    const deg = v => v == null ? null : Math.round(v) + "°C";
    const now = !t ? "Reading the sensors…"
      : (t.gpu == null && t.cpu == null
          ? (t.pressure == null ? "No temperature can be read on this computer, so a limit would have no effect here."
              : "This computer gives no temperatures, only whether it is already slowing down for heat. A limit pauses the model while it is.")
          : `Now: ${[t.gpu != null ? "GPU " + deg(t.gpu) : null, t.cpu != null ? "CPU " + deg(t.cpu) : null].filter(Boolean).join(" · ")}`);
    const limit = (key, label, start) => h("div", { class: "row" },
      h("label", { class: "check grow", style: "padding:0" }, h("input", { type: "checkbox", checked: adv[key] > 0, onchange: e => saveAdv({ [key]: e.target.checked ? start : 0 }, true) }),
        h("span", {}, label)),
      adv[key] > 0 ? [h("label", { class: "sr", for: key }, label + " in degrees Celsius"),
        h("input", { id: key, type: "number", min: 40, max: 110, step: 1, value: adv[key], style: "width:84px", onchange: e => saveAdv({ [key]: +e.target.value || start }, true) }),
        h("span", { class: "hint" }, "°C")] : null);
    return h("div", { class: "card tcard" },
      h("div", {}, h("b", { style: "font-size:15px" }, "Temperature limit"), h("div", { class: "hint", style: "font-size:13px;margin-top:2px" }, now)),
      limit("temp_limit_gpu", "Pause the model when the GPU reaches", 80),
      limit("temp_limit_cpu", "Pause the model when the CPU reaches", 90),
      h("div", { class: "row" }, h("label", { class: "grow", for: "rest" }, "Rest after every page"),
        h("input", { id: "rest", type: "number", min: 0, max: 600, step: 5, value: adv.rest_seconds, style: "width:84px", onchange: e => saveAdv({ rest_seconds: +e.target.value || 0 }, true) }),
        h("span", { class: "hint" }, "seconds")),
      h("div", { class: "hint" }, "The limits are for this computer. When Traslado runs the model itself, the model is paused where it is at the limit and continues 5°C below it" +
        (S.app.posix ? "." : " (on Windows the pause happens between pages only).") +
        " A model on another computer cannot be measured from here: give it a rest after every page instead."));
  }

  function draw() {
    if (!alive()) return;                                  // another screen is open now
    const adv = S.app.advanced;
    const open = root.querySelector("details.adv") ? root.querySelector("details.adv").open : false;
    const keepY = root.querySelector(".setup") ? root.querySelector(".setup").scrollTop : 0;
    mount(
      h("div", { class: "toolbar" }, h("a", { class: "back", href: S.cameFrom || "#/library" }, svg(ICON.back), S.cameFrom ? "Back to the document" : "Library"), h("div", { class: "title" }, h("h1", {}, "Settings"))),
      h("div", { class: "setup" }, h("div", { class: "inner" },
        h("div", {}, h("h1", {}, "Settings")),
        h("div", { class: "card" },
          h("div", { class: "field" }, h("label", { for: "who" }, "Your name"),
            h("input", { id: "who", type: "text", value: S.app.user_name_set ? S.app.user_name : "", placeholder: S.app.user_name, maxlength: 60, onchange: e => saveName(e.target.value) }),
            h("div", { class: "hint" }, "Written next to every change you make, so that people who share a document can see who did what."))),
        updatesCard(),
        modelCard(),
        tempCard(),
        animCard(),
        h("details", { class: "adv", open: open }, h("summary", {}, "Advanced"),
          h("div", { class: "in" },
            h("label", { class: "check" }, h("input", { type: "checkbox", checked: !!adv.auto_transcribe, onchange: e => saveAdv({ auto_transcribe: e.target.checked }) }),
              h("span", {}, h("b", {}, "Start transcribing a document as soon as it is imported"), h("div", { class: "hint" }, "Off: an imported document waits until you press Transcribe, so you can set it up first and choose which pages to start with."))),
            h("label", { class: "check" }, h("input", { type: "checkbox", checked: adv.auto_outline, onchange: e => saveAdv({ auto_outline: e.target.checked }) }),
              h("span", {}, h("b", {}, "Work out each document's structure when its last page is transcribed"), h("div", { class: "hint" }, "Off: the structure is only worked out when you ask for it."))),
            h("label", { class: "check" }, h("input", { type: "checkbox", checked: adv.confirm_boxes, onchange: e => saveAdv({ confirm_boxes: e.target.checked }) }),
              h("span", {}, h("b", {}, "Ask the model to confirm line positions when they are in doubt"), h("div", { class: "hint" }, "Lines are located on the scan by a small text detector that runs on this computer. When what it finds does not clearly match the transcription, the model is shown the page with the boxes numbered and asked which box holds each line: one short extra call for that page."))),
            h("label", { class: "check" }, h("input", { type: "checkbox", checked: adv.short_keys, onchange: e => saveAdv({ short_keys: e.target.checked }) }),
              h("span", {}, h("b", {}, "Short field names"), h("div", { class: "hint" }, "The model writes one-letter field names that are expanded afterwards: about 8% faster with drafts on. Its effect on transcription accuracy has not been measured, so it is off unless you turn it on."))),
            h("div", { class: "field" }, h("label", { for: "side" }, "Page image size sent to the model"),
              h("select", { id: "side", onchange: e => saveAdv({ image_side: +e.target.value }) },
                [1280, 1600, 2000, 2400].map(v => h("option", { value: v, selected: v === adv.image_side }, `${v} pixels on the long side${v === 1600 ? " (default)" : ""}`))),
              h("div", { class: "hint" }, "Larger helps with small or faint writing and takes longer to transcribe.")),
            h("div", { class: "field" }, h("label", { for: "mtp" }, "Drafts (MTP), when Traslado runs the model"),
              h("select", { id: "mtp", onchange: e => saveAdv({ mtp: e.target.value }) },
                h("option", { value: "auto", selected: adv.mtp === "auto" }, "Use them when the model has them (default)"),
                h("option", { value: "off", selected: adv.mtp === "off" }, "Off"))),
            null)),
        uninstallCard(),
        h("div", { class: "hint", style: "margin-top:18px" }, `Traslado ${S.app.version || ""} is built with open-source software. `,
          h("button", { class: "btn link small", onclick: async () => { try { const r = await api("POST", "/api/licenses/open"); if (!r.ok) toast("The licences are in " + r.path); } catch (e) { toast(e.message); } } }, "Open-source licences"))
      )));
    root.querySelector(".setup").scrollTop = keepY;
  }
  draw();
  discover();
  readCat().then(() => { if (alive()) draw(); });
  cmpDocs().then(() => { if (alive()) draw(); });
  readTemps().then(draw);
  const timer = setInterval(async () => { const typing = document.activeElement && ["INPUT", "SELECT"].includes(document.activeElement.tagName);
    await readTemps(); if (typing || st.testing) return;
    const old = root.querySelector(".tcard"); if (old) old.replaceWith(tempCard()); }, 5000);      // only the temperatures change
  alive.cleanup = () => clearInterval(timer);
  if (st.mode === "remote" && st.url) listRemote();
}

// ---------------------------------------------------------------------------------------------- library
function docStatus(d) {
  if (d.active > 0) {
    if (d.paused) return { pill: h("span", { class: "pill grey" }, `Paused at ${d.ready} of ${d.pages}`), go: "Open", href: `#/doc/${d.id}`, group: "active" };
    return { pill: h("span", { class: "pill blue" }, d.current ? `Transcribing page ${d.current} of ${d.pages}` : `Waiting · ${d.ready} of ${d.pages} transcribed`), go: "Open", href: `#/doc/${d.id}`, group: "active" };
  }
  if (d.fresh > 0 && d.fresh === d.pages) return { pill: h("span", { class: "pill grey" }, "Not transcribed yet"), go: "Open", href: `#/review/${d.id}/1`, group: "active" };
  if (d.fresh > 0 && !d.flags) return { pill: h("span", { class: "pill grey" }, `${plural(d.fresh, "page")} not started`), go: "Open", href: `#/review/${d.id}/1`, group: "active" };
  if (d.errors > 0 && d.ready === 0) return { pill: h("span", { class: "pill red" }, "Could not be transcribed"), go: "Open", href: `#/doc/${d.id}`, group: "review" };
  if (d.flags > 0) return { pill: h("span", { class: "pill amber" }, plural(d.flags, "line") + " to review"), go: "Review", href: `#/review/${d.id}/1`, group: "review" };
  if (d.errors > 0) return { pill: h("span", { class: "pill red" }, plural(d.errors, "page") + " not transcribed"), go: "Open", href: `#/doc/${d.id}`, group: "review" };
  return { pill: h("span", { class: "pill green" }, "Finished"), go: "Export", href: `#/export/${d.id}`, group: "done" };
}

async function viewLibrary() {
  const alive = guard();
  let docs = [], engine = null, importing = "", confirmId = null, over = false;
  const picker = h("input", { type: "file", multiple: true, class: "sr", "aria-label": "Choose scans, photos, PDFs or Traslado files",
    accept: ".pdf,.jpg,.jpeg,.png,.tif,.tiff,.bmp,.gif,.webp,.heic,.heif,.traslado,application/pdf,image/*", onchange: e => { upload(e.target.files); e.target.value = ""; } });
  picker.__persist = true;

  let dl = null, up = S.app.update || null, fitNote = null, queueN = 0;
  async function load() { const r = await api("GET", "/api/docs"); docs = r.docs; engine = r.engine; dl = r.download || dl; up = r.update || up; fitNote = r.model_fit || null; queueN = r.queue || 0; }
  async function upDo(path, body) { try { const r = await api("POST", path, body); if (r.update) { up = r.update; S.app.update = up; } } catch (e) { toast(e.message); } draw(); }
  function updateCard() {
    /* a newer version is published: say so once per version, with the installer for this computer */
    if (!up || !up.on || !up.show || !up.found) return null;
    const f = up.found, mb = f.asset ? ` (${Math.round(f.asset.size / 1e6)} MB)` : "";
    return h("div", { class: "getmodel update" },
      h("div", { class: "grow" }, h("b", {}, `Traslado ${f.version} is available`),
        h("div", { class: "hint" }, `You have ${up.current}. ${f.asset ? "The download opens in your browser; install it over this copy." : "There is no installer for this computer in that release; its page has what there is."} Your documents and settings stay as they are.`)),
      h("button", { class: "btn", onclick: () => upDo("/api/update/skip") }, "Skip this version"),
      h("button", { class: "btn", onclick: () => upDo("/api/update/open", { what: "page" }) }, "What's new"),
      f.asset ? h("button", { class: "btn primary", onclick: () => upDo("/api/update/open", { what: "asset" }) }, "Download" + mb) : null);
  }
  async function getModel(on) { try { dl = (await api(on ? "POST" : "DELETE", "/api/model/download")).download; } catch (e) { toast(e.message); } draw(); }
  function modelCard() {
    /* no model on this computer: the default one is offered, and its download shown while it runs */
    const es = engine ? engine.state : "idle";
    if (!dl || dl.present || !(dl.wanted || ["working", "error", "stopped"].includes(dl.state))) return null;
    const pct = dl.total ? Math.min(100, 100 * dl.got / dl.total) : 0, gb = v => (v / 1e9).toFixed(1);
    return h("div", { class: "getmodel" },
      h("div", { class: "grow" }, h("b", {}, dl.state === "working" ? `Downloading ${dl.label}` : "No model on this computer yet"),
        dl.state === "working"
          ? [h("div", { class: "bar", role: "img", "aria-label": `${Math.round(pct)}% downloaded` }, h("span", { style: `width:${pct.toFixed(1)}%` })),
             h("div", { class: "hint" }, `${gb(dl.got)} of ${gb(dl.total)} GB · ${dl.file}. Pages wait until it is here; you can keep importing.`)]
          : h("div", { class: "hint" }, dl.state === "error" ? dl.error : `Traslado can download ${dl.label}: ${dl.gb} GB, from Hugging Face (${dl.repo}). It needs ${dl.needs}.${dl.state === "stopped" ? " The download was stopped and carries on from where it is." : ""} Or choose a model of your own in Settings.`)),
      dl.state === "working" ? h("button", { class: "btn", onclick: () => getModel(false) }, "Stop")
        : h("button", { class: "btn primary", onclick: () => getModel(true) }, dl.state === "stopped" || dl.state === "error" ? "Carry on downloading" : `Download ${dl.label}`));
  }
  async function upload(files) {
    files = [...(files || [])];
    if (!files.length || importing) return;
    importing = files.length === 1 ? `Importing ${files[0].name}…` : `Importing ${files.length} files…`;
    draw();
    const fd = new FormData();
    files.forEach(f => fd.append("files", f, f.name));
    try {
      const r = await api("POST", "/api/docs", fd);
      importing = "";
      const said = [...(r.messages || []), ...(r.problems || [])];
      if (said.length) toast(said.join(" "));
      if (r.shared) { await load(); draw(); } else nav(`#/doc/${r.doc.id}`);
    } catch (e) { importing = ""; toast(e.message); draw(); }
  }
  async function remove(id) { try { await api("DELETE", `/api/docs/${id}`); } catch (e) { toast(e.message); } confirmId = null; await load(); draw(); }

  function draw() {
    if (!alive()) return;                                  // another screen is open now
    const rows = docs.map(d => ({ d, s: docStatus(d) }));
    const count = g => rows.filter(r => r.s.group === g).length;
    const q = S.search.trim().toLowerCase();
    const shown = rows.filter(r => (!q || r.d.name.toLowerCase().includes(q)));
    const be = S.app.backend, es = engine ? engine.state : "idle";
    const keepFocus = document.activeElement && document.activeElement.id === "search";
    mount(
      h("div", { class: "toolbar tb2 lib" }, h("div", { class: "title" }, h("h1", {}, "Traslado")),
        h("label", { class: "sr", for: "search" }, "Search documents"),
        h("input", { id: "search", type: "search", value: S.search, placeholder: "Search documents", style: "flex:0 1 260px;min-height:34px",
                     oninput: e => { S.search = e.target.value; draw(); } }),
        h("span", { class: "tgrow" }),                      // the queue, the model and Import stand at the right
        modelQueue(engine, draw, queueN ? { text: (engine && engine.state === "working" && engine.message) || `${plural(queueN, "request")} in line`, eta: "", pct: 0, n: queueN } : null, null),
        h("button", { class: "btn tile exp", onclick: () => picker.click() }, svg("M8 10V2M5 5l3-3 3 3M3 13h10", 18), h("span", {}, "Import")), picker),
      queueBox(""),
      h("div", { class: "body wrap" },
        h("div", { class: "main" }, h("div", { class: "inner full" },
          h("h2", { class: "big" }, "Documents"),
          updateCard(),
          modelCard(),
          fitNote ? h("div", { class: "getmodel", style: "border-color:var(--amber-line);background:var(--amber-bg2)" },
            h("div", { class: "grow" }, h("b", {}, `${fitNote.label} may not run well on this computer`), h("div", { class: "hint" }, fitNote.text + (fitNote.pick ? ` ${fitNote.pick} suits this computer better.` : ""))),
            h("a", { class: "btn", href: "#/settings" }, "Choose a model")) : null,
          h("div", { class: "drop" + (over ? " over" : "") },
            importing ? [h("span", { class: "spinner" }), h("div", { class: "t" }, importing), h("div", { class: "hint" }, "Long PDFs take a little while to turn into pages.")]
              : [svg(ICON.up, 34), h("div", { class: "t" }, "Drop scans, photos or PDFs here"),
                 h("button", { class: "btn", onclick: () => picker.click() }, "Choose files…")]),
          docs.length ? h("div", { class: "shelf" }, shown.length ? shown.map(({ d, s }) =>
            h("div", { class: "dcard", "data-k": d.id },
              h("button", { class: "open", title: `${d.name} · all its pages`, onclick: () => nav(`#/doc/${d.id}`) },
                h("span", { class: "pic" }, h("img", { src: coverUrl(d), alt: "", loading: "lazy", draggable: "false" }),
                  d.active > 0 ? h("span", { class: "bar", role: "img", "aria-label": `${d.ready} of ${d.pages} pages transcribed` }, h("span", { style: `width:${Math.round(100 * d.ready / Math.max(1, d.pages))}%` })) : null),
                h("b", {}, d.name),
                h("span", { class: "meta" }, d.active > 0 && d.eta != null ? fmtDur(steady("lib:" + d.id, d.eta)) + " left" : plural(d.pages, "page") + (d.sections ? ` \u00b7 ${plural(d.sections, "section")}` : "")),
                s.pill),
              confirmId === d.id
                ? h("span", { class: "del on" }, h("button", { class: "btn small danger", onclick: () => remove(d.id) }, "Delete"), h("button", { class: "btn small", onclick: () => { confirmId = null; draw(); } }, "Cancel"))
                : h("button", { class: "del", "aria-label": `Delete ${d.name}`, title: "Delete this document", onclick: () => { confirmId = d.id; draw(); } }, "×")))
            : h("div", { class: "empty" }, "No documents match."))
            : h("div", { class: "empty" }, "Nothing here yet. Import a scan, a phone photo or a PDF to begin."),
          h("div", { class: "hint" }, "Documents and their text are kept on this computer and are not sent anywhere.")))));
    if (keepFocus) { const s = document.getElementById("search"); s.focus(); s.setSelectionRange(s.value.length, s.value.length); }
  }

  const stopDrag = e => { e.preventDefault(); };
  const onOver = e => { e.preventDefault(); if (!over) { over = true; draw(); } };
  const onLeave = e => { if (e.relatedTarget === null && over) { over = false; draw(); } };
  const onDrop = e => { e.preventDefault(); over = false; upload(e.dataTransfer.files); };
  window.addEventListener("dragover", onOver); window.addEventListener("dragleave", onLeave);
  window.addEventListener("drop", onDrop); window.addEventListener("dragenter", stopDrag);
  const timer = setInterval(async () => {
    if (confirmId || importing || over) return;
    try { const before = JSON.stringify([docs, engine && engine.state, dl]); await load(); if (JSON.stringify([docs, engine && engine.state, dl]) !== before) draw(); } catch (e) { /* next tick */ }
  }, 2000);
  alive.cleanup = () => { clearInterval(timer); window.removeEventListener("dragover", onOver); window.removeEventListener("dragleave", onLeave);
    window.removeEventListener("drop", onDrop); window.removeEventListener("dragenter", stopDrag); };
  await load();
  draw();
}

// ---------------------------------------------------------------------------------------------- processing
const KINDS = [["new", "not started"], ["waiting", "waiting"], ["reading", "transcribing"], ["checking", "checking"], ["flag", "to review"], ["ready", "transcribed"], ["checked", "checked"], ["err", "not transcribed"]];
function pageLegend(pages) {
  /* how many pages are in each state, in the colours the cards use */
  const count = {};
  pages.forEach(p => { const k = pageLabel(p).kind; count[k] = (count[k] || 0) + 1; });
  return h("div", { class: "legend" }, KINDS.filter(([k]) => count[k]).map(([k, word]) => h("span", { class: "lg s-" + k, "data-k": k }, h("i", {}), `${count[k]} ${word}`)));
}
/* A page's state under its picture: in words where they fit, and where they do not, as a symbol (with the count, for
   lines to review) instead of words cut short. Whether they fit is measured after drawing (fitCaps) and remembered by
   page, so the next drawing is right at once. */
const STATE_ICO = { flag: "M4 14V2.5M4 3h8l-2 3 2 3H4", checked: "M3 8.5l3.2 3.2L13 4.5", ready: "M3.5 1.5h6l3 3v10h-9zM9.5 1.5v3h3M5.5 8h5M5.5 10.5h5",
  reading: "M2.5 13.5l1-3.6L11 2.4l2.6 2.6-7.5 7.5zM9.6 3.8l2.6 2.6", checking: "M7 2.5a4.5 4.5 0 1 0 0 9 4.5 4.5 0 0 0 0-9zM10.3 10.3l3.2 3.2",
  err: "M8 2.5 14 13H2zM8 6.5v3M8 11.2v.3", new: "M8 3a5 5 0 1 0 0 10A5 5 0 0 0 8 3z", waiting: "M8 2.5a5.5 5.5 0 1 0 0 11 5.5 5.5 0 0 0 0-11zM8 5v3.2l2 1.3" };
const capTight = new Map();
function stateCap(n, l) {
  const was = capTight.get(n), short = l.kind === "flag" ? String(parseInt(l.text, 10) || "") : "";
  return h("span", { class: "pst" + (was && was.text === l.text && was.tight ? " tight" : ""), "data-n": n, "data-text": l.text, title: l.text },
    svg(STATE_ICO[l.kind] || STATE_ICO.waiting, 14), short ? h("em", { class: "short" }, short) : null, h("em", { class: "full" }, l.text));
}
let capCtx = null, capFont = "", capWide = new Map();
function fitCaps() {
  /* Everything is read first and written after: a class changed between two measurements would have the browser lay
     the whole list out again for every page (which is what made dragging the list's width slow in a long document). */
  const all = document.querySelectorAll(".prow .pn .pst"); if (!all.length) return;
  const first = all[0].querySelector("em.full") || all[0], grid = !!all[0].closest(".plist.grid");
  const font = getComputedStyle(first).font, cs = getComputedStyle(all[0]), pad = parseFloat(cs.paddingLeft) + parseFloat(cs.paddingRight);
  capCtx = capCtx || document.createElement("canvas").getContext("2d");
  if (font !== capFont) { capFont = font; capWide = new Map(); }
  capCtx.font = font;
  const todo = [];
  for (const sp of all) {
    const w = sp.clientWidth; if (!w) continue;
    const text = sp.getAttribute("data-text") || "";
    let need = capWide.get(text); if (need == null) { need = capCtx.measureText(text).width + 2; capWide.set(text, need); }
    const room = grid ? w - pad : sp.closest(".prow").getBoundingClientRect().right - sp.parentElement.getBoundingClientRect().left - 10;
    const tight = need > room;
    capTight.set(+sp.getAttribute("data-n"), { text, tight });
    if (sp.classList.contains("tight") !== tight) todo.push([sp, tight]);
  }
  for (const [sp, tight] of todo) sp.classList.toggle("tight", tight);
}
function pageLabel(p) {
  const flags = p.lines.filter(l => l.status === "flag").length;
  /* kind: one of seven states, each with its own colour (KINDS) */
  if (p.state === "ready") return flags ? { cls: "flag", kind: "flag", text: `${flags} to review` }
    : (p.checked ? { cls: "ready", kind: "checked", text: "\u2713 Checked" } : { cls: "ready", kind: "ready", text: "Transcribed" });
  if (p.state === "reading") return { cls: "now", kind: "reading", text: "Transcribing" };
  if (p.state === "checking") return { cls: "now", kind: "checking", text: "Checking" };
  if (p.state === "error") return { cls: "err", kind: "err", text: "Not transcribed" };
  if (p.state === "new") return { cls: "new", kind: "new", text: "Not started" };
  return { cls: "", kind: "waiting", text: "Waiting" };
}

async function viewDoc(id) {
  /* the document has one screen now: its pages, its text and its tools together */
  return viewReview(id);
}

// ---------------------------------------------------------------------------------------------- review
function wordDiff(a, b) {
  /* -> [aParts, bParts] of [text, changed]; a longest-common-subsequence over words */
  const A = a.split(/\s+/).filter(Boolean), B = b.split(/\s+/).filter(Boolean);
  const m = A.length, n = B.length, L = Array.from({ length: m + 1 }, () => new Array(n + 1).fill(0));
  for (let i = m - 1; i >= 0; i--) for (let j = n - 1; j >= 0; j--) L[i][j] = A[i] === B[j] ? L[i + 1][j + 1] + 1 : Math.max(L[i + 1][j], L[i][j + 1]);
  const oa = [], ob = [];
  let i = 0, j = 0;
  while (i < m || j < n) {
    if (i < m && j < n && A[i] === B[j]) { oa.push([A[i], false]); ob.push([B[j], false]); i++; j++; }
    else if (j < n && (i === m || L[i][j + 1] >= L[i + 1][j])) { ob.push([B[j], true]); j++; }
    else { oa.push([A[i], true]); i++; }
  }
  return [oa, ob];
}
const diffNodes = (parts, tag) => parts.flatMap(([t, ch], k) => [k ? " " : "", ch ? h(tag, {}, t) : t]);

function describeEvent(e) {
  /* one change from a document's history, in words */
  const d = e.data || {}, who = e.who || "The model";
  const at = e.page ? (e.line ? `line ${e.line} on page ${e.page}` : `page ${e.page}`) : "";
  const quote = d.text ? `: “${d.text.length > 70 ? d.text.slice(0, 70) + "…" : d.text}”` : "";
  switch (e.kind) {
    case "line": return `${who} ${{ accept: "accepted the suggestion for", keep: "kept the first transcription of", edit: "edited", restore: "restored an earlier text of", reopen: "reopened" }[d.action] || "changed"} ${at}${quote}`;
    case "checked": return `${who} marked ${at} ${d.checked ? "checked" : "not checked"}`;
    case "reread": return `${who} asked for ${at} to be transcribed again`;
    case "vocab": return d.source === "model" ? `The model built the list of keywords and entities (${plural(d.items || 0, "entity", "entities")})` : `${who} edited the list of keywords and entities (${plural(d.items || 0, "entry", "entries")})`;
    case "tagged": return `${plural(d.pages || 0, "page")} tagged with the list of keywords and entities`;
    case "region": return `${who} transcribed a marked area of page ${e.page} again${d.removed && d.removed.length ? `, replacing ${plural(d.removed.length, "line")}` : ", adding to the page"}${quote}`;
    case "note": return d.note ? `${who} left a note for the model on page ${e.page}: “${d.note.length > 70 ? d.note.slice(0, 70) + "…" : d.note}”` : `${who} removed the note for the model on page ${e.page}`;
    case "read": return `Page ${e.page} transcribed${d.model ? " by " + d.model : ""} (${plural(d.lines || 0, "line")})`;
    case "outline": return d.source === "model" ? `The model worked out the structure (${plural((d.sections || []).length, "section")})` : `${who} edited the structure (${plural((d.sections || []).length, "section")})`;
    case "rename": return `${who} renamed the document to “${d.name}”`;
    case "options": return `${who} changed how the document is transcribed`;
    case "shared": return `${who} saved a copy to share`;
    case "opened": return `${who} opened the copy shared by ${d.from || "someone"}`;
    case "merge": return `${who} merged ${plural(d.changes || 0, "change")}${d.from ? " by " + d.from : ""}${d.pages ? ` and ${plural(d.pages, "page")}` : ""}`;
    case "created": return `${who} imported the document`;
    default: return `${who}: ${e.kind}`;
  }
}

async function viewReview(id, pageArg, tabArg) {
  const alive = guard();
  let doc, sum, engine, n = Math.max(1, parseInt(pageArg, 10) || 1), sel = null, editing = null, zoom = S.reviewZoom || "fit", overlay = false, fitW = 0;
  function fitWidth() {
    /* the width at which the whole page is visible in the pane: as tall as the pane allows, never wider than it */
    const sw = root.querySelector(".scanwrap"), p = page();
    if (!sw || !p) return 0;
    return Math.max(120, Math.floor(Math.min(sw.clientWidth - 40, (sw.clientHeight - 40) * (p.w || 3) / (p.h || 4))));
  }
  function fitSheet() {
    if (zoom !== "fit") return;
    const w = fitWidth(), sh = root.querySelector(".sheet");
    if (w && sh && Math.abs(w - fitW) > 1) { fitW = w; sh.style.width = w + "px"; if (overlay) fitOverlay(); }
  }
  let wheelSum = 0, wheelAt = 0;
  function zoomWheel(e) {
    /* Ctrl (or Cmd) and the wheel, or a pinch on a trackpad, zoom the scan; the place under the pointer stays under it */
    if (!e.ctrlKey && !e.metaKey) return;
    e.preventDefault();
    if (e.timeStamp - wheelAt > 400) wheelSum = 0;
    wheelAt = e.timeStamp; wheelSum += e.deltaMode === 1 ? e.deltaY * 30 : e.deltaY;
    if (Math.abs(wheelSum) < 30) return;
    const step = wheelSum < 0 ? 10 : -10; wheelSum = 0;
    const sw = root.querySelector(".scanwrap"), sh = sw && sw.querySelector(".sheet"); if (!sh) return;
    const r = sh.getBoundingClientRect(), w = sw.getBoundingClientRect(), fx = (e.clientX - r.left) / Math.max(1, r.width), fy = (e.clientY - r.top) / Math.max(1, r.height), was = zoom;
    setZoom(step); if (zoom === was) return;
    const keep = () => { const s2 = root.querySelector(".scanwrap"), h2 = s2 && s2.querySelector(".sheet"); if (!h2) return; const q = h2.getBoundingClientRect();
      s2.scrollLeft += q.left + fx * q.width - e.clientX; s2.scrollTop += q.top + fy * q.height - e.clientY; };
    keep(); requestAnimationFrame(keep);
  }
  function setZoom(step) {
    if (step === "fit") zoom = "fit";
    else { const sw = root.querySelector(".scanwrap"), unit = Math.abs(step) < 25 ? 10 : 25, now = zoom === "fit" ? Math.round(100 * (fitW || fitWidth()) / Math.max(1, sw.clientWidth - 40) / unit) * unit : zoom;
      zoom = Math.max(25, Math.min(300, now + step)); }
    S.reviewZoom = zoom; fitW = 0; draw();
  }
  let tab = tabArg === "again" || tabArg === "config" || S.reviewTab === "config" ? "config" : "text", lineHist = null, firstDraw = true;
  // ---- the structure, kept beside the list of sections: folded until asked for, edited as one text
  let stOpen = false, stText = null, stLocks = new Set(), stDirty = false, depth = 3;
  try { depth = Math.max(1, Math.min(3, +(localStorage.getItem("traslado.depth") || 3))); } catch (e) { /* no storage here */ }
  if (tabArg === "structure") stOpen = true;
  const setStOpen = on => { stOpen = on; try { localStorage.setItem("traslado.stopen", on ? "1" : "0"); } catch (e) { /* fine */ } };
  // How wide the page list is, in pixels: its right edge is dragged. A narrow list is one page per row; wider, the
  // pages are shown as cards, as many across as fit, growing with the list.
  const MINPW = 168;      // the narrowest the page list goes: a row still holds its number and its longest label ("Not transcribed")
  /* Following the model: while pages are being transcribed, go to each page as the model starts on it. followPref is
     the document's setting (kept); follow is what is happening now. Opening another page by hand stops the following
     without changing the setting, the way a chat stops scrolling along when you scroll up; the control on the progress
     bar (or F) takes it up again. */
  let pw = MINPW, cols = 1, wall = false, follow = true, followPref = true, byModel = false, sizing = null;
  function setFollow(on, keep) {
    follow = on;
    if (keep) { followPref = on; try { localStorage.setItem("traslado.follow." + id, on ? "1" : "0"); } catch (x) { /* fine */ } }
    if (on && engine && engine.doc === id && engine.page && engine.page !== n && engine.state === "working") { byModel = true; goPage(engine.page); byModel = false; reveal("both"); return; }
    draw();
  }
  let hideScan = !!S.hideScan, hideText = !!S.hideText;      // either pane can be folded away; with the scan folded the pages take its room
  const setFold = (which, on) => { if (which === "scan") { hideScan = on; S.hideScan = on; } else { hideText = on; S.hideText = on; } fitW = 0; hidePop(); draw(); if (!on) reveal("both"); };
  const foldBtn = (cls, label, on, glyph) => h("button", { class: "fold " + cls, "aria-label": label, title: label, onclick: on }, glyph);
  let tw = 520;                                              // the transcription's width: its own, whatever the scan does
  try { pw = Math.max(MINPW, +(localStorage.getItem("traslado.pw") || MINPW)); tw = Math.max(300, +(localStorage.getItem("traslado.tw") || 520)); } catch (e) { /* no storage here */ }
  /* While the index is edited its pane is as wide as its longest line needs (within what the window can spare), so
     no line has to be scrolled sideways. */
  let stMeasure = null;
  function stWidth() {
    const ta = document.getElementById("sttext"), text = stText != null ? stText : (ta ? ta.value : "");
    stMeasure = stMeasure || document.createElement("canvas").getContext("2d");
    stMeasure.font = ta ? getComputedStyle(ta).font : '13px ui-monospace, "SF Mono", Menlo, Consolas, monospace';
    const longest = Math.max(0, ...String(text || "").split("\n").map(l => stMeasure.measureText(l.replace(/\t/g, "  ")).width));
    return Math.round(Math.max(440, Math.min(longest + 9 + 34 + 2 + 20 + 22, Math.max(440, window.innerWidth - 560))));      // (440: the Sections row with its two buttons on one line)
  }
  /* The index opens as wide as its longest line asks, so that every section and summary is read whole on one line
     (up to what the window can give: only then is a title cut short). */
  let tocMemo = { key: "", w: 320 };
  function tocWidth() {
    const parts = railParts(), key = window.innerWidth + "|" + parts.map(p => p.level + p.label + p.from + "-" + p.to).join("\n");
    if (tocMemo.key === key) return tocMemo.w;
    stMeasure = stMeasure || document.createElement("canvas").getContext("2d");
    const fam = getComputedStyle(document.body).fontFamily;
    let longest = 0;
    parts.forEach(p => { stMeasure.font = `${p.level === 1 && p.named ? 700 : 500} 13px ${fam}`; const lab = stMeasure.measureText(p.label).width;
      stMeasure.font = `400 13px ${fam}`; const rg = stMeasure.measureText(p.from === p.to ? String(p.from) : `${p.from}–${p.to}`).width;
      longest = Math.max(longest, [0, 8, 20, 32][p.level] + lab * 1.03 + 6 + rg + 6 + 6 + 8 + 2); });
    tocMemo = { key, w: Math.round(Math.max(320, Math.min(longest + 12 + 16 + 4, Math.max(320, window.innerWidth - 420)))) };      // (320: the head with Pin and Edit in words)
    return tocMemo.w;
  }
  const railW = () => stOpen ? stWidth() : (railOpen() ? tocWidth() : 34);
  const maxTw = () => Math.max(300, window.innerWidth - railW() - (hideScan ? 300 : pw + 9 + 300) - 9);
  const colsFor = w => w < 246 ? 1 : Math.floor((w - 18 + 8) / 118);      // cards only once two of full width fit: narrower ones would not hold their labels
  const maxPw = () => Math.max(MINPW, window.innerWidth - railW() - (hideText ? 0 : Math.min(tw, 640) + 9) - 300);
  const sizeDown = (e, which) => { if (e.button !== 0) return; e.preventDefault(); const el = root.querySelector(which === "text" ? ".pane.text" : ".pcol");
    sizing = { x: e.clientX, w: el ? el.getBoundingClientRect().width : (which === "text" ? tw : pw), which: which || "pages" }; document.body.classList.add("sizing");
    // One page is held at its height on the screen while the list is resized, so the eye can stay on it as the pages
    // rearrange: the open page if it is in view, else the page nearest the pointer.
    const list = root.querySelector(".plist");
    if (list) { const lr = list.getBoundingClientRect(), rows = [...list.querySelectorAll(".prow")].filter(r => { const b = r.getBoundingClientRect(); return b.bottom > lr.top && b.top < lr.bottom; });
      const mid = r => { const b = r.getBoundingClientRect(); return Math.abs((b.top + b.bottom) / 2 - e.clientY); };
      const hold = rows.find(r => r.getAttribute("aria-current") === "true") || rows.sort((a, b) => mid(a) - mid(b))[0];
      if (hold) sizing.hold = { page: hold.dataset.page, top: hold.getBoundingClientRect().top - lr.top }; } };
  function holdPage() {
    const hd = sizing && sizing.hold, list = root.querySelector(".plist"), row = hd && list && list.querySelector(`.prow[data-page="${hd.page}"]`);
    if (row) list.scrollTop += (row.getBoundingClientRect().top - list.getBoundingClientRect().top) - hd.top;
  }
  /* Dragging a divider: the pane is given its new width at once, straight on the element (the browser lays it out again,
     which is quick), and the screen is drawn again only when the pointer rests for a moment and when it lets go. Drawing
     everything again at every move of the pointer took a twentieth of a second or more with a long list of entities
     or pages, which is what made the divider trail behind the hand. */
  let sizeRaf = 0, sizeLater = 0;
  const sizeShow = () => { sizeRaf = 0; if (!sizing) return;
    if (sizing.which === "text") { const el = root.querySelector(".pane.text"); if (el) el.style.flex = `0 0 ${tw}px`; }
    else { const el = root.querySelector(".pcol"); if (el) el.style.flexBasis = pw + "px"; }
    holdPage();
    clearTimeout(sizeLater); sizeLater = setTimeout(() => { if (sizing && alive()) { draw(); holdPage(); } }, 90); };
  const sizeMove = e => { if (!sizing) return;
    if (sizing.which === "text") { const w = Math.round(Math.max(300, Math.min(maxTw(), sizing.w - (e.clientX - sizing.x)))); if (w === tw) return; tw = w; fitW = 0; }
    else { const w = Math.round(Math.max(MINPW, Math.min(maxPw(), sizing.w + e.clientX - sizing.x))); if (w === pw) return; pw = w; }
    if (!sizeRaf) sizeRaf = requestAnimationFrame(sizeShow); };
  const sizeUp = () => { if (!sizing) return; clearTimeout(sizeLater); if (sizeRaf) { cancelAnimationFrame(sizeRaf); sizeRaf = 0; } const was = sizing; sizing = null; document.body.classList.remove("sizing"); try { localStorage.setItem("traslado.pw", String(pw)); localStorage.setItem("traslado.tw", String(tw)); } catch (e) { /* fine */ } saveView(); draw(); sizing = was; holdPage(); sizing = null; };
  const saveView = () => { try { localStorage.setItem("traslado.view." + id, JSON.stringify({ n })); } catch (e) { /* fine */ } };
  let wallN = 0;
  function wallCols() {
    /* how many pages fit across the wall, from the room it has */
    const el = root.querySelector(".pcol.wall .plist"), w = el ? el.clientWidth : Math.max(400, window.innerWidth - 260 - (hideText ? 0 : 480));
    wallN = Math.max(2, Math.floor((w - 36 + 10) / (132 + 10)));
    return wallN;
  }
  const setCols = k => { cols = Math.max(1, Math.min(6, k)); S.reviewCols = cols; saveView(); draw(); };
  const setWall = on => { wall = on; S.reviewWall = on; dock = true; saveView(); hidePop(); draw(); if (!on) reveal("both"); const r = root.querySelector('.prow[aria-current="true"]'); if (r) r.scrollIntoView({ block: "nearest" }); };
  let keysOpen = !!S.keysOpen;
  const SHORTCUTS = [
    ["Pages", [["← →", "Previous and next page"], ["Home / End", "First and last page"], ["N", "Next line waiting for review"], ["T", "Overlay transcription on and off"], ["Ctrl + scroll", "Zoom the scan in and out"], ["B", "Bookmark the page, or take the bookmark off"], ["F", "While pages are being transcribed: follow the model, or stay here"],
               ["Ctrl+A", "Select every page (again to let go)"], ["Shift-click / Ctrl-click", "Select a run of pages / add or remove one"], ["Double-click a page", "Open or fold the scan"]]],
    ["Reviewing a line", [["↑ ↓", "Previous and next line"], ["A", "Accept the suggestion"], ["K", "Keep the original"], ["E", "Type the line yourself"]]],
    ["Editing the page text", [["Enter", "New paragraph; inside a line, break it in two"], ["Tab / Shift+Tab", "Indent the line, or bring it back"], ["Backspace at a line's start", "Take off its indentation, then its paragraph break"],
               ["Esc", "Put unsaved typing back"], ["Ctrl-click a line", "Select lines to delete together"], ["Delete", "Delete the selected lines"]]],
    ["Everywhere", [["Ctrl+Z", "Undo (inside the text: the text's own undo)"], ["Ctrl+Y or Ctrl+Shift+Z", "Redo"], ["Esc", "Let go of a selection, cancel what is being drawn, or remove the box drawn on the scan"], ["Delete", "Remove the chosen mask"]]],
    ["Searching", [["#", "In “Words in the text”: suggests keywords and bookmarks"], ["Tab or Enter", "Complete the suggestion"], ["↑ ↓", "Move through the suggestions"]]],
    ["Excluding an area", [["Click", "Place a corner"], ["Enter or double-click", "Close the shape"], ["Backspace", "Take the last corner back"], ["Alt", "Place or drag a corner without snapping"]]]];
  let pageMarks = true;                                       // the pages coloured by their state
  try { pageMarks = localStorage.getItem("traslado.pagemarks") !== "0"; } catch (e) { /* no storage here */ }
  let stInfo = !!S.stInfo;      // the index editor's notes on how an entry is written: folded until asked for
  let structOn = true; try { structOn = localStorage.getItem("traslado.struct") !== "0"; } catch (x) { /* fine */ }      // the index's titles shown in the transcription
  let marks = true, docOpen = !!S.cfgDocOpen;      // line-status highlighting; the settings' help texts; the document card
  try { marks = localStorage.getItem("traslado.marks") !== "0"; } catch (e) { /* no storage here */ }
  let blockText = S.blockText !== false;                     // page text is the usual view; line by line on request                             // the transcription as running text instead of a list of lines
  let drag = null, region = null, noteDraft = null, dragged = 0;     // a box being drawn on the scan; the marked area and what was read in it
  const BADGE = { flag: ["Review", "amber"], fixed: ["Corrected", "green"], kept: ["Kept", "grey"], edited: ["Edited", "blue"] };
  let renaming = false, confirmDelete = false, coverMenu = false, picking = false, loadedAt = 0, dock = true;
  const take = r => { doc = r.doc; sum = r.summary; engine = r.engine || engine; loadedAt = performance.now(); noteTurns(doc); };
  async function load() { take(await api("GET", `/api/docs/${id}`)); n = Math.min(n, doc.pages.length || 1); }
  const page = () => doc.pages[n - 1];
  const flagsOn = p => p.lines.filter(l => l.status === "flag");
  // (while the model works on the index, what it has found so far is shown as it grows, in place of the sections there were)
  /* The pages whose text the model is reading just now, for work other than transcription (the index, summaries,
     entities, categories, tagging, a question): the page list marks them, a whole section by its box. */
  function readingNow() {
    const out = new Set(), o = doc.outline || {};
    if (o.state === "working" && o.reading) for (let q = o.reading.from; q <= o.reading.to; q++) out.add(q);
    Object.values(doc.jobs || {}).forEach(j => { if (j.state === "working" && Array.isArray(j.reading)) j.reading.forEach(q => out.add(q)); });
    return out;
  }
  const outlineLive = () => (doc.outline.state === "working" || doc.outline.state === "queued") && Array.isArray(doc.outline.live);
  const sections = () => (outlineLive() ? doc.outline.live : doc.outline.sections) || [];
  function firstSel() { const p = page(); const f = flagsOn(p)[0]; sel = f ? f.id : (p.lines[0] ? p.lines[0].id : null); }
  function goPage(q, t) {
    /* another page of the same document: change what is shown in place, so the page list and the panes stay put */
    pageNoteOpen = false; focusArm = false; nb.page.saving = false; nb.page.name = ""; nb.page.title = ""; nb.page.from = ""; nb.page.arm = ""; nb.page.q = ""; nb.page.libOpen = false;
    if (t) { tab = t; S.reviewTab = t === "ask" ? "text" : t; }
    // a page opened by hand while the model is on another one: stop following it (the setting is not changed)
    if (!byModel && follow && sum.active > 0 && q !== n && !(engine && engine.doc === id && engine.page === q)) follow = false;
    n = Math.max(1, Math.min(doc.pages.length, q)); secSel = null; sel = null; editing = null; lineHist = null; drag = null; region = null; noteDraft = null; maskSel = null; editPts = null; poly = null; nodeDrag = null; guide = null; lineSel = new Set(); textSel = [];
    history.replaceState(null, "", `#/review/${id}/${n}`);
    saveView();
    fitW = 0;
    draw();
    const sw = root.querySelector(".scanwrap"), ls = root.querySelector(".lines");
    if (sw) sw.scrollTop = 0;
    if (ls) ls.scrollTop = 0;
    reveal("both");
  }
  const lineNo = l => page().lines.indexOf(l) + 1;
  function setTab(t) { tab = t; S.reviewTab = t; lineHist = null; dock = true; draw(); }

  // ---- undo and redo: each decision or typed change is remembered as the lines it touched, before and after
  const undone = [], redone = [];
  const snap = (pg, ids) => ids.map(i => { const l = pg.lines.find(x => x.id === i); return l ? { id: i, text: l.text, status: l.status, role: l.role, indent: l.indent || 0 } : null; }).filter(Boolean);
  function record(pn, before) {
    const pg = doc.pages[pn - 1], after = snap(pg, before.map(b => b.id));
    const ch = before.map(b => ({ id: b.id, a: b, b: after.find(x => x.id === b.id) })).filter(c => c.b && (c.a.text !== c.b.text || c.a.status !== c.b.status || c.a.role !== c.b.role || c.a.indent !== c.b.indent));
    if (ch.length) { undone.push({ page: pn, rid: pg.rid || "", ch }); if (undone.length > 300) undone.shift(); redone.length = 0; }
  }
  async function step(dir) {
    const from = dir < 0 ? undone : redone, to = dir < 0 ? redone : undone, word = dir < 0 ? "undo" : "redo";
    const en = from.pop();
    if (!en) { toast(`Nothing to ${word}.`); return; }
    const setLines = part => api("POST", `/api/docs/${id}/pages/${part.page}/lines`, { rid: part.rid, changes: part.ch.map(c => { const v = dir < 0 ? c.a : c.b; return { id: c.id, action: "set", text: v.text, status: v.status, role: v.role, indent: v.indent }; }) });
    if (en.carve) {                                          // words made a note: put back in their line, or made a note again
      try {
        if (dir < 0) { take(await api("POST", `/api/docs/${id}/pages/${en.page}/lines/remove`, { ids: en.carve.made }));
          take(await api("POST", `/api/docs/${id}/pages/${en.page}/lines`, { changes: [Object.assign({ action: "set" }, en.carve.was)] })); }
        else { const r = await api("POST", `/api/docs/${id}/pages/${en.page}/lines/${en.carve.was.id}/carve`, { start: en.carve.start, end: en.carve.end }); take(r); en.carve.made = r.made; }
      } catch (e) { toast(e.message); draw(); return; }
      to.push(en); toast(dir < 0 ? "The words are back in their line." : "Made a note again."); editing = null; lineHist = null;
      if (en.page !== n) { goPage(en.page); return; }
      sel = en.carve.was.id; draw(); return;
    }
    if (en.anchor) {                                         // a note's number moved: back where it was, or moved again
      const a = dir < 0 ? en.anchor.was : en.anchor.now;
      try { take(await api("POST", `/api/docs/${id}/pages/${en.page}/lines/${en.anchor.note}`, { action: "anchor", line: a ? a.line : null, at: a ? a.at : null })); }
      catch (e) { toast(e.message); draw(); return; }
      to.push(en); toast(dir < 0 ? "The note's number is back where it was." : "The note's number moved again.");
      if (en.page !== n) { goPage(en.page); return; }
      draw(); return;
    }
    if (en.split) {                                          // a line break typed inside a line: joined again, or broken again
      try {
        if (dir < 0) { take(await api("POST", `/api/docs/${id}/pages/${en.page}/lines/remove`, { ids: [en.split.made] }));
          take(await api("POST", `/api/docs/${id}/pages/${en.page}/lines`, { changes: [Object.assign({ action: "set" }, en.split.was)] })); }
        else { const r = await api("POST", `/api/docs/${id}/pages/${en.page}/lines/${en.split.was.id}/split`, { left: en.split.left, right: en.split.right, role: en.split.role, blank: en.split.blank }); take(r); en.split.made = r.made; }
      } catch (e) { toast(e.message); draw(); return; }
      to.push(en); toast(dir < 0 ? "Line joined again." : "Line broken again."); editing = null; lineHist = null;
      if (en.page !== n) { goPage(en.page); return; }
      sel = en.split.was.id; draw(); reveal("both"); return;
    }
    if (en.del) {                                            // lines taken off the page: put back where they were, or taken off again
      try { take(dir < 0 ? await api("POST", `/api/docs/${id}/pages/${en.page}/lines/insert`, { rid: en.rid, items: en.del })
                         : await api("POST", `/api/docs/${id}/pages/${en.page}/lines/remove`, { ids: en.del.map(x => x.line.id) })); } catch (e) { toast(e.message); draw(); return; }
      to.push(en); toast(`${dir < 0 ? "Put back" : "Removed again"}: ${plural(en.del.length, "line")} of page ${en.page}.`);
      editing = null; lineHist = null; lineSel = new Set();
      if (en.page !== n) { goPage(en.page); return; }
      if (dir < 0) sel = en.del[0].line.id;
      draw(); reveal("both"); return;
    }
    if (en.group) {                                          // one step over several pages (suggestions accepted on all of them)
      let bad = "";
      for (const part of en.group) { try { take(await setLines(part)); } catch (e) { bad = e.message; } }
      to.push(en);
      toast(bad ? `Some pages could not be changed: ${bad}` : `${dir < 0 ? "Undone" : "Done again"}: ${plural(en.group.reduce((t, x) => t + x.ch.length, 0), "line")} on ${plural(en.group.length, "page")}.`);
      editing = null; lineHist = null; draw(); return;
    }
    try {
      if (en.checked) take(await api("PATCH", `/api/docs/${id}/pages/${en.page}`, { checked: dir < 0 ? en.checked[0] : en.checked[1] }));
      else take(await setLines(en));
    } catch (e) { toast(e.message); draw(); return; }
    to.push(en);
    const what = en.checked ? `page ${en.page} ${(dir < 0 ? en.checked[0] : en.checked[1]) ? "marked checked" : "not marked checked"}` : (en.ch.length === 1 ? `line ${doc.pages[en.page - 1].lines.findIndex(l => l.id === en.ch[0].id) + 1} of page ${en.page}` : `${en.ch.length} lines of page ${en.page}`);
    toast(`${dir < 0 ? "Undone" : "Done again"}: ${what}.`);
    editing = null; lineHist = null;
    if (en.page !== n) { goPage(en.page); if (!en.checked) { sel = en.ch[0].id; draw(); reveal("both"); } showInList(); return; }
    if (!en.checked) sel = en.ch[0].id;
    draw(); reveal("both");
  }
  function undoKey(e) {
    /* Ctrl or Cmd with Z (undo), Y or Shift-Z (redo). While a line is being typed in, the keys undo the typing as usual. */
    const k = (e.key || "").toLowerCase();
    if (!(e.metaKey || e.ctrlKey) || e.altKey || (k !== "z" && k !== "y")) return false;
    const t = e.target;
    if (["INPUT", "TEXTAREA", "SELECT"].includes(t.tagName || "")) return false;
    if (t.isContentEditable) {
      const lid = t.getAttribute("data-line"), l = lid == null ? null : page().lines.find(x => String(x.id) === lid);
      if (!l || t.textContent.replace(/\s+/g, " ").trim() !== l.text) return false;
      t.blur();
    }
    e.preventDefault(); e.stopPropagation();
    step(k === "y" || e.shiftKey ? 1 : -1);
    return true;
  }
  function showInList() {
    /* bring the open page into view in the page list and its section into view in the Index, and point it out */
    const row = root.querySelector('.prow[aria-current="true"]');
    if (row) { row.scrollIntoView({ block: "center" }); row.classList.remove("ping"); void row.offsetWidth; row.classList.add("ping"); setTimeout(() => row.classList.remove("ping"), 1300); }
    const part = root.querySelector('.toc button[aria-current="true"]');
    if (part) part.scrollIntoView({ block: "nearest" });
    markRail();
  }
  // ---- several lines chosen in the text (Ctrl- or Shift-click), to take off the page together
  let lineSel = new Set();
  async function deleteLines(ids) {
    const p = page(), del = p.lines.map((l, k) => ({ at: k, line: l })).filter(x => ids.includes(x.line.id)).map(x => ({ at: x.at, line: JSON.parse(JSON.stringify(x.line)) }));
    if (!del.length) return;
    const first = p.lines.findIndex(l => ids.includes(l.id)), rid = p.rid || "", at0 = n;
    try { take(await api("POST", `/api/docs/${id}/pages/${n}/lines/remove`, { ids: del.map(x => x.line.id) })); } catch (e) { toast(e.message); draw(); return; }
    undone.push({ page: at0, rid, del }); redone.length = 0;
    lineSel = new Set(); editing = null; lineHist = null;
    const next = page().lines[Math.min(first, page().lines.length - 1)]; sel = next ? next.id : null;
    toast(`${plural(del.length, "line")} removed from the page.`, { label: "Undo", run: () => step(-1) });
    draw(); reveal("both");
  }
  function pickLine(l, e) {
    /* Ctrl or Cmd adds or lets go one line; Shift takes the run from the line the cursor is on */
    if (e.shiftKey && sel != null) { const ls = page().lines, a = ls.findIndex(x => x.id === sel), b = ls.findIndex(x => x.id === l.id);
      if (a >= 0 && b >= 0) for (let k = Math.min(a, b); k <= Math.max(a, b); k++) lineSel.add(ls[k].id); }
    else if (lineSel.has(l.id)) lineSel.delete(l.id); else { if (!lineSel.size && sel != null && sel !== l.id && e.shiftKey) lineSel.add(sel); lineSel.add(l.id); }
    if (document.activeElement && document.activeElement.isContentEditable) document.activeElement.blur();
    draw();
  }
  async function keepAll() {
    /* every line flagged with nothing suggested for it (a word that could not be made out): left as it is */
    const p = page(), ids = p.lines.filter(l => l.status === "flag" && !l.suggest).map(l => l.id);
    if (!ids.length) return;
    const before = snap(p, ids);
    try { take(await api("POST", `/api/docs/${id}/pages/${n}/lines`, { rid: p.rid || "", changes: ids.map(i => ({ id: i, action: "keep" })) })); } catch (e) { toast(e.message); return; }
    record(n, before);
    toast(`${plural(ids.length, "line")} left as ${ids.length === 1 ? "it is" : "they are"}.`, { label: "Undo", run: () => step(-1) });
    editing = null; lineHist = null; const f = flagsOn(page())[0]; if (f) sel = f.id;
    draw(); reveal("both");
  }
  async function acceptAll(reject) {
    /* every suggestion on this page: taken, or (reject) turned down, which keeps what was first transcribed */
    const p = page(), ids = p.lines.filter(l => l.status === "flag" && l.suggest).map(l => l.id);
    if (!ids.length) return;
    const before = snap(p, ids);
    try { take(await api("POST", `/api/docs/${id}/pages/${n}/lines`, { rid: p.rid || "", changes: ids.map(i => ({ id: i, action: reject === true ? "keep" : "accept" })) })); } catch (e) { toast(e.message); return; }
    record(n, before);
    const rest = flagsOn(page()).length;
    toast(`${reject === true ? "Rejected" : "Accepted"} ${plural(ids.length, "suggestion")} on this page${reject === true ? ": the first transcription stands" : ""}.${rest ? ` ${plural(rest, "line")} without a suggestion still to review.` : ""}`, { label: "Undo", run: () => step(-1) });
    editing = null; lineHist = null; const f = flagsOn(page())[0]; if (f) sel = f.id;
    draw(); reveal("both");
  }
  /* How long some pages will take, from what this computer has measured: the check pass alone for a review, the
     whole of a page for a transcription. -> seconds, or null when nothing has been measured yet. */
  function expect(kind, count) {
    const secs = k => doc.pages.map(q => ((q.stats || {})[k] || {}).seconds).filter(v => v > 0), avg = a => a.length ? a.reduce((t, v) => t + v, 0) / a.length : 0;
    const check = avg(secs("check")), read = avg(secs("read")), whole = (engine && engine.speed && engine.speed.sec_per_page) || (read ? read + check : 0);
    const per = kind === "recheck" ? (check || whole * 0.35) : whole;
    return per > 0 && count > 0 ? per * count : null;
  }
  const about = (kind, count) => { const t = expect(kind, count); return t ? ` · ${t < 50 ? "about " + Math.max(1, Math.round(t)) + " s" : fmtDur(t)}` : ""; };
  const suggOn = q => q.state === "ready" ? q.lines.filter(l => l.status === "flag" && l.suggest) : [];
  async function acceptMany(pages, reject) {
    /* every suggestion on these pages, taken or (reject) turned down, as one step that can be undone */
    const group = []; let bad = "";
    for (const k of pages) {
      const q = doc.pages[k - 1], ids = suggOn(q).map(l => l.id);
      if (!ids.length) continue;
      const before = snap(q, ids);
      try { take(await api("POST", `/api/docs/${id}/pages/${k}/lines`, { rid: q.rid || "", changes: ids.map(i => ({ id: i, action: reject ? "keep" : "accept" })) })); } catch (e) { bad = e.message; continue; }
      const now = doc.pages[k - 1], after = snap(now, ids);
      group.push({ page: k, rid: now.rid || "", ch: before.map(b => ({ id: b.id, a: b, b: after.find(x => x.id === b.id) })).filter(c => c.b) });
    }
    if (group.length) { undone.push({ group }); redone.length = 0; }
    const total = group.reduce((t, x) => t + x.ch.length, 0);
    toast(bad ? bad : (total ? `${reject ? "Rejected" : "Accepted"} ${plural(total, "suggestion")} on ${plural(group.length, "page")}${reject ? ": the first transcription stands" : ""}.` : "There were no suggestions on these pages."), total ? { label: "Undo", run: () => step(-1) } : undefined);
    editing = null; lineHist = null; draw();
  }
  function acceptAsk(reject) {
    /* from the page list: the selected pages, or with none selected every page of the document (asked first).
       reject: turn the suggestions down instead, which keeps what was first transcribed. */
    reject = reject === true;
    const pick = [...selPages].sort((x, y) => x - y), pages = (pick.length ? pick : doc.pages.map(q => q.n)).filter(k => suggOn(doc.pages[k - 1]).length);
    const total = pages.reduce((t, k) => t + suggOn(doc.pages[k - 1]).length, 0);
    if (!total) { toast(pick.length ? "No suggestions are waiting on the selected pages." : "No suggestions are waiting in this document."); return; }
    if (pick.length) { acceptMany(pages, reject); return; }
    toast(`${reject ? "Reject" : "Accept"} all ${plural(total, "suggestion")} on ${plural(pages.length, "page")} of this document?`, { label: reject ? "Reject them" : "Accept them", run: () => acceptMany(pages, reject) });
  }
  async function recheckPages(pages) {
    try { const r = await api("POST", `/api/docs/${id}/recheck`, { pages }); take(r); startGroup("recheck", r.rechecked); sel = null; } catch (e) { toast(e.message); }
    draw();
  }
  async function act(lid, body, stay) {
    const before = snap(page(), [lid]), at0 = n;
    try { take(await api("POST", `/api/docs/${id}/pages/${n}/lines/${lid}`, body)); } catch (e) { toast(e.message); return; }
    record(at0, before);
    editing = null; lineHist = null;
    if (stay) { draw(); return; }                            // typed in place: the selection stays where the person put it
    if (body.action !== "reopen" && body.action !== "restore") { const at = page().lines.findIndex(l => l.id === lid); const next = page().lines.find((l, k) => k > at && l.status === "flag") || flagsOn(page())[0]; if (next) sel = next.id; }
    draw(); reveal("both");
  }
  function nextFlag() {
    const p = page(), here = flagsOn(p);
    const at = p.lines.findIndex(l => l.id === sel);
    const after = p.lines.find((l, k) => l.status === "flag" && k > at);
    if (after) { sel = after.id; if (tab !== "text") tab = "text"; draw(); reveal("both"); showInList(); return; }
    for (let k = 1; k <= doc.pages.length; k++) {
      const q = doc.pages[(n - 1 + k) % doc.pages.length];
      if (q.state === "ready" && flagsOn(q).length && q.n !== n) { S.reviewTab = "text"; goPage(q.n, "text");
        const f = flagsOn(page())[0]; if (f) { sel = f.id; draw(); reveal("both"); }      // the line to review is selected, here and on the scan
        showInList(); return; }
    }
    if (here.length) { sel = here[0].id; if (tab !== "text") tab = "text"; draw(); reveal("both"); showInList(); } else toast("Nothing left to review in this document.");
  }
  function select(lid, from) { if (editing && editing !== lid) editing = null; if (lineHist && lineHist.lid !== lid) lineHist = null; sel = lid; draw(); reveal(from === "scan" ? "text" : "scan"); }
  function reveal(which) {
    if (which !== "scan") { const e = root.querySelector(".lr.sel, .w.sel"); if (e) e.scrollIntoView({ block: "nearest" }); }
    if (which !== "text") { const e = root.querySelector(".band.sel"); if (e) e.scrollIntoView({ block: "nearest" }); }
  }
  async function reread() { try { await saveDocNote(); await saveNote(); take(await api("POST", `/api/docs/${id}/pages/${n}/reread`)); sel = null; region = null; draw(); } catch (e) { toast(e.message); } }

  // ---- masks: areas of the scan painted over before the page is read (the facing page of a book, a stamp, a later note)
  async function setMasks(list, say) {
    try { take(await api("PUT", `/api/docs/${id}/pages/${n}/masks`, { masks: list })); } catch (e) { toast(e.message); return; }
    region = null;
    if (maskSel != null && (page().masks || [])[maskSel]) editPts = maskPts(page().masks[maskSel]); else { maskSel = null; editPts = null; }
    toast(say || "Masks changed. Transcribe the page again to apply them.", { label: "Transcribe again", run: reread });
    draw();
  }
  // A mask is a shape with corners. One is drawn by clicking its corners on the scan; a mask that is selected shows
  // its corners, which are dragged; the small marks between corners are dragged to make a new corner.
  let maskSel = null, editPts = null, poly = null, nodeDrag = null, guide = null, foldDocSay = "";
  const foldSay = {};
  const maskPts = m => m.pts ? m.pts.map(q => q.slice()) : [[m.x0, m.y0], [m.x1, m.y0], [m.x1, m.y1], [m.x0, m.y1]];
  const allNodes = (skipI) => (page().masks || []).flatMap((m, k) => (k === maskSel && editPts ? editPts : maskPts(m)).filter((_q, i) => !(k === maskSel && i === skipI)));
  function snapPt(x, y, others, e) {
    /* a corner snaps to the edges of the picture and into line with other corners; Alt places it freely */
    guide = null;
    if (e && e.altKey) return [Math.round(x), Math.round(y)];
    const r = root.querySelector(".sheet").getBoundingClientRect(), tx = 9000 / r.width, ty = 9000 / r.height;
    let gx = null, gy = null;
    for (const c of [0, 1000].concat(others.map(q => q[0]))) if (Math.abs(x - c) <= tx && (gx == null || Math.abs(x - c) < Math.abs(x - gx))) gx = c;
    for (const c of [0, 1000].concat(others.map(q => q[1]))) if (Math.abs(y - c) <= ty && (gy == null || Math.abs(y - c) < Math.abs(y - gy))) gy = c;
    guide = { x: gx, y: gy };
    return [Math.round(gx != null ? gx : x), Math.round(gy != null ? gy : y)];
  }
  function selectMask(k) { const m = (page().masks || [])[k]; if (!m) { maskSel = null; editPts = null; } else { maskSel = k; editPts = maskPts(m); } poly = null; draw(); }
  function startPoly() { if (hideScan) { hideScan = false; S.hideScan = false; fitW = 0; } poly = { pts: [], cur: null }; maskSel = null; editPts = null; region = null; drag = null; draw(); }
  function endPoly(keep) {
    const pts = poly ? poly.pts : []; poly = null; guide = null;
    if (!keep || pts.length < 3) { if (keep) toast("A mask needs at least three corners."); draw(); return; }
    const list = (page().masks || []).concat([{ pts, by: "user" }]);
    maskSel = list.length - 1; editPts = null;
    setMasks(list);
  }
  function polyClick(e) {
    const [x0, y0] = sheetPoint(e), r = root.querySelector(".sheet").getBoundingClientRect();
    const px = (a, b) => Math.hypot((a[0] - b[0]) * r.width / 1000, (a[1] - b[1]) * r.height / 1000);
    if (poly.pts.length >= 3 && px([x0, y0], poly.pts[0]) < 12) { endPoly(true); return; }      // back on the first corner: closed
    const pt = snapPt(x0, y0, allNodes().concat(poly.pts), e), last = poly.pts[poly.pts.length - 1];
    if (last && px(pt, last) < 5) return;                                                         // the second click of a double-click
    poly.pts.push(pt); poly.cur = pt; draw();
  }
  const saveEdit = () => setMasks((page().masks || []).map((m, k) => k === maskSel ? { pts: editPts, by: "user" } : m));
  const nodeDown = (e, i) => { if (e.button !== 0) return; e.stopPropagation(); e.preventDefault(); nodeDrag = { i, moved: false }; };
  const midDown = (e, i) => { if (e.button !== 0) return; e.stopPropagation(); e.preventDefault();
    const a = editPts[i], b = editPts[(i + 1) % editPts.length]; editPts.splice(i + 1, 0, [Math.round((a[0] + b[0]) / 2), Math.round((a[1] + b[1]) / 2)]); nodeDrag = { i: i + 1, moved: true }; draw(); };
  function removeNode(i) { if (!editPts || editPts.length <= 3) { toast("A mask keeps at least three corners. Remove the whole mask with its ×."); return; } editPts.splice(i, 1); saveEdit(); }
  const regSeen = {};
  // ---- figures: pictures found on the pages, each with its caption
  function figNums() {
    /* {figure id: its number in the document}, in page order */
    const out = {}; let k = 0;
    doc.pages.forEach(q => (q.figures || []).slice().sort((a, b) => a.y0 - b.y0 || a.x0 - b.x0).forEach(f => { out[f.id] = ++k; }));
    return out;
  }
  let figSel = null, figDraft = null;
  async function figAct(body, pn) {
    try { take(await api("POST", `/api/docs/${id}/pages/${pn || n}/figures`, body)); } catch (e) { toast(e.message); return false; }
    draw(); return true;
  }
  const CAPFROM = { page: "Printed with it on the page", model: "Written by the model", you: "Written by you" };
  function figLayer(p) {
    const nums = figNums();
    return (p.figures || []).map(f => {
      const on = figSel === f.id, wide = f.x1 - f.x0;
      return h("div", { class: "figbox" + (on ? " on" : "") + (f.whole ? " whole" : ""), "data-k": "g" + f.id, style: `left:${f.x0 / 10}%;top:${f.y0 / 10}%;width:${wide / 10}%;height:${(f.y1 - f.y0) / 10}%`,
                        onpointerdown: e => e.stopPropagation(), onclick: e => { e.stopPropagation(); figSel = on ? null : f.id; figDraft = null; draw(); } },
        h("span", { class: "figlab" }, `Figure ${nums[f.id]}`),
        h("div", { class: "figtip", role: "tooltip" }, f.caption || (f.caption_from === "" ? "No caption yet: the model writes one when it is free." : "No caption")),
        on ? h("div", { class: "figpop " + (f.y1 <= 700 ? "below" : f.y0 >= 300 ? "above" : "inside"), onclick: e => e.stopPropagation(), onpointerdown: e => e.stopPropagation() },
          h("div", { class: "caps" }, `Figure ${nums[f.id]} · caption`),
          h("textarea", { id: "figcap", rows: 3, maxlength: 300, value: figDraft != null ? figDraft : (f.caption || ""), placeholder: "What the picture shows",
                          oninput: e => { figDraft = e.target.value; } }),
          h("div", { class: "hint" }, CAPFROM[f.caption_from] || "No caption yet"),
          h("div", { class: "row", style: "gap:6px;flex-wrap:wrap" },
            h("button", { class: "btn small primary", onclick: async () => { const v = (root.querySelector("#figcap") || {}).value || ""; if (await figAct({ action: "caption", id: f.id, caption: v })) { figDraft = null; toast(v.trim() ? "Caption saved." : "The model will write a caption."); } } }, "Save"),
            h("button", { class: "btn small", title: "The model writes a caption from the picture and the text of this page and the ones before it", onclick: () => { figDraft = null; figAct({ action: "ask", id: f.id }).then(ok => ok && toast("The model will write a caption.")); } }, "Ask the model"),
            h("span", { class: "grow" }),
            h("button", { class: "btn small danger", title: "Not a picture: it is taken off and not found again", onclick: () => { figSel = null; figAct({ action: "remove", id: f.id }); } }, "Not a picture"))) : null);
    });
  }
  function figuresField() {
    const nums = figNums(), total = Object.keys(nums).length, j = (doc.jobs || {}).figures, going = j && (j.state === "queued" || j.state === "working");
    const ready = doc.pages.filter(q => q.state === "ready").length;
    return h("div", { class: "field" }, h("div", { class: "label" }, "Figures"),
      h("div", { class: "hint" }, total ? `${plural(total, "figure")} found: engravings, maps, drawings and the like, each framed on the scan with its caption.`
        : "Engravings, maps, drawings and photographs on the pages are found as each page is transcribed, and framed on the scan with their captions."),
      h("div", { class: "hint" }, "A caption printed with a picture is used as it is. Otherwise the model writes one from the picture and the text of its page and the pages before it."),
      jobLine("figures", "Finding the figures"));
  }
  function surveyField() {
    /* The model looks at a few sample pages and says what kind of document this is. Before each page is first
       transcribed, Traslado itself turns it upright and notes picture pages; what the model says settles the pages
       it was unsure of, and is shown here. */
    const j = (doc.jobs || {}).survey, going = j && ["queued", "working"].includes(j.state), sv = doc.survey && doc.survey.summary;
    const turned = doc.pages.filter(q => q.reg && q.reg.turn).length, pics = doc.pages.filter(q => q.reg && q.reg.picture).length, looked = doc.pages.filter(q => q.reg).length;
    const W = { handwritten: "handwritten", printed: "printed", both: "handwritten and printed", none: "without writing" };
    return h("div", { class: "field" }, h("div", { class: "label" }, "The pictures"),
      looked ? h("div", { class: "regsum" }, `${plural(looked, "page")} looked at so far: ${turned ? plural(turned, "page") + " turned upright" : "none needed turning"}${pics ? `, ${plural(pics, "picture page")} (no fold or columns looked for)` : ""}.`)
        : h("div", { class: "hint" }, "Each page is turned upright, if it needs it, and checked for being a picture rather than writing, just before it is first transcribed."),
      sv && sv.looked ? h("div", { class: "survey" }, h("b", {}, `The model looked at ${plural(sv.looked, "page")}: `),
        [`${W[sv.writing] || sv.writing}`, sv.two_pages ? `${sv.two_pages} with two pages in one picture` : null, sv.facing_strip ? `${sv.facing_strip} with a strip of the facing page` : null,
         sv.columns > 1 ? `up to ${sv.columns} columns` : null, sv.margin_notes ? `${sv.margin_notes} with notes in the margins` : null, sv.footnotes ? `${sv.footnotes} with footnotes` : null,
         sv.turned ? `${sv.turned} not upright as photographed` : null, sv.pictures ? `${plural(sv.pictures, "picture")}` : null].filter(Boolean).join("; ") + ".") : null,
      jobLine("survey", "Looking over the document"));
  }
  async function turnPage(deg) {
    try { take(await api("POST", `/api/docs/${id}/pages/${n}/turn`, { deg })); } catch (e) { toast(e.message); return; }
    const p = page();
    draw();
    if (p.state === "waiting") toast("Turned. The page will be transcribed again the right way up.");
    else if (p.lines && p.lines.length) toast("Turned. Lines you worked on are kept; transcribe the page again to place them on the turned picture.", { label: "Transcribe again", run: reread });
  }
  async function findFold() {
    try {
      const r = await api("POST", `/api/docs/${id}/pages/${n}/masks/find`); take(r);
      const f = r.fold, k = (page().masks || []).findIndex(m => m.by === "auto");
      if (f) {
        foldSay[n] = `Fold found ${Math.round(f.x / 10)}% of the way across${Math.abs(f.lean) >= 8 ? ", leaning" : ""}: the ${f.side} ${Math.round(f.share * 100)}% of the picture is masked.${r.masked.length ? "" : " That is the mask this page already had."} Drag its corners to adjust it.`;
        if (k >= 0) { maskSel = k; editPts = maskPts(page().masks[k]); }
        if (r.masked.length) toast("Fold found and masked. Transcribe the page again to apply it.", { label: "Transcribe again", run: reread }); else toast("Fold found: it is the mask already on this page.");
      } else { foldSay[n] = "No fold was found on this page. Use “Exclude area” to mark the facing page yourself."; toast("No fold was found on this page."); }
    } catch (e) { toast(e.message); }
    draw();
  }
  const maskName = m => { const wide = m.x1 - m.x0, tall = m.y1 - m.y0;
    if (m.pts && m.by !== "auto") return `A shape with ${m.pts.length} corners, ${Math.round(wide / 10)}% by ${Math.round(tall / 10)}%`;
    return m.by === "auto" ? `Facing page, ${m.x0 <= 5 ? "left" : "right"} ${Math.round(wide / 10)}% (found automatically)`
      : (tall >= 950 ? `${Math.round(wide / 10)}% of the width, from ${Math.round(m.x0 / 10)}%` : `An area ${Math.round(wide / 10)}% by ${Math.round(tall / 10)}%`); };
  async function docMasks(action) {
    try { const r = await api("POST", `/api/docs/${id}/masks`, { action }); take(r);
      foldDocSay = action === "find"
        ? `Looked at ${plural(r.looked, "page")}: ${r.folds.length ? `a fold on ${plural(r.folds.length, "page")} (${pageRuns(r.folds)})` : "no fold found on any of them"}.`
          + (r.masked.length ? ` ${plural(r.masked.length, "page")} newly masked and being transcribed again (${pageRuns(r.masked)}).` : (r.folds.length ? " Those pages were masked already; nothing changed." : ""))
          + (r.skipped.length ? ` ${plural(r.skipped.length, "page")} left alone because ${r.skipped.length === 1 ? "it has a mask" : "they have masks"} drawn by hand (${pageRuns(r.skipped)}).` : "")
        : (r.masked.length ? `Automatic masks removed from ${plural(r.masked.length, "page")} (${pageRuns(r.masked)}); being transcribed again.` : "There were no automatic masks to remove.");
      toast(r.masked.length ? `${action === "find" ? "Masked the facing page on" : "Removed the automatic masks from"} ${plural(r.masked.length, "page")}. ${r.masked.length === 1 ? "It is" : "They are"} being transcribed again.` : (action === "find" ? (doc.pages.some(q => (q.masks || []).length) ? `Nothing new: ${plural(doc.pages.filter(q => (q.masks || []).length).length, "page")} already masked, no fold found on the others.` : "No fold was found on any page.") : "There were no automatic masks."));
      if (r.masked.length) startGroup("reread", r.masked); } catch (e) { toast(e.message); }
    draw();
  }

  // ---- reading a marked part of the page again, and notes for the model
  const noteNow = () => noteDraft != null ? noteDraft : (page().note || "");
  // the notes to the model for the whole document (options.notes), and whether the box for this page's own notes is shown
  let noteScope = S.noteScope === "page" ? "page" : "doc";      // which note the box in Transcription controls is writing
  let docNoteDraft = null, pageNoteOpen = false, focusArm = false, bare = !!S.scanBare;
  const docNoteNow = () => docNoteDraft != null ? docNoteDraft : (doc.options.notes || "");
  async function saveDocNote() {
    if (docNoteDraft == null || docNoteDraft.trim() === (doc.options.notes || "")) { docNoteDraft = null; return; }
    const v = docNoteDraft.trim(); docNoteDraft = null;
    await patch({ options: { notes: v } });
  }
  async function saveNote() {
    if (noteDraft == null || noteDraft.trim() === (page().note || "")) { noteDraft = null; return; }
    const v = noteDraft; noteDraft = null;
    take(await api("PATCH", `/api/docs/${id}/pages/${n}`, { note: v }));
  }
  async function keepNotes(list) { try { S.app = await api("POST", "/api/settings", { saved_notes: list.map(x => typeof x === "string" ? { name: "", text: x } : x) }); } catch (e) { toast(e.message); } draw(); }
  function addToNote(text) {
    const cur = noteNow().trim();
    if (cur.includes(text)) return;
    noteDraft = cur ? cur + " " + text : text;
    saveNote().then(draw, e => toast(e.message));
  }
  async function readRegion() {
    if (!region || region.busy) return;
    const mine = region;
    region.busy = true; region.error = ""; region.lines = null; draw();
    try {
      await saveNote();
      const r = await api("POST", `/api/docs/${id}/pages/${n}/region`, { box: mine.box, note: noteNow() });
      if (region !== mine) return;
      Object.assign(mine, { busy: false, box: r.box, lines: r.lines, removed: r.removed });
      if (!r.lines.length) mine.error = "The model found no writing in that area.";
    } catch (e) { if (region !== mine) return; mine.busy = false; mine.error = e.message; }
    draw();
  }
  async function applyRegion(replace, role) {
    const mine = region, lines = role ? mine.lines.map(l => Object.assign({}, l, { role })) : mine.lines;
    let res;
    try { res = await api("POST", `/api/docs/${id}/pages/${n}/region/apply`, { box: mine.box, lines, removed: replace ? mine.removed : [], clean: role === "margin" }); take(res); }
    catch (e) { toast(e.message); return; }
    if (res.again) toast("Added as a marginal note. The transcription had taken in part of that area, so it is masked and the page is being transcribed again without it.");
    const first = page().lines.find(l => l.text === mine.lines[0].text && l.top === mine.lines[0].top);
    region = null; tab = "text"; S.reviewTab = "text"; if (first) sel = first.id;
    draw(); reveal("both");
  }
  const sheetPoint = e => { const r = root.querySelector(".sheet").getBoundingClientRect();
    return [Math.max(0, Math.min(1000, 1000 * (e.clientX - r.left) / r.width)), Math.max(0, Math.min(1000, 1000 * (e.clientY - r.top) / r.height))]; };
  function showDrag() {
    const el = root.querySelector(".selbox"), b = drag && drag.on ? drag : null;
    if (!el || !b) return;
    el.hidden = false;
    el.style.cssText = `left:${Math.min(b.x0, b.x1) / 10}%;top:${Math.min(b.y0, b.y1) / 10}%;width:${Math.abs(b.x1 - b.x0) / 10}%;height:${Math.abs(b.y1 - b.y0) / 10}%`;
  }
  /* The lines of writing a box on the scan runs over: a line counts when the box covers its middle, or two fifths of its
     height, and reaches into it from the side. */
  function boxHits(box) {
    return page().lines.filter(l => { if (l.top == null) return false; const x0 = l.left != null ? l.left : 15, x1 = l.right != null ? l.right : 985, mid = (l.top + l.bottom) / 2;
      const over = Math.min(box.y1, l.bottom) - Math.max(box.y0, l.top);
      return box.x1 > x0 && box.x0 < x1 && ((mid >= box.y0 && mid <= box.y1) || over >= 0.4 * Math.max(1, l.bottom - l.top)); }).map(l => l.id);
  }
  // while the box is dragged: the lines it has taken in so far are framed on the scan and marked in the text, as they come and go
  function liveHits() {
    const on = drag && drag.on && !focusArm ? new Set(boxHits({ x0: Math.min(drag.x0, drag.x1), y0: Math.min(drag.y0, drag.y1), x1: Math.max(drag.x0, drag.x1), y1: Math.max(drag.y0, drag.y1) }).map(String)) : new Set();
    root.querySelectorAll(".sheet .band").forEach(b => b.classList.toggle("inbox", on.has(String(b.__k != null ? b.__k : b.getAttribute("data-k")))));
    root.querySelectorAll(".flow .w[data-line], .lines .lr[data-k]").forEach(w => w.classList.toggle("inbox", on.has(w.getAttribute("data-line") || w.getAttribute("data-k"))));
  }
  const onDown = e => { if (e.button !== 0) return;
    if (poly) { e.preventDefault(); polyClick(e); return; }
    if (maskSel != null) { maskSel = null; editPts = null; draw(); }
    if (page().state !== "ready") return; const [x, y] = sheetPoint(e); drag = { x0: x, y0: y, x1: x, y1: y, cx: e.clientX, cy: e.clientY, on: false }; };
  const onMove = e => {
    if (nodeDrag && editPts) { const [x, y] = sheetPoint(e); editPts[nodeDrag.i] = snapPt(x, y, allNodes(nodeDrag.i), e); nodeDrag.moved = true; e.preventDefault(); draw(); return; }
    if (poly) { if (e.target.closest && e.target.closest(".sheet")) { const [x, y] = sheetPoint(e); poly.cur = snapPt(x, y, allNodes().concat(poly.pts), e); draw(); } return; }
    if (!drag) return;
    if (!drag.on && Math.abs(e.clientX - drag.cx) + Math.abs(e.clientY - drag.cy) < 7) return;
    const began = !drag.on;
    drag.on = true; [drag.x1, drag.y1] = sheetPoint(e);
    e.preventDefault(); if (began) draw();                   // the selected line's box steps aside while an area is drawn
    showDrag(); liveHits();
  };
  const onUp = () => {
    if (nodeDrag) { const moved = nodeDrag.moved; nodeDrag = null; guide = null; dragged = Date.now(); if (moved) saveEdit(); else draw(); return; }
    if (!drag) return;
    const d = drag; drag = null;
    if (!d.on) return;
    dragged = Date.now();                                    // the click that ends a drag must not select a line
    const box = { x0: Math.round(Math.min(d.x0, d.x1)), y0: Math.round(Math.min(d.y0, d.y1)), x1: Math.round(Math.max(d.x0, d.x1)), y1: Math.round(Math.max(d.y0, d.y1)) };
    if (box.x1 - box.x0 < 15 || box.y1 - box.y0 < 8) { draw(); return; }
    if (!focusArm) {
      /* The usual drag: the lines of writing the box runs over are selected, and shown selected in the transcription (the
         other way round from selecting text there, which frames its lines on the scan). */
      const hit = boxHits(box);
      if (hit.length) { if (hideText) { hideText = false; S.hideText = false; fitW = 0; } if (tab !== "text") { tab = "text"; S.reviewTab = "text"; }
        editing = null; lineSel = new Set(); textSel = hit.length > 1 ? hit : []; sel = hit[0]; draw(); reveal("text");
        /* In the page text, the lines are selected as a selection made there by hand would be (the browser's own selection
           over them), when they follow one another; lines that do not (a box over one of two columns) keep the marking. */
        const fe = flowEl(), all = page().lines.map(l => l.id), i0 = all.indexOf(hit[0]), run = hit.every((v, k) => all[i0 + k] === v);
        if (fe && run) { const a = fe.querySelector(`[data-line="${hit[0]}"]`), z = fe.querySelector(`[data-line="${hit[hit.length - 1]}"]`);
          if (a && z) { fe.focus({ preventScroll: true }); const r = document.createRange(); r.setStart(a, 0); r.setEnd(z, z.childNodes.length);
            const sn = window.getSelection(); sn.removeAllRanges(); sn.addRange(r); } } }
      else draw();
      return;
    }
    // "Focus on area" was pressed first: this box is a part of the page to transcribe again
    focusArm = false;
    region = { box, busy: false, lines: null, removed: [], error: "" };
    tab = "config"; S.reviewTab = "config";
    draw();
  };
  /* A box of notes to the model, used for the whole document and for one page. The same widget does both: what is
     typed, the prompts switched on from the library (each shown in full in a colour of its own, so that everything
     the model is given can be read), keeping what is typed in the library under a short name, and the library
     itself: switch a prompt on or off, load one to edit it, or delete it. */
  const NB_COLORS = ["#7C3AED", "#0E7490", "#B45309", "#BE185D", "#15803D", "#1D4ED8", "#9A3412", "#4D7C0F"], PRESET_COLORS = { esp: "#0F766E", abbr: "#A21CAF" };
  const nb = { doc: { q: "", saving: false, name: "", title: "", from: "", arm: "", busy: false, wide: new Set() }, page: { q: "", saving: false, name: "", title: "", from: "", arm: "", busy: false, wide: new Set() } };
  const abbrNow = () => typeof doc.options.abbr === "boolean" ? doc.options.abbr : (!!doc.options.period && doc.options.abbrev !== "keep");
  const library = () => (S.app.saved_notes || []).map(x => typeof x === "string" ? { name: x.split(/\s+/).slice(0, 4).map(w => w[0]).join("").toUpperCase(), text: x } : x);
  function notesBox(c) {
    const st = nb[c.key], say = e => toast(e.message), lib = library(), parts = c.parts(), typed = c.text().trim();
    // (the two notes Traslado comes with: for the document they are its own two switches; for a page they are notes like any other)
    const taken = x => !!(c.taken && c.taken(x));
    const built = [{ key: "esp", name: "ESP", title: "Early modern Spanish hand", text: (S.app.presets || {}).esp || "" }, { key: "abbr", name: "ABBR", title: "Abbreviations", text: (S.app.presets || {}).abbr || "" }].filter(x => x.text);
    const colorOf = t => { const pre = built.find(x => x.text === t); return pre ? PRESET_COLORS[pre.key] : NB_COLORS[Math.max(0, lib.findIndex(x => x.text === t)) % NB_COLORS.length]; };
    const same = lib.find(x => x.name.toLowerCase() === (st.name || "").trim().toLowerCase());
    const kept = lib.find(x => x.text === typed);
    // (a note loaded from the library is being worked on: Save writes it back, Save as keeps it and makes another)
    if (st.from && !lib.some(x => x.name === st.from)) st.from = "";
    const src = st.from ? lib.find(x => x.name === st.from) : null;
    const label = x => x.title ? `${x.name} · ${x.title}` : x.name;
    const save = async () => {
      const title = (st.title || "").trim();
      const name = (st.name || "").trim() || (title || typed).split(/\s+/).slice(0, 4).map(w => w[0]).join("").toUpperCase();
      if (same && same.text !== typed && st.arm !== "over:" + name) { st.arm = "over:" + name; draw(); return; }      // a note of that abbreviation is there: asked once more
      st.arm = ""; st.name = ""; st.title = ""; st.saving = false; st.from = name;
      await keepNotes([Object.assign({ name, text: typed }, title ? { title } : {})].concat(lib.filter(x => x.name.toLowerCase() !== name.toLowerCase())));
    };
    // the note that was loaded, written back with what is typed now (its abbreviation and name stay)
    const saveBack = async () => { if (!src) return; await keepNotes(lib.map(x => x === src ? Object.assign({}, x, { text: typed }) : x)); };
    const suggest = async () => { st.busy = true; draw(); try { const r = await api("POST", "/api/notes/name", { text: typed }); st.name = r.abbr || st.name; st.title = r.name || st.title; st.arm = ""; } catch (e) { toast(e.message); } st.busy = false; draw(); };
    const toggle = async x => { const on = parts.some(q => q.text === x.text);
      // switched on while it is open in the box: the box lets go of it (emptied, unless it holds changes not yet saved, which stay as a custom note)
      if (!on && st.from === x.name) { st.from = ""; st.saving = false; st.arm = ""; if (typed === x.text) { c.setDraft(""); try { await c.save(); } catch (e) { say(e); } } }
      try { await c.setParts(on ? parts.filter(q => q.text !== x.text) : parts.concat([Object.assign({ name: x.name, text: x.text }, x.title ? { title: x.title } : {})])); } catch (e) { say(e); } draw(); };
    const load = async x => { if (typed && typed !== x.text && st.arm !== "load:" + x.name) { st.arm = "load:" + x.name; draw(); return; }      // something is typed: asked once more before it is replaced
      st.arm = ""; st.from = x.name; st.saving = false; st.name = ""; st.title = "";
      try { if (parts.some(q => q.text === x.text)) await c.setParts(parts.filter(q => q.text !== x.text));      // (in the box to be changed: no longer also added as it was)
        c.setDraft(x.text); await c.save(); } catch (e) { say(e); }
      draw(); };
    const q = (st.q || "").trim().toLowerCase(), hit = (nm, tx, ti) => !q || (nm + " " + (ti || "") + " " + tx).toLowerCase().includes(q);
    const presets = c.presets ? [["esp", "ESP", "Early modern Spanish hand: period spelling kept exactly, never modernised", !!doc.options.period, v => patch({ options: { period: v, abbr: abbrNow() } })],
                                 ["abbr", "ABBR", "Abbreviations expanded, the added letters in [brackets]", abbrNow(), v => patch({ options: { abbr: v } })]].filter(([_k, nm, what]) => hit(nm, what)) : [];
    const shown = lib.filter(x => hit(x.name, x.text, x.title));
    // ---- the library: always there, in a panel of its own, a short list that scrolls, with a box to search it
    const libOpen = !c.sub || !!st.libOpen;
    const libPanel = h("div", { class: "nbpanel nbl" + (c.sub ? (libOpen ? "" : " shut") : " top") + (c.scope === "page" ? " forpage" : ""), "data-k": "nbl" + c.key },
      // (for a page the library is folded to its name and the bookshelf until that is clicked)
      c.sub ? h("button", { class: "nblibhd nbfold", "aria-expanded": String(libOpen), title: libOpen ? "Fold the library" : "Open the library to pick notes for this page", onclick: () => { st.libOpen = !libOpen; draw(); } },
                svg(ICO_SHELF, 16), h("b", {}, "Note Library"), h("span", { class: "hint keep" }, String(lib.length + built.length)), h("span", { class: "grow" }), h("span", { class: "chev" }, libOpen ? "▾" : "▸"))
            : h("div", { class: "nblibhd" }, svg(ICO_SHELF, 16), h("b", {}, "Note Library"), 
                h("input", { class: "nbq", type: "search", value: st.q || "", placeholder: "Search the library", "aria-label": "Search the note library", oninput: e => { st.q = e.target.value; draw(); }, onkeydown: e => e.stopPropagation() })),
      c.sub && libOpen ? h("input", { class: "nbq", type: "search", value: st.q || "", placeholder: "Search the library", "aria-label": "Search the note library", oninput: e => { st.q = e.target.value; draw(); }, onkeydown: e => e.stopPropagation() }) : null,
      !libOpen ? null : h("div", { class: "nblib" + (c.sub ? " mini" : "") },
        presets.map(([k, nm, what, on, set]) => h("div", { class: "nbrowl preset", "data-k": "pre" + k, style: `--c:${PRESET_COLORS[k]}` },
          h("label", { class: "check" }, h("input", { type: "checkbox", checked: on, onchange: e => set(e.target.checked).then(draw, say) }), h("b", { class: "nbtag" }, nm)),
          h("span", { class: "nbwhat", title: what }, what), h("span", { class: "hint keep" }, "built in"))),
        c.presets ? null : built.filter(x => hit(x.name, x.text, x.title)).map(x => { const dup = taken(x);
          return h("div", { class: "nbrowl preset" + (dup ? " dup" : ""), "data-k": "pre" + x.key, style: `--c:${PRESET_COLORS[x.key]}`, title: dup ? "Already in the document wide notes" : null },
            h("label", { class: "check" }, h("input", { type: "checkbox", disabled: dup, checked: dup || parts.some(p => p.text === x.text), onchange: () => toggle(x) }), h("b", { class: "nbtag" }, x.name)),
            h("span", { class: "nbwhat", title: x.text }, h("b", {}, x.title), " · ", x.text), h("span", { class: "hint keep" }, dup ? "in the document's" : "built in")); }),
        shown.map(x => h("div", { class: "nbrowl" + (src === x ? " cur" : "") + (taken(x) ? " dup" : ""), "data-k": "lib" + x.name, style: `--c:${NB_COLORS[lib.indexOf(x) % NB_COLORS.length]}`, title: taken(x) ? "Already in the document wide notes" : null },
          h("label", { class: "check" }, h("input", { type: "checkbox", disabled: taken(x), checked: taken(x) || parts.some(p => p.text === x.text), onchange: () => toggle(x) }), h("b", { class: "nbtag" }, x.name)),
          h("span", { class: "nbwhat", title: x.text }, x.title ? [h("b", {}, x.title), " · "] : null, x.text),
          h("button", { class: "btn link small" + (st.arm === "load:" + x.name ? " danger" : ""), title: "Put this note in the box below to change it", onclick: () => load(x) }, st.arm === "load:" + x.name ? "Replace what is typed?" : "Edit"),
          h("button", { class: "btn link small danger", "aria-label": `Delete ${x.name} from the library`, onclick: () => keepNotes(lib.filter(z => z !== x)) }, "Delete"))),
        !presets.length && !shown.length && (c.presets || !built.some(x => hit(x.name, x.text, x.title))) ? h("div", { class: "hint keep", style: "padding:4px 2px" }, q ? "Nothing in the library matches." : "Nothing has been kept yet. Write a custom note below and save it to the library to use it again.") : null));
    /* From the top: the library in a panel of its own; a pipe from it to the custom note; the custom note; a second
       pipe; and at the end the notes as the model is given them, set like a page. One wire for each library note that
       is switched on runs from the library's list straight through the custom note's panel (which keeps a margin for
       them) to the page, and the custom note sends a thick wire of its own down beside them. */
    const wires = (c.presets ? [doc.options.period ? PRESET_COLORS.esp : null, abbrNow() ? PRESET_COLORS.abbr : null].filter(Boolean) : []).concat(parts.map(x => colorOf(x.text)));
    /* All in whole pixels, from the left edge of the column: the conduit starts at 22 and holds, inside 1px walls and
       8px of room, the wires (3px, 4px apart) and then a place for the custom note's own wire (6px). */
    const nw = wires.length, forpage = c.scope === "page" ? " forpage" : "";
    const LANE = 22, laneW = 1 + 8 + (nw ? nw * 7 - 4 + 6 : 0) + 6 + 8 + 1, ownX = LANE + laneW - 1 - 8 - 6, pl = LANE + laneW + 10 - 2;
    const frame = h("div", { class: "field nbox nbcust" + forpage, "data-k": "nb" + c.key, style: `padding-left:${pl}px` },
      h("div", { class: "row nbrow", style: "gap:6px" },
        h("label", { for: c.id, class: "nbttl" }, "Custom Note"),

        src && !st.saving ? h("span", { class: "nbfrom", style: `--c:${NB_COLORS[lib.indexOf(src) % NB_COLORS.length]}`, title: `Loaded from the library: ${label(src)}` }, "editing ", h("b", {}, label(src))) : null,
        h("span", { class: "grow" }),
        st.saving ? null
        : src ? [h("button", { class: "btn small primary", disabled: !typed || src.text === typed, title: `Write what is typed back to ${src.name} in the library`, onclick: () => saveBack().catch(say) }, src.text === typed ? "Saved" : "Save"),
                 h("button", { class: "btn small", disabled: !typed, title: "Keep this as another note in the library, under an abbreviation and name of its own", onclick: () => { st.saving = true; st.arm = ""; st.name = ""; st.title = ""; draw(); setTimeout(() => { const e = document.getElementById(c.id + "abbr"); if (e) e.focus(); }, 30); } }, "Save as…"),
                 h("button", { class: "btn link small", title: "Stop working on the loaded note and empty the box", onclick: () => { st.from = ""; c.setDraft(""); c.save().then(draw, say); } }, "Close")]
        : [typed ? h("button", { class: "btn link small", onclick: () => { c.setDraft(""); st.arm = ""; c.save().then(draw, say); } }, "Clear") : null,
           h("button", { class: "btn small", disabled: !typed || !!kept, title: kept ? `Kept in the library as ${kept.name}` : "Keep this note in the library, to use on other pages and documents", onclick: () => { st.saving = true; st.arm = ""; draw(); setTimeout(() => { const e = document.getElementById(c.id + "abbr"); if (e) e.focus(); }, 30); } },
             kept ? `In the library · ${kept.name}` : "Save to library")]),
      st.saving ? h("div", { class: "row nbsave", style: "gap:6px" },
        h("input", { class: "nbname", id: c.id + "abbr", type: "text", maxlength: 24, value: st.name || "", placeholder: "Abbr.", "aria-label": "An abbreviation for this note: a few letters", title: "An abbreviation to find this note by: one to four letters (more if you like)",
                     oninput: e => { st.name = e.target.value; st.arm = ""; }, onchange: () => draw(), onkeydown: e => { e.stopPropagation(); if (e.key === "Enter") { e.preventDefault(); st.name = e.target.value; save().catch(say); } else if (e.key === "Escape") { st.saving = false; st.arm = ""; draw(); } } }),
        h("input", { class: "nbtitle", id: c.id + "title", type: "text", maxlength: 60, value: st.title || "", placeholder: "Name of this note", "aria-label": "A name for this note", title: "A name in plain words, shown beside the abbreviation",
                     oninput: e => { st.title = e.target.value; }, onkeydown: e => { e.stopPropagation(); if (e.key === "Enter") { e.preventDefault(); st.title = e.target.value; save().catch(say); } else if (e.key === "Escape") { st.saving = false; st.arm = ""; draw(); } } }),
        h("button", { class: "btn small", disabled: st.busy || !typed, title: "Have the model suggest an abbreviation and a name", onclick: suggest }, st.busy ? "…" : h("i", { style: "font-style:normal;color:var(--accent)" }, "✦"), " Suggest"),
        h("button", { class: "btn small " + (st.arm.startsWith("over:") ? "danger" : "primary"), onclick: () => save().catch(say) }, st.arm.startsWith("over:") ? `Replace “${same ? same.name : st.name}”?` : "Save"),
        h("button", { class: "btn link small", onclick: () => { st.saving = false; st.arm = ""; draw(); } }, "Cancel")) : null,
      // (the input, and from the middle of its left side its own wire: out to the conduit, round a corner and down to the page)
      h("div", { class: "nbta", "data-k": "ta" }, h("span", { class: "nbownw" + (typed ? "" : " none"), "data-k": "own", "aria-hidden": "true", style: `left:${ownX - pl - 2}px;width:${pl + 2 - ownX}px` }),
      h("textarea", { id: c.id, rows: c.sub ? 2 : 3, "data-fit": "1", maxlength: 800, value: c.text(), placeholder: c.placeholder,
                      // (drawn again at every keystroke, so the buttons that save the note come alive as soon as there is something to save)
                      oninput: e => { c.setDraft(e.target.value); st.arm = ""; draw(); }, onchange: () => c.save().then(draw, say) })),
      c.extra || null);
    // ---- the notes as they are sent: the document's, then this page's, each piece in the colour it has in the library
    const P = S.app.presets || {}, LEAD = S.app.leads || {}, OWN = "#1F5FD1", OWNP = "#0F766E";
    const seg = (k, tag, text, col, own) => h("div", { class: "nbseg" + (own ? " own" : ""), "data-k": k, style: `--c:${col}` }, h("span", { class: "nbsegtag" }, tag), h("div", { class: "nbsegtx" }, text));
    const dTyped = docNoteNow().trim(), pTyped = noteNow().trim(), dParts = Array.isArray(doc.options.parts) ? doc.options.parts : [], pParts = Array.isArray(page().parts) ? page().parts : [];
    const rules = [doc.options.period && P.esp ? seg("esp", "ESP · Early modern Spanish hand", P.esp, PRESET_COLORS.esp) : null, abbrNow() && P.abbr ? seg("abbr", "ABBR · Abbreviations", P.abbr, PRESET_COLORS.abbr) : null].filter(Boolean);
    const said = (typed, list, col, pre) => (typed ? [seg(pre + "own", "Custom note", typed, col, true)] : []).concat(list.map((x, i) => seg(pre + i, x.name ? label(x) : "Note", x.text, colorOf(x.text))));
    const dSaid = said(dTyped, dParts, OWN, "d"), pSaid = said(pTyped, pParts, OWNP, "p"), empty = !rules.length && !dSaid.length && !pSaid.length;
    const sheet = h("div", { class: "nbdoc" + forpage, "data-k": "nbdoc" },
      h("div", { class: "nbsheet", style: window.__sheetH ? `height:${window.__sheetH}px` : null, tabindex: 0, role: "group", "aria-label": `The notes as the model is given them with page ${n}` },
        h("div", { class: "nbshd" }, h("span", { class: "nbstitle" }, "Notes sent to the transcription model")),
        empty ? h("p", { class: "nbnone" }, "No notes. The model is given Traslado's own instructions only.") : null,
        rules.length || dSaid.length ? [h("h4", {}, "For the whole document"), rules, dSaid.length ? [h("p", { class: "nblead" }, LEAD.doc || ""), dSaid] : null] : null,
        pSaid.length ? [h("h4", {}, `For page ${n} only`), h("p", { class: "nblead" }, LEAD.page || ""), pSaid] : null));
    // which note is being written, in a row of its own over everything that follows it
    const scopeRow = h("div", { class: "nbscoperow", "data-k": "nbscope" },
h("div", { class: "seg nbscope", role: "group", "aria-label": "Which note is being written" },
          [["doc", "Document Wide Note", (doc.options.notes || "").trim() || (doc.options.parts || []).length || doc.options.period || abbrNow()], ["page", "Page Specific Note", (page().note || "").trim() || (page().parts || []).length]].map(([k, lab, has]) =>
            h("button", { class: (c.scope === k ? "on " : "") + "s" + k, "aria-pressed": String(c.scope === k), title: k === "doc" ? "Notes given to the model with every page of this document" : `Notes given to the model with page ${n} only, after the document wide notes`,
                          onclick: () => { if (noteScope === k) return; noteScope = k; S.noteScope = k; draw(); setTimeout(() => { const e = document.getElementById(k === "page" ? "pnote" : "dnote"); if (e) e.focus(); }, 30); } },
              lab, has ? h("i", { class: "has", title: "Has notes" }) : null))));
    return [c.scope ? scopeRow : null, libPanel,
      h("div", { class: "nbmid" + forpage, "data-k": "nbmid" },
        h("div", { class: "nbgap", "data-k": "g1" }),
        frame,
        h("div", { class: "nbgap g2", "data-k": "g2" }),
        // the conduit, from the library's panel through the custom note's to the page's; the wires in it; the custom note's own
        h("span", { class: "nblane", "data-k": "lane", "aria-hidden": "true", style: `left:${LANE}px;width:${laneW}px` }),
        nw ? h("span", { class: "nbthru", "data-k": "nbthru", "aria-hidden": "true", style: `left:${LANE + 9}px` }, wires.map((col, i) => h("i", { "data-k": "w" + i, style: `background:${col}` }))) : null,
        null),
      sheet];
  }
  const ICO_SHELF = "M2 13.5h12M3.5 13.5V4.5h2.2v9M5.7 13.5V6h2.2v7.5M9 13.3 7.9 5.6l2.1-.4 1.2 7.8M2 3h12";      // books on a shelf
  const ICO_PAGE = "M3.5 1.5h6l3 3v10h-9zM9.5 1.5v3h3M5.5 8h5M5.5 10.5h5M5.5 13h3";
  const ICO_FOCUS = "M5.5 5.5h5v5h-5zM8 1.5v2M8 12.5v2M1.5 8h2M12.5 8h2M3.2 3.2l1.3 1.3M12.8 3.2l-1.3 1.3M3.2 12.8l1.3-1.3M12.8 12.8l-1.3-1.3";      // a square with short strokes all round it
  const ICO_EXCL = "M3 3h10v10H3zM3 3l10 10M13 3L3 13";        // a square crossed out
  const armFocus = () => { if (hideScan) { hideScan = false; S.hideScan = false; fitW = 0; } if (poly) endPoly(false); focusArm = !focusArm && !region; if (region) region = null; draw(); };
  function againTab() {
    const p = page(), own = noteNow().trim(), o = doc.options;
    const waiting = p.state !== "ready", showOwn = pageNoteOpen || !!own || (p.parts || []).length > 0;
    const say = e => toast(e.message);
    return h("div", { class: "lines again" },
      // ---- what the model is told: for the whole document, and (added with +) for this page only
      // ---- what the model is told, and under it, joined to it by the tree, what it is then asked to do with this page
      h("div", { class: "aibox tcbox" },
      /* One box for both kinds of note: a switch on its title row says which is being written, for the whole document or
         for this page only. The frame changes colour with it, and the library above shows what is switched on for that one. */
      noteScope === "page"
        ? notesBox({ key: "page", id: "pnote", label: "Notes to AI", note: `page ${n} only`, scope: "page",
                     placeholder: "For example: the lower half is a list of names; the last three lines are in another hand",
                     text: noteNow, setDraft: v => { noteDraft = v; }, save: saveNote, parts: () => (Array.isArray(page().parts) ? page().parts : []),
                     setParts: async list => { take(await api("PATCH", `/api/docs/${id}/pages/${n}`, { parts: list })); },
                     // (what the document's notes already hold is not offered again for the page: the model would be told it twice)
                     taken: x => (x.key === "esp" && !!doc.options.period) || (x.key === "abbr" && abbrNow()) || (doc.options.parts || []).some(q => q.text === x.text) })
        : notesBox({ key: "doc", id: "dnote", label: "Notes to AI", presets: true, scope: "doc",
                     placeholder: "For example: the hand writes long s; the marginal notes are by another writer; expand q with a bar as que",
                     text: docNoteNow, setDraft: v => { docNoteDraft = v; }, save: saveDocNote, parts: () => (Array.isArray(doc.options.parts) ? doc.options.parts : []), setParts: list => patch({ options: { parts: list } }) }),
        h("div", { class: "aiflow" + (noteScope === "page" ? " forpage" : "") },
          h("div", { class: "airow big", "data-k": "page" }, h("div", { class: "grow" }, h("b", {}, `Page ${n}`), h("div", { class: "hint keep" }, about("reread", 1).replace(" · ", ""))),
            h("button", { class: "aibtn " + (p.state === "ready" || p.state === "error" ? "redo" : "make"), title: p.lines && p.lines.length ? "Transcribes and checks the page from the start, with these notes. What is there now is replaced; decisions made on its lines are kept in the history." : "Transcribes and checks the page, with these notes",
                          onclick: () => { focusArm = false; reread(); } }, svg(ICO_PAGE, 15), p.state === "ready" || p.state === "error" ? "Transcribe page" : "Start over"),
            h("button", { class: "aibtn add" + (focusArm || region ? " on" : ""), "aria-pressed": String(focusArm || !!region), disabled: waiting, title: waiting ? "Available when the page has been transcribed" : "Transcribe one part of the page again: press this, then drag a box round it on the scan. The model is shown only that part, enlarged.", onclick: armFocus }, svg(ICO_FOCUS, 15), "Focus on area"),
            poly ? [h("button", { class: "aibtn make", disabled: poly.pts.length < 3, onclick: () => endPoly(true) }, "Finish the area"), h("button", { class: "aibtn add", onclick: () => endPoly(false) }, "Cancel")]
                 : h("button", { class: "aibtn add", title: "Leave an area out of the transcription: draw it corner by corner, and it is painted over before the model sees the page", onclick: () => { focusArm = false; startPoly(); } }, svg(ICO_EXCL, 15), "Exclude area")))),
      h("div", { class: "ctlpanel" },
      // ---- what can be done with the page: a part of it again, an area left out, or all of it again
      poly || focusArm || region || (p.masks || []).length || foldSay[n] ? h("div", { class: "field" }, h("div", { class: "caps" }, poly || (p.masks || []).length ? "Excluded areas" : "Focus on area"),
        poly ? h("div", { class: "hint keep" }, "Click on the scan to place each corner. Click the first corner again, double-click, or press Enter to close the shape; Backspace takes the last corner back, Esc cancels.")
          : focusArm && !region ? h("div", { class: "hint keep" }, "Drag a box on the scan round the part to look at again.")
          : null,
        region ? [h("div", { class: "row" }, h("span", { class: "grow" }, region.busy ? "Transcribing the marked area…" : (region.lines && region.lines.length ? "The model read this in the marked area:" : "An area is marked on the scan.")),
              region.busy ? h("span", { class: "spinner" }) : null),
             region.error ? h("div", { class: "note", style: "margin:0" }, region.error) : null,
             region.lines && region.lines.length ? h("div", { class: "prop" }, region.lines.map(l => h("div", { class: l.role === "heading" ? "hd" : "" }, l.text))) : null,
             region.lines && region.lines.length ? h("div", { class: "choices" },
               h("div", { class: "caps" }, "Where should this text go?"),
               h("div", { class: "choice" }, h("button", { class: "btn primary", onclick: () => applyRegion(false, "margin") }, "Add as a marginal note"),
                 h("div", {}, "It is a note beside the text. All of it becomes one note, kept out of the running text and listed under Marginal notes, as a footnote. If the transcription had taken some of these words into the text, the area is masked and the page is transcribed again without it; decisions already made on this page's lines are then made again.")),
               region.removed.length ? h("div", { class: "choice" }, h("button", { class: "btn", onclick: () => applyRegion(true) }, `Replace the ${plural(region.removed.length, "line")} in the box`),
                 h("div", {}, `The box lies over ${region.removed.length === 1 ? "this line" : "these lines"} of the transcription. ${region.removed.length === 1 ? "It is" : "They are"} taken out and the new text is put in ${region.removed.length === 1 ? "its" : "their"} place:`,
                   h("div", { class: "goes" }, p.lines.filter(l => region.removed.includes(l.id)).map(l => h("div", {}, l.text))))) : null,
               h("div", { class: "choice" }, h("button", { class: "btn", onclick: () => applyRegion(false) }, "Add to the text as new lines"),
                 h("div", {}, "It is writing the transcription missed. It is put into the running text where the box sits. Nothing already on the page changes."))) : null,
             h("div", { class: "row", style: "gap:6px;flex-wrap:wrap" },
               region.lines && region.lines.length
                 ? h("button", { class: "btn", disabled: region.busy, onclick: readRegion }, "Transcribe it again")
                 : h("button", { class: "btn primary", disabled: region.busy, onclick: readRegion }, "Transcribe this area"),
               h("button", { class: "btn", disabled: region.busy, title: "Paint this area over, so nothing in it is transcribed", onclick: () => setMasks((p.masks || []).concat([Object.assign({}, region.box, { by: "user" })])) }, "Exclude this area"),
               h("button", { class: "btn", disabled: region.busy || waiting, title: "This area is a picture: it is framed, given a caption (the one printed with it, else one from the model) and exported with the text",
                             onclick: async () => { const b = region.box; if (await figAct({ action: "add", box: b })) { region = null; toast("Marked as a figure."); draw(); } } }, "It is a figure"),
               h("button", { class: "btn link small", onclick: () => { region = null; focusArm = false; draw(); } }, "Clear the box"))] : null,
        (p.masks || []).length ? [region || focusArm ? h("div", { class: "caps", style: "margin-top:6px" }, "Excluded areas") : null,
          h("div", { class: "masklist", title: "An excluded area is painted over before the model sees the page. Click one on the scan to select it, then drag its corners." }, p.masks.map((m, k) => h("div", { class: "row", "data-k": k, style: "gap:8px" },
            h("span", { class: "mdot" + (m.by === "auto" ? " auto" : "") }), h("span", { class: "grow" }, maskName(m)),
            h("button", { class: "btn link small", onclick: () => selectMask(k === maskSel ? -1 : k) }, k === maskSel ? "Done" : "Edit"),
            h("button", { class: "btn link small danger", onclick: () => { maskSel = null; editPts = null; setMasks(p.masks.filter((_x, j) => j !== k)); } }, "Remove")))),
          null] : null,
        foldSay[n] ? h("div", { class: "foldsay", role: "status" }, foldSay[n]) : null) : null,
      h("div", { class: "field" }, h("div", { class: "caps" }, "Domain specific masking"),
        h("div", { class: "label" }, "Books"),
        h("label", { class: "check", title: "When a page is a book photographed open, the strip of the facing page beyond the fold is painted over before transcription, so its words are not picked up. The masks are shown on the scan and listed above." }, h("input", { type: "checkbox", id: "fold", checked: (doc.options.fold || "auto") !== "off", onchange: async e => { await opt("fold", e.target.checked ? "auto" : "off"); draw(); } }),
          h("span", {}, h("b", {}, "Mask occluded pages"))),
        doc.pages.some(q => (q.masks || []).some(m => m.by === "auto")) ? h("div", { class: "row" }, h("button", { class: "btn small", onclick: () => docMasks("clear") }, "Remove the automatic masks")) : null,
        foldDocSay ? h("div", { class: "foldsay", role: "status" }, foldDocSay) : null),
      h("div", { class: "field" }, h("div", { class: "caps" }, "Text layout extraction"),
        h("label", { class: "check", title: "Two pages or columns in one picture are each cut out and transcribed on their own, left to right, so no line is read across the gap. Off: the picture is transcribed in one go." }, h("input", { type: "checkbox", id: "colsopt", checked: (o.columns || "auto") !== "off", onchange: async e => { await opt("columns", e.target.checked ? "auto" : "off"); draw(); } }),
          h("span", {}, h("b", {}, "Split columns into separate images")))),
      h("div", { class: "field" }, h("div", { class: "caps" }, "Review settings"),
        h("label", { class: "check", title: "After transcribing a page, the model reads it again against the scan and suggests corrections for you to accept or reject. That doubles the time a page takes; a small model can do it badly." }, h("input", { type: "checkbox", id: "checkopt", checked: (o.check || "on") !== "off", onchange: async e => { await opt("check", e.target.checked ? "on" : "off"); draw(); } }),
          h("span", {}, h("b", {}, "Model auto review after transcription")))),
      h("div", { class: "field" }, h("div", { class: "caps" }, "Index, entities and questions"),
        h("label", { class: "check", title: "Building the index, finding categories and entities, tagging pages and Ask the model normally read the transcription only. On: the model is also shown the picture of each page, so it can use what only the picture shows (a heading's size and place, a drawing, a word transcribed wrong). A call takes one picture, so the pages are then read one at a time: much slower, about as long a page as transcribing it, and a picture takes a large share of the model's context. Summaries and the writing of an answer still work from the text." },
          h("input", { type: "checkbox", id: "imgopt", checked: !!o.images, onchange: async e => { await opt("images", e.target.checked); draw(); } }),
          h("span", {}, h("b", {}, "Model also looks at page images"))))),
      p.state !== "ready" && p.state !== "error" ? h("div", { class: "hint keep" }, "This page is being transcribed. Changing the notes starts it over with the new notes.") : null);
  }
  async function setChecked(v) {
    const was = !!page().checked, at0 = n;
    try { take(await api("PATCH", `/api/docs/${id}/pages/${n}`, { checked: v })); } catch (e) { toast(e.message); return; }
    if (was !== !!v) { undone.push({ page: at0, checked: [was, !!v] }); redone.length = 0; }
    if (v) { const nx = doc.pages.find(p => p.n > n && p.state === "ready" && !p.checked); if (nx) { goPage(nx.n); return; } }
    draw();
  }
  async function showLineHistory(l) {
    if (lineHist && lineHist.lid === l.id) { lineHist = null; draw(); return; }
    try { const r = await api("GET", `/api/docs/${id}/history?page=${n}&line=${l.id}`); lineHist = { lid: l.id, events: r.history.filter(e => e.kind === "line" && e.rev === page().rev) }; }
    catch (e) { toast(e.message); return; }
    draw();
  }

  // ======== the document's own tools (once a separate screen): filters, selection, keywords, cover, title
  async function patch(body) { try { take(await api("PATCH", `/api/docs/${id}`, body)); } catch (e) { toast(e.message); } }
  let cfgOpen = false;                                      // the configuration row starts folded
  // ---- which pages are shown: by state, by words in the text, by tag, by a search by meaning
  let kwOpen = false, fStatus = new Set(), fText = "", fTags = new Set(), fMeaning = false, query = "", batchTag = true, vPrompt = null, vTypes = null, newTerm = "", newType = "";
  const fold = t => String(t || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
  const job = k => (doc.jobs || {})[k] || null, running = k => { const j = job(k); return !!j && (j.state === "queued" || j.state === "working"); };
  let topK = 10;                                              // how many pages a search by meaning returns
  try { topK = Math.max(3, Math.min(50, +(localStorage.getItem("traslado.topk") || 10))); } catch (e) { /* no storage here */ }
  let found = null, finding = null, askQ = "", emDl = null;      // found: { q, hits, source }; finding: the search in progress
  const hits = () => found ? found.hits : null;
  /* Bookmarks: a name on a page for finding it again. "#" in the words search suggests bookmarks and keywords, Tab
     completes, and "#name" shows the pages that carry it ("#bookmarked": every bookmarked page). */
  let bmEdit = false, sug = null;
  const slug = t => fold(t).replace(/[^\p{L}\p{N}]+/gu, "-").replace(/^-+|-+$/g, "");
  // a bookmark goes on every selected page when several are selected, else on the open page
  const bmPages = () => selPages.size > 1 ? [...selPages].sort((a, b) => a - b) : [n];
  // the page whose bookmark is shown and named: the open one, or (when it is not among the selected) the first selected page that has one
  const bmPage = () => { const t = bmPages(); return t.length < 2 || t.includes(n) ? page() : (t.map(k => doc.pages[k - 1]).find(q => q.bookmark) || doc.pages[t[0] - 1]); };
  async function setBookmark(pn, on, name) {
    const pages = bmPages();
    try { take(await api("POST", `/api/docs/${id}/pages/${pn}/bookmark`, Object.assign({ on, name: name || "" }, pages.length > 1 ? { pages } : {})));
      if (pages.length > 1) toast(on ? `${name ? "“" + name + "”" : "A bookmark"} is on ${pages.length} pages.` : `The bookmark is off ${pages.length} pages.`); } catch (e) { toast(e.message); }
    draw();
  }
  /* The names of the bookmarks there are, suggested while one is typed: Tab (or a click) completes, the arrows choose. */
  let bmPick = 0;
  function bmNames(typed) {
    const t = String(typed || "").trim().toLowerCase(), seen = new Set(), out = [];
    doc.pages.forEach(p => { const b = p.bookmark || ""; if (!b || /^Page \d+$/.test(b) || seen.has(b.toLowerCase())) return; seen.add(b.toLowerCase()); out.push(b); });
    return out.filter(b => b.toLowerCase() !== t && (!t || b.toLowerCase().startsWith(t) || b.toLowerCase().split(/\s+/).some(w => w.startsWith(t))))
      .sort((a, b) => (b.toLowerCase().startsWith(t) - a.toLowerCase().startsWith(t)) || a.localeCompare(b)).slice(0, 6);
  }
  function bmSuggest(input, all) {
    const box = document.getElementById("bmsug"); if (!box) return [];
    const names = input ? bmNames(all ? "" : input.value) : []; bmPick = Math.max(0, Math.min(bmPick, names.length - 1));
    box.replaceChildren(...names.map((nm, k) => h("button", { class: "bmopt" + (k === bmPick ? " on" : ""), role: "option", "aria-selected": String(k === bmPick), tabindex: "-1",
      onpointerdown: e => { e.preventDefault(); input.value = nm; input.blur(); } }, h("span", {}, nm), k === bmPick ? h("kbd", {}, "Tab") : null)));
    box.hidden = !names.length; box.dataset.all = all ? "1" : "";
    if (names.length) { const r = input.getBoundingClientRect(); box.classList.toggle("up", r.top > window.innerHeight / 2); }
    return names;
  }
  function bmKey(e) {
    e.stopPropagation();
    const box = document.getElementById("bmsug"), all = !!(box && box.dataset.all), names = bmNames(all ? "" : e.target.value);
    if (e.key === "Tab" && names.length) { e.preventDefault(); e.target.value = names[Math.min(bmPick, names.length - 1)]; bmPick = 0; bmSuggest(e.target); return; }
    if ((e.key === "ArrowDown" || e.key === "ArrowUp") && names.length) { e.preventDefault(); bmPick = (bmPick + (e.key === "ArrowDown" ? 1 : names.length - 1)) % names.length; bmSuggest(e.target, all); return; }
    if (e.key === "Enter") e.target.blur();
    if (e.key === "Escape") { bmEdit = false; draw(); }
  }
  // (a bookmark just made still has its page's name, all of it selected: every bookmark there is, is offered)
  const bmFocus = () => { bmPick = 0; const i = document.getElementById("bmname"); if (i) { i.focus(); i.select(); bmSuggest(i, /^Page \d+$/.test(i.value)); } };
  function hashNames() {
    /* everything "#" can stand for: keywords first, then bookmarks, then the word for all bookmarked pages */
    const out = [];
    ((doc.vocab || {}).items || []).forEach(it => { const g = slug(it.term); if (g) out.push({ kind: "tag", slug: g, label: it.term, note: it.type || "keyword", id: it.id }); });
    doc.pages.forEach(p => { const g = slug(p.bookmark || ""); if (g) out.push({ kind: "bookmark", slug: g, label: p.bookmark, note: `bookmark · page ${p.n}`, page: p.n }); });
    if (doc.pages.some(p => p.bookmark)) out.push({ kind: "all", slug: "bookmarked", label: "bookmarked", note: "every bookmarked page" });
    return out;
  }
  function hashMatch(p, hsl, names) {
    /* does page p carry #hsl? An exact name wins; while a name is still being typed, its beginning is enough. */
    const exact = names.some(x => x.slug === hsl), ok = g => exact ? g === hsl : g.startsWith(hsl);
    if (p.bookmark && (ok(slug(p.bookmark)) || ok("bookmarked"))) return true;
    return (p.tags || []).some(t => { const x = names.find(y => y.kind === "tag" && y.id === t); return x && ok(x.slug); });
  }
  const tagFiltering = () => fTags.size > 0 || (() => { const hs = textTerms().hash; if (!hs.length) return false; const names = hashNames(); return hs.some(g => g && names.some(x => x.kind === "tag" && x.slug.startsWith(g))); })();
  function sugFor(el) {
    /* the "#word" the cursor is in, and what it could be completed to */
    const v = el.value, at = el.selectionStart == null ? v.length : el.selectionStart;
    let a0 = at; while (a0 > 0 && !/\s/.test(v[a0 - 1])) a0--;
    let b0 = at; while (b0 < v.length && !/\s/.test(v[b0])) b0++;
    const tok = v.slice(a0, b0);
    if (tok[0] !== "#" || /^\/.+\/[a-z]*$/.test(v.trim())) return null;
    const q = slug(tok.slice(1)), names = hashNames();
    const first = names.filter(x => x.slug.startsWith(q)), rest = names.filter(x => !x.slug.startsWith(q) && q && x.slug.includes(q));
    const seen = new Set(), items = first.concat(rest).filter(x => { const k = x.kind + x.slug + (x.page || ""); if (seen.has(k)) return false; seen.add(k); return true; }).slice(0, 8);
    return { a0, b0, q, items, at: sug && sug.q === q ? Math.min(sug.at, Math.max(0, items.length - 1)) : 0, empty: !names.length };
  }
  function sugTake(k) {
    const el = document.getElementById("ftext"), it = sug && sug.items[k == null ? sug.at : k];
    if (!el || !it) return;
    const v = el.value, put = "#" + it.slug + " ", where = sug.a0 + put.length;
    fText = v.slice(0, sug.a0) + put + v.slice(sug.b0).replace(/^\s+/, "");
    el.value = fText; sug = null; draw();
    el.focus(); try { el.setSelectionRange(where, where); } catch (e) { /* not a text field in this engine */ }
  }
  async function findNow(q) {
    /* search by meaning: the first time for a document (and after its text changed) it is prepared first */
    q = q.trim(); if (!q) { toast("Type what to look for."); return; }
    finding = { q, state: "asking" }; draw();
    for (;;) {
      let r;
      try { r = await api("POST", `/api/docs/${id}/find`, { q, k: topK }); } catch (e) { if (alive() && finding && finding.q === q) { finding = { q, state: "error", error: e.message }; draw(); } return; }
      if (!alive() || !finding || finding.q !== q) return;
      if (r.state === "ready") { found = { q, hits: r.hits, source: "embed" }; fMeaning = true; finding = null; draw(); return; }
      finding = Object.assign({ q }, r); if (r.download) emDl = r.download; draw();
      if (r.state !== "indexing") return;
      await new Promise(z => setTimeout(z, 700));
    }
  }
  async function getEmbed() {
    /* the small search model: downloaded once, then the search is tried again */
    try { emDl = (await api("POST", "/api/embed/download")).download; } catch (e) { toast(e.message); return; }
    draw();
    while (alive() && emDl && emDl.state === "working") { await new Promise(z => setTimeout(z, 1000)); try { emDl = (await api("GET", "/api/embed/download")).download; } catch (e) { /* next tick */ } if (alive()) draw(); }
    if (alive() && emDl && emDl.state === "done" && finding) findNow(finding.q);
  }
  function findLine() {
    if (!finding) { aiTrack("index", false); return null; }
    const ix = aiTrack("index", finding.state === "indexing" || finding.state === "asking", finding.total, finding.done);
    if (finding.state === "asking") return aiBar("Searching", ix.left, ix.t0, null);
    if (finding.state === "indexing") return aiBar(["Preparing this document for searching", finding.total ? ` · page ${Math.min(finding.total, finding.done + 1)} of ${finding.total}` : "", ". It is done once; later searches answer at once."], ix.left, ix.t0, null);
    if (finding.error === "download") { const d = emDl || {}, pct = d.total ? Math.min(100, 100 * d.got / d.total) : 0;
      return h("div", { class: "note", style: "margin:0" },
        d.state === "working" ? [h("b", {}, `Downloading ${d.label}`), h("div", { class: "bar" }, h("span", { style: `width:${pct.toFixed(1)}%` })), h("div", { class: "hint" }, `${(d.got / 1e9).toFixed(2)} of ${(d.total / 1e9).toFixed(2)} GB`)]
          : [h("b", {}, "Search by meaning needs a small model"), h("div", {}, d.state === "error" ? d.error : `${d.label || "Qwen3-Embedding 0.6B"}: ${d.gb || 0.6} GB, from Hugging Face. It understands over a hundred languages, Spanish among them, and runs beside the transcription model.`),
             h("button", { class: "btn primary small", onclick: getEmbed }, d.state === "error" || d.state === "stopped" ? "Carry on downloading" : "Download it")]); }
    return h("div", { class: "note", style: "margin:0" }, finding.error || "The search did not go through.", h("button", { class: "btn link small", onclick: () => { finding = null; draw(); } }, "Dismiss"));
  }
  const filtering = () => fStatus.size || fText.trim() || fTags.size || (fMeaning && hits());      // (textTerms is defined below)
  /* What "Words in the text" asks for -> { res: patterns that must all be found, regex: was it written as /…/, bad: why it
     cannot be used }. Plain words are looked for anywhere; a word with * (any letters) or ? (one letter) is matched as
     a whole word; /…/ is a regular expression. Accents and capitals are ignored. */
  let termsFor = null, termsNow = null;
  function textTerms() {
    if (termsFor === fText) return termsNow;
    const whole = fText.trim(), isRe = /^\/(.+)\/[a-z]*$/.test(whole), out = { res: [], regex: false, bad: "", hash: [] }, esc = t => t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    // "#name" words are bookmarks and keywords, not words to find in the text
    const raw = isRe ? whole : whole.split(/\s+/).filter(w => { if (w[0] !== "#") return true; const g = slug(w.slice(1)); if (g) out.hash.push(g); return false; }).join(" ");
    const m = /^\/(.+)\/[a-z]*$/.exec(raw);
    if (m) { out.regex = true; try { out.res.push(new RegExp(m[1], "giu")); } catch (e) { out.bad = String(e.message || e).split(": ").pop(); } }
    else fold(raw).split(/\s+/).filter(Boolean).forEach(w => {
      if (!/[*?]/.test(w)) { if (w.length > 1 || /\d/.test(w) || raw.length === 1) out.res.push(new RegExp(esc(w), "giu")); return; }
      if (!/[^*?]/.test(w)) return;                                      // only stars: nothing to look for
      const body = w.split(/([*?])/).map(x => x === "*" ? "[\\p{L}\\p{N}'’-]*" : (x === "?" ? "[\\p{L}\\p{N}]" : esc(x))).join("");
      try { out.res.push(new RegExp("(?<![\\p{L}\\p{N}])" + body + "(?![\\p{L}\\p{N}])", "giu")); }
      catch (e) { out.res.push(new RegExp(body, "giu")); }             // an older browser engine: without the whole-word edges
    });
    termsFor = fText; termsNow = out; return out;
  }
  const has = (re, text) => { re.lastIndex = 0; return re.test(text); };
  function shows(p) {
    if (fStatus.size && !fStatus.has(pageLabel(p).kind)) return false;
    if (fTags.size && ![...fTags].some(t => (p.tags || []).includes(t))) return false;      // tagged with any of the entities that are on
    if (fMeaning && hits() && !hits().some(x => x.page === p.n)) return false;
    const tt = textTerms();
    if (tt.hash.length) { const names = hashNames(); if (!tt.hash.every(g => hashMatch(p, g, names))) return false; }
    if (tt.res.length) { const plain = p.lines.map(l => l.text).join(" "), text = fold(plain); if (!tt.res.every(re => has(re, text) || (tt.regex && has(re, plain)))) return false; }
    return true;
  }
  function markSearch() {
    /* the words being searched for are marked in the transcription (and in the text over the scan). They are marked
       by the browser over the text as it is, without changing it, so typing in it is not disturbed. */
    if (!(window.CSS && CSS.highlights && window.Highlight)) return;
    const tt = textTerms();
    if (!tt.res.length) { CSS.highlights.delete("search"); return; }
    const ranges = [];
    root.querySelectorAll(".pane.text [data-line], .band .ot").forEach(el => {
      const walk = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
      for (let t = walk.nextNode(); t; t = walk.nextNode()) {
        let f = ""; for (let i = 0; i < t.data.length; i++) { const c = fold(t.data[i]); f += c.length === 1 ? c : (c[0] || " "); }      // letter for letter, so places agree
        for (const re of tt.res) for (const src of (tt.regex ? [f, t.data] : [f])) { if (src.length !== t.data.length) continue; re.lastIndex = 0;
          for (let m = re.exec(src); m; m = re.exec(src)) { if (!m[0].length) { re.lastIndex++; continue; } const r = document.createRange(); r.setStart(t, m.index); r.setEnd(t, m.index + m[0].length); ranges.push(r); } }
      }
    });
    CSS.highlights.set("search", new Highlight(...ranges));
  }
  async function startJob(body) { try { take(await api("POST", `/api/docs/${id}/jobs`, body)); } catch (e) { toast(e.message); } draw(); }
  let titleSeen = null, titleRan = null;
  function titleNews() {
    /* the model's title has just been put in: say so, with a way back. Only for a suggestion seen running on this
       screen: one that was finished before the document was opened is old news. */
    const j = job("title");
    if (!j) return;
    if (j.state === "queued" || j.state === "working") { titleRan = j.id; return; }
    if (j.id === titleSeen || (j.state !== "done" && j.state !== "error")) return;
    titleSeen = j.id;
    if (titleRan !== j.id) return;
    if (j.state === "error") { toast("No title could be suggested: " + j.error); return; }
    const was = j.result.was;
    if (j.result.title === was) toast("The model suggests the title the document already has.");
    else toast(`Titled “${j.result.title}”.`, { label: "Undo", run: async () => { await patch({ name: was }); draw(); } });
  }
  async function stopJob(kind) { try { take(await api("DELETE", `/api/docs/${id}/jobs/${kind}`)); } catch (e) { toast(e.message); } if (kind === "search" && found && found.source === "ask") fMeaning = false; draw(); }
  async function saveVocab(body) { try { take(await api("PUT", `/api/docs/${id}/vocab`, body)); } catch (e) { toast(e.message); } draw(); }
  /* One look for every piece of work the model does for the document (categories, entities, tagging, the index's
     sections, figures, the look over the document, an answer): a bar that fills with the time left counted down
     inside it, a line saying what is being done, and Stop. */
  const aiT0 = {}, aiPer = {};
  function aiBar(text, left, t0, onStop, fin) {
    const gone = (Date.now() - t0) / 1000;
    // (finished: a full bar that says so, not a countdown that has run out)
    if (fin) return h("div", { class: "aiprog fin" }, h("span", { class: "grow" }, h("div", { class: "abar", role: "progressbar", "aria-label": "Finished" }, h("span", { class: "fill full", style: "width:100%" }), h("b", {}, "Done"))));
    return h("div", { class: "aiprog" },
      h("span", { class: "grow" },
        h("div", { class: "abar", role: "progressbar", "aria-label": "Time left", "data-t0": t0, "data-at": Date.now(), "data-left": left == null ? "" : left.toFixed(1) },
          h("span", { class: "fill" + (left == null ? " idle" : ""), style: `width:${left == null ? 30 : Math.max(4, Math.min(97, 100 * gone / Math.max(1, gone + left))).toFixed(1)}%` }), h("b", {}, barText(left))),
        h("div", { class: "hint keep" }, text)),
      onStop ? h("button", { class: "btn small", onclick: onStop }, "Stop") : null);
  }
  function aiTrack(key, busy, steps, done) {
    /* -> {t0, left} for a piece of work seen running: the time left from the steps done so far, else from what a
       step took the last time this kind of work ran in this session */
    if (!busy) { const t = aiT0[key]; if (t) { if (t.steps) aiPer[key] = (Date.now() - t.t) / 1000 / t.steps; delete aiT0[key]; } return null; }
    const t = aiT0[key] = aiT0[key] || { t: Date.now() };
    if (steps) t.steps = steps;
    const gone = (Date.now() - t.t) / 1000;
    return { t0: t.t, left: steady("ai:" + key + ":" + t.t, steps && done ? gone / done * (steps - done) : (steps && aiPer[key] ? Math.max(0, aiPer[key] * steps - gone) : null), done || 0) };
  }
  function jobLine(kind, label) {
    const j = job(kind), busy = !!j && (j.state === "queued" || j.state === "working"), tr = aiTrack("job:" + kind, busy, j && j.total, j && j.done);
    if (j && j.state === "error") return h("div", { class: "note", style: "margin:0" }, j.error);
    if (!busy) return null;
    return aiBar([label, j.total ? ` · step ${Math.min(j.total, j.done + 1)} of ${j.total}` : " · waiting for the model"], tr.left, tr.t0, () => stopJob(kind));
  }
  // ---- Ask the model: conversations. A question, the model's answer with what it rests on, and follow-ups
  let askChat = null, askSeen = null, askRefs = new Set(), askSums = new Set(), askRefOpen = new Set(), askHits = new Set(), askFold = new Set(), askInfo = new Set(), askT0 = null, askPer = 0, askView = "list", askEnter = false, askMenu = false, askRename = null, askUnseen = new Set();
  const flatText = t => String(t || "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase().replace(/[^a-z0-9]/g, "");
  function askGo(pn, quote) {
    /* open the page a quote or a reference is on, the line a quote begins on selected; the conversation stays where it is scrolled */
    const at = () => root.querySelector(".askpanel .chat"), sc = at(), y = sc ? sc.scrollTop : 0, back = () => { const c = at(); if (c) c.scrollTop = y; };
    goPage(pn, "ask");
    if (quote) { const want = flatText(quote).slice(0, 24);
      if (want.length > 5) { const l = page().lines.find(x => { const t = flatText(x.text); return t.includes(want) || (t.length > 8 && want.startsWith(t.slice(-Math.min(t.length, 12)))) || flatText(quote).startsWith(t.slice(0, 18)); });
        if (l) { sel = l.id; draw(); reveal("scan"); } } }
    back(); requestAnimationFrame(back); setTimeout(back, 60);
  }
  const barText = left => left == null ? "working…" : left < 1.5 ? "almost done…" : (left < 60 ? `about ${Math.max(1, Math.round(left))} s left` : `about ${Math.floor(left / 60)}:${String(Math.round(left % 60)).padStart(2, "0")} left`);
  // the bars count down between redraws
  if (!window.__abarTick) window.__abarTick = setInterval(() => document.querySelectorAll(".abar").forEach(b => {
    if (b.dataset.left === "") return;                      // no estimate: the bar's own animation shows it is working
    const now = Date.now(), left = Math.max(0, +b.dataset.left - (now - +b.dataset.at) / 1000), gone = (now - +b.dataset.t0) / 1000;
    b.querySelector(".fill").style.width = Math.max(4, Math.min(97, 100 * gone / Math.max(1, gone + left))).toFixed(1) + "%"; b.querySelector("b").textContent = barText(left); }), 500);
  function askEnd(turn) {
    /* after a question is sent, the end of the conversation is shown; when its answer comes, the top of that answer */
    [60, 350].forEach(ms => setTimeout(() => { const c = root.querySelector(".askpanel .chat"); if (!c) return;
      const t = turn && c.querySelector(`[data-k="t${turn}"]`); c.scrollTop = t ? Math.max(0, t.offsetTop - c.offsetTop - 8) : c.scrollHeight; }, ms));
  }
  function askPanel() {
    const j = job("search"), busy = running("search"), past = doc.searches || [], when = t => new Date(t * 1000).toLocaleDateString(undefined, { day: "numeric", month: "short" });
    // conversations: a question and the follow-ups asked after it, oldest turn first; the newest conversation first
    const by = {}; past.forEach(x => { (by[x.chat || x.id] = by[x.chat || x.id] || []).push(x); });
    const chats = Object.entries(by).map(([cid, turns]) => ({ id: cid, turns: turns.slice().sort((a, b) => a.t - b.t) })).map(c => Object.assign(c, { t: c.turns[c.turns.length - 1].t })).sort((a, b) => b.t - a.t);
    chats.forEach(c => { const first = c.turns.find(x => x.id === c.id) || c.turns[0]; c.title = first.title || c.turns[0].query; });
    // an answer that has just come: shown at once in the conversation that is open on it (a new one becomes that
    // conversation); anywhere else its card in the list gets a dot until the conversation is opened
    if (askSeen) past.forEach(x => { if (askSeen.has(x.id)) return; const cid = x.chat || x.id;
      if (askView === "chat" && (askChat === cid || (askChat == null && !x.chat))) { askChat = cid; askFold.delete(x.id); askEnd(x.id); } else askUnseen.add(cid); });
    askSeen = new Set(past.map(x => x.id));
    if (askChat && !by[askChat]) { askChat = null; if (!(busy && !j.chat)) askView = "list"; }
    const cur = askView === "chat" ? (chats.find(c => c.id === askChat) || null) : null, shown = found && found.source === "ask" ? found : null;
    const openChat = c => { askChat = c.id; askView = "chat"; askEnter = true; askMenu = false; askRename = null; askUnseen.delete(c.id); askRefs = new Set(); askSums = new Set(); draw(); askEnd(); };
    const toList = () => { askView = "list"; askChat = null; askEnter = true; askMenu = false; askRename = null; draw(); };
    const forget = async c => { try { take(await api("DELETE", `/api/docs/${id}/searches/${c.id}`)); if (found && c.turns.some(x => x.id === found.id)) { found = null; fMeaning = false; } if (askChat === c.id) { askChat = null; askView = "list"; } askMenu = false; } catch (e) { toast(e.message); } draw(); };
    const rename = async (c, title) => { askRename = null; askMenu = false; title = title.trim(); if (title && title !== c.title) { try { take(await api("PATCH", `/api/docs/${id}/searches/${c.id}`, { title })); } catch (e) { toast(e.message); } } draw(); };
    const quoteBox = (pn, q, key, cited) => h("button", { class: "aquote" + (cited ? " cited" : ""), "data-k": key, title: `Open page ${pn} at this passage`, onclick: () => askGo(pn, q) }, h("span", { class: "qm", "aria-hidden": "true" }, "“"), h("span", {}, q));
    const send = () => { if (busy) return; const q = askQ.trim(); if (!q) { toast("Type your question."); return; } askQ = ""; const box = document.getElementById("askq"); if (box) box.value = "";
      if (askView !== "chat") { askView = "chat"; askChat = null; askEnter = true; }      // asked from the list: a new conversation, opened on its question
      startJob(Object.assign({ kind: "search", query: q }, cur ? { chat: cur.id } : {})); askEnd(); };
    const turnView = x => {
      const s = x.summary || null, hitOf = {}; x.hits.forEach(hh => { hitOf[hh.page] = hh; });
      const folded = askFold.has(x.id), refsOpen = askRefOpen.has(x.id);
      const answer = !x.hits.length ? "I found no page that matches." : (s && s.answer ? s.answer : `${plural(x.hits.length, "page")} match${x.hits.length === 1 ? "es" : ""}.`);
      const points = s && s.points && s.points.length ? h("div", { class: "apoints" }, s.points.map((pt, pi) => {
        // one chip a page; what opens under the point is that page's summary when the page is cited, else the quotes cited from it
        const pages = []; pt.refs.forEach(r => { let g = pages.find(q => q.page === r.page); if (!g) pages.push(g = { page: r.page, whole: false, quotes: [] }); if (r.quote) g.quotes.push(r.quote); else g.whole = true; });
        // (a full reply comes in groups: the group's title stands over its first point, with how many it holds)
        const head = pt.group && (pi === 0 || s.points[pi - 1].group !== pt.group) ? h("div", { class: "apgroup", "data-k": "gr" + pi }, h("b", {}, pt.group), h("span", {}, String(s.points.filter(q => q.group === pt.group).length))) : null;
        return [head, h("div", { class: "apoint" + (pt.group ? " in" : ""), "data-k": "pt" + pi },
          h("div", { class: "aptext" }, pt.text, pages.map(g => { const key = `${x.id}:${pi}:${g.page}`, on = askRefs.has(key);
            return h("button", { class: "aref" + (on ? " on" : ""), "data-k": key, "aria-expanded": String(on), title: `What this rests on, from page ${g.page}`, onclick: () => { if (on) askRefs.delete(key); else askRefs.add(key); draw(); } }, `p. ${g.page}`); })),
          pages.filter(g => askRefs.has(`${x.id}:${pi}:${g.page}`)).map(g => { const hh = hitOf[g.page] || { quotes: [], why: "" }, key = `${x.id}:${pi}:${g.page}`, qs = hh.quotes || [], more = askSums.has(key);
            return h("div", { class: "arefbox", "data-k": "rb" + key },
              g.whole || !g.quotes.length
                ? [h("button", { class: "asum", "aria-expanded": String(more), disabled: !qs.length, title: qs.length ? (more ? "Hide its quotes" : "Show the quotes this rests on") : "", onclick: () => { if (more) askSums.delete(key); else askSums.add(key); draw(); } },
                     qs.length ? h("span", { class: "chev" }, more ? "▾" : "▸") : null, h("span", {}, hh.why || `Page ${g.page}`)),
                   more ? qs.map((q, k) => quoteBox(g.page, q, key + "q" + k, g.quotes.includes(k + 1))) : null]
                : g.quotes.map(k => qs[k - 1] ? quoteBox(g.page, qs[k - 1], key + "q" + k, false) : null)); }))]; })) : null;
      const refs = x.hits.length ? h("div", { class: "arefs" + (refsOpen ? " open" : "") },
        h("div", { class: "arefhead" },
          h("button", { class: "arefttl", "aria-expanded": String(refsOpen), title: refsOpen ? "Collapse the references" : "Show the pages this rests on", onclick: () => { if (refsOpen) askRefOpen.delete(x.id); else askRefOpen.add(x.id); draw(); } },
            h("span", { class: "chev" }, refsOpen ? "▾" : "▸"), h("b", {}, `References · ${x.hits.length}`)),
          refsOpen ? h("div", { class: "arefacts" },
            x.hits.length > 1 ? h("button", { class: "btn link small", onclick: () => { const mine = x.hits.map(hh => x.id + ":" + hh.page), any = mine.some(k => askHits.has(k)); mine.forEach(k => any ? askHits.delete(k) : askHits.add(k)); draw(); } }, x.hits.some(hh => askHits.has(x.id + ":" + hh.page)) ? "Hide quotes" : "Show quotes") : null) : null),
        refsOpen ? h("div", { class: "apages" }, x.hits.map(hh => { const hk = x.id + ":" + hh.page, open = askHits.has(hk), qs = hh.quotes || [];
          return h("div", { class: "apage" + (open ? " open" : ""), "data-k": hh.page, "aria-current": String(hh.page === n) },
            h("div", { class: "aprow" },
              h("button", { class: "aptog", "aria-expanded": String(open), title: open ? "Hide the quotes" : "Show the quotes from this page", onclick: () => { if (open) askHits.delete(hk); else askHits.add(hk); draw(); } },
                h("span", { class: "chev" }, open ? "▾" : "▸"), h("b", {}, `Page ${hh.page}`), h("span", { class: "why" }, hh.why || "")),
              qs.length ? null : h("span", { class: "qcount none", title: "The model gave no quote that stands in this page" }, "no quote"),
              h("button", { class: "btn link small", onclick: () => askGo(hh.page) }, "Open")),
            open ? h("div", { class: "apquotes" }, qs.length ? qs.map((q, k) => quoteBox(hh.page, q, hk + "q" + k, false)) : h("div", { class: "hint keep" }, "The model said this page matches but could not point to a passage in it, also when asked again.")) : null); })) : null) : null;
      return h("div", { class: "turn" + (folded ? " folded" : ""), "data-k": "t" + x.id },
        h("div", { class: "msg me" }, h("div", { class: "bub" }, x.query)),
        h("div", { class: "msg ai" }, h("div", { class: "bub" },
          h("button", { class: "foldbtn", "aria-label": folded ? "Open this answer" : "Collapse this answer", title: folded ? "Open this answer" : "Collapse this answer", onclick: () => { if (folded) askFold.delete(x.id); else askFold.add(x.id); draw(); } }, folded ? "▸" : "▾"),
          h("div", { class: "aanswer" }, answer),
          folded ? null : [s && s.failed ? h("div", { class: "hint keep" }, "The pages were found, but the answer could not be written: ", s.failed) : null,
            points, refs,
            h("div", { class: "ameta" },
              askInfo.has(x.id) ? h("span", { class: "grow" }, `${x.model || "The model’s"} answer ${x.direct ? "with existing reference only" : (x.asked ? `after searching for “${x.asked}”` : `after reading ${plural(x.pages || 0, "page")}`)} on ${when(x.t)}`) : h("span", { class: "grow" }),
              h("button", { class: "infobtn", "aria-expanded": String(askInfo.has(x.id)), "aria-label": "How this answer was made", title: "How this answer was made", onclick: () => { if (askInfo.has(x.id)) askInfo.delete(x.id); else askInfo.add(x.id); draw(); } }, "i"))])));
    };
    const k = sum.ask || {};
    // how long is left: from the steps done so far once there are some, else from this computer's measured reading speed
    const pkey = busy ? (j.query || "") + "|" + (j.chat || "") : null;
    if (!busy && askT0 && askT0.calls) askPer = (Date.now() - askT0.t) / 1000 / askT0.calls;      // what a call took, for the next estimate
    if (busy && askT0 && askT0.key === pkey) askT0.calls = (j.total || 0) + 1 + (j.chat ? 1 : 0);
    if (!busy) askT0 = null; else if (!askT0 || askT0.key !== pkey) askT0 = { key: pkey, t: Date.now() };
    const gone = askT0 ? (Date.now() - askT0.t) / 1000 : 0, each = k.seconds && k.calls ? k.seconds / (k.calls + 1) : (askPer || null), whole = k.seconds || (each && k.calls ? each * (k.calls + 1) : null);
    // (the steps: each part of the text read, then the answer written)
    const stepsDone = j && j.total ? (j.writing ? j.total : j.done || 0) : 0;
    const left = !busy ? null : stepsDone ? gone / stepsDone * (j.total + 1 - stepsDone)
      : j.total ? (whole ? Math.max(0, whole - gone) : null) : (each ? Math.max(0, each - gone) : null);
    const pending = busy && askView === "chat" && ((j.chat || null) === (cur ? cur.id : null)) ? h("div", { class: "turn", "data-k": "pending" },
      h("div", { class: "msg me" }, h("div", { class: "bub" }, j.query || "")),
      h("div", { class: "msg ai" }, h("div", { class: "bub wait" },
        aiBar([j.writing ? "Writing the answer" : j.total ? `Reading the text · step ${Math.min(j.total, j.done + 1)} of ${j.total}` : (j.chat ? "Looking at the conversation so far" : "Waiting for the model"), j.asked ? ` · searching for “${j.asked}”` : ""],
              left, askT0.t, () => stopJob("search")),
        // the pages found so far, with what the model noted and quoted from each, as the steps end
        (j.live || []).length ? h("div", { class: "arefs open sofar" },
          h("div", { class: "arefhead" }, h("span", { class: "arefttl", style: "cursor:default" }, h("b", {}, `Found so far · ${plural(j.live.length, "page")}`))),
          h("div", { class: "apages" }, j.live.map(hh => h("div", { class: "apage open", "data-k": hh.page, "aria-current": String(hh.page === n) },
            h("div", { class: "aprow" }, h("span", { class: "aptog", style: "cursor:default" }, h("b", {}, `Page ${hh.page}`), h("span", { class: "why" }, hh.why || "")),
              h("button", { class: "btn link small", onclick: () => askGo(hh.page) }, "Open")),
            (hh.quotes || []).length ? h("div", { class: "apquotes" }, hh.quotes.map((q, k) => quoteBox(hh.page, q, "live" + hh.page + "q" + k, false))) : null)))) : null))) : null;
    const composer = h("div", { class: "composer" },
      h("textarea", { id: "askq", rows: 2, maxlength: 400, value: askQ, "aria-label": cur ? "A follow-up question" : "Your question", placeholder: askView === "chat" ? "Ask a follow-up…" : "Ask about this document…",
                      oninput: e => { askQ = e.target.value; },
                      onkeydown: e => { e.stopPropagation(); if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); send(); } else if (e.key === "Escape" && askView === "chat" && !e.target.value) toList(); } }),
      h("button", { class: "btn primary send", disabled: busy || !sum.ready, title: "Send (Ctrl+Enter)", onclick: send }, busy ? "…" : "Ask"),
      doc.options.images ? h("div", { class: "hint keep askpics" }, `Page images are on for this document: the model reads one page a call (${plural(sum.ready, "call")}).`) : null);
    const enter = askEnter ? " enter" : ""; askEnter = false;
    if (askView !== "chat") {
      /* home: the conversations there are, newest first; the chat bar under them starts a new one */
      const last = c => { const t = c.turns[c.turns.length - 1], sm = t.summary || {}; return sm.answer || (t.hits.length ? `${plural(t.hits.length, "page")} found.` : "No page matches."); };
      return h("div", { class: "lines doctab askpanel chatmode" },
        h("div", { class: "chat clist" + enter },
          chats.length ? h("div", { class: "clhead" }, h("b", {}, "Conversations")) : null,
          busy && !j.chat ? h("button", { class: "ccard", "data-k": "new", onclick: () => { askView = "chat"; askChat = null; askEnter = true; draw(); askEnd(); } },
            h("span", { class: "ctop" }, h("b", {}, j.query || ""), h("span", { class: "cmeta" }, "now")), h("span", { class: "cprev" }, h("span", { class: "spinner" }), " Answering…")) : null,
          chats.map(c => { const going = busy && j.chat === c.id;
            return h("button", { class: "ccard" + (askUnseen.has(c.id) ? " unseen" : ""), "data-k": c.id, title: "Open this conversation", onclick: () => openChat(c) },
              h("span", { class: "ctop" }, askUnseen.has(c.id) ? h("i", { class: "cdot", role: "img", "aria-label": "A new answer" }) : null, h("b", {}, c.title), h("span", { class: "cmeta" }, when(c.t))),
              h("span", { class: "cprev" }, going ? [h("span", { class: "spinner" }), " Answering…"] : [last(c), c.turns.length > 1 ? ` · ${plural(c.turns.length, "question")}` : ""])); }),
          !chats.length && !busy ? h("div", { class: "chatempty" }, "Ask a question about this document, or ask the model to find something in it.")
            : h("div", { class: "clhint" }, "Type below to start a new conversation. Click a card to pick one up where you left it."),
          j && j.state === "error" ? h("div", { class: "note", style: "margin:0" }, j.error) : null),
        composer);
    }
    /* a conversation: a panel of its own, with the way back and its name over it */
    const title = cur ? cur.title : (busy ? j.query || "New conversation" : "New conversation");
    const pagesOf = cur ? [...new Map(cur.turns.flatMap(t => t.hits).map(hh => [hh.page, hh])).values()].sort((a, b) => a.page - b.page) : [];
    const filtered = cur && shown && shown.id === cur.id;
    return h("div", { class: "lines doctab askpanel chatmode", onkeydown: e => { if (e.key === "Escape" && askRename == null && !e.defaultPrevented) { e.stopPropagation(); if (askMenu) { askMenu = false; draw(); } else toList(); } } },
      h("div", { class: "chathead" },
        h("button", { class: "cback", "aria-label": "All conversations", title: "All conversations (Esc)", onclick: toList }, svg("M10 3 5 8l5 5", 16), "All"),
        askRename != null && cur
          ? h("input", { id: "chatname", class: "ctitle", type: "text", value: askRename, maxlength: 80, "aria-label": "Name of this conversation",
              oninput: e => { askRename = e.target.value; }, onkeydown: e => { e.stopPropagation(); if (e.key === "Enter") e.target.blur(); else if (e.key === "Escape") { askRename = null; draw(); } },
              onblur: e => { if (askRename != null) rename(cur, e.target.value); } })
          : h("b", { class: "ctitle", title }, title),
        cur ? h("span", { class: "cmenuwrap" },
          h("button", { class: "cmore" + (askMenu ? " on" : ""), "aria-label": "Rename or forget this conversation", "aria-expanded": String(askMenu), onclick: () => { askMenu = !askMenu; draw(); } }, "···"),
          askMenu ? h("div", { class: "cmenu", role: "menu" },
            h("button", { role: "menuitem", onclick: () => { askMenu = false; askRename = cur.title; draw(); const x = document.getElementById("chatname"); if (x) { x.focus(); x.select(); } } }, "Rename"),
            pagesOf.length ? h("button", { role: "menuitem", onclick: () => { askMenu = false; if (filtered) { found = null; fMeaning = false; } else { found = { q: cur.title, hits: pagesOf, source: "ask", id: cur.id }; fMeaning = true; } draw(); } },
              filtered ? "Show all pages in the page list" : "Show its pages in the page list") : null,
            h("div", { class: "csep" }),
            h("button", { role: "menuitem", class: "danger", onclick: () => forget(cur) }, "Forget this conversation")) : null) : null),
      h("div", { class: "chat" + enter, onclick: () => { if (askMenu) { askMenu = false; draw(); } } }, cur ? cur.turns.map(turnView) : null, pending,
        !cur && !pending ? h("div", { class: "chatempty" }, "Ask a question about this document, or ask the model to find something in it.") : null,
        j && j.state === "error" ? h("div", { class: "note", style: "margin:0" }, j.error) : null),
      composer);
  }

  // ---- Keywords and entities: see (the plots), browse (the list), change (by hand, or with the model), tag
  const KWPAL = ["#5B8DEF", "#E8A33D", "#4CB782", "#D9647A", "#9B7BE0", "#3FB6C6", "#C98A5E", "#8FA838", "#E06FB8", "#7A8AA0", "#B5654A", "#5E6AD2"];
  let kwMode = "view", kwSort = "order", kwGroup = false, kwCat = null, kwOn = new Set(), kwWide = new Set(), kwPaint = null, newTypeName = "", newAbout = "", kwArm = "";
  // a category's colour darkened enough to be read as text on white
  const kwInk = t => { const c = kwColor(t), n = parseInt(c.slice(1), 16), f = v => Math.round(v * 0.68).toString(16).padStart(2, "0"); return "#" + f(n >> 16) + f((n >> 8) & 255) + f(n & 255); };
  function dragRows(ev, listSel, key, done) {
    /* reorder a list by dragging a row's tab: a line shows where the row will land; done(from, to) is given its old and new place */
    ev.preventDefault();
    const rows = () => [...root.querySelectorAll(listSel + " > [data-drag]")], from = rows().findIndex(r => r.dataset.k === key); if (from < 0) return;
    let slot = from;
    const paint = on => rows().forEach((r, i, a) => { r.classList.toggle("dragging", on && i === from); r.classList.toggle("dropb", on && slot === i && slot !== from && slot !== from + 1); r.classList.toggle("dropa", on && slot === a.length && i === a.length - 1 && from !== a.length - 1); });
    const mv = e => { const rs = rows(); slot = rs.length; for (let i = 0; i < rs.length; i++) { const b = rs[i].getBoundingClientRect(); if (e.clientY < b.top + b.height / 2) { slot = i; break; } } paint(true); };
    const up = () => { window.removeEventListener("pointermove", mv); window.removeEventListener("pointerup", up); window.removeEventListener("pointercancel", up); paint(false); document.body.classList.remove("rowdrag");
      const to = slot > from ? slot - 1 : slot; if (to !== from) done(from, to); };
    document.body.classList.add("rowdrag"); paint(true);
    window.addEventListener("pointermove", mv); window.addEventListener("pointerup", up); window.addEventListener("pointercancel", up);
  }
  const moved = (a, from, to) => { const b = a.slice(), [x] = b.splice(from, 1); b.splice(Math.max(0, Math.min(b.length, to)), 0, x); return b; };
  // the tab a row is dragged by (the arrow keys move the row too)
  const dragTab = (listSel, key, label, color, k, n, done) => h("button", { class: "dtab", style: color ? `background:${color}` : "", "aria-label": `Move ${label}: drag, or use the up and down arrow keys`, title: "Drag to reorder",
    onpointerdown: e => dragRows(e, listSel, key, done),
    onkeydown: e => { if (e.key === "ArrowUp" && k > 0) { e.preventDefault(); done(k, k - 1); } else if (e.key === "ArrowDown" && k < n - 1) { e.preventDefault(); done(k, k + 1); } } }, h("span", { "aria-hidden": "true" }, "⋮⋮"));
  const kwColor = t => KWPAL[Math.max(0, doc.vocab.types.indexOf(t)) % KWPAL.length];
  const kwVal = it => it.tagged || it.count || 0;
  /* An entity switched on or off: in the chart, and as a filter of the page list (pages tagged with any entity that is on),
     the same switch. An entity no page is tagged with yet is only shown in the chart: it would filter every page away. */
  function kwSet(itId, v) {
    if (v) { kwOn.add(itId); if (doc.pages.some(p => (p.tags || []).includes(itId))) fTags.add(itId); } else { kwOn.delete(itId); fTags.delete(itId); }
  }
  function kwPlots(items) {
    /* two plots: how much there is of each type, and every entry by how many pages it is on */
    const types = doc.vocab.types.filter(t => items.some(x => x.type === t)), anyTag = items.some(x => x.tagged);
    const per = types.map(t => { const its = items.filter(x => x.type === t); return { t, n: its.length, v: its.reduce((a, x) => a + kwVal(x), 0) }; });
    const top = Math.max(1, ...per.map(x => x.v || x.n));
    const cats = h("div", { class: "kwcats", role: "group", "aria-label": "Categories: click one to show only its entities in the chart below" }, per.map(c => { const w = Math.max(3, 100 * (c.v || c.n) / top), on = kwCat === c.t;
      // a name longer than its bar stands beside the bar, in dark text; inside it only where it fits
      const box = root.querySelector(".kwcats"), track = Math.max(120, (box ? box.clientWidth : 420) - 102), out = w / 100 * track < c.t.length * 7.6 + 18;
      return h("button", { class: "kwcat" + (on ? " on" : "") + (kwCat && !on ? " dim" : ""), "data-k": c.t, "aria-pressed": String(on), title: on ? "Show every category again" : `Show only ${c.t} in the chart below`,
        onclick: () => { kwCat = on ? null : c.t; draw(); } },
        h("span", { class: "trk" }, h("span", { class: "cb", style: `width:${w}%;background:${kwColor(c.t)}` }), h("span", { class: "nm" + (out ? " out" : ""), style: out ? `margin-left:${w}%` : "" }, c.t)), h("span", { class: "ct", title: `${c.n} ${c.n === 1 ? "entity" : "entities"}, on ${c.v} ${c.v === 1 ? "page" : "pages"} in all` }, h("small", {}, `${c.n} ${c.n === 1 ? "entity" : "entities"}`), h("b", {}, c.v))); }));
    // every entry as a bar, tallest first, in the colour of its type
    const list = items.filter(x => !kwCat || x.type === kwCat).slice().sort((a, b) => kwVal(b) - kwVal(a) || a.term.localeCompare(b.term)), cut = list.slice(0, 160);
    // labels: the top entry of each category, and the chosen one. They stand above the bars as a staircase, from the tallest
    // bar's label at the top left down to the right, one row each, so none can cover a bar or another label.
    // labels: every entity that is switched on, and the top entity of each category. Each name stands just over its own
    // bar when it can (the bars to its right are no taller, so there is room over them); where names or their lines would
    // run into each other, the one further left goes a row higher. The drawing keeps one height whatever is switched on.
    const EXTRA = Math.min(6, cut.length);
    const tops = []; types.forEach(t => { const i = cut.findIndex(x => x.type === t); if (i >= 0) tops.push(i); });
    // (one unit of the drawing is one pixel: its width is the pane's, measured, so narrowing the pane never shrinks the lettering)
    const host = root.querySelector(".kwchart") || root.querySelector(".lines.kw"), W = Math.max(280, Math.min(1400, Math.round((host ? host.clientWidth : 540) - (root.querySelector(".kwchart") ? 22 : 46))));
    requestAnimationFrame(() => { const el = root.querySelector(".kwchart"); if (el && Math.abs(el.clientWidth - 22 - W) > 3 && el.clientWidth - 22 >= 280) draw(); });      // the pane's width has changed since this was drawn
    const ROW = 17, L = 46, R = 8, BOT = 8, ROWS = Math.max(1, types.length + EXTRA), H = 12 + ROW * ROWS + 130 + BOT, pw = W - L - R, max = Math.max(1, ...cut.map(kwVal));
    /* The drawing keeps one height. Inside it the bars rise as far as the names leave room: rows are kept over the tallest
       bar only as the names that are wanted need them (found below by trying one row, then two, ...), so with few names
       the bars fill nearly all of it. */
    let TOP = 12 + ROW, ph = H - TOP - BOT;
    const bw = Math.min(40, pw / Math.max(1, cut.length)), gap = bw > 6 ? Math.min(3, bw * 0.18) : (bw > 2.5 ? 0.6 : 0);
    const X = i => L + i * bw, Yt = v => TOP + ph - Math.max(v ? 2 : 0.5, ph * v / max);
    const place = want => { const done = [], left = [];
      want.slice().sort((a, b) => b - a).forEach(i => { const it = cut[i], text = it.term.length > 30 ? it.term.slice(0, 29) + "…" : it.term, tw = text.length * 7.7 + 4, cx = X(i) + (bw - gap) / 2, ty = Yt(kwVal(it));
        // the name stands to the right of its bar's line; where there is no room left there, to the left of it
        const toLeft = cx + 9 + tw > W - 2 && cx - 9 - tw >= L, x0 = toLeft ? cx - 9 - tw : Math.max(L, Math.min(cx + 9, W - tw - 2)), x1 = x0 + tw;
        // no lower than just over its own bar, and over every bar its lettering runs across
        let y = ty - 6;
        for (let k = Math.max(0, Math.floor((x0 - L) / bw)); k < cut.length && X(k) < x1; k++) y = Math.min(y, Yt(kwVal(cut[k])) - 6);
        for (let guard = 0; guard < 400; guard++) {
          const hit = done.find(o => (o.x0 < x1 + 4 && o.x1 > x0 - 4 && Math.abs(o.y - y) < ROW)                                   // two names in the same place
            || (o.cx > x0 - 3 && o.cx < x1 + 3 && o.y - ROW < y && y < o.ty + 4)                                                // this name across the other's line
            || (cx > o.x0 - 3 && cx < o.x1 + 3 && o.y > y - 4 && o.y < ty + ROW - 4));                                           // this line through the other's name
          if (!hit) break;
          y = Math.min(y - 1, hit.y - ROW);
        }
        if (y < 13) { left.push(i); return; }
        done.push({ i, it, text, cx, ty, x0, x1, tw, y, toLeft }); });
      return { done, left }; };
    const on = cut.map((x, i) => kwOn.has(x.id) ? i : -1).filter(i => i >= 0);
    // every name if all fit; else the ones switched on come before the tops of the categories
    let placed = null;
    for (let r = 1; r <= ROWS; r++) {
      TOP = 12 + ROW * r; ph = H - TOP - BOT;
      placed = place([...new Set(tops.concat(on))]);
      if (!placed.left.length || (r >= 2 && !placed.left.some(i => on.includes(i)))) break;      // (the tops of the categories are named where they fit; rows are added only for what is switched on)
      if (r === ROWS && placed.left.some(i => on.includes(i))) { const p2 = place(on); if (p2.left.length < placed.left.filter(i => on.includes(i)).length) placed = p2; }
    }
    const labels = placed.done.sort((a, b) => a.i - b.i);
    const chart = svgEl("svg", { class: "kwhist", viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": `${cut.length} entities by the number of pages each is ${anyTag ? "tagged on" : "found on"}` },
      svgEl("line", { class: "base", x1: L, x2: W - R, y1: TOP + ph + 0.5, y2: TOP + ph + 0.5 }),
      // the y axis: what the height of a bar counts, with the top of the scale and its middle
      svgEl("line", { class: "base", x1: L - 0.5, x2: L - 0.5, y1: TOP, y2: TOP + ph + 0.5 }),
      [...new Set([max, Math.round(max / 2), 0])].map(v => [svgEl("line", { class: "base", x1: L - 4, x2: L - 0.5, y1: (TOP + ph - ph * v / max + 0.5).toFixed(1), y2: (TOP + ph - ph * v / max + 0.5).toFixed(1) }),
        svgEl("text", { class: "tick", x: L - 6, y: (TOP + ph - ph * v / max + 4).toFixed(1), "text-anchor": "end" }, String(v))]),
      svgEl("text", { class: "axis", transform: `translate(12 ${(TOP + ph / 2).toFixed(1)}) rotate(-90)`, "text-anchor": "middle" }, "Counts (pages)"),
      cut.map((it, i) => svgEl("rect", { class: "b" + (kwOn.has(it.id) ? " sel" : "") + (kwOn.size && !kwOn.has(it.id) ? " dim" : ""), "data-k": it.id, x: X(i).toFixed(2), y: Yt(kwVal(it)).toFixed(2), width: Math.max(0.6, bw - gap).toFixed(2), height: (TOP + ph - Yt(kwVal(it))).toFixed(2), fill: kwColor(it.type), rx: bw > 8 ? 1.5 : 0,
        onclick: () => { kwSet(it.id, !kwOn.has(it.id)); draw(); } }, svgEl("title", {}, `${it.term} (${it.type}): ${kwVal(it)} ${kwVal(it) === 1 ? "page" : "pages"}`))),
      labels.map(lb => {
        // the line from a bar to its name: up, then across to the near end of the name, whichever side the name is on; straight up to under it when it stands over the bar
        const right = lb.x0 >= lb.cx;
        const d = right ? `V${(lb.y - 3.5).toFixed(1)} H${(lb.x0 - 2).toFixed(1)}` : (lb.toLeft ? `V${(lb.y - 3.5).toFixed(1)} H${(lb.cx - 7).toFixed(1)}` : `V${(lb.y + 3.5).toFixed(1)}`);
        return [svgEl("path", { class: "lead", d: `M${lb.cx.toFixed(1)} ${(lb.ty - 2).toFixed(1)} ${d}` }),
        svgEl("circle", { class: "leaddot", cx: lb.cx.toFixed(1), cy: (lb.ty - 2).toFixed(1), r: 1.6, fill: kwColor(lb.it.type) }),
        // (a name to the left ends exactly at its line: set from its end, whatever its real width)
        svgEl("text", Object.assign({ class: "lab" + (kwOn.has(lb.it.id) ? " sel" : ""), y: lb.y.toFixed(1) }, lb.toLeft ? { x: (lb.cx - 9).toFixed(1), "text-anchor": "end" } : { x: (lb.x0 + 1).toFixed(1) }), lb.text)]; }));
    return h("div", { class: "kwplots" }, cats,
      h("div", { class: "kwchart" }, kwCat ? h("div", { class: "kwdh" }, h("span", { class: "grow" }), h("button", { class: "kwall", onclick: () => { kwCat = null; draw(); } }, "show all categories")) : null,
        chart, list.length > cut.length ? h("div", { class: "kwdh" }, `The ${cut.length} with the most pages are drawn.`) : null));
  }
  function keywordsRow() {
    const v = doc.vocab, tp = sum.tagging || {}, items = v.items, types = v.types, sel = [...selPages].sort((a, b) => a - b);
    const tagBusy = running("tag"), vocabBusy = running("vocab"), typesBusy = running("types"), aiBusy = vocabBusy || typesBusy;
    if (kwCat && !types.includes(kwCat)) kwCat = null;
    [...kwOn].forEach(k => { if (!items.some(x => x.id === k)) kwOn.delete(k); });
    const notes = vPrompt != null ? vPrompt : v.prompt;
    // nothing made yet: no entities, and the categories still the ones every document starts with
    const untouched = !items.length && types.join("|") === "person|place|institution|work|date|keyword", empty = !items.length && kwMode === "view";
    const saveItems = its => saveVocab({ items: its });
    const seg = (label, cur, opts, set) => h("div", { class: "kwseg", role: "group", "aria-label": label }, opts.map(([k, t]) => h("button", { "aria-pressed": String(cur === k), "data-k": String(k), onclick: () => { set(k); draw(); } }, t)));
    // ---- the model's two routines, both steered by the same notes
    const armed = key => kwArm === key;
    const routine = (key, title, addLabel, redoLabel, has, run) => h("div", { class: "airow", "data-k": key },
      h("div", { class: "grow" }, h("b", {}, title)),
      has ? h("button", { class: "aibtn add", disabled: aiBusy || !sum.ready, title: "Keeps everything there is and adds what is missing", onclick: () => { kwArm = ""; run(true); } }, h("i", {}, "+"), addLabel) : null,
      h("button", { class: "aibtn " + (has ? "redo" : "make") + (armed(key) ? " armed" : ""), disabled: aiBusy || !sum.ready, title: has ? "Throws away what there is and makes it anew" : "", onclick: () => { if (has && !armed(key)) { kwArm = key; draw(); return; } kwArm = ""; run(false); } },
        h("i", {}, has ? "↻" : "✦"), has ? swapLabel(armed(key) ? "Click again: replaces all" : redoLabel, armed(key) ? redoLabel : "Click again: replaces all") : addLabel.replace(/^Add /, "Create ")));
    const ai = kwMode === "ai" ? h("div", { class: "aibox" },
      h("div", { class: "field" }, h("label", { for: "vprompt" }, "Notes to AI"),
        h("textarea", { id: "vprompt", rows: 3, "data-fit": "1", maxlength: 1200, value: notes, placeholder: "What the index is for and what to look out for. For example: the nuns and confessors named, the convents and towns, the devotions and illnesses described",
                        oninput: e => { vPrompt = e.target.value; }, onchange: e => saveVocab({ prompt: e.target.value }) })),
      h("div", { class: "aiflow" },
        routine("types", "1 · Categories", "Add categories", "Rewrite categories", !untouched,
          keep => startJob({ kind: "types", prompt: notes, keep })),
        jobLine("types", "Choosing the categories"),
        routine("vocab", "2 · Entities", "Add entities", "Rewrite entities", items.length > 0,
          keep => startJob({ kind: "vocab", prompt: notes, types, keep })),
        jobLine("vocab", "Finding the entities"))) : null;
    // ---- the types of entry: above the entities, which fall under them
    const addType = (at, name) => { const nv = String(name || "").trim().toLowerCase(); if (!nv) return false; if (types.includes(nv)) { toast("There is already a category with that name."); return false; }
      const a = types.slice(); a.splice(at, 0, nv); saveVocab({ types: a }); return true; };
    // a place to type a new category: between two rows (it opens when pointed at or clicked into), and always at the end
    const typeSlot = at => h("input", { class: "tyins" + (at === types.length ? " last" : ""), "data-k": "ins" + at, type: "text", maxlength: 24, placeholder: at === types.length ? "Type a new category…" : "Type a new category to put here…", "aria-label": at === types.length ? "A new category, at the end" : `A new category, before ${types[at]}`,
      onkeydown: e => { e.stopPropagation(); if (e.key === "Enter") e.target.blur(); else if (e.key === "Escape") { e.target.value = ""; e.target.blur(); } },
      onchange: e => { const v = e.target.value; e.target.value = ""; addType(at, v); } });
    const typeEdit = kwMode === "manual" ? h("div", { class: "kwtypes edit" },
      h("div", { class: "tylist" }, types.map((t, k) => [h("div", { class: "tyrow", "data-k": t, "data-drag": "1" },
        dragTab(".tylist", t, `the category ${t}`, kwColor(t), k, types.length, (from, to) => saveVocab({ types: moved(types, from, to) })),
        h("input", { type: "text", value: t, maxlength: 24, "aria-label": `Category ${k + 1}`, style: `color:${kwInk(t)}`,
          onchange: e => { const nv = e.target.value.trim().toLowerCase(); if (!nv || nv === t) { e.target.value = t; return; } if (types.includes(nv)) { toast("There is already a category with that name."); e.target.value = t; return; }
            saveVocab({ types: types.map(x => x === t ? nv : x), items: items.map(x => x.type === t ? Object.assign({}, x, { type: nv }) : x) }); } }),
        h("button", { class: "delbtn", disabled: types.length < 2, "aria-label": `Delete the category ${t}`, title: items.some(x => x.type === t) ? "Delete this category: its entities go under the last category" : "Delete this category",
          onclick: () => saveVocab({ types: types.filter(x => x !== t) }) }, "Delete"))]), typeSlot(types.length)))
      : null;
    const vj = job("vocab"), tj = job("types"), vlive = running("vocab") && vj && vj.live ? vj.live : [], tlive = running("types") && tj && tj.live ? tj.live : [];
    const typeNames = kwMode !== "manual" ? [types.filter(t => !running("types") || (tj && tj.keep) || tlive.includes(t) || !tlive.length).map(t => h("b", { class: "tyname", "data-k": t, style: `color:${kwInk(t)}` }, t)),
      tlive.filter(t => !types.includes(t)).map(t => h("b", { class: "tyname coming", "data-k": "live" + t }, t))] : null;
    // ---- the entities
    const order = {}; items.forEach((x, k) => { order[x.id] = k; });
    const sorted = kwMode === "manual" ? items : items.slice().sort(kwSort === "count" ? (a, b) => kwVal(b) - kwVal(a) || order[a.id] - order[b.id] : kwSort === "alpha" ? (a, b) => a.term.localeCompare(b.term, undefined, { sensitivity: "base" }) : (a, b) => order[a.id] - order[b.id]);
    const move = (it, d) => { const a = items.slice(), k = a.indexOf(it); if (k + d < 0 || k + d >= a.length) return; [a[k + d], a[k]] = [a[k], a[k + d]]; saveItems(a); };
    /* One entity a row, in columns that line up down the list: its name, a wide switch, its definition, its category, its
       pages. The switch turns the entity on in the chart; it is pressed, or the pointer is dragged down over several with
       the button held, which turns them all the way the first one went. A click on the definition opens it in full. */
    const setOn = (itId, v) => { if (v === kwOn.has(itId)) return; kwSet(itId, v); draw(); };
    const viewRow = it => { const on = kwOn.has(it.id), wide = kwWide.has(it.id), c = kwColor(it.type);
      return h("div", { class: "erow cols" + (on ? " on" : "") + (wide ? " wide" : ""), "data-k": it.id, style: `--c:${c};--ci:${kwInk(it.type)}` },
        h("span", { class: "tm", title: it.term }, it.term),
        h("button", { class: "etog", "aria-pressed": String(on), "aria-label": `${it.term}: ${on ? "shown in the chart; switch off" : "show in the chart"}`, title: on ? "Shown in the chart. Click to switch off; drag over several to switch them together." : "Show this entity in the chart. Drag over several to switch them together.",
                      onpointerdown: e => { e.preventDefault(); kwPaint = !on; if (kwPaint && kwCat && it.type !== kwCat) kwCat = null; setOn(it.id, kwPaint); const up = () => { kwPaint = null; window.removeEventListener("pointerup", up); }; window.addEventListener("pointerup", up); },
                      onpointerenter: () => { if (kwPaint != null) setOn(it.id, kwPaint); },
                      onkeydown: e => { if (e.key === " " || e.key === "Enter") { e.preventDefault(); setOn(it.id, !on); } } }),
        h("button", { class: "ab" + (it.about ? "" : " none"), "aria-expanded": String(wide), title: wide ? "Show one line" : "Show all of it", onclick: () => { if (wide) kwWide.delete(it.id); else kwWide.add(it.id); draw(); } },
          h("span", {}, it.about || "No definition yet")),
        kwGroup ? h("span", {}) : h("span", { class: "ty" }, it.type), h("span", { class: "n" }, kwVal(it))); };
    const typeSelect = (cur, label, set) => h("select", { class: "tysel", "aria-label": label, style: `color:${kwInk(cur)};border-left-color:${kwColor(cur)}`, onchange: e => set(e.target.value) },
      types.map(t => h("option", { value: t, selected: t === cur, style: `color:${kwInk(t)}` }, t)));
    const editRow = (it, k) => h("div", { class: "erow edit", "data-k": it.id, "data-drag": "1" },
      dragTab(".elist.edit", it.id, it.term, "", k, items.length, (from, to) => saveItems(moved(items, from, to))),
      h("input", { class: "tm", type: "text", value: it.term, maxlength: 60, "aria-label": "Entity", onchange: e => saveItems(items.map(x => x.id === it.id ? Object.assign({}, x, { term: e.target.value }) : x)) }),
      typeSelect(it.type, "Category", v => saveItems(items.map(x => x.id === it.id ? Object.assign({}, x, { type: v }) : x))),
      h("button", { class: "delbtn", "aria-label": `Delete ${it.term}`, title: "Delete from the list", onclick: () => { fTags.delete(it.id); saveItems(items.filter(x => x.id !== it.id)); } }, "Delete"),
      h("input", { class: "ab", type: "text", value: it.about || "", maxlength: 160, placeholder: "Definition (shown here and in the exported index)", "aria-label": `Definition of ${it.term}`,
                   onchange: e => saveItems(items.map(x => x.id === it.id ? Object.assign({}, x, { about: e.target.value }) : x)) }));
    const addNew = () => { if (!newTerm.trim()) return; const t = newTerm, a = newAbout; newTerm = ""; newAbout = ""; saveItems(items.concat([{ term: t, type: newType && types.includes(newType) ? newType : types[types.length - 1], about: a }])); };
    // what the model has found so far in a run that is still going: entities, and categories, appear as they come
    const coming = vlive.length ? h("div", { class: "elist sofar", "aria-live": "polite" }, h("div", { class: "ehead" }, h("b", {}, "Found so far"), h("span", {}, vlive.length)),
      vlive.slice().reverse().map((it, k) => h("div", { class: "erow", "data-k": "live" + (vlive.length - k) }, h("div", { class: "emain", style: "cursor:default" },
        h("span", { class: "tm" }, it.term), h("span", { class: "ab" }, it.about || ""), h("span", { class: "ty", style: `color:${kwInk(it.type)}` }, it.type))))) : null;
    let body;
    if (!items.length) body = null;
    else if (kwMode === "manual") body = h("div", { class: "elist edit" }, items.map(editRow));
    else if (kwGroup) body = h("div", { class: "elist" }, types.filter(t => sorted.some(x => x.type === t)).map(t => [h("div", { class: "ehead", "data-k": "h" + t }, h("b", { style: `color:${kwInk(t)}` }, t), h("span", {}, sorted.filter(x => x.type === t).length)), sorted.filter(x => x.type === t).map(viewRow)]));
    else body = h("div", { class: "elist" }, sorted.map(viewRow));
    const summary = items.length ? `${plural(items.length, "entity", "entities")} in ${plural(types.filter(t => items.some(x => x.type === t)).length, "category", "categories")} · ${doc.pages.filter(p => (p.tags || []).length).length} of ${sum.ready} pages tagged` : "";
    return h("div", { class: "lines doctab kw" },
      // tagging first, in a panel of its own over the plots: it is what fills them
      !items.length ? null : h("div", { class: "tagpanel" },
        tp.fits === false ? h("div", { class: "hint keep", style: "color:var(--red-ink)" }, "The list is too long for this model's context. Shorten it or raise the context size in Settings.") : null,
        h("div", { class: "row tagrow" },
          h("button", { class: "aibtn make", disabled: !items.length || tagBusy || !sum.ready, onclick: () => tagPages(null) }, h("i", {}, "✦"), "Tag all pages"),
          h("button", { class: "aibtn add", disabled: !items.length || tagBusy || !sel.length, title: sel.length ? "" : "Select pages on the cards first", onclick: () => tagPages(sel) },
            h("i", {}, "+"), sel.length ? `Tag the ${plural(sel.length, "selected page")}` : "Tag selected pages")),
        jobLine("tag", "Tagging")),
      items.length ? kwPlots(items) : null,
      empty ? [h("div", { class: "kwbar", "data-k": "cats0" }, h("div", { class: "grow catline" }, h("b", {}, "Categories"), typeNames)), h("div", { class: "kwstart", "data-k": "start" },
        h("button", { class: "btn", title: "Write the categories and the entities yourself", onclick: () => { kwMode = "manual"; draw(); const x = document.getElementById("vnew"); if (x) x.focus(); } }, "Manually create list"),
        h("button", { class: "btn primary", disabled: !sum.ready, title: sum.ready ? "Have the model choose the categories and find the entities" : "Available when a page has been transcribed", onclick: () => { kwMode = "ai"; draw(); } }, "✦ AI assisted create"))]
      // the categories first, with the buttons that change the list (by hand, or with the model); the entities fall under them
      : h("div", { class: "kwbar" }, h("div", { class: "grow catline" }, h("b", {}, "Categories"), typeNames),
        h("button", { class: "btn small" + (kwMode === "manual" ? " dark" : ""), "aria-pressed": String(kwMode === "manual"), title: "Change the categories and the entities by hand", onclick: () => { kwMode = kwMode === "manual" ? "view" : "manual"; kwArm = ""; draw(); } }, kwMode === "manual" ? "Done" : "Edit"),
        h("button", { class: "btn small ai" + (kwMode === "ai" ? " dark" : ""), "aria-pressed": String(kwMode === "ai"), title: "Have the model choose the categories and find the entities", onclick: () => { kwMode = kwMode === "ai" ? "view" : "ai"; kwArm = ""; draw(); } }, kwMode === "ai" ? "Close AI" : "✦ AI assisted")),
      ai, kwMode !== "ai" ? [jobLine("types", "Choosing the categories"), jobLine("vocab", "Finding the entities")] : null,
      typeEdit,
      empty ? null : h("div", { class: "kwbar" }, h("div", { class: "grow" }, h("b", {}, "Entities"), summary ? h("span", { class: "hint keep" }, " · " + summary) : null)),
      items.length && kwMode !== "manual" ? h("div", { class: "kwtools" }, seg("Sort the entities", kwSort, [["order", "Entry order"], ["count", "Most pages"], ["alpha", "A–Z"]], k => { kwSort = k; }),
        seg("Group the entities", kwGroup, [[false, "All"], [true, "By category"]], k => { kwGroup = k; }),
        // (always there, so that switching the first entity on does not move the list under the pointer)
        h("button", { class: "btn link small", disabled: !kwOn.size && !fTags.size, title: "Switch every entity off: in the chart, and as a filter of the page list", onclick: () => { kwOn = new Set(); fTags = new Set(); draw(); } }, `Switch off · ${kwOn.size}`)) : null,
      kwMode === "manual" && items.length ? h("div", { class: "hint keep" }, "In the order of the list. Drag an entity by the tab on its left; its definition is the second line.") : null,
      coming,
      running("vocab") && vj && !vj.keep && vlive.length ? null : body,
      kwMode === "manual" ? h("div", { class: "erow edit add" }, h("span", {}),
        h("input", { id: "vnew", class: "tm", type: "text", value: newTerm, maxlength: 60, placeholder: "Add an entity", oninput: e => { newTerm = e.target.value; }, onkeydown: e => { if (e.key === "Enter") addNew(); } }),
        typeSelect(newType && types.includes(newType) ? newType : types[types.length - 1], "Category of the new entity", v => { newType = v; draw(); }),
        h("button", { class: "btn small", onclick: addNew }, "Add"),
        h("input", { class: "ab", type: "text", value: newAbout, maxlength: 160, placeholder: "Its definition (optional)", oninput: e => { newAbout = e.target.value; }, onkeydown: e => { if (e.key === "Enter") addNew(); } })) : null);
  }
  function filterBar(shown) {
    const count = {};
    doc.pages.forEach(p => { const k = pageLabel(p).kind; count[k] = (count[k] || 0) + 1; });
    const hs = hits();
    return h("div", { class: "fbar" },
      h("div", { class: "row", style: "gap:6px 8px;flex-wrap:wrap" },
        KINDS.filter(([k]) => count[k]).map(([k, word]) => h("button", { class: "fchip s-" + k, "data-k": k, "aria-pressed": String(fStatus.has(k)), title: `Show only pages that are ${word}`,
          onclick: () => { if (fStatus.has(k)) fStatus.delete(k); else fStatus.add(k); draw(); } }, h("i", {}), `${count[k]} ${word}`)),
        [...fTags].map(t => { const it = doc.vocab.items.find(x => x.id === t); return it ? h("button", { class: "fchip tag", "data-k": "t" + t, "aria-pressed": "true", title: "Stop filtering by this entity (it is switched off in the entity list too)", onclick: () => { fTags.delete(t); kwOn.delete(t); draw(); } }, it.term, " ×") : null; }),
        filtering() ? h("span", { class: "hint", style: "font-size:13px" }, `${shown.length} of ${doc.pages.length} shown`) : null,
        filtering() ? h("button", { class: "btn link small", onclick: () => { fStatus = new Set(); fTags = new Set(); kwOn = new Set(); fText = ""; fMeaning = false; draw(); } }, "Show all") : null,
        filtering() && shown.length ? h("button", { class: "btn link small", onclick: () => { selPages = new Set(shown.map(p => p.n)); anchor = null; draw(); } }, "Select shown") : null),
      h("div", { class: "row", style: "gap:8px;flex-wrap:wrap" },
        h("div", { class: "hwrap", style: "flex:1 1 180px" },
          h("input", { id: "ftext", type: "search", value: fText, placeholder: "Words in the text · #keyword or bookmark · trad* · /regex/", "aria-label": "Show pages whose text has these words", style: "width:100%;min-height:34px",
                     autocomplete: "off", role: "combobox", "aria-expanded": String(!!(sug && sug.items.length)), "aria-controls": "hsug",
                     title: "Pages that have all these words. # suggests keywords and bookmarks: Tab completes, and #name shows the pages that carry it. * stands for any letters and ? for one (trad*, h?zer, *mente). Write /…/ for a regular expression, for example /a[ñn]o de 17\\d\\d/. Accents and capitals are ignored.",
                     oninput: e => { fText = e.target.value; sug = sugFor(e.target); draw(); },
                     onclick: e => { const g = sugFor(e.target); if ((g && g.q) !== (sug && sug.q) || !!g !== !!sug) { sug = g; draw(); } },
                     onblur: () => { setTimeout(() => { if (sug && document.activeElement !== document.getElementById("ftext")) { sug = null; draw(); } }, 150); },
                     onkeydown: e => { e.stopPropagation();
                       if (!sug) return;
                       if (e.key === "Escape") { e.preventDefault(); sug = null; draw(); return; }
                       if (!sug.items.length) return;
                       if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); sug.at = (sug.at + (e.key === "ArrowDown" ? 1 : sug.items.length - 1)) % sug.items.length; draw(); return; }
                       if (e.key === "Tab" || e.key === "Enter") { e.preventDefault(); sugTake(); } } }),
          sug ? h("div", { class: "hsug", id: "hsug", role: "listbox" },
            sug.items.length ? sug.items.map((x, k) => h("button", { class: "hs" + (k === sug.at ? " on" : ""), role: "option", "aria-selected": String(k === sug.at), "data-k": x.kind + x.slug + (x.page || ""),
                onpointerdown: e => { e.preventDefault(); sugTake(k); } },
                h("b", {}, "#" + x.slug), x.label !== x.slug ? h("span", { class: "lb" }, x.label) : null, h("span", { class: "nt" }, x.note)))
              : h("div", { class: "hint", style: "padding:8px 10px;font-size:13px" }, sug.empty ? "No keywords or bookmarks yet. Bookmark a page with B, or build the keyword list." : "No keyword or bookmark begins like that."),
            sug.items.length ? h("div", { class: "hk" }, "Tab to complete · ↑ ↓ to choose") : null) : null),
        h("input", { id: "fquery", type: "search", value: query, placeholder: "Search by meaning: what are you looking for?", "aria-label": "Search by meaning", style: "flex:2 1 260px;min-height:34px",
                     oninput: e => { query = e.target.value; }, onkeydown: e => { e.stopPropagation(); if (e.key === "Enter") findNow(query); } }),
        h("button", { class: "btn small", disabled: !sum.ready || (finding && ["asking", "indexing"].includes(finding.state)), title: "Find the pages that speak of this, in any wording or language", onclick: () => findNow(query) }, "Search")),
      textTerms().bad ? h("div", { class: "hint", style: "color:var(--red-ink);font-size:13px" }, `Not a pattern that can be used: ${textTerms().bad}`) : null,
      findLine(),
      hs ? h("div", { class: "simbox" },
        h("div", { class: "row found", style: "gap:8px;flex-wrap:wrap" },
          h("b", { class: "grow" }, found.source === "ask" ? `“${found.q}” · found by the model: ${plural(hs.length, "page")}` : (hs.length ? `“${found.q}” · the ${hs.length} most similar pages` : `“${found.q}”: nothing to compare yet`)),
          found.source === "embed" ? h("label", { class: "check mini", title: "How many pages a search returns" }, h("span", {}, "Top"),
            h("select", { "aria-label": "How many pages a search returns", onchange: e => { topK = +e.target.value; try { localStorage.setItem("traslado.topk", String(topK)); } catch (x) { /* fine */ } findNow(found.q); } },
              [5, 10, 20, 50].map(v => h("option", { value: v, selected: topK === v }, v)))) : null,
          h("label", { class: "check mini", title: "Show only these pages in the page list" }, h("input", { type: "checkbox", checked: fMeaning, onchange: e => { fMeaning = e.target.checked; draw(); } }), h("span", {}, "Only these pages")),
          h("button", { class: "btn link small", onclick: () => { found = null; fMeaning = false; draw(); } }, "Clear")),
        hs.length ? h("div", { class: "simlist" }, hs.map((x, k) => h("button", { class: "simhit", "data-k": x.page, "aria-current": String(x.page === n), title: "Open this page at the passage",
          onclick: () => { goPage(x.page); if (x.line && page().lines.some(l => l.id === x.line)) { sel = x.line; draw(); reveal("both"); } } },
          h("span", { class: "rk" }, k + 1), h("b", {}, `Page ${x.page}`), x.score != null ? h("span", { class: "sc", title: "Similarity to your question: 1 is the same meaning, 0 unrelated" }, x.score.toFixed(2)) : null,
          h("span", { class: "tx" }, x.why || "")))) : null) : null);
  }

  // ---- selecting pages on the cards: drag across them, or Shift-click / Ctrl-click, then transcribe them again together
  let selPages = new Set(), dragSel = null, anchor = null, dragEnded = 0;
  const selRange = () => dragSel && dragSel.on ? [Math.min(dragSel.from, dragSel.to), Math.max(dragSel.from, dragSel.to)] : null;
  function runs(list) {
    /* 3, 4, 5, 9 -> "3–5, 9" */
    const out = []; let a = null, b = null;
    for (const n of list) { if (b != null && n === b + 1) { b = n; continue; } if (a != null) out.push(a === b ? `${a}` : `${a}–${b}`); a = b = n; }
    if (a != null) out.push(a === b ? `${a}` : `${a}–${b}`);
    return out.join(", ");
  }
  /* Dragging over the pages draws a box; every page it touches is chosen. With Ctrl, Cmd or Shift held the box adds
     to what is already chosen. (Ctrl/Cmd-click adds or removes a single page; Shift-click takes a run.) */
  function listDown(e) {
    if (e.button !== 0 || picking || e.target.closest("input, a, .gbar, .pfilt")) return;
    const t = e.target.closest(".prow");
    const list = root.querySelector(".plist");
    // the corner where the drag began stays on the page it began on: it moves with the list when the list scrolls
    dragSel = { x0: e.clientX, y0: e.clientY, cx: e.clientX, cy: e.clientY, list, sx: list ? list.scrollLeft : 0, sy: list ? list.scrollTop : 0, on: false, add: e.shiftKey || e.metaKey || e.ctrlKey, set: new Set(), from: t ? +t.dataset.page : null, box: null };
    if (list) { dragSel.onScroll = () => selBox(); list.addEventListener("scroll", dragSel.onScroll); }
  }
  function selBox() {
    const d = dragSel; if (!d || !d.on) return;
    const ax = d.x0 - (d.list ? d.list.scrollLeft - d.sx : 0), ay = d.y0 - (d.list ? d.list.scrollTop - d.sy : 0);
    const lr = d.list ? d.list.getBoundingClientRect() : { top: 0, bottom: window.innerHeight };
    const x0 = Math.min(ax, d.cx), y0 = Math.min(ay, d.cy), x1 = Math.max(ax, d.cx), y1 = Math.max(ay, d.cy);
    const vy0 = Math.max(y0, lr.top), vy1 = Math.min(y1, lr.bottom);                       // drawn only where the list is
    d.box.style.cssText = `left:${x0}px;top:${vy0}px;width:${x1 - x0}px;height:${Math.max(0, vy1 - vy0)}px`;
    const hit = new Set();
    root.querySelectorAll(".plist .prow").forEach(r => { const b = r.getBoundingClientRect(); if (b.left < x1 && b.right > x0 && b.top < y1 && b.bottom > y0) hit.add(+r.dataset.page); });
    if (hit.size !== d.set.size || [...hit].some(k => !d.set.has(k))) { d.set = hit; draw(); }
  }
  const selMove = e => {
    if (!dragSel) return;
    const d = dragSel;
    if (!d.on && Math.abs(e.clientX - d.x0) + Math.abs(e.clientY - d.y0) < 7) return;
    if (!d.on) { d.on = true; d.box = document.createElement("div"); d.box.className = "marquee"; document.body.append(d.box); hidePop(); }
    e.preventDefault();
    d.cx = e.clientX; d.cy = e.clientY;
    // near the top or bottom of the list while dragging: the list scrolls, and the box grows with it
    if (d.list && !d.auto) d.auto = setInterval(() => { if (!dragSel || !dragSel.on) return; const lr = d.list.getBoundingClientRect(), v = d.cy < lr.top + 28 ? -14 : (d.cy > lr.bottom - 28 ? 14 : 0); if (v) d.list.scrollTop += v; }, 30);
    selBox();
  };
  const selUp = () => {
    if (!dragSel) return;
    const d = dragSel; dragSel = null;
    if (d.box) d.box.remove();
    if (d.auto) clearInterval(d.auto);
    if (d.list && d.onScroll) d.list.removeEventListener("scroll", d.onScroll);
    if (!d.on) return;
    dragEnded = Date.now();
    if (!d.add && d.set.size === 1) {                        // a drag over one page only: that page is opened, no group is made
      const only = [...d.set][0]; selPages = new Set(); anchor = null;
      if (only !== n) goPage(only); else draw();
      return;
    }
    if (!d.add) selPages = new Set();
    d.set.forEach(k => selPages.add(k));
    anchor = d.from;
    draw();
  };
  function tileClick(pn, e) {
    if (Date.now() - dragEnded < 350) return;               // the click that ends a drag
    if (picking) { coverPage(pn); return; }
    if (e.metaKey || e.ctrlKey) { if (selPages.has(pn)) selPages.delete(pn); else selPages.add(pn); anchor = pn; draw(); return; }
    if (e.shiftKey) {
      /* a run: from the page last clicked (or, with nothing chosen yet, the open page) to this one, either way
         round, over the pages as they are listed now: pages a filter hides are not taken, and a list in another
         order (a search by meaning) gives the run as it is seen */
      const rows = [...root.querySelectorAll(".plist .prow")].map(r => +r.dataset.page), from = anchor != null && rows.includes(anchor) ? anchor : (rows.includes(n) ? n : null);
      const i = from == null ? -1 : rows.indexOf(from), j = rows.indexOf(pn);
      if (i < 0 || j < 0) { selPages.add(pn); anchor = pn; draw(); return; }
      rows.slice(Math.min(i, j), Math.max(i, j) + 1).forEach(k => selPages.add(k));
      if (anchor == null) anchor = from;
      draw(); return;
    }
    if (selPages.size) { if (selPages.has(pn)) selPages.delete(pn); else selPages.add(pn); anchor = pn; draw(); return; }   // while selecting, a click adds or removes
    hidePop(); if (hideScan && hideText) { hideScan = false; hideText = false; S.hideScan = false; S.hideText = false; fitW = 0; } anchor = pn; goPage(pn);      // with both folded there would be nothing to see
    const hit = found && fMeaning && found.hits.find(x => x.page === pn && x.line);
    if (hit && page().lines.some(l => l.id === hit.line)) { sel = hit.line; draw(); reveal("both"); }
  }
  async function rereadChosen() {
    const pages = [...selPages].sort((a, b) => a - b);
    try { take(await api("POST", `/api/docs/${id}/reread`, { pages })); toast(`${plural(pages.length, "page")} will be transcribed again, next in line.`); selPages = new Set(); anchor = null; }
    catch (e) { toast(e.message); }
    draw();
  }

  // ---- the cover
  const coverPicker = h("input", { type: "file", class: "sr", accept: "image/*", "aria-label": "Choose a picture for the cover",
    onchange: async e => { const f = e.target.files[0]; e.target.value = ""; if (!f) return; const fd = new FormData(); fd.append("file", f);
      try { take(await api("POST", `/api/docs/${id}/cover`, fd)); } catch (err) { toast(err.message); } coverMenu = false; draw(); } });
  coverPicker.__persist = true;
  async function coverPage(n) { try { take(await api("PUT", `/api/docs/${id}/cover`, { page: n })); } catch (e) { toast(e.message); } picking = false; coverMenu = false; draw(); }

  const mine = () => engine && engine.doc === id;
  function pageFrac() {
    /* how far through the current page, from how long pages have taken on this machine with this model */
    if (!(mine() && engine.state === "working" && engine.page_elapsed != null && engine.speed)) return null;
    const el = engine.page_elapsed + (performance.now() - loadedAt) / 1000, spp = Math.max(1, engine.speed.sec_per_page);
    return { f: el <= spp ? 0.97 * el / spp : 0.97 + 0.025 * (1 - spp / el), left: Math.max(0, spp - el) };
  }
  const mainPct = () => { const pf = pageFrac(); return 100 * (sum.ready + sum.errors + (pf ? pf.f : 0)) / Math.max(1, sum.pages); };
  const opt = (k, v) => patch({ options: { [k]: v } });
  function pageView() {
    /* which pages are chosen, which are shown, and what to say on them */
    const live = dragSel && dragSel.on ? dragSel : null;
    const picked = n => live ? (live.set.has(n) || (live.add && selPages.has(n))) : selPages.has(n);
    const chosen = doc.pages.filter(p => picked(p.n)).map(p => p.n), why = {}, termOf = {};
    if (fMeaning && hits()) hits().forEach((x, k) => { why[x.page] = `#${k + 1}${x.score != null ? " · " + x.score.toFixed(2) : ""} · ${x.why || ""}`; });
    doc.vocab.items.forEach(x => { termOf[x.id] = x.term; });
    return { picked, chosen, shown: doc.pages.filter(shows), why, termOf };
  }
  // ---- work on a group of pages: a progress bar where the buttons were, and a mark on each page of the group
  let groupRun = null;
  function startGroup(kind, pages) { groupRun = { kind, pages: pages.slice(), fin: new Set(), now: null, stop: false, over: false, timer: null }; selPages = new Set(); anchor = null; }
  function groupState() {
    const g = groupRun; if (!g) return null;
    const marks = {}; let done = 0, error = "";
    if (g.kind === "recheck") g.pages.forEach(k => { const st = (doc.pages[k - 1] || {}).state; marks[k] = st !== "checking" ? "done" : (engine && engine.doc === id && engine.page === k && engine.state === "working" ? "now" : "wait"); });
    else if (g.kind === "reread") g.pages.forEach(k => { const st = (doc.pages[k - 1] || {}).state; marks[k] = st === "ready" || st === "error" ? "done" : (st === "reading" || st === "checking" ? "now" : "wait"); });
    else if (g.kind === "tag") { const j = job("tag"), fin = new Set((j && j.fin) || []), now = new Set((j && j.now) || []), live = j && (j.state === "queued" || j.state === "working");
      g.pages.forEach(k => { marks[k] = !live || fin.has(k) ? "done" : (now.has(k) && j.state === "working" ? "now" : "wait"); });
      if (j && j.state === "error") error = j.error; }
    else g.pages.forEach(k => { marks[k] = g.fin.has(k) ? "done" : (g.now === k ? "now" : "wait"); });
    g.pages.forEach(k => { if (marks[k] === "done") done++; });
    if ((done >= g.pages.length || g.stop) && !g.over) { g.over = true; g.timer = setTimeout(() => { if (groupRun === g) { groupRun = null; if (alive()) draw(); } }, error ? 5000 : 1500); }
    const left = g.kind === "reread" || g.kind === "recheck" ? expect(g.kind, g.pages.length - done) : null;
    return { label: { reread: "Transcribing", recheck: "Reviewing again", tag: "Tagging", rebox: "Locating the lines on" }[g.kind] + " " + plural(g.pages.length, "page"), done, total: g.pages.length, marks, error, left,
             now: g.pages.find(k => marks[k] === "now") };
  }
  async function rereadPages(pages) {
    try { take(await api("POST", `/api/docs/${id}/reread`, { pages })); startGroup("reread", pages); } catch (e) { toast(e.message); }
    draw();
  }
  async function tagPages(pages) {
    const list = pages || doc.pages.filter(q => q.state === "ready" && q.lines.length).map(q => q.n);
    try { take(await api("POST", `/api/docs/${id}/jobs`, pages ? { kind: "tag", batch: batchTag, pages } : { kind: "tag", batch: batchTag })); startGroup("tag", list); } catch (e) { toast(e.message); }
    draw();
  }
  async function reboxPages(pages) {
    startGroup("rebox", pages); const g = groupRun; draw();
    for (const k of pages) {
      if (g.stop || groupRun !== g) break;
      g.now = k; draw();
      try { take(await api("POST", `/api/docs/${id}/rebox`, { pages: [k] })); } catch (e) { /* a page not read yet: skip it */ }
      g.fin.add(k); g.now = null; draw();
    }
    g.stop = true; draw();
  }
  function selBar(chosen) {
    // (transcribing or checking the selected pages again is shown by the queue, not here: these controls stay free for the next request)
    const gs = groupState(), g = groupRun && (groupRun.kind === "reread" || groupRun.kind === "recheck") ? null : gs;
    if (g) return h("div", { class: "gbar" },
      h("b", {}, g.label),
      // the same bar as the model's other work: the time left inside it, what is being done under it, Stop
      (() => { if (!groupRun.t0) groupRun.t0 = Date.now();
        const stop = groupRun.kind !== "reread" && groupRun.kind !== "recheck" && g.done < g.total && !groupRun.stop ? () => { groupRun.stop = true; if (groupRun.kind === "tag") stopJob("tag"); else draw(); } : null;
        const gone = (Date.now() - groupRun.t0) / 1000, left = g.error || g.done >= g.total ? 0 : (g.left ? g.left : (g.done ? gone / g.done * (g.total - g.done) : null));
        return aiBar(g.error ? g.error : (g.done >= g.total ? "Done" : (g.now ? `Page ${g.done + 1}/${g.total}` : `${g.done}/${g.total} done`)), left, groupRun.t0, stop, !g.error && g.done >= g.total); })());
    if (picking) return h("div", { class: "gbar" }, h("b", { class: "grow" }, "Click a page to use it as the cover."), h("button", { class: "btn small", onclick: () => { picking = false; draw(); } }, "Cancel"));
    if (!chosen.length) return null;
    // (a narrow page list has no room for the expected times: they move into the buttons' tooltips)
    const roomy = wall || pw >= 330, eta = kind => roomy ? h("span", { class: "eta" }, about(kind, chosen.length)) : null, tip = kind => roomy ? "" : " Expected: " + String(about(kind, chosen.length) || "").replace(/^[\s·]+/, "") + ".";
    return h("div", { class: "gbar" }, h("b", { class: "grow" }, `${plural(chosen.length, "page")} selected (${runs(chosen)})`),
      h("button", { class: "btn small primary", disabled: !!dragSel, title: "Transcribe the selected pages again." + tip("reread"), onclick: () => rereadPages(chosen) }, "Transcribe again", eta("reread")),
      h("button", { class: "btn small", disabled: !!dragSel, title: "Check these pages against their scans again, without transcribing them again. Lines you have decided or typed are kept." + tip("recheck"), onclick: () => recheckPages(chosen) }, "Review again", eta("recheck")),
      doc.vocab.items.length ? h("button", { class: "btn small", disabled: !!dragSel || running("tag"), onclick: () => tagPages(chosen) }, "Tag them") : null,
      h("button", { class: "btn small", onclick: () => { selPages = new Set(); anchor = null; draw(); } }, "Clear"));
  }

  // ---- structure
  async function saveSections(list) {
    try { take(await api("PUT", `/api/docs/${id}/outline`, { sections: list })); } catch (e) { toast(e.message); }
    draw();
  }
  let stPrompt = null;
  let stArm = false;
  async function buildOutline(keep, scenes) { stArm = false; try { take(await api("POST", `/api/docs/${id}/outline/build`, { prompt: stPrompt != null ? stPrompt : (doc.outline.prompt || ""), keep: !!keep, scenes: !!scenes })); } catch (e) { toast(e.message); } stText = null; stDirty = false; draw(); }
  /* The structure as text. One section per line:   ## Title @ 12.3
     the number of # is the level (1 to 3), then the title, then @ page.line where it starts (line counted from the
     top of that page). The padlock at the right end of a line locks that section: a rewrite by the model keeps it. */
  const lineNoOf = (pg, lid) => { const q = doc.pages[pg - 1]; const k = q ? q.lines.findIndex(l => l.id === lid) : -1; return k < 0 ? 1 : k + 1; };
  const structText = list => list.map(x => `${"#".repeat(x.level)} ${x.title} @ ${x.page}.${lineNoOf(x.page, x.line)}`).join("\n");
  function parseStruct(text) {
    /* -> one entry per line of the text: { ok, level, title, page, lineNo, key } or { ok: false, blank } */
    return text.split("\n").map(raw => {
      if (!raw.trim()) return { ok: false, blank: true };
      const m = raw.match(/^\s*(#{0,3})\s*(.*?)\s*@\s*(\d+)(?:\s*[.,:]\s*(\d+))?\s*$/);
      if (!m || !m[2]) return { ok: false };
      const pg = +m[3], q = doc.pages[pg - 1];
      if (!q) return { ok: false };
      const lineNo = Math.max(1, Math.min(Math.max(1, q.lines.length), +(m[4] || 1)));
      return { ok: true, level: Math.max(1, m[1].length), title: m[2].slice(0, 160), page: pg, lineNo, place: `${pg}.${lineNo}`, key: `${pg}.${lineNo}/${Math.max(1, m[1].length)}` };
    });
  }
  function openStruct() { stOpen = true; if (!stDirty) { stText = structText(sections()); stLocks = new Set(sections().filter(x => x.locked).map(x => `${x.page}.${lineNoOf(x.page, x.line)}/${x.level}`)); } draw(); }
  function structSections() {
    const old = {}; sections().forEach(x => { old[`${x.page}.${lineNoOf(x.page, x.line)}/${x.level}`] = x; });
    const out = [], seen = new Set(), used = new Set();
    parseStruct(stText).forEach(r => {
      if (!r.ok || seen.has(r.key)) return;
      seen.add(r.key);
      // (the section that stood here: at this level, or, when its level was changed, the only one at this place)
      const there = sections().filter(x => `${x.page}.${lineNoOf(x.page, x.line)}` === r.place);
      const q = doc.pages[r.page - 1], was = old[r.key] || (there.length === 1 && !used.has(there[0].id) ? there[0] : null), lid = q.lines[r.lineNo - 1] ? q.lines[r.lineNo - 1].id : 1;
      if (was) used.add(was.id);
      const same = was && was.title === r.title && was.level === r.level;
      out.push({ id: was ? was.id : undefined, title: r.title, level: r.level, page: r.page, line: lid, locked: stLocks.has(r.key), by: same ? was.by : "user", kind: same ? was.kind : undefined });
    });
    return out;
  }
  /* What is typed in the index's editor is saved by itself: a moment after the typing stops, and only when every line can be
     read (a line half typed is left alone, in red, with nothing said). The text in the box is not set out again while it is
     being typed in; that happens when the box is left. */
  let stTimer = 0, stBusy = false, stSaved = null, stCaret = null;
  function autoStruct(wait) {
    clearTimeout(stTimer);
    stTimer = setTimeout(async () => {
      if (!stOpen || !stDirty || stText === stSaved) return;
      const text = stText, rows = parseStruct(text);
      if (rows.some(r => !r.ok && !r.blank)) return;
      stBusy = true; draw();
      try { take(await api("PUT", `/api/docs/${id}/outline`, { sections: structSections() })); stSaved = text; } catch (e) { toast(e.message); }
      stBusy = false;
      if (stText !== text) autoStruct();                    // more was typed meanwhile
      else if (document.activeElement !== document.getElementById("sttext")) stDirty = false;
      draw();
    }, wait == null ? 700 : wait);
  }
  async function applyStruct() {
    const rows = parseStruct(stText), bad = rows.filter(r => !r.ok && !r.blank).length;
    if (bad) { toast(`${plural(bad, "line")} could not be understood (marked in red). Each needs a title and “@ page.line”.`); return; }
    stDirty = false;
    try { take(await api("PUT", `/api/docs/${id}/outline`, { sections: structSections() })); } catch (e) { toast(e.message); stDirty = true; }
    if (!stDirty) { stText = structText(sections()); stLocks = new Set(sections().filter(x => x.locked).map(x => `${x.page}.${lineNoOf(x.page, x.line)}/${x.level}`)); }
    draw();
  }
  function toggleLock(key) {
    if (stLocks.has(key)) stLocks.delete(key); else stLocks.add(key);
    if (stDirty) { stSaved = null; autoStruct(0); draw(); return; }      // while the text is being typed in: saved with it, at once
    applyStruct();
  }
  function syncStruct() {
    const ta = document.getElementById("sttext"); if (!ta) return;
    root.querySelectorAll(".sted .mv").forEach(e => { e.style.transform = `translateY(${-ta.scrollTop}px)`; });
    // the padlocks stand left of the box's scrollbar (and above the one along the bottom), whatever its width on this
    // system; where scrollbars are drawn over the text only while scrolling, room is left for one all the same
    const lk = root.querySelector(".sted .stlocks");
    if (lk) { const bw = ta.offsetWidth - ta.clientWidth - 2, bh = ta.offsetHeight - ta.clientHeight - 2, tall = ta.scrollHeight > ta.clientHeight + 1;
      lk.style.right = (tall ? Math.max(bw, 12) : 0) + "px"; lk.style.bottom = Math.max(0, bh) + "px"; }
  }
  function structWidget() {
    const o = doc.outline, running = o.state === "queued" || o.state === "working", list = sections();
    if (!stDirty) { stText = structText(list); stLocks = new Set(list.filter(x => x.locked).map(x => `${x.page}.${lineNoOf(x.page, x.line)}/${x.level}`)); }
    const rows = parseStruct(stText || "");
    const LOCK = "M4.5 7V5a3.5 3.5 0 0 1 7 0v2M3.5 7h9v6.5h-9z", OPEN = "M4.5 7V5a3.5 3.5 0 0 1 6.7-1.4M3.5 7h9v6.5h-9z";
    return h("div", { class: "stw open" },
      h("div", { class: "stbody" },
        h("div", { class: "sted", style: `height:${Math.min(16, Math.max(4, rows.length + 1)) * 25 + 16}px` },
          h("div", { class: "stback" }, h("div", { class: "mv" }, rows.map((r, i) => h("div", { class: "sl" + (r.ok && stLocks.has(r.key) ? " lk" : "") + (!r.ok && !r.blank ? " bad" : ""), "data-k": i })))),
          h("textarea", { id: "sttext", spellcheck: "false", wrap: "off", "aria-label": "The structure, one section per line", value: stText || "",
                          placeholder: "# Title of a part @ 1.1\n## A chapter in it @ 3.1",
                          oninput: e => { stText = e.target.value; stDirty = true; stCaret = e.target.selectionStart; autoStruct(); draw(); }, onscroll: syncStruct,
                          onkeyup: e => { stCaret = e.target.selectionStart; }, onclick: e => { stCaret = e.target.selectionStart; },
                          // (leaving the box: what was typed and saved is set out again in the index's own form)
                          onblur: e => { stCaret = e.target.selectionStart; if (stDirty && stText === stSaved) { stDirty = false; draw(); } },
                          onkeydown: e => { e.stopPropagation(); if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); clearTimeout(stTimer); autoStruct(0); } } }),
          h("div", { class: "stlocks" }, h("div", { class: "mv" }, rows.map((r, i) => r.ok
            ? h("button", { class: "lkb" + (stLocks.has(r.key) ? " on" : ""), "data-k": i, "aria-pressed": String(stLocks.has(r.key)), "aria-label": stLocks.has(r.key) ? `Unlock “${r.title}”` : `Lock “${r.title}”`,
                            title: stLocks.has(r.key) ? "Locked: a rewrite by the model keeps this section exactly. Click to unlock." : "Lock this section, so a rewrite by the model keeps it", onclick: () => toggleLock(r.key) },
                svg(stLocks.has(r.key) ? LOCK : OPEN, 13))
            : h("span", { class: "lkb none", "data-k": i }))))),
        h("button", { class: "stinfohd", "aria-expanded": String(stInfo), onclick: () => { stInfo = !stInfo; S.stInfo = stInfo; draw(); } }, h("span", {}, "Info ", h("i", { "aria-hidden": "true" }, stInfo ? "▴" : "▾"))),
        stInfo ? h("div", { class: "stinfo" },
          h("pre", { class: "stex", "aria-label": "How an entry is written" },
            h("b", {}, "#"), " Top level\n",
            "   ", h("b", {}, "##"), " Middle level\n",
            "      ", h("b", {}, "###"), " Bottom level  ", h("span", { class: "at" }, "@ page number.line number")),
          h("div", { class: "hint keep" }, h("span", { class: "at" }, "@ 12.3"), " is page 12, line 3: where the entry starts. Delete a line to remove its entry. The padlock keeps an entry through a rewrite by the model.")) : null,
        h("div", { class: "row", style: "gap:8px;flex-wrap:wrap" },
          // (no Apply: what is typed is saved a moment after the typing stops, once every line can be read)
          (() => { const bad = rows.filter(r => !r.ok && !r.blank).length;
            return h("span", { class: "stsave" + (bad ? " bad" : ""), role: "status" }, bad ? `${plural(bad, "line")} in red cannot be read yet: not saved` : stBusy ? "Saving…" : ""); })(),
          h("span", { class: "grow" }),
          h("button", { class: "aibtn make atbtn", disabled: page().state !== "ready" || !page().lines.length || sel == null, title: sel == null ? "Select a line in the transcription first" : "Puts the place of the line selected in the transcription (@ page.line) into the text where the cursor is",
                        onclick: () => { const p = page(), k = p.lines.findIndex(l => l.id === sel) + 1; if (k < 1) return;
                          const ta = document.getElementById("sttext"), text = stText || "", at = Math.max(0, Math.min(text.length, stCaret != null ? stCaret : text.length));
                          // on an empty line a whole entry is begun; elsewhere only the place is put in
                          const ls = text.lastIndexOf("\n", at - 1) + 1, le = text.indexOf("\n", at), lineNow = text.slice(ls, le < 0 ? text.length : le);
                          const l = p.lines[k - 1], put = lineNow.trim() ? (/\s$/.test(text.slice(0, at)) || at === ls ? "" : " ") + `@ ${n}.${k}` : `# ${l && l.role === "heading" ? l.text : "New section"} @ ${n}.${k}`;
                          stText = text.slice(0, at) + put + text.slice(at); stCaret = at + put.length; stDirty = true; autoStruct(); draw();
                          if (ta) { ta.focus(); ta.setSelectionRange(stCaret, stCaret); } } },
            h("i", {}, "@"), "Insert selected line's position at cursor")),
        h("div", { class: "aibox", style: "padding-top:10px;border-top:1px solid var(--line2)" },
          h("div", { class: "field" }, h("label", { for: "stprompt" }, "Notes to AI"),
            h("textarea", { id: "stprompt", rows: 2, "data-fit": "1", maxlength: 600, value: stPrompt != null ? stPrompt : (o.prompt || ""), placeholder: "For example: one section per letter; treat the licences and dedication as one opening section",
                            oninput: e => { stPrompt = e.target.value; }, onkeydown: e => e.stopPropagation() })),
          h("div", { class: "aiflow" },
            h("div", { class: "airow", "data-k": "outline" }, h("div", { class: "grow" }, h("b", {}, "Sections")),
              list.length ? h("button", { class: "aibtn add", disabled: !sum.ready || running || stDirty, title: stDirty ? "Apply or discard your changes first" : "Keeps every section there is and adds the ones that are missing", onclick: () => buildOutline(true) }, h("i", {}, "+"), "Add sections") : null,
              h("button", { class: "aibtn " + (list.length ? "redo" : "make") + (stArm ? " armed" : ""), disabled: !sum.ready || running || stDirty,
                            title: stDirty ? "Apply or discard your changes first" : (list.length ? "The model proposes the sections again; only the locked ones are kept" : "The model reads the transcription and proposes the sections"),
                            onclick: () => { if (list.length && !stArm) { stArm = true; draw(); return; } buildOutline(false); } },
                h("i", {}, list.length ? "↻" : "✦"), list.length ? swapLabel(stArm ? "Click again to replace" : "Rewrite sections", stArm ? "Rewrite sections" : "Click again to replace") : "Create sections")),
            // (the summaries have a row of their own under the sections', so the pane's least width fits each row on one line)
            h("div", { class: "airow", "data-k": "scenes" }, h("div", { class: "grow" }, h("b", {}, "Summaries")),
              h("button", { class: "aibtn " + (list.length && !list.some(x => x.kind === "scene") ? "go" : "add"), disabled: !list.length || !sum.ready || running || stDirty, title: !list.length ? "Summaries go under sections: create the sections first" : stDirty ? "Apply or discard your changes first" : "The model reads each chapter (each section with none inside it) and adds, under its title, a short summary of each situation it is made of. One call a chapter; earlier summaries are replaced, locked ones stay.", onclick: () => buildOutline(false, true) }, h("i", {}, "+"), "Add summaries")))),
        (() => { if (!running) { aiTrack("outline", false); return null; }
          // (where it stands comes with the document: the part it is on, of how many, and when it began)
          const parts = o.parts || 0, done = Math.max(0, (o.part || 0) - 1) + (o.subs ? Math.max(0, (o.sub || 0) - 1) / o.subs : 0), t0 = o.state === "working" && o.started ? o.started * 1000 : Date.now(), gone = (Date.now() - t0) / 1000;
          const tr = aiTrack("outline", true, parts, done), left = o.state === "queued" ? null : (parts && done ? steady("outline:" + id + ":" + o.started, gone / done * (parts - done), done) : tr.left);
          return aiBar([o.state === "queued" ? (engine && engine.held ? "The queue is paused" : o.paused ? "Put down while newer work is done; it goes on after that" : "In line for the model") : (o.scenes ? "Summarising the chapters" : "Working out the sections"),
                        parts && o.state !== "queued" ? (o.subs ? ` · checking title ${Math.min(o.subs, Math.max(1, o.sub))} of ${o.subs} on its page` : ` · ${o.scenes ? "chapter" : "part"} ${Math.min(parts, Math.max(1, o.part))} of ${parts}`) : ""], left, t0, null); })(),
        o.state === "error" ? h("div", { class: "note", style: "margin:0" }, "It could not be worked out. ", o.error) : null,
        o.state === "ready" && o.note ? h("div", { class: "note", style: "margin:0", role: "status" }, o.note) : null));
  }
  // ---- left navigation: sections of the document, then its pages
  function railParts() {
    const N = doc.pages.length, shown = sections().filter(s => s.level <= depth);
    if (shown.length) {
      const parts = shown.map((s, i) => { const nx = shown.slice(i + 1).find(x => x.level <= s.level);
        return { id: s.id, label: s.title, level: s.level, from: s.page, line: s.line, to: Math.max(s.page, nx ? nx.page - (nx.line > 1 && lineNoOf(nx.page, nx.line) > 1 ? 0 : 1) : N), named: true, locked: s.locked }; });
      parts[0].from = 1;
      return parts;
    }
    const k = Math.min(5, N), parts = [];
    for (let i = 0; i < k; i++) { const from = Math.floor(i * N / k) + 1, to = Math.floor((i + 1) * N / k); parts.push({ label: from === to ? `Page ${from}` : `Pages ${from}–${to}`, level: 1, from, to, named: false }); }
    return parts;
  }
  /* From a section's title in the transcription to its place: the section is chosen and the page list goes to its pages.
     An index that is open is scrolled to the entry; one that is folded away stays folded. Nothing is opened for editing. */
  function toIndex(sec) {
    secSel = sec.id; draw(); jumpTo(sec.page, sec.id);
    const rail = root.querySelector(".rail"), b = root.querySelector(`.rail .toc button[data-sec="${sec.id}"]`);
    if (b && rail && (railOpen() || rail.classList.contains("show"))) { b.scrollIntoView({ block: "center" }); b.classList.add("ping"); setTimeout(() => b.classList.remove("ping"), 1200); }
  }
  function jumpTo(from, sid, quiet) {

    /* The list is scrolled so that what was asked for begins at its top with every title over it in view: a part
       of the document from its panel's own title, a chapter from its title under the part's (which stays up). */
    const list = root.querySelector(".plist"), row = list && list.querySelector(`[data-page="${from}"]`);
    if (!row) return;
    const box = row.closest(".sgroup"), srun = row.closest(".srun"), panel = row.closest(".stop");
    const y = el => list.scrollTop + el.getBoundingClientRect().top - list.getBoundingClientRect().top;
    const hgt = el => el ? el.offsetHeight : 0, head = (el, c) => el && el.querySelector(":scope > " + c);
    // what begins here, from the outside in: the panel, the chapter's run, the box, or only the page
    let at = row, held = 0;
    if (box && box.querySelector(".prow") === row) { at = box;
      if (srun && srun.querySelector(".sgroup") === box && head(srun, ".phd")) at = srun;
      if (panel && srun && panel.querySelector(".srun") === srun && (at === srun || !head(srun, ".phd")) && head(panel, ".phd")) at = panel; }
    // the titles over it that are held at the top of the list while it is scrolled: room is left for them
    if (at !== panel) held += hgt(head(panel, ".phd.l1"));
    if (at === box || at === row) held += hgt(head(srun, ".phd.l2"));
    if (at === row) held += hgt(head(box, ".sgt"));
    const want = Math.max(0, y(at) - held - (at === panel ? 6 : 5));
    // (following the model: at once and without taking the focus; a smooth scroll would be cut short by the next redraw)
    if (quiet) { if (Math.abs(list.scrollTop - want) > 6) list.scrollTop = want; return; }
    list.scrollTo({ top: want, behavior: "smooth" });
    row.focus({ preventScroll: true });
  }
  function markRail() {
    const list = root.querySelector(".plist"); if (!list) return;
    /* The first page in view, by where the rows really are on the screen. (Their offsetTop was used, which counts from
       the section's own box since the sections became boxes: the wrong page was found, and its entry in the index stayed
       lit in white beside the one chosen.) The rows run down the list in order, so the first in view is found by halving. */
    const rows = list.querySelectorAll(".prow"), edge = list.getBoundingClientRect().top + 4;
    let lo = 0, hi = rows.length - 1, topRow = null;
    while (lo <= hi) { const mid = (lo + hi) >> 1; if (rows[mid].getBoundingClientRect().bottom > edge) { topRow = rows[mid]; hi = mid - 1; } else lo = mid + 1; }
    const at = topRow ? +topRow.dataset.page : 1;
    // one entry at a time: the lowest listed section the top page of the list is in
    let best = null;
    root.querySelectorAll(".toc button").forEach(b => { b.classList.remove("here"); if (at >= +b.dataset.from && at <= +b.dataset.to && (!best || +b.dataset.level >= +best.dataset.level)) best = b; });
    if (best && best.getAttribute("aria-current") !== "true") best.classList.add("here");
  }
  function showPop(q, row) {
    hidePop();
    const words = (t, k) => { const w = t.split(/\s+/); return w.slice(0, k).join(" ") + (w.length > k ? "…" : ""); };
    const l = pageLabel(q);
    const text = q.lines.length ? q.lines.slice(0, 5).map(x => h("div", { class: x.role === "heading" ? "hd" : "" }, words(x.text, 6)))
      : [h("div", { class: "hd" }, q.state === "ready" ? "No text found" : l.text)];
    const pop = h("div", { class: "ppop", role: "tooltip" },
      h("img", { src: img(id, q.n, true), alt: "" }),
      h("div", { class: "txt" }, h("div", { class: "pg" }, `Page ${q.n} · ${l.text}`), text, q.lines.length > 5 ? h("div", { class: "more" }, `and ${q.lines.length - 5} more lines`) : null));
    document.body.append(pop);
    const r = row.getBoundingClientRect(), ph = pop.offsetHeight;
    pop.style.left = (r.right + 10) + "px";
    pop.style.top = Math.max(8, Math.min(window.innerHeight - ph - 8, r.top + r.height / 2 - ph / 2)) + "px";
  }
  let rdNow = new Set(), rdMark = new Map(), rdTries = 0, railShow = false, wasBusy = {}, rdSeen = "";
  const aiBusy = () => ["queued", "working"].includes((doc.outline || {}).state) || Object.values(doc.jobs || {}).some(j => j.state === "queued" || j.state === "working");
  // switched on while the model is at work: what it is doing is shown at once (the panel, the pages read), not only from its next start
  function followAi(on) { setFollow(on, true); if (on) { wasBusy = {}; rdSeen = ""; followNow(); } else { railShow = false; draw(); } }
  let railHeld = false;
  function onRailMove(e) {
    /* Past the index's right edge: an unpinned index folds away. This holds whether it was opened by the pointer or has just
       been unpinned with the pointer still on it; the button last clicked in it loses the keyboard focus, which would keep
       it open. */
    const rail = root.querySelector(".rail"), box = rail && (rail.querySelector(".railin") || rail);
    if (!rail || e.clientX <= box.getBoundingClientRect().right + 6) return;
    railHeld = false; rail.classList.remove("show");
    if (!rail.classList.contains("auto")) return;
    const a = document.activeElement; if (a && rail.contains(a) && !["INPUT", "TEXTAREA", "SELECT"].includes(a.tagName)) a.blur();
  }
  const railOpen = () => pinned || (railShow && ["queued", "working"].includes(doc.outline.state));      // (shown by itself while the index is written, in follow mode)
  let pinned = false;                                       // the Index stays open only when pinned (or while it is being edited)
  try { pinned = localStorage.getItem("traslado.pin") === "1"; } catch (e) { /* no storage here */ }
  let secSel = null;                                        // a section picked by clicking its box of pages (until another page is opened)
  let popFor = null;                                        // the page whose preview is showing: it opens only when the pointer moves over a page
  function hidePop() { popFor = null; document.querySelectorAll(".ppop").forEach(e => e.remove()); }

  function navColumn() {
    // A page just asked for shows as being worked on at once, before the model has taken it up: the next one in line.
    const soon = doc.paused || doc.pages.some(q => q.state === "reading" || q.state === "checking") ? 0 : ((doc.pages.find(q => q.state === "waiting" && q.urgent) || {}).n || 0);
    const parts = railParts(), flagged = new Set(doc.pages.filter(q => flagsOn(q).length).map(q => q.n));
    const pv = pageView(), gs = groupState();
    // the one section the open page is in: the lowest listed one (never a part and its chapter both)
    /* the lines of the tree: at each level above an entry, a vertical line if that branch goes on below; at its own
       level an elbow into the entry */
    const later = (k, d) => { for (let j = k + 1; j < parts.length; j++) { if (parts[j].level < d) return false; if (parts[j].level === d) return true; } return false; };
    const guides = k => { const L = parts[k].level, out = [];
      for (let d = 2; d <= L; d++) { const x = 13 + (d - 2) * 12;
        if (d < L) { if (later(k, d)) out.push(h("i", { class: "gl v", style: `left:${x}px` })); }
        else out.push(h("i", { class: "gl e" + (later(k, d) ? " c" : ""), style: `left:${x}px` })); }
      return out; };
    let curPart = -1;
    const chosenSec = secSel && sections().find(x => x.id === secSel);
    if (chosenSec) {          // the section picked in the pages: itself if it is listed, else the lowest listed section it lies in
      curPart = parts.findIndex(pt => pt.id === secSel);
      if (curPart < 0) parts.forEach((pt, k) => { if (chosenSec.page >= pt.from && chosenSec.page <= pt.to && (curPart < 0 || pt.level >= parts[curPart].level)) curPart = k; });
    } else {
      // (several sections can share the open page: the one the selected line stands in, not simply the last of them)
      const at = sel != null ? lineNoOf(n, sel) : null;
      parts.forEach((pt, k) => { if (n >= pt.from && n <= pt.to && !(at != null && pt.named && pt.from === n && pt.line && lineNoOf(n, pt.line) > at) && (curPart < 0 || pt.level >= parts[curPart].level)) curPart = k; });
    }
    const starts = {};
    sections().forEach(s => { (starts[s.page] = starts[s.page] || []).push(s); });
    // The pages in boxes, one per lowest branch of the structure: a section with no sections inside it. The
    // sections above it (a book, a part) are headings between the boxes, not boxes of their own. A page belongs
    // to the last section that starts on it, or else to the one before.
    const all = sections(), boxed = all.length > 0, groups = [];
    const isLeaf = k => !(all[k + 1] && all[k + 1].level > all[k].level);
    doc.pages.forEach(q => {
      const begins = all.map((s, k) => ({ s, k })).filter(x => x.s.page === q.n);
      if (begins.length) {
        const last = begins[begins.length - 1];
        const heads = begins.filter(x => x !== last && !isLeaf(x.k)).map(x => x.s);
        const also = begins.filter(x => x !== last && isLeaf(x.k)).map(x => x.s.title);      // short sections that begin and end on this page
        groups.push({ id: last.s.id, heads, level: last.s.level, title: also.concat([last.s.title]).join(" · "), pages: [] });
      } else if (!groups.length) groups.push({ id: "", heads: [], level: 1, title: "", pages: [] });
      groups[groups.length - 1].pages.push(q);
    });
    if (groups.length > 1 && !groups[0].id) { groups[1].pages = groups[0].pages.concat(groups[1].pages); groups.shift(); }   // pages before the first section belong to it
    // A search by meaning with "only these pages" on: the pages in order of similarity, best first, as one run
    // (the sections are set aside for as long as it is shown).
    const ranked = fMeaning && found && found.source === "embed" && found.hits.length;
    if (ranked) { groups.length = 0; groups.push({ id: "", heads: [], level: 1, title: `Most similar to “${found.q}”, best first`, pages: found.hits.map(x => doc.pages[x.page - 1]).filter(Boolean) }); }
    // Side by side: a section's pages run across, and sections share a row when they fit. One that does not fit
    // the rest of a row starts the next row, and the last one in a row is widened to the end of it.
    const across = wall ? wallCols() : cols, shownGroups = groups.filter(g => !filtering() || g.pages.some(shows));
    let used = 0, rowOf = [];
    const closeRow = () => { if (rowOf.length && used < across) rowOf[rowOf.length - 1].span += across - used; rowOf = []; used = 0; };
    shownGroups.forEach(g => { const k = Math.max(1, g.pages.filter(shows).length); g.span = Math.min(k, across);
      if (g.heads.length || used + g.span > across) closeRow();
      rowOf.push(g); used += g.span; if (used >= across) { rowOf = []; used = 0; } });
    closeRow();
    const deepest = sections().reduce((m, x) => Math.max(m, x.level || 1), 0);      // how deep this document's structure goes: no more levels are offered than it has
    return [
      h("div", { class: "rail" + (stOpen ? " wide" : (railOpen() ? "" : " auto" + (railHeld ? " show" : ""))), style: stOpen ? `flex-basis:${stWidth()}px` : `--rw:${tocWidth()}px`,
                 // unpinned, it folds away when the pointer leaves, also after something in it was clicked (which leaves the keyboard focus there)
                 // unpinned, it opens under the pointer and stays open until the pointer goes past its right edge (onRailMove): moving
                 // up into the top bar, or down past the list, does not fold it
                 onmouseenter: e => { if (!railHeld) { railHeld = true; e.currentTarget.classList.add("show"); } } },
       h("div", { class: "railmini", "aria-hidden": "true" }, svg("M2 3.5h5M3.5 5v3.5h2.5M6 8.5h5M7.5 10v3h2M9.5 13h4.5", 15), h("span", {}, "Index")),
       h("div", { class: "railin" },
        h("div", { class: "railhead" },
          // the title row: Pin at the far left (the first thing under the pointer when the index opens from the left edge), the
          // title in the middle; the row under it: how deep the list goes at the left, Edit at the right
          h("div", { class: "rh1" },
            stOpen ? h("span", {}) : h("button", { class: "btn small hbtn pin" + (railOpen() ? " on" : ""), "aria-pressed": String(railOpen()), "aria-label": railOpen() ? "Unpin the index: let it fold away" : "Pin the index open",
                            title: railOpen() ? "Pinned open. Click to let the index fold away when the pointer leaves it." : "Pin the index open",
                            onclick: () => { const on = !railOpen(); pinned = on; railShow = false; railHeld = !on; try { localStorage.setItem("traslado.pin", pinned ? "1" : "0"); } catch (x) { /* fine */ } draw(); } },      // (unpinned with the pointer on it: it stays until the pointer leaves to the right)
                 svg("M6 2.5h4l-.6 4 2.1 2.3H4.5l2.1-2.3zM8 8.8v4.7", 14), h("span", { class: "lbl" }, "Pin")),
            h("div", { class: "rtitle", role: "heading", "aria-level": "2" }, "Index"),
            h("span", { class: "rend" },
              ["queued", "working"].includes(doc.outline.state) ? h("span", { class: "spinner", style: "width:11px;height:11px", title: "The model is working out the sections" }) : null,
              null)),
          stOpen ? h("div", { class: "rh2" }, h("span", { class: "rdepth" }, "Editing"), h("span", { class: "grow" }),
                     h("button", { class: "btn small hbtn dark", title: "Back to the list of sections", onclick: () => { setStOpen(false); draw(); } }, svg(ICON.ok, 14), h("span", { class: "lbl" }, "Done")))
          : h("div", { class: "rh2" },
            deepest < 2 ? null : [h("label", { class: "rdepth", for: "stdepth", title: "How many levels of sections are listed" }, "Depth", svg("M2 3.5h5M3.5 5v3.5h2.5M6 8.5h5M7.5 10v3h2M9.5 13h4.5", 15)),
              h("select", { id: "stdepth", title: "How many levels of sections are listed", style: "width:52px;min-height:26px;padding:0 4px;font-size:13px",
                            onchange: e => { depth = +e.target.value; try { localStorage.setItem("traslado.depth", String(depth)); } catch (x) { /* fine */ } draw(); } },
                Array.from({ length: deepest }, (_x, k) => k + 1).map(v => h("option", { value: v, selected: Math.min(depth, deepest) === v }, v)))],
            h("span", { class: "grow" }),
            h("button", { class: "btn small hbtn edit", "aria-label": "Edit the index", title: "Edit the index: add, rename, move or lock sections, or have the model write them", onclick: () => { setStOpen(true); openStruct(); } },
              svg("M3 13l.6-2.9L10.9 2.8l2.3 2.3-7.3 7.3zM9.6 4.1l2.3 2.3", 14), h("span", { class: "lbl" }, "Edit")))),
        stOpen ? structWidget() :
        h("div", { class: "toc" + (parts.some(pt => pt.level === 3) ? " deep" : ""), role: "group", "aria-label": parts[0] && parts[0].named ? "Sections of the document" : "Parts of the document", title: "Double-click a section to edit the index as text",
                   ondblclick: e => { if (e.target === e.currentTarget) { setStOpen(true); openStruct(); } } },
          outlineLive() ? h("div", { class: "hint", style: "margin:2px 8px 6px" }, sections().some(x => !x.locked) ? "As the model has written them so far; they may still change" : "Sections appear here as the model writes them") : null,
          !outlineLive() && parts[0] && !parts[0].named ? h("button", { class: "btn link small", style: "align-self:flex-start;margin:2px 6px 6px", onclick: () => { setStOpen(true); openStruct(); } }, "No sections yet · set them up") : null,
          parts.map((pt, k) => h("button", { class: "tl l" + pt.level + (pt.named ? "" : " plain") + (doc.outline.state === "working" && doc.outline.reading && doc.outline.reading.id && doc.outline.reading.id === pt.id ? " rd" : ""), "data-k": k, "data-from": pt.from, "data-to": pt.to, "data-level": pt.level, "data-sec": pt.id || "", title: `${pt.label} (${pt.from === pt.to ? "page " + pt.from : "pages " + pt.from + "–" + pt.to})`,
              "aria-current": String(k === curPart),
              ondblclick: () => { setStOpen(true); openStruct(); if (!pt.named) return; const key = `@ ${pt.from}.${pt.line ? lineNoOf(pt.from, pt.line) : 1}`;
                setTimeout(() => { const ta = document.getElementById("sttext"); if (!ta) return; const rows = ta.value.split("\n"), at = Math.max(0, rows.findIndex(r => r.trimEnd().endsWith(key)));
                  const end = rows.slice(0, at + 1).join("\n").length;
                  ta.focus(); ta.setSelectionRange(end, end);                                   // the cursor at the end of the line, nothing selected
                  ta.scrollTop = Math.max(0, 7 + at * 25 + 12 - ta.clientHeight / 2); ta.scrollLeft = 0; syncStruct(); }, 80); },
              onclick: () => { if (pt.from !== n) goPage(pt.from); if (pt.named && pt.id) secSel = pt.id; if (pt.line) sel = pt.line; draw(); if (pt.line) reveal("both"); jumpTo(pt.from, pt.id); } },
            guides(k), h("span", { class: "lb" }, pt.label), h("span", { class: "rg" }, pt.from === pt.to ? pt.from : `${pt.from}–${pt.to}`),
            doc.pages.slice(pt.from - 1, pt.to).some(q => flagged.has(q.n)) ? h("span", { class: "dot amber", title: "Has lines to review" }) : null))))),
      h("div", { class: "pcol" + (wall ? " wall" : "") + (pageMarks ? "" : " plain"), style: wall ? "" : `flex-basis:${pw}px` },
       // The controls above the page list. Nothing in them is ever cut off: in a narrow list the two small ones are icons
       // only and the suggestion buttons take their short names, and each row wraps whole.
       (() => { const mini = !wall && pw < 250, short = !wall && pw < 330;
        return h("div", { class: "phead" + (mini ? " tight" : "") }, h("div", { class: "phrow" }, h("div", { class: "caps grow" }, "Pages"),
          h("button", { class: "btn small ptog", "aria-pressed": String(pageMarks), "aria-label": "Status colours", title: "Status colours: colour the pages by their state (to review, transcribed, checked…). The open page and the page being transcribed are marked either way.",
            onclick: () => { pageMarks = !pageMarks; try { localStorage.setItem("traslado.pagemarks", pageMarks ? "1" : "0"); } catch (x) { /* fine */ } draw(); } },
            h("span", { class: "sw", "aria-hidden": "true" }, h("i", {}), h("i", {}), h("i", {})), mini ? null : h("span", {}, "Status colours")),
          wall || cols >= 3 || filtering() ? null : h("button", { class: "btn small", title: "Search the document: by words, or by meaning", "aria-label": "Search the document",
            onclick: () => { pw = Math.max(pw, 372); try { localStorage.setItem("traslado.pw", String(pw)); } catch (x) { /* fine */ } draw(); const q = document.getElementById("fquery"); if (q) q.focus(); } }, svg("M7 2.5a4.5 4.5 0 1 0 0 9a4.5 4.5 0 0 0 0-9zM10.4 10.4l3.1 3.1", 14), mini ? null : " Search")),
         h("div", { class: "phrow" },
          h("button", { class: "btn small review", disabled: !sum.flags, title: selPages.size ? "Accept every suggestion on the selected pages" : "Accept every suggestion in the document (asks first)", onclick: () => acceptAsk(false) },
            selPages.size ? (short ? "Accept on selected" : "Accept suggestions on selected") : (short ? "Accept all" : "Accept all suggestions")),
          h("button", { class: "btn small", disabled: !doc.pages.some(q => suggOn(q).length), title: (selPages.size ? "Turn down every suggestion on the selected pages" : "Turn down every suggestion in the document (asks first)") + ": what was first transcribed stands. For when the check has gone wrong.", onclick: () => acceptAsk(true) },
            selPages.size ? (short ? "Reject on selected" : "Reject suggestions on selected") : (short ? "Reject all" : "Reject all suggestions")))); })(),
      wall || cols >= 3 || filtering() ? h("div", { class: "pfilt" }, filterBar(pv.shown)) : null,
      h("div", { class: "plist" + (wall || cols > 1 ? " grid" : ""), onscroll: markRail, onmouseleave: hidePop, onpointerdown: listDown },
        filtering() && !pv.shown.length ? h("div", { class: "empty", style: "padding:18px" }, "No page matches.") : null,
        // The document's largest sections each stand in a panel of their own, their title staying in view over
        // their pages as the list is scrolled (and under it the title of the chapter the top of the list is in).
        (() => { rdNow = readingNow(); const runs = []; shownGroups.forEach((g, gi) => { const top = g.heads.find(x => x.level === 1), sub = g.heads.find(x => x.level === 2);
            if (top || !runs.length || g.level === 1) runs.push({ head: top || null, subs: [] });
            const r = runs[runs.length - 1], last = r.subs[r.subs.length - 1];
            // a chapter that has its own title line over its boxes is a run of its own, ending where the next chapter begins
            if (sub || !last || (last.head && g.level <= 2)) r.subs.push({ head: sub || null, items: [] });
            r.subs[r.subs.length - 1].items.push({ g, gi }); });
          /* What the model is reading is marked at the largest whole thing: a part of the document when every page of it is
             read, else a chapter, else a section's box, else the pages one by one. */
          rdMark = new Map();
          if (rdNow.size) { const all = items => items.every(({ g }) => g.pages.length && g.pages.every(q => rdNow.has(q.n)));
            runs.forEach(run => { const every = run.subs.flatMap(sr => sr.items);
              if (run.head && all(every)) { run.read = true; every.forEach(({ g }) => rdMark.set(g, "part")); return; }
              run.subs.forEach(sr => { if (sr.head && all(sr.items)) { sr.read = true; sr.items.forEach(({ g }) => rdMark.set(g, "run")); }
                else sr.items.forEach(({ g }) => { if (g.title && all([{ g }])) rdMark.set(g, "box"); }); }); }); }
          return runs; })().map((run, ri) => h("div", { class: "stop" + (run.head ? " part" : "") + (run.read ? " orbit" : ""), "data-k": "run" + (run.head ? run.head.id : "r" + ri) },
          run.head ? h("div", { class: "phd l1", "data-k": "h" + run.head.id, title: run.head.title }, run.head.title) : null,
          run.subs.map((sr, si) => h("div", { class: "srun" + (sr.head ? " deep" : "") + (sr.read ? " orbit" : ""), "data-k": "sr" + (sr.head ? sr.head.id : ri + "." + si) },
            sr.head ? h("div", { class: "phd l2", "data-k": "h" + sr.head.id, title: sr.head.title }, sr.head.title) : null,
            h("div", { class: "sgrid", style: wall || cols > 1 ? `grid-template-columns:repeat(${across}, minmax(0, 1fr))` : "" }, sr.items.map(({ g, gi }) =>
         h("div", { class: "sgroup l" + g.level + (g.title ? "" : " loose") + ((secSel ? g.id === secSel : g.pages.some(q => q.n === n)) ? " cur" : "") + (rdMark.get(g) === "box" ? " orbit" : ""), "data-k": "g" + (g.id || gi), style: wall || cols > 1 ? `grid-column:span ${g.span}` : "",
                          onclick: e => { if (e.target.closest(".prow") || Date.now() - dragEnded < 350) return;
                            if (e.shiftKey || e.ctrlKey || e.metaKey) {      // with Shift, Ctrl or Cmd: all of this section's pages are chosen, or let go if they all were
                              const ns = g.pages.filter(shows).map(q => q.n), all = ns.length && ns.every(k => selPages.has(k));
                              ns.forEach(k => all ? selPages.delete(k) : selPages.add(k)); anchor = ns[0] || anchor; draw(); return; }
                            if (!g.id) return; secSel = g.id; draw();
                            const it = root.querySelector('.toc button[aria-current="true"]'); if (it) it.scrollIntoView({ block: "nearest" }); } },
          g.title ? h("div", { class: "sgt", title: g.title + " · click to select this section · Shift- or Ctrl-click to choose or let go all its pages" }, g.title) : null,
          h("div", { class: "sgp", style: wall || cols > 1 ? `grid-template-columns:repeat(${g.span}, minmax(0, 1fr))` : "" }, g.pages.filter(shows).map(q => { const l = q.n === soon ? { cls: "now", kind: "reading", text: "Starting" } : pageLabel(q), mk = gs ? gs.marks[q.n] : null, tg = (q.tags || []).map(t => pv.termOf[t]).filter(Boolean);
            return [
              h("button", { class: "prow s-" + l.kind + (l.cls === "now" || q.n === soon ? " now orbit" : mk === "now" ? (rdMark.has(g) ? " now" : " now orbit") : (rdNow.has(q.n) && !rdMark.has(g) ? " orbit" : "")) + (pv.picked(q.n) ? " picked" : "") + (mk && !rdMark.has(g) ? " g-" + mk : ""), "data-page": q.n, "aria-current": String(q.n === n),
                            "aria-label": `Page ${q.n}, ${l.text}`, title: (pv.why[q.n] ? pv.why[q.n] + " · " : "") + (tg.length ? tg.join(", ") : ""),
                            onclick: e => tileClick(q.n, e),
                            ondblclick: e => { if (e.shiftKey || e.ctrlKey || e.metaKey || picking) return; selPages = new Set(); anchor = null; if (n !== q.n) goPage(q.n); setFold("scan", !hideScan); },
                            onmousemove: e => { if (!wall && cols === 1 && popFor !== q.n && !dragSel) { showPop(q, e.currentTarget); popFor = q.n; } }, onmouseleave: () => { if (popFor === q.n) hidePop(); } },
                h("img", { src: img(id, q.n, true), alt: "", loading: "lazy", draggable: "false" }),
                tg.length && (wall || cols > 1) && tagFiltering() ? h("span", { class: "tgs" }, tg.length) : null,
                q.bookmark ? h("span", { class: "bkm", title: "Bookmarked: " + q.bookmark }) : null,
                (q.masks || []).length ? h("span", { class: "mkd", title: `${plural(q.masks.length, "masked area")} on this page` }) : null,
                h("span", { class: "pn" }, h("b", {}, q.n), stateCap(q.n, l)))]; })))))))))),
       selBar(pv.chosen),
       hideScan ? foldBtn("atr" + (hideText ? " up" : ""), "Show the scan", () => setFold("scan", false), "‹") : null,
       hideScan && hideText ? foldBtn("atr down", "Show the transcription", () => setFold("text", false), "‹") : null),
      wall ? null : h("div", { class: "psplit", role: "separator", "aria-orientation": "vertical", "aria-label": "Drag to make the page list wider or narrower", title: "Drag to make the page list wider or narrower", onpointerdown: e => sizeDown(e, "pages") },
        h("span", {}))];
  }

  // ---- the transcription tab
  function fixCard(l) {
    const openNoSugg = page().lines.filter(x => x.status === "flag" && !x.suggest).length;
    const s = l.suggest, reason = S.app.reasons[s ? s.kind : "unclear"] || "";
    const [da, db] = s ? wordDiff(l.draft, s.text) : [[], []];
    return h("div", { class: "fix" },
      s ? null : h("div", { class: "why" }, reason),
      s ? h("div", { class: "cmp" }, h("span", { class: "k" }, "Transcribed"), h("span", { class: "old" }, diffNodes(da, "del")),
            h("span", { class: "k" }, "Suggested"), h("span", { class: "new" }, diffNodes(db, "ins"))) : null,
      editing === l.id ? editRow(l) : h("div", { class: "acts" },
        s ? h("button", { class: "btn review", onclick: () => act(l.id, { action: "accept" }) }, "Accept suggestion") : null,
        h("button", { class: "btn" + (s ? "" : " primary"), onclick: () => { editing = l.id; draw(); focusEdit(); } }, "Type it myself"),
        h("button", { class: "btn", onclick: () => act(l.id, { action: "keep" }) }, s ? "Keep original" : "Leave as it is"),
        !s && openNoSugg > 1 ? h("button", { class: "btn", title: "Every line on this page that is flagged with nothing suggested for it is left as it is", onclick: keepAll }, `Leave all ${openNoSugg} as they are`) : null,
        h("button", { class: "btn link small danger", title: "Take this line off the page", onclick: () => deleteLines([l.id]) }, "Delete line")));
  }
  function editRow(l) {
    const save = () => { const v = document.getElementById("edit").value; if (v.trim()) act(l.id, { action: "edit", text: v }); };
    return h("div", { class: "acts" },
      h("label", { class: "sr", for: "edit" }, `Text of line ${lineNo(l)}`),
      h("input", { id: "edit", type: "text", value: l.text === l.draft && l.suggest ? l.suggest.text : l.text, style: "flex:1 1 240px",
                   onkeydown: e => { e.stopPropagation(); if (e.key === "Enter") save(); if (e.key === "Escape") { editing = null; draw(); } } }),
      h("button", { class: "btn primary", onclick: save }, "Save"), h("button", { class: "btn", onclick: () => { editing = null; draw(); } }, "Cancel"));
  }
  function focusEdit() { const i = document.getElementById("edit"); if (i) { i.focus(); i.setSelectionRange(i.value.length, i.value.length); } }
  function lineHistory(l) {
    const ev = lineHist.events, texts = [];
    const rows = [h("div", { class: "hrow" }, h("span", { class: "hw" }, "First transcription"), h("span", { class: "ht" }, l.draft),
      l.text !== l.draft ? h("button", { class: "btn link small", onclick: () => act(l.id, { action: "restore", text: l.draft }) }, "Restore") : null)];
    ev.forEach(e => { rows.push(h("div", { class: "hrow" }, h("span", { class: "hw" }, `${e.who || "Someone"} · ${fmtWhen(e.t)}`), h("span", { class: "ht" }, e.data.text),
      e.data.text !== l.text && !texts.includes(e.data.text) ? h("button", { class: "btn link small", onclick: () => act(l.id, { action: "restore", text: e.data.text }) }, "Restore") : null)); texts.push(e.data.text); });
    return h("div", { class: "hist" }, ev.length ? rows : [rows[0], h("div", { class: "hint" }, "No changes to this line yet.")]);
  }
  /* A line of the transcription that can be typed in where it stands: in the text, or drawn over the scan. Clicking
     it selects the line and puts the cursor in it. Leaving it, or Enter, saves a changed text; Escape puts it back. */
  const typed = (l, onScan) => ({ contenteditable: "plaintext-only", spellcheck: "false", "data-k": l.id, "data-line": l.id,
    onfocus: () => { if (sel !== l.id) { sel = l.id; editing = null; draw(); reveal(onScan ? "text" : "scan"); } },
    onmousedown: e => { if (!onScan && (e.ctrlKey || e.metaKey || e.shiftKey)) { e.preventDefault(); pickLine(l, e); } },
    onblur: e => { const t = e.target.textContent.replace(/\s+/g, " ").trim(); if (!t) { deleteLines([l.id]); return; } if (t !== l.text) act(l.id, { action: "edit", text: t }, true); else if (onScan) fitOverlay(); },
    onkeydown: e => { if (undoKey(e)) return; e.stopPropagation();
      if (e.key === "Escape") { e.preventDefault(); e.target.textContent = l.text; e.target.blur(); }
      else if (e.key === "Enter" || (e.key === "ArrowDown" && e.altKey) || (e.key === "ArrowUp" && e.altKey)) { e.preventDefault();
        const box = e.target.closest(".pane") || root, all = [...box.querySelectorAll("[data-line]")], k = all.indexOf(e.target), nx = all[k + (e.key === "ArrowUp" ? -1 : 1)], where = onScan ? ".pane.scan" : ".pane.text";
        e.target.blur(); if (nx) { const want = nx.getAttribute("data-line"); setTimeout(() => { const el = root.querySelector(`${where} [data-line="${want}"]`); if (el) el.focus(); }, 60); } } } });
  // ---- The page text is one text. It is typed in, selected across lines and deleted from like any text; what was
  // changed is worked out from it afterwards, line by line: a line whose words differ is an edit, a line that is
  // no longer there (or is empty) is removed. Saved when the cursor leaves a line, on Enter, and on leaving the text.
  let flowSkip = false, flowBusy = false, flowUndoAt = 0, flowT = 0, textSel = [];      // textSel: the lines a selection in the text runs over
  const flowClass = l => { const bd = BADGE[l.status]; return "w" + (bd ? " st-" + l.status : "") + (l.id === sel ? " sel" : "") + (lineSel.has(l.id) || (textSel.length > 1 && textSel.includes(l.id)) ? " pick" : "") + (l.cap ? " capl" : "") + (l.fig ? " figt" : "") + (String(l.id) === hovLine ? " hov" : ""); };
  /* Which line of the page text the pointer is on. A line's boxes are measured as the pointer moves (so a resized
     window or a scrolled page needs nothing recalculated), each grown to meet the rows above and below it: the
     highlight stays while the pointer is anywhere in a line's rows, also in the space between them. */
  let hovLine = null, hovRaf = 0, hovAt = null, lastNow = "";
  function flowHover(e) {
    hovAt = { x: e.clientX, y: e.clientY, flow: e.currentTarget };
    if (hovRaf) return;
    hovRaf = requestAnimationFrame(() => { hovRaf = 0; if (!hovAt) return;
      const { x, y, flow } = hovAt, lh = parseFloat(getComputedStyle(flow).lineHeight) || 30;
      const inside = w => [...w.getClientRects()].some(r => { const grow = Math.max(0, (lh - r.height) / 2) + 0.5; return x >= r.left - 3 && x <= r.right + 3 && y >= r.top - grow && y <= r.bottom + grow; });
      const ws = [...flow.querySelectorAll(".w")], cur = hovLine != null ? ws.find(w => w.dataset.line === hovLine) : null;
      const over = e.target && e.target.closest ? e.target.closest(".w") : null;
      // the line the pointer is really on wins; in the space between rows the line already lit keeps it, else the nearest row's line takes it
      const hit = (over && flow.contains(over) ? over : null) || (cur && inside(cur) ? cur : null) || ws.find(inside) || null;
      flowHoverSet(flow, hit ? hit.dataset.line : null); });
  }
  function flowHoverSet(flow, lid) {
    if (lid === hovLine) return;
    hovLine = lid;
    flow.querySelectorAll(".w.hov").forEach(w => w.classList.remove("hov"));
    if (lid != null) flow.querySelectorAll(`.w[data-line="${lid}"]`).forEach(w => w.classList.add("hov"));
  }
  const flowEl = () => root.querySelector(".flow[contenteditable]");
  let partSel = null, noteDrag = null;          // words selected inside one line; a note's number being dragged
  function textAt(span, node, off) {
    /* a place in the page text -> the same place as characters of the line's own text (numbers of notes left out) */
    let k = 0;
    const walk = document.createTreeWalker(span, NodeFilter.SHOW_TEXT);
    for (let t = walk.nextNode(); t; t = walk.nextNode()) {
      if (t.parentElement.closest('[contenteditable="false"]')) continue;
      if (t === node) return k + off;
      if (node.nodeType === 1 && node.contains(t) && [...node.childNodes].indexOf(t) >= off) return k;
      k += t.data.length;
    }
    return k;
  }
  async function carve(part) {
    const p = page(), at0 = n, was = snap(p, [part.line])[0];
    let r;
    try { r = await api("POST", `/api/docs/${id}/pages/${at0}/lines/${part.line}/carve`, { start: part.start, end: part.end }); take(r); } catch (e) { toast(e.message); return; }
    undone.push({ page: at0, rid: p.rid || "", carve: { was, made: r.made, start: part.start, end: part.end } }); redone.length = 0;
    partSel = null; textSel = [];
    toast("The selected words are a marginal note now. Drag its number to move it.", { label: "Undo", run: () => step(-1) });
    flowPut(part.line, part.start);
  }
  function markDown(e, note) {
    /* a note's number dragged to another place in the text: where it is let go is where it stands */
    if (e.button !== 0) return;
    e.preventDefault(); e.stopPropagation();
    const ghost = document.createElement("div");
    ghost.className = "fnghost"; ghost.textContent = e.currentTarget.textContent; document.body.appendChild(ghost);
    noteDrag = { note, ghost, moved: false, x: e.clientX, y: e.clientY };
    e.currentTarget.classList.add("dragging");
    const move = ev => { const dx = ev.clientX - noteDrag.x, dy = ev.clientY - noteDrag.y; if (Math.abs(dx) + Math.abs(dy) > 3) noteDrag.moved = true;
      ghost.style.left = ev.clientX + 6 + "px"; ghost.style.top = ev.clientY - 18 + "px"; };
    const up = async ev => {
      window.removeEventListener("pointermove", move); window.removeEventListener("pointerup", up);
      const d = noteDrag; noteDrag = null; ghost.remove();
      if (!d || !d.moved) { draw(); return; }
      let node = null, off = 0;
      if (document.caretRangeFromPoint) { const rg = document.caretRangeFromPoint(ev.clientX, ev.clientY); if (rg) { node = rg.startContainer; off = rg.startOffset; } }
      else if (document.caretPositionFromPoint) { const cp = document.caretPositionFromPoint(ev.clientX, ev.clientY); if (cp) { node = cp.offsetNode; off = cp.offset; } }
      const el = node && (node.nodeType === 1 ? node : node.parentElement), sp = el && el.closest(".flow [data-line]");
      const l = sp && page().lines.find(x => x.id === +sp.getAttribute("data-line"));
      if (!l || l.role === "margin") { toast("Let go of the number inside a line of the text."); draw(); return; }
      const at = textAt(sp, node, off), nl = page().lines.find(x => x.id === d.note), was = nl && nl.anchor ? Object.assign({}, nl.anchor) : null, now = { line: l.id, at };
      try { take(await api("POST", `/api/docs/${id}/pages/${n}/lines/${d.note}`, { action: "anchor", line: l.id, at })); } catch (x) { toast(x.message); draw(); return; }
      undone.push({ page: n, rid: page().rid || "", anchor: { note: d.note, was, now } }); redone.length = 0;
      const fe = flowEl(); if (fe && document.activeElement === fe) { flowSkip = true; fe.blur(); }
      draw();
    };
    window.addEventListener("pointermove", move); window.addEventListener("pointerup", up);
  }
  function flowRead(el) {
    /* what the text says now -> { line id: its words }. Words typed between two lines belong to the line before them. */
    const got = {}; let last = null, lead = "";
    const walk = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    for (let t = walk.nextNode(); t; t = walk.nextNode()) {
      const pe = t.parentElement; if (!pe || pe.closest('[contenteditable="false"]')) continue;
      const own = pe.closest("[data-line]"), txt = t.data;
      if (own) { const k = +own.getAttribute("data-line"); got[k] = (got[k] || "") + (lead && !(k in got) ? lead + " " : "") + txt; lead = ""; last = k; }
      else if (txt.trim()) { if (last != null) got[last] += " " + txt; else lead += txt; }
    }
    for (const k of Object.keys(got)) got[k] = got[k].replace(/\s+/g, " ").trim();
    // everything was replaced by new words (select all, then type): they become the first line, the rest goes
    if (lead.trim() && !Object.values(got).some(Boolean) && page().lines[0]) got[page().lines[0].id] = lead.replace(/\s+/g, " ").trim();
    return got;
  }
  async function flowSave(el) {
    if (!el || flowBusy || page().state !== "ready") return false;
    const p = page(), got = flowRead(el), at0 = n;
    const edits = p.lines.filter(l => got[l.id] && got[l.id] !== l.text).map(l => ({ id: l.id, action: "edit", text: got[l.id] }));
    const gone = p.lines.filter(l => !got[l.id]).map(l => l.id);
    if (!edits.length && !gone.length) return false;
    flowBusy = true;
    try {
      if (edits.length) { const before = snap(p, edits.map(x => x.id)); take(await api("POST", `/api/docs/${id}/pages/${at0}/lines`, { rid: p.rid || "", changes: edits })); record(at0, before); }
      if (gone.length && n === at0) await deleteLines(gone);
    } catch (e) { toast(e.message); }
    flowBusy = false; editing = null; lineHist = null;
    if (n === at0) draw();
    return true;
  }
  function flowCaret() {
    /* where the cursor or the selection is: the line it is on becomes the selected line; a selection over several
       lines marks them all, here and as one area on the scan */
    const el = flowEl(), s0 = window.getSelection();
    if (!el || document.activeElement !== el || !s0.rangeCount) { if (textSel.length) { textSel = []; draw(); } return; }
    const r = s0.getRangeAt(0), spans = [...el.querySelectorAll("[data-line]")];
    const over = s0.isCollapsed ? [] : spans.filter(x => r.intersectsNode(x) && x.textContent.trim()).map(x => +x.getAttribute("data-line"));
    const fn = s0.focusNode, fe = fn && (fn.nodeType === 1 ? fn : fn.parentElement), on = fe && fe.closest("[data-line]");
    const cur = on ? +on.getAttribute("data-line") : (over.length ? over[over.length - 1] : sel);
    const same = over.length === textSel.length && over.every((v, k) => v === textSel[k]);
    // words selected inside one line: they can be made a note of their own
    let part = null;
    if (!s0.isCollapsed && over.length <= 1) {
      const sp = spans.find(x => x.contains(r.startContainer)), ep = spans.find(x => x.contains(r.endContainer));
      if (sp && sp === ep) { const a = textAt(sp, r.startContainer, r.startOffset), b = textAt(sp, r.endContainer, r.endOffset);
        const lid = +sp.getAttribute("data-line"), l = page().lines.find(x => x.id === lid);
        if (l && b > a && sp.textContent.slice(a, b).trim() && sp.textContent.slice(a, b).trim().length < l.text.trim().length) part = { line: lid, start: a, end: b }; }
    }
    const partSame = JSON.stringify(part) === JSON.stringify(partSel);
    partSel = part;
    if (cur === sel && same) { if (!partSame) draw(); return; }
    const moved = cur !== sel;
    textSel = over; sel = cur; editing = null; if (lineSel.size) lineSel = new Set();
    // the line just left is saved, once the cursor has settled (the text's own undo moves it about for a moment)
    if (moved && s0.isCollapsed) { clearTimeout(flowT); flowT = setTimeout(() => { if (alive() && Date.now() - flowUndoAt > 600) flowSave(flowEl()); }, 350); }
    draw(); if (moved) reveal("scan");
  }
  function flowWhere() {
    /* the line the cursor is on, and how far into its words -> { l, span, off, text } or null */
    const s0 = window.getSelection(), el = flowEl();
    if (!el || !s0.rangeCount || !s0.isCollapsed) return null;
    const fn = s0.focusNode, fe = fn && (fn.nodeType === 1 ? fn : fn.parentElement);
    let span = fe && fe.closest("[data-line]");
    if (!span || !el.contains(span)) {
      // the cursor stands between two lines (just before a line's first letter, or after its last): it counts as
      // the start of the line after it, or else the end of the line before it
      if (!fn || !el.contains(fn)) return null;
      const all = [...el.querySelectorAll("[data-line]")], here = document.createRange();
      here.setStart(s0.focusNode, s0.focusOffset); here.collapse(true);
      const cmp = x => { const r = document.createRange(); r.selectNodeContents(x); return here.compareBoundaryPoints(Range.START_TO_START, r); };
      const after = all.find(x => cmp(x) <= 0), before = all.filter(x => cmp(x) > 0).pop();
      // just before a line's first letter: the start of that line; after a block's last letter: the end of its last line
      const block = fe.closest("p, h3") || fe;
      span = after && block.contains(after) ? after : (before || after);
      if (!span) return null;
      const l0 = page().lines.find(x => x.id === +span.getAttribute("data-line")); if (!l0) return null;
      return { l: l0, span, off: span === after ? 0 : span.textContent.length, text: span.textContent };
    }
    const l = page().lines.find(x => x.id === +span.getAttribute("data-line")); if (!l) return null;
    const r = document.createRange(); r.selectNodeContents(span); r.setEnd(s0.focusNode, s0.focusOffset);
    return { l, span, off: r.toString().length, text: span.textContent };
  }
  function flowPut(lineId, off) {
    /* draw the text afresh (it is left alone while it has the cursor) and put the cursor back in a line */
    const el = flowEl(); if (el && document.activeElement === el) { flowSkip = true; el.blur(); }
    sel = lineId; textSel = []; draw();
    const f = flowEl(), sp = f && f.querySelector(`[data-line="${lineId}"]`); if (!sp) return;
    f.focus();
    const rg = document.createRange(), tn = sp.firstChild;
    if (tn && tn.nodeType === 3) rg.setStart(tn, Math.max(0, Math.min(tn.data.length, off == null ? tn.data.length : off))); else rg.selectNodeContents(sp);
    rg.collapse(true); const s1 = window.getSelection(); s1.removeAllRanges(); s1.addRange(rg);
  }
  async function flowFormat(l, body, off) {
    const before = snap(page(), [l.id]), at0 = n;
    try { take(await api("POST", `/api/docs/${id}/pages/${at0}/lines/${l.id}`, Object.assign({ action: "format" }, body))); } catch (e) { toast(e.message); return; }
    record(at0, before); flowPut(l.id, off);
  }
  async function flowBreak() {
    /* Enter: a line break where the cursor is. At the start of a line that line begins a new paragraph; at its end the
       next line does; inside it the line is broken in two, and the second part begins a new paragraph. */
    const w = flowWhere(); if (!w) return;
    const norm = t => t.replace(/\s+/g, " ").trim(), left = norm(w.text.slice(0, w.off)), right = norm(w.text.slice(w.off)), el = flowEl(), at0 = n;
    await flowSave(el);
    const l = page().lines.find(x => x.id === w.l.id); if (!l || n !== at0) return;
    const ls = page().lines, next = ls[ls.indexOf(l) + 1];
    // in a list, a break begins a new entry (a new bullet); elsewhere a new paragraph
    let inList = false;
    for (let k = ls.indexOf(l); k >= 0; k--) { const q = ls[k]; if (q.role === "margin") continue; if (q.role === "item") inList = true; if (q.role !== "text") break; }
    const role = inList ? "item" : "para";
    if (!left) { if (l.role === "text") await flowFormat(l, { role }, 0); else toast(l.role === "item" ? "This line already begins a list entry." : "This line already begins a new paragraph."); return; }
    const was = { id: l.id, text: l.text, status: l.status, role: l.role, indent: l.indent || 0 };
    if (!right && next && next.role === "text") { await flowFormat(next, { role }, 0); return; }
    // inside a line: it is broken in two. At the end of a list entry or a paragraph: a new, empty one to type in
    const blank = !right;
    try { const r = await api("POST", `/api/docs/${id}/pages/${at0}/lines/${l.id}/split`, { left, right, role, blank }); take(r);
      undone.push({ page: at0, split: { was, left, right, role, blank, made: r.made } }); redone.length = 0; flowPut(r.made, 0);
      if (blank) { const sp = flowEl() && flowEl().querySelector(`[data-line="${r.made}"]`); if (sp) { const rg = document.createRange(); rg.selectNodeContents(sp); const s1 = window.getSelection(); s1.removeAllRanges(); s1.addRange(rg); } }
    } catch (e) { toast(e.message); }
  }
  function flowKey(e) {
    if ((e.metaKey || e.ctrlKey) && !e.altKey && ["z", "y"].includes((e.key || "").toLowerCase())) { e.stopPropagation(); flowUndoAt = Date.now(); return; }      // the text's own undo
    e.stopPropagation();
    if (e.key === "Escape") { e.preventDefault(); flowSkip = true; textSel = []; e.currentTarget.blur(); draw(); }
    else if (e.key === "Enter") { e.preventDefault(); if (page().state === "ready") flowBreak(); }
    else if (e.key === "Tab") {                               // indentation: Tab sets the line in, Shift+Tab brings it back
      const w = flowWhere(); if (!w || page().state !== "ready") return;
      e.preventDefault();
      const to = Math.max(0, Math.min(4, (w.l.indent || 0) + (e.shiftKey ? -1 : 1)));
      if (to !== (w.l.indent || 0)) flowSave(flowEl()).then(() => { const l = page().lines.find(x => x.id === w.l.id); if (l) flowFormat(l, { indent: to }, w.off); });
    }
    else if (e.key === "Backspace") {                         // at the very start of a line: first its indentation goes, then its paragraph break
      const w = flowWhere(); if (!w || w.off !== 0 || page().state !== "ready") return;
      if (w.l.indent) { e.preventDefault(); flowSave(flowEl()).then(() => { const l = page().lines.find(x => x.id === w.l.id); if (l) flowFormat(l, { indent: l.indent - 1 }, 0); }); }
      else if (w.l.role === "para" && page().lines[0] !== w.l) { e.preventDefault(); flowSave(flowEl()).then(() => { const l = page().lines.find(x => x.id === w.l.id); if (l) flowFormat(l, { role: "text" }, 0); }); }
    }
  }
  function flowDown(e) {
    const sp = e.target.closest && e.target.closest("[data-line]");
    if (sp && (e.ctrlKey || e.metaKey)) { e.preventDefault(); const l = page().lines.find(x => x.id === +sp.getAttribute("data-line")); if (l) pickLine(l, e); }
  }
  function flowSync() {
    /* while the text has the cursor it is left as typed; only the marks on its lines are brought up to date */
    const el = flowEl(); if (!el || document.activeElement !== el) return;
    const by = {}; page().lines.forEach(l => { by[l.id] = l; });
    el.querySelectorAll("[data-line]").forEach(x => { const l = by[+x.getAttribute("data-line")]; if (l) { const c = flowClass(l); if (x.className !== c) x.className = c; } });
  }
  function noteGroups(lines) {
    /* marginal notes -> [[its lines]]: lines that follow one another and were made a note together are one note */
    const out = []; let prev = null;
    lines.forEach(l => { if (l.role === "margin" && l.text.trim()) { if (prev && prev.role === "margin" && (prev.grp || "") === (l.grp || "")) out[out.length - 1].push(l); else out.push([l]); } prev = l; });
    return out;
  }
  async function setNote(ids, on) {
    /* the chosen lines become one marginal note (or go back into the text) */
    const p = page(), before = snap(p, ids), grp = "g" + Date.now().toString(36), at0 = n;
    try { take(await api("POST", `/api/docs/${id}/pages/${at0}/lines`, { rid: p.rid || "", changes: ids.map(i => ({ id: i, action: "format", role: on ? "margin" : "text", grp })) })); } catch (e) { toast(e.message); return; }
    record(at0, before); lineSel = new Set(); textSel = [];
    toast(on ? (ids.length > 1 ? `${ids.length} lines made one marginal note.` : "Made a marginal note.") : "Moved back into the text.", { label: "Undo", run: () => step(-1) });
    flowPut(ids[0], 0);
  }
  function noteAnchors(lines) {
    /* marginal notes -> { note id: id of the line of text it stands beside } (the same rule the exports use) */
    const main = lines.filter(l => l.role !== "margin" && l.text.trim()), out = {};
    lines.forEach((l, k) => { if (l.role !== "margin") return;
      if (l.anchor && main.some(m => m.id === l.anchor.line)) { out[l.id] = l.anchor.line; return; }     // placed by the person
      const placed = main.filter(m => m.top != null && m.bottom != null);
      if (l.top != null && l.bottom != null && placed.length) { const mid = (l.top + l.bottom) / 2; out[l.id] = placed.reduce((a, m) => Math.abs((m.top + m.bottom) / 2 - mid) < Math.abs((a.top + a.bottom) / 2 - mid) ? m : a).id; return; }
      const before = lines.slice(0, k).filter(m => main.includes(m)), after = lines.slice(k + 1).filter(m => main.includes(m));
      out[l.id] = before.length ? before[before.length - 1].id : (after.length ? after[0].id : null); });
    return out;
  }
  function textTab(p, ready) {
    const liveNow = engine && engine.doc === id && engine.live && engine.live.page === n && engine.live.lines.length && (p.state === "reading" || p.state === "checking") ? engine.live.lines : null;
    if (liveNow) return h("div", { class: "lines livepage" },
      h("div", { class: "row", style: "gap:8px" }, h("span", { class: "spinner" }), h("b", {}, p.state === "checking" ? "Checking this page against the scan…" : "Transcribing this page…"),
        h("span", { class: "grow hint", style: "font-size:13px;text-align:right" }, "As the model writes it. You can review it when both passes are done.")),
      h("div", { class: "flow livetext" + (p.state === "checking" ? " checking" : "") }, h("p", {}, liveNow.map((t, i) => [h("span", { class: "ll", "data-k": i }, t), " "]), p.state === "reading" ? h("span", { class: "caret" }) : null)));
    const fresh = doc.pages.filter(q => q.state === "new").map(q => q.n);
    if (p.state === "new") return h("div", { class: "note plain" }, h("b", {}, "This page has not been transcribed."),
      h("div", {}, "Nothing is sent to the model until you ask. Set up the document first if you like (Transcription controls), then start."),
      h("div", { class: "row" }, fresh.length > 1 ? h("button", { class: "btn primary", onclick: () => rereadPages(fresh) }, fresh.length === doc.pages.length ? `Transcribe all ${fresh.length} pages` : `Transcribe the ${fresh.length} pages not started`) : null,
        h("button", { class: "btn" + (fresh.length > 1 ? "" : " primary"), onclick: reread }, fresh.length > 1 ? `Only page ${n}` : "Transcribe this page")));
    if (!ready && !(p.state === "checking" && p.lines.length)) return p.state === "error"
      ? h("div", { class: "note" }, h("b", {}, "This page could not be transcribed."), h("div", {}, p.error), h("button", { class: "btn primary", onclick: reread }, "Transcribe it again"))
      : h("div", { class: "lines livepage blank", "aria-label": "The transcription appears here as it is written" });      // blank until the text comes
    if (!p.lines.length) return h("div", { class: "note" }, h("b", {}, "No text was found on this page."), h("button", { class: "btn", onclick: reread }, "Transcribe it again"));
    const starts = {};
    if (structOn) sections().filter(s => s.page === n).forEach(s => { starts[s.line] = s; });      // (the index's titles are drawn into the text unless switched off)
    [...lineSel].forEach(i => { if (!p.lines.some(l => l.id === i)) lineSel.delete(i); });
    const pickBar = lineSel.size ? h("div", { class: "tray" }, h("div", { class: "row", style: "gap:8px" },
      h("b", { class: "grow" }, `${plural(lineSel.size, "line")} selected`),
      h("button", { class: "btn small", onclick: () => setNote(p.lines.filter(l => lineSel.has(l.id)).map(l => l.id), true) }, lineSel.size === 1 ? "Make a marginal note" : "Make one marginal note"),
      h("button", { class: "btn small danger", onclick: () => deleteLines([...lineSel]) }, lineSel.size === 1 ? "Delete line" : `Delete ${lineSel.size} lines`),
      h("button", { class: "btn small", onclick: () => { lineSel = new Set(); draw(); } }, "Clear"))) : null;
    const lineDetail = l => { const isSel = true; return [
        isSel && l.status === "flag" ? fixCard(l) : null,
        isSel && l.status !== "flag" ? (h("div", { class: "acts", style: "padding:0 4px" },
              l.status !== "ok" ? h("button", { class: "btn link small", onclick: () => act(l.id, { action: "reopen" }) }, l.suggest ? "Undo and decide again" : "Put back the first transcription") : null)) : null]; };
    const pageTags = (p.tags || []).map(t => (doc.vocab.items.find(x => x.id === t) || {}).term).filter(Boolean);
    const tagLine = pageTags.length ? h("div", { class: "ptags" }, pageTags.map(t => h("span", { class: "ptag", "data-k": t }, t))) : null;
    const viewSeg0 = h("div", { class: "seg tv", role: "group", "aria-label": "How the transcription is shown" },
      h("button", { "aria-pressed": String(!blockText), onclick: () => { blockText = false; S.blockText = false; draw(); reveal("text"); } }, "Line by line"),
      h("button", { "aria-pressed": String(blockText), onclick: () => { blockText = true; S.blockText = true; draw(); reveal("text"); } }, "Page text"));
    const viewSeg = h("div", { class: "tvrow" }, viewSeg0,
      // (offered only where there is something to mark: a line to review, or one corrected, kept or edited)
      p.lines.some(l => l.status && l.status !== "ok") ? h("label", { class: "check mini", "data-k": "marks", title: "Mark lines by their state: to review, corrected, kept, edited" }, h("input", { type: "checkbox", checked: marks, onchange: e => { marks = e.target.checked; try { localStorage.setItem("traslado.marks", marks ? "1" : "0"); } catch (x) { /* fine */ } draw(); } }), h("span", {}, "Review highlighting")) : null,
      sections().length ? h("label", { class: "check mini", "data-k": "struct", title: "Show the index's section and summary titles in the transcription, where each begins" }, h("input", { type: "checkbox", checked: structOn, onchange: e => { structOn = e.target.checked; try { localStorage.setItem("traslado.struct", structOn ? "1" : "0"); } catch (x) { /* fine */ } draw(); } }), h("span", {}, "Index titles")) : null,
      tagLine);
    if (blockText) {
      /* the page as running text: headings, paragraphs and list entries, with each written line still its own piece to click */
      const blocks = []; let cur = null;
      // marginal notes stand apart from the text: a small number where each belongs, the notes themselves underneath
      const notes = noteGroups(p.lines), marksAt = {}, anchors = noteAnchors(p.lines);      // a note may run over several lines
      notes.forEach((g, k) => { const a = anchors[g[0].id]; if (a != null) (marksAt[a] = marksAt[a] || []).push({ k: k + 1, note: g[0].id, at: g[0].anchor && g[0].anchor.line === a && g[0].anchor.at != null ? g[0].anchor.at : null }); });
      p.lines.forEach(l => {
        if (l.role === "margin") return;
        if (starts[l.id]) { blocks.push({ type: "sec", sec: starts[l.id], l }); cur = null; }
        if (l.role === "heading") { blocks.push({ type: "h", lines: [l] }); cur = null; }
        else if (l.role === "item") { cur = { type: "li", lines: [l] }; blocks.push(cur); }
        else if (l.role === "para" || !cur || cur.type === "h") { cur = { type: "p", lines: [l] }; blocks.push(cur); }
        else cur.lines.push(l);
      });
      const fnm = (m, l) => h("sup", { class: "fnm mv", contenteditable: "false", "data-k": "f" + l.id + "." + m.k, "data-note": m.note,
        title: `Marginal note ${m.k}. Drag it to where the note belongs in the text.`, onpointerdown: e => markDown(e, m.note) }, m.k);
      const piece = (l, last) => { const split = !last && /[A-Za-zÀ-ÿ]-$/.test(l.text), ms = marksAt[l.id] || [], len = l.text.length;
        // a note's number stands where the person put it in the line, or at its end
        const inside = ms.filter(m => m.at != null && m.at < len).sort((a, b) => a.at - b.at), ends = ms.filter(m => !(m.at != null && m.at < len));
        let body = [l.text];
        if (inside.length) { body = []; let from = 0; inside.forEach(m => { body.push(l.text.slice(from, m.at), fnm(m, l)); from = m.at; }); body.push(l.text.slice(from)); }
        return [l.indent ? h("span", { class: "ind", contenteditable: "false", "data-k": "i" + l.id, style: `width:${2 * l.indent}em` }) : null,
                h("span", { class: flowClass(l), "data-k": l.id, "data-line": l.id }, body),
                ends.map(m => fnm(m, l)), split ? "" : " "]; };
      const fnums = figNums(), figAfter = {};
      (p.figures || []).forEach(f => { (figAfter[f.after == null ? "top" : f.after] = figAfter[f.after == null ? "top" : f.after] || []).push(f); });
      const figChip = f => h("button", { class: "figref", contenteditable: "false", "data-k": "fig" + f.id, title: f.caption || "No caption yet",
        onmousedown: e => e.preventDefault(), onclick: () => { figSel = f.id; figDraft = null; draw(); reveal("scan"); } }, svg("M2.5 3.5h11v9h-11zM2.5 10.5l3.5-3 3 2.5 2-1.5 2.5 2", 13), `Figure ${fnums[f.id]}`);
      const cl = p.lines.find(l => l.id === sel), bd = cl && BADGE[cl.status];
      return h("div", { class: "lines blockmode" }, viewSeg,
        h("div", { class: "flow", contenteditable: "plaintext-only", spellcheck: "false", role: "textbox", "aria-multiline": "true", "aria-label": `Transcription of page ${n}`,
                   onkeydown: flowKey, onblur: e => { if (flowSkip) { flowSkip = false; return; } flowSave(e.currentTarget); }, onmousedown: flowDown,
                   onmousemove: flowHover, onmouseleave: e => { hovAt = null; flowHoverSet(e.currentTarget, null); },
                   ondragstart: e => e.preventDefault() }, blocks.map((b, k) => b.type === "sec"
          ? h("button", { class: "secchip l" + b.sec.level, contenteditable: "false", "data-k": "s" + b.sec.id, title: "Select this section and show its pages", onclick: () => { sel = b.l.id; toIndex(b.sec); } },
              h("span", { class: "lv" }, "§".repeat(b.sec.level)), h("span", { class: "tt" }, b.sec.title), b.sec.locked ? h("span", { class: "lk" }, "locked") : null)
          : [k === 0 && figAfter.top ? h("p", { class: "figrow", contenteditable: "false", "data-k": "figtop" }, figAfter.top.map(figChip)) : null,
             h(b.type === "h" ? "h3" : "p", { class: b.type === "li" ? "li" : "", "data-k": "b" + b.lines[0].id }, b.lines.map((l, q) => piece(l, q === b.lines.length - 1))),
             b.lines.some(l => figAfter[l.id]) ? h("p", { class: "figrow", contenteditable: "false", "data-k": "figs" + b.lines[0].id }, b.lines.flatMap(l => (figAfter[l.id] || []).map(figChip))) : null]),
          notes.length ? h("div", { class: "fnotes", "data-k": "fnotes" }, h("div", { class: "caps", contenteditable: "false" }, "Marginal notes"),
            notes.map((g, k) => h("p", { class: "fn", "data-k": "b" + g[0].id }, h("sup", { class: "fnm", contenteditable: "false" }, k + 1), " ",
              g.map((l, q) => [h("span", { class: flowClass(l), "data-k": l.id, "data-line": l.id }, l.text), q < g.length - 1 && !/[A-Za-zÀ-ÿ]-$/.test(l.text) ? " " : ""])))) : null),
        pickBar || (cl ? h("div", { class: "tray" },
          h("div", { class: "row", style: "gap:8px" }, h("span", { class: "caps" }, `Line ${lineNo(cl)}`), bd ? h("span", { class: "pill " + bd[1] }, bd[0]) : null,
            h("span", { class: "grow" }),
            (() => { const ids = textSel.length > 1 ? textSel.slice() : [cl.id], many = ids.length > 1, byId = {};
              p.lines.forEach(l => { byId[l.id] = l; });
              const toText = ids.every(i => byId[i] && byId[i].role === "margin");          // all of them notes: back into the text, all at once
              const part = partSel && partSel.line === cl.id && cl.role !== "margin" ? partSel : null;
              return [part ? h("button", { class: "btn link small", title: "The selected words become a marginal note of their own; its number stands where they were",
                  onmousedown: e => e.preventDefault(), onclick: () => carve(part) }, "Make the selected words a note") : null,
                h("button", { class: "btn link small", title: toText ? "These lines belong in the running text, not in the margin" : "A note written in the margin: kept out of the text and shown as a footnote. Select several lines in the text first to make them one note.",
                onmousedown: e => e.preventDefault(), onclick: () => setNote(ids, !toText) }, toText ? (many ? `Move these ${ids.length} lines into the text` : "Move into the text") : (many ? `Make these ${ids.length} lines a marginal note` : "Make it a marginal note"))]; })(),
            cl.status !== "flag" ? h("button", { class: "btn link small danger", onclick: () => deleteLines([cl.id]) }, "Delete line") : null),
          lineDetail(cl)) : null));
    }
    /* line by line: one box, a numbered row per written line, each typed in directly */
    const cl2 = p.lines.find(l => l.id === sel), bd2 = cl2 && BADGE[cl2.status];
    return h("div", { class: "lines blockmode" }, viewSeg,
      h("div", { class: "led" }, p.lines.filter(l => l.role !== "margin").concat(p.lines.filter(l => l.role === "margin")).map((l, k, all) => { const bd = BADGE[l.status], sec = starts[l.id];
        return [l.role === "margin" && (k === 0 || all[k - 1].role !== "margin") ? h("div", { class: "ledhead", "data-k": "mgh" }, "Marginal notes") : null,
          sec ? h("button", { class: "secchip l" + sec.level, "data-k": "s" + sec.id, title: "Select this section and show its pages", onclick: () => { sel = l.id; toIndex(sec); } },
            h("span", { class: "lv" }, "§".repeat(sec.level)), h("span", { class: "tt" }, sec.title), sec.locked ? h("span", { class: "lk" }, "locked") : null) : null,
          h("div", { class: "lr" + (bd ? " st-" + l.status : "") + (l.id === sel ? " sel" : "") + (lineSel.has(l.id) ? " pick" : "") + (l.role === "heading" ? " hd" : "") + (l.role === "margin" ? " mg" : ""), "data-k": "r" + l.id, onclick: e => { if (e.target === e.currentTarget || e.target.classList.contains("no")) { if (e.ctrlKey || e.metaKey || e.shiftKey) { pickLine(l, e); return; } const t = e.currentTarget.querySelector(".tx"); if (t) t.focus(); } } },
            h("span", { class: "no" }, lineNo(l)), h("span", Object.assign({ class: "tx" + (l.indent ? " in" + l.indent : ""), "aria-label": `Line ${lineNo(l)}` }, typed(l)), l.text),
            bd ? h("span", { class: "pill " + bd[1] }, bd[0]) : null)]; })),
      pickBar || (cl2 && (cl2.status !== "ok")) && h("div", { class: "tray" },
        h("div", { class: "row", style: "gap:8px" }, h("span", { class: "caps" }, `Line ${lineNo(cl2)}`), bd2 ? h("span", { class: "pill " + bd2[1] }, bd2[0]) : null),
        lineDetail(cl2)));
  }

  function draw() {
    if (!alive()) return;                                  // another screen is open now
    const keep = {};
    for (const c of ["scanwrap", "lines", "plist"]) { const e = root.querySelector("." + c); if (e) keep[c] = [e.scrollTop, e.scrollLeft]; }
    hidePop();
    wall = hideScan;                                         // the pages fill the scan's room when it is folded
    pw = Math.max(MINPW, Math.min(maxPw(), pw)); cols = wall ? Math.max(3, wallN || 6) : colsFor(pw);
    const p = page(), ready = p.state === "ready", left = ready ? flagsOn(p).length : 0;
    if (sel != null && !p.lines.some(l => l.id === sel)) sel = null;      // no line is selected until the user picks one
    const total = sum.flags;
    const side = textTab(p, ready);
    if (isNaN(n) || !p) return;
    const box = region && region.box;
    const o = doc.options;
    const marking = !!((drag && drag.on) || region || poly || maskSel != null || nodeDrag);      // an area is being drawn or adjusted on the scan
    const maskLayer = p => {
      const masks = p.masks || [];
      if (maskSel != null && !masks[maskSel]) { maskSel = null; editPts = null; }
      const shape = (m, k) => k === maskSel && editPts ? editPts : maskPts(m), str = pts => pts.map(q => q.join(",")).join(" ");
      return [
        svgEl("svg", { class: "masksvg", viewBox: "0 0 1000 1000", preserveAspectRatio: "none" },
          masks.map((m, k) => svgEl("polygon", { class: "mpoly" + (m.by === "auto" ? " auto" : "") + (k === maskSel ? " sel" : ""), "data-k": "p" + k, points: str(shape(m, k)),
            onpointerdown: e => { if (poly || e.button !== 0) return; e.stopPropagation(); if (maskSel !== k) selectMask(k); } })),
          poly && poly.pts.length ? svgEl("polyline", { class: "mdraft", points: str(poly.pts.concat(poly.cur ? [poly.cur] : [])) }) : null),
        masks.map((m, k) => { const pts = shape(m, k), xs = pts.map(q => q[0]), ys = pts.map(q => q[1]), x0 = Math.min(...xs), y0 = Math.min(...ys), x1 = Math.max(...xs), y1 = Math.max(...ys);
          return h("div", { class: "maskbox" + (m.by === "auto" ? " auto" : ""), "data-k": "m" + k, style: `left:${x0 / 10}%;top:${y0 / 10}%;width:${(x1 - x0) / 10}%;height:${(y1 - y0) / 10}%` },
            h("span", { class: "mlabel", title: maskName(m) }, x1 - x0 < 160 ? "Mask" : (m.by === "auto" ? "Masked · facing page" : "Masked")),
            h("button", { class: "mx", "aria-label": "Remove this mask", title: "Remove this mask", onclick: e => { e.stopPropagation(); maskSel = null; editPts = null; setMasks(p.masks.filter((_x, j) => j !== k)); },
                          onpointerdown: e => e.stopPropagation() }, "×")); }),
        maskSel != null && editPts ? editPts.map((q, i) => { const r = editPts[(i + 1) % editPts.length];
          return h("button", { class: "mmid", "data-k": "h" + i, "aria-label": "Drag to make a new corner here", title: "Drag to make a new corner", style: `left:${(q[0] + r[0]) / 20}%;top:${(q[1] + r[1]) / 20}%`, onpointerdown: e => midDown(e, i) }); }) : null,
        maskSel != null && editPts ? editPts.map((q, i) => h("button", { class: "mnode" + (nodeDrag && nodeDrag.i === i ? " on" : ""), "data-k": "n" + i, "aria-label": `Corner ${i + 1}: drag to move, double-click to remove`, title: "Drag to move · double-click to remove",
          style: `left:${q[0] / 10}%;top:${q[1] / 10}%`, onpointerdown: e => nodeDown(e, i), ondblclick: e => { e.stopPropagation(); removeNode(i); } })) : null,
        poly ? poly.pts.map((q, i) => h("span", { class: "mnode draft" + (i === 0 && poly.pts.length >= 3 ? " close" : ""), "data-k": "d" + i, style: `left:${q[0] / 10}%;top:${q[1] / 10}%` })) : null,
        guide && (nodeDrag || poly) && guide.x != null ? h("i", { class: "mguide v", style: `left:${guide.x / 10}%` }) : null,
        guide && (nodeDrag || poly) && guide.y != null ? h("i", { class: "mguide h", style: `top:${guide.y / 10}%` }) : null];
    };
    titleNews();
    const coverMenuBox = coverMenu ? h("div", { class: "covermenu" },
      h("button", { class: "btn small", onclick: () => { picking = true; coverMenu = false; draw(); } }, "Pick a page…"),
      h("button", { class: "btn small", onclick: () => coverPicker.click() }, "Upload a picture…"),
      doc.cover && (doc.cover.custom || doc.cover.page > 1) ? h("button", { class: "btn small", onclick: () => coverPage(1) }, "Use the first page") : null,
      h("button", { class: "btn link small", onclick: () => { coverMenu = false; draw(); } }, "Close")) : null;
    const deleteRow = () => 
          confirmDelete ? h("div", { class: "row" }, h("button", { class: "btn danger", onclick: async () => { try { await api("DELETE", `/api/docs/${id}`); nav("#/library"); } catch (e) { toast(e.message); } } }, "Delete document"),
              h("button", { class: "btn", onclick: () => { confirmDelete = false; draw(); } }, "Cancel"))
            : h("div", {}, h("button", { class: "btn link danger", onclick: () => { confirmDelete = true; draw(); } }, "Delete this document…"));
    const pv = pageView();
    const isDoc = t => t === "config" || t === "keywords";
    const shownTab = tab;
    const openPanel = k => { if (hideText) { hideText = false; S.hideText = false; fitW = 0; } setTab(shownTab === k ? "text" : k); };
    const ctlBtn = (k, label, icon, tip) => h("button", { class: "btn ctl tile" + (shownTab === k ? " on" : ""), "aria-pressed": String(shownTab === k), "data-ctl": k, title: tip, "aria-label": tip.split(":")[0], onclick: () => openPanel(k) }, svg(icon, 18), h("span", {}, label));
    const busyPage = p.state === "reading" || p.state === "checking";
    const many = [...selPages].sort((x, y) => x - y);
    const paneTitle = { text: "Transcription", config: "Transcription controls", keywords: "Keyword and entity extraction", ask: "Ask the model" }[shownTab];
    const sugg = ready ? p.lines.filter(l => l.status === "flag" && l.suggest).length : 0;
    const twNow = Math.max(300, Math.min(maxTw(), tw));
    const side2 = shownTab === "config" ? h("div", { class: "lines doctab cfgpanel" },
        h("div", { class: "scard" }, h("div", { class: "again inpanel" }, [...againTab().childNodes])),
        h("div", { class: "scard" + (keysOpen ? "" : " shut") },
          h("button", { class: "schd tog", "aria-expanded": String(keysOpen), onclick: () => { keysOpen = !keysOpen; S.keysOpen = keysOpen; draw(); } },
            h("span", { class: "chev" }, keysOpen ? "▾" : "▸"), h("b", {}, "Keyboard shortcuts")),
          keysOpen ? h("div", { class: "keylist" }, SHORTCUTS.map(([title, rows]) => [h("div", { class: "caps" }, title), rows.map(([k, what]) => h("div", { class: "krow" }, h("kbd", {}, k), h("span", {}, what)))])) : null))
      : (shownTab === "keywords" ? keywordsRow() : (shownTab === "ask" ? askPanel() : side));
    const fresh = doc.pages.filter(q => q.state === "new").map(q => q.n);
    const working = mine() && engine.state === "working";
    if (working && engine.page) lastNow = `${engine.step === "check" ? "Checking" : "Transcribing"} page ${engine.page} of ${sum.pages}`;
    if (sum.active === 0) lastNow = "";
    const nowText = sum.active === 0 ? "" : (doc.paused ? `Paused at ${sum.ready} of ${sum.pages}`
      : (working && engine.page ? lastNow
        // (a pause to cool, and the model starting again after it, are told by the model widget; here the place in
        //  the document stays as it was. Only a model that is not there at all is said here.)
        : (engine.state === "nomodel" ? "Waiting for the model" : (lastNow || `${sum.ready} of ${sum.pages} pages done`))));
    mount(
      h("div", { class: "toolbar tb2" }, h("a", { class: "back", href: "#/library" }, svg(ICON.back), "Library"),
        h("div", { class: "coverbox" },
          h("button", { class: "cover mini", title: "Change the cover", "aria-label": "Change the document's cover picture", onclick: () => { coverMenu = !coverMenu; picking = false; draw(); } },
            h("img", { src: coverUrl(doc), alt: "", draggable: "false" })),
          coverMenuBox, coverPicker),
        h("div", { class: "title" }, renaming
          ? h("input", { id: "rename", type: "text", value: doc.name, "aria-label": "Document name", style: "max-width:420px;min-height:32px",
              onkeydown: e => { e.stopPropagation(); if (e.key === "Enter") e.target.blur(); if (e.key === "Escape") { renaming = false; draw(); } },
              onblur: async e => { renaming = false; const v = e.target.value.trim(); e.target.id = ""; if (v && v !== doc.name) await patch({ name: v }); draw(); } })
          : h("h1", {}, doc.name),
          h("div", { class: "sub" }, `Page ${n} of ${doc.pages.length} · `,
            h("button", { class: "btn link small", onclick: () => { renaming = true; draw(); const i = document.getElementById("rename"); i.focus(); i.select(); } }, "Rename"), " · ",
            sum.ready ? h("button", { class: "btn link small", disabled: running("title"), title: "The model reads the transcription and proposes a title for the document", onclick: () => startJob({ kind: "title" }) },
              running("title") ? "Finding a title…" : "Suggest a title") : null)),
        /* the model and its queue, always there; then the page's actions and the panels; Export at the end */
        modelQueue(engine, draw,
          sum.active > 0 ? { text: nowText, eta: !doc.paused && sum.eta != null ? fmtDur(steady("sum:" + id, sum.eta)) + " left" : (doc.paused ? "document paused" : ""), pct: mainPct(), n: sum.queue }
            : aiBusy() ? { text: (engine && engine.message) || "The model is working", eta: "", pct: 0, n: sum.queue, tone: "ai" }
            : sum.queue ? { text: `${plural(sum.queue, "request")} in line`, eta: "", pct: 0, n: sum.queue }
            : sum.errors && !sum.ready ? { text: "Could not be transcribed", eta: "", pct: 0, n: 0, tone: "err" } : null,
          { on: follow, can: sum.active > 0 || aiBusy(), set: v => (sum.active > 0 ? setFollow(v, true) : followAi(v)),
            tip: follow ? "Following the model: the screen keeps to what it is working on. Click, or press F, to stay where you are." : "Not following. Click, or press F, to see what the model is working on as it works." }),
        sum.active > 0 ? h("button", { class: "btn tile docpause", title: doc.paused ? "Let this document's pages go on" : "Hold this document's pages; the rest of the queue goes on", onclick: async () => { await patch({ paused: !doc.paused }); draw(); } },
          svg(doc.paused ? "M5 3.2v9.6l8-4.8z" : "M5 3v10M11 3v10", 16), h("span", {}, doc.paused ? "Resume doc" : "Pause doc")) : null,
        h("div", { class: "ctls" },
          !many.length && fresh.length > 1 && page().state === "new"
            ? [h("button", { class: "btn tbtn go", title: "Transcribe and check every page that has not been started. It becomes one entry in the queue.", onclick: () => rereadPages(fresh) },
                 h("span", { class: "tico" }, svg("M3.5 1.5h6l3 3v10h-9zM9.5 1.5v3h3M5.5 8h5M5.5 10.5h5M5.5 13h3", 20)),
                 h("span", { class: "tl2" }, h("b", {}, fresh.length === doc.pages.length ? `Transcribe all ${fresh.length} pages` : `Transcribe the ${fresh.length} pages not started`), h("span", { class: "eta" }, about("reread", fresh.length).replace(/^\s*·\s*/, "")))),
               h("button", { class: "btn tile", title: "Transcribe only the page that is open, to see how it comes out", onclick: reread }, svg("M3.5 1.5h6l3 3v10h-9zM9.5 1.5v3h3", 18), h("span", {}, `Only p. ${n}`))]
            : h("button", { class: "btn tbtn" + (busyPage && !many.length ? " busy" : ""), title: many.length > 1 ? `Transcribe the ${many.length} selected pages again, from the start, ahead of the pages waiting their turn` : "Transcribe and check this page now, from the start, ahead of the pages waiting their turn",
                          onclick: () => many.length ? rereadPages(many) : reread() },
              h("span", { class: "tico" }, svg("M3.5 1.5h6l3 3v10h-9zM9.5 1.5v3h3M5.5 8h5M5.5 10.5h5M5.5 13h3", 20)),
              h("span", { class: "tl2" }, h("b", {}, many.length > 1 ? `Transcribe ${many.length} pages` : `Transcribe page ${many.length ? many[0] : n}`), h("span", { class: "eta" }, about("reread", many.length || 1).replace(/^\s*·\s*/, "")))),
          ctlBtn("config", "Controls", "M13.5 2.5c-4.2 0-7.6 2.2-8 6.6l-.4 1.8 1.8-.4c4.4-.4 6.6-3.800 6.600-8zM2.500 13.500l7.500-7.500M7.500 10.500l2.500-.500M5.500 8.500l.500-2.500", "Transcription controls: notes to the model for the document and the page, transcribing a part or all of a page again, excluded areas, columns and the automatic review"),
          ctlBtn("keywords", "Keywords", "M2.5 8.5v-6h6l5 5-6 6zM5.5 5.5h.01", "Keyword and entity extraction: build a list of keywords and entities from the text, and tag the pages with it"),
          ctlBtn("ask", "Ask", "M2.5 3.5h11v7h-6l-3 2.5v-2.5h-2z", "Ask the model: have the language model read the transcription to answer a question. Slow, and every search is kept"),
          h("a", { class: "btn tile exp", href: `#/export/${id}`, title: "Export this document" }, svg("M8 2v8M5 7l3 3 3-3M3 13h10", 18), h("span", {}, "Export")))),
      queueBox(id),
      h("div", { class: "body" + (hideScan ? " noscan" : "") + (hideText ? " notext" : "") + (marks ? "" : " nomarks") },
        navColumn(),
        h("div", { class: "pane scan" },
          foldBtn("atl", "Hide the scan, to give the pages its room", () => setFold("scan", true), "›"),
          hideText ? foldBtn("atr", "Show the transcription", () => setFold("text", false), "‹") : null,
          h("div", { class: "panehead" }, 
            h("button", { class: "btn small" + (overlay ? " dark" : ""), style: "min-height:28px;margin-right:4px;padding:0 9px;white-space:nowrap;flex:none", "aria-pressed": String(overlay), title: "Draw the transcription over the written lines, where it can be typed in directly (T)",
                          onclick: () => { overlay = !overlay; draw(); } }, "Overlay transcription"),
            h("span", { class: "turngrp" },
              h("button", { class: "iconbtn", "aria-label": "Turn the page a quarter to the left", title: "Turn the page a quarter to the left", onclick: () => turnPage(90) }, svg("M4.5 6.5H9a3.5 3.5 0 0 1 0 7H7M4.5 6.5 7 4M4.5 6.5 7 9", 15)),
              h("button", { class: "iconbtn", "aria-label": "Turn the page a quarter to the right", title: "Turn the page a quarter to the right", onclick: () => turnPage(270) }, svg("M11.5 6.5H7a3.5 3.5 0 0 0 0 7h2M11.5 6.5 9 4M11.5 6.5 9 9", 15))),
            h("button", { class: "iconbtn bare" + (bare ? " on" : ""), "aria-pressed": String(bare), "aria-label": bare ? "Show what is drawn over the scan" : "Hide everything drawn over the scan",
                          title: bare ? "The scan alone is shown. Click to show what is drawn over it again: lines, excluded areas, figures, columns." : "Hide everything drawn over the scan (lines, excluded areas, figures, columns) and see the picture alone",
                          onclick: () => { bare = !bare; S.scanBare = bare; draw(); } },
              svg(bare ? "M2 2l12 12M6.5 4.3A6.6 6.6 0 0 1 8 4.1c3.4 0 5.6 3.9 5.6 3.9a10 10 0 0 1-1.7 2.1M9.9 10.9A6 6 0 0 1 8 11.9C4.6 11.9 2.4 8 2.4 8a10 10 0 0 1 2.4-2.7" : "M2.4 8S4.6 4.1 8 4.1 13.6 8 13.6 8 11.4 11.9 8 11.9 2.4 8 2.4 8zM8 6.3a1.7 1.7 0 1 0 0 3.4 1.7 1.7 0 0 0 0-3.4z", 15)),
            h("button", { class: "btn small ph icb" + (focusArm ? " dark" : ""), "aria-pressed": String(focusArm), disabled: p.state !== "ready", title: focusArm ? "Drag a box on the scan round the part to transcribe again. Click to cancel." : "Transcribe one part of the page again: press this, then drag a box round it on the scan",
                          onclick: armFocus }, svg(ICO_FOCUS, 14), swapLabel(focusArm ? "Drag a box…" : "Focus area", focusArm ? "Focus area" : "Drag a box…")),
            h("button", { class: "btn small ph icb" + (poly ? " dark" : ""), "aria-pressed": String(!!poly), title: "Exclude an area from the transcription: draw it corner by corner, and it is painted over before the page is transcribed", onclick: () => { focusArm = false; poly ? endPoly(false) : startPoly(); } }, svg(ICO_EXCL, 14), poly ? "Cancel area" : "Exclude area"),
            h("span", { class: "zoomgrp" },
            h("button", { class: "iconbtn", "aria-label": "Zoom out", disabled: zoom !== "fit" && zoom <= 25, onclick: () => setZoom(-25) }, "−"),
            h("button", { class: "btn small" + (zoom === "fit" ? " dark" : ""), style: "min-width:52px;min-height:28px;padding:0 8px", "aria-pressed": String(zoom === "fit"),
                          title: zoom === "fit" ? "The whole page fits the height of this pane" : "Fit the whole page in this pane", onclick: () => setZoom("fit") }, zoom === "fit" ? "Fit" : zoom + "%"),
            h("button", { class: "iconbtn", "aria-label": "Zoom in", disabled: zoom !== "fit" && zoom >= 300, onclick: () => setZoom(25) }, "+"))),
          h("div", { class: "scanwrap", onwheel: zoomWheel }, h("div", { class: "sheet" + (bare && !poly && !region ? " bare" : "") + (poly ? " drawing" : "") + (overlay ? " ov" : "") + (["reading", "checking"].includes(p.state) || (p.state === "waiting" && p.urgent) || (region && region.busy) ? " orbit" : ""), style: zoom === "fit" ? (fitW ? `width:${fitW}px` : "width:60%") : `width:${zoom}%`, onpointerdown: onDown,
                                                      ondblclick: () => { if (poly) endPoly(true); },
                                                      onclickcapture: e => { if (poly || Date.now() - dragged < 350) { e.stopPropagation(); e.preventDefault(); } } },
            h("img", { src: img(id, n), alt: `Scan of page ${n}`, draggable: "false" }),
            (p.columns || []).slice(1).map((c, k) => h("i", { class: "coldiv", "data-k": "c" + k, title: `Transcribed as ${p.columns.length} columns, left to right`, style: `left:${c[0] / 10}%` })),
            maskLayer(p),
            marking ? null : figLayer(p),
            h("div", { class: "selbox" + (region && region.busy ? " busy" : ""), hidden: !box,
                       style: box ? `left:${box.x0 / 10}%;top:${box.y0 / 10}%;width:${(box.x1 - box.x0) / 10}%;height:${(box.y1 - box.y0) / 10}%` : "" },
              box && !region.busy ? h("button", { class: "mx", "aria-label": "Remove this box", title: "Remove this box (Esc)",
                onpointerdown: e => e.stopPropagation(), onclick: e => { e.stopPropagation(); region = null; noteDraft = null; draw(); } }, "×") : null),
            (() => { const ls = ready && textSel.length > 1 ? p.lines.filter(l => textSel.includes(l.id) && l.top != null) : [];
              if (ls.length < 2 || marking) return null;
              const x0 = Math.min(...ls.map(l => l.left != null ? l.left : 15)), x1 = Math.max(...ls.map(l => l.right != null ? l.right : 985)), y0 = Math.min(...ls.map(l => l.top)), y1 = Math.max(...ls.map(l => l.bottom));
              return h("div", { class: "multisel", style: `left:${x0 / 10 - 0.8}%;top:${y0 / 10 - 0.3}%;width:${(x1 - x0) / 10 + 1.6}%;height:${(y1 - y0) / 10 + 0.6}%` }); })(),
            ready ? (() => {
              // a line whose sides are not known is drawn as wide as the page's writing (the lines that are known), not the picture
              const known = p.lines.filter(l => l.top != null && l.left != null && l.right != null && !l.fig);
              const tx0 = known.length ? Math.min(...known.map(l => l.left)) : 60, tx1 = known.length ? Math.max(...known.map(l => l.right)) : 940;
              const figs = (p.figures || []).filter(f => !f.removed);
              // ... and one that is only roughly placed and falls on a picture is not drawn at all: the words in a picture
              // (a map's names, a cover's lettering) lie anywhere, and their guide lines were a clutter across it
              const onFig = l => l.fig || (l.box_ok === false && figs.some(f => { const cy = (l.top + l.bottom) / 2, a0 = l.left != null ? l.left : tx0, a1 = l.right != null ? l.right : tx1;
                return (f.whole || (cy >= f.y0 && cy <= f.y1 && a0 < f.x1 && a1 > f.x0)); }));
              return p.lines.filter(l => l.top != null && !(onFig(l) && l.id !== sel)).map(l => {
              const x0 = Math.max(0, (l.left != null ? l.left : tx0) / 10 - 0.6), x1 = Math.min(100, (l.right != null ? l.right : tx1) / 10 + 0.6);
              return h(overlay ? "div" : "button", { class: "band" + (l.status === "flag" ? " flag" : "") + (l.id === sel && textSel.length < 2 && !marking ? " sel" : "") + "" + (l.role === "margin" ? " mg" : ""), "data-k": l.id,
                            "aria-label": overlay ? null : `Line ${lineNo(l)}: ${l.text}`, 
                            style: `top:${l.top / 10}%;height:${Math.max(1.2, (l.bottom - l.top) / 10)}%;left:${x0}%;width:${x1 - x0}%`, onclick: () => select(l.id, "scan") },
                overlay ? h("span", { class: "over" }, h("span", Object.assign({ class: "ot", "aria-label": `Line ${lineNo(l)}`, onpointerdown: e => e.stopPropagation(), onclick: e => e.stopPropagation() }, typed(l, true)), l.text)) : null); }); })() : null)),
          poly ? h("div", { class: "scansay" }, h("span", { class: "grow" }, poly.pts.length ? `${plural(poly.pts.length, "corner")} placed. ${poly.pts.length >= 3 ? "Click the first corner, double-click or press Enter to close." : "Keep clicking to place corners."}` : "Excluding an area: click on the scan to place its corners. They snap to the edges."),
              h("button", { class: "btn small primary", disabled: poly.pts.length < 3, onclick: () => endPoly(true) }, "Finish"), h("button", { class: "btn small", onclick: () => endPoly(false) }, "Cancel"))
            : (foldSay[n] ? h("div", { class: "scansay" }, h("span", { class: "grow" }, foldSay[n]),
                (p.masks || []).length && p.state === "ready" ? h("button", { class: "btn small", onclick: reread }, "Transcribe again") : null,
                h("button", { class: "btn link small", onclick: () => { delete foldSay[n]; draw(); } }, "Dismiss")) : null),
          /* what was done to the picture before it was transcribed: turned upright, or taken as a picture page */
          p.reg && (p.reg.turn && p.reg.by !== "you" || p.reg.picture) && !regSeen[n] ? h("div", { class: "scansay regsay" },
            h("span", { class: "grow" }, [p.reg.turn && p.reg.by !== "you" ? `Turned upright before transcribing (it came ${({ 90: "turned to the right", 180: "upside down", 270: "turned to the left" })[p.reg.turn]}${p.reg.how === "pages around" ? "; settled by the pages around it" : p.reg.how === "model" ? "; as the model saw it" : ""}).` : null,
              p.reg.picture ? " Taken as a picture rather than a page of writing: no fold or columns are looked for." : null].filter(Boolean).join(" ")),
            h("button", { class: "btn link small", onclick: () => { regSeen[n] = true; draw(); } }, "OK")) : null,
          ready && p.lines.length && !p.boxes ? h("div", { class: "hint", style: "padding:6px 16px;background:var(--bar);border-top:1px solid var(--line2)" },
            "The lines of this page could not be located on the scan, so they are not highlighted.") : null),
        hideText ? null : h("div", { class: "psplit tsplit", role: "separator", "aria-orientation": "vertical", "aria-label": "Drag to make the transcription wider or narrower", title: "Drag to make the transcription wider or narrower", onpointerdown: e => sizeDown(e, "text") }, h("span", {})),
        h("div", { class: "pane text", style: `flex:0 0 ${twNow}px;max-width:none` },
          h("div", { class: "panehead" }, h("div", { class: "caps grow", style: "white-space:nowrap;overflow:hidden;text-overflow:ellipsis" }, paneTitle),
            shownTab !== "text" ? h("button", { class: "btn small", "data-closepanel": "1", onclick: () => setTab("text") }, "Close") : null),
          foldBtn("atl", "Hide the transcription", () => setFold("text", true), "›"),
          side2)),
      h("div", { class: "foot" },
        h("div", { class: "msg" }, h("span", { class: "revcount" }, !ready && !sum.flags ? "" : [
            ready ? (left ? h("b", { class: "amb" }, `${plural(left, "line")} to review on this page`) : (sum.flags ? "Nothing to review on this page" : null)) : null,
            ready && sum.flags && sum.flags !== left ? " · " : null,
            sum.flags && sum.flags !== left ? `${plural(sum.flags, "line")} in the document` : null]),
          /* the bookmark of the open page: here, where there is always room for its name */
          (() => { const many = bmPages().length > 1 ? bmPages().length : 0, bp = bmPage();
            return bp.bookmark
              ? h("span", { class: "bmk" }, svg("M4 2.5h8v11.5l-4-3-4 3z", 13),
                  bmEdit ? [h("input", { id: "bmname", type: "text", value: bp.bookmark, maxlength: 60, "aria-label": many ? `Name of the bookmark of the ${many} selected pages` : "Name of this page's bookmark", autocomplete: "off", role: "combobox", "aria-controls": "bmsug",
                      oninput: e => { bmPick = 0; bmSuggest(e.target); }, onkeydown: bmKey,
                      onblur: e => { if (!bmEdit) return; bmEdit = false; const v = e.target.value.trim(); if (v && v !== bp.bookmark) setBookmark(n, true, v); else draw(); } }),
                    h("div", { id: "bmsug", class: "bmsug", role: "listbox", "aria-label": "Bookmarks there are", hidden: true })]
                    : h("button", { class: "btn link small", title: (many ? `Rename: the name goes on all ${many} selected pages. ` : "Rename this bookmark. ") + "Find it again with #" + slug(bp.bookmark) + " in the search", onclick: () => { bmEdit = true; draw(); bmFocus(); } }, bp.bookmark),
                  many && !bmEdit ? h("button", { class: "btn link small", title: `Put this bookmark on all ${many} selected pages`, onclick: () => setBookmark(n, true, bp.bookmark) }, `→ ${many} pages`) : null,
                  h("button", { class: "bmx", "aria-label": many ? `Take the bookmark off the ${many} selected pages` : "Take the bookmark off this page", title: many ? `Take the bookmark off the ${many} selected pages (B)` : "Take the bookmark off (B)", onclick: () => { bmEdit = false; setBookmark(n, false); } }, "×"))
              : h("button", { class: "btn small bmadd", title: (many ? `Bookmark the ${many} selected pages (B).` : "Bookmark this page (B).") + " Name it, and find it again with # in the search",
                  onclick: async () => { await setBookmark(n, true); bmEdit = true; draw(); bmFocus(); } }, svg("M4 2.5h8v11.5l-4-3-4 3z", 13), many ? ` Bookmark ${many} pages` : " Bookmark"); })()),
        h("span", { class: "split" },
          h("button", { class: "btn opt first", disabled: !undone.length, "aria-label": "Undo", title: "Undo the last change (Ctrl+Z)", onclick: () => step(-1) }, svg("M6 3.5 2.5 7 6 10.5M3 7h6.5a3.5 3.5 0 0 1 0 7H7", 15)),
          h("button", { class: "btn opt", disabled: !redone.length, "aria-label": "Redo", title: "Redo (Ctrl+Y)", onclick: () => step(1) }, svg("M10 3.5 13.5 7 10 10.5M13 7H6.5a3.5 3.5 0 0 0 0 7H9", 15))),
        h("button", { class: "btn", disabled: !total, title: "Go to the next line waiting for review (N)", onclick: nextFlag }, "Next flag"),
        ready && tab === "text" ? h("button", { class: "btn", title: "Check this page against its scan again, without transcribing it again. Lines you have decided or typed are kept.", onclick: () => recheckPages([n]) }, "Review again", h("span", { class: "eta" }, about("recheck", 1))) : null,
        ready && tab === "text" ? h("button", { class: "btn", disabled: !sugg, title: "Accept every suggestion on this page. Lines flagged without a suggestion are left for you.", onclick: () => acceptAll(false) }, sugg ? `Accept all ${sugg} suggestions`.replace("all 1 suggestions", "the 1 suggestion") : "Accept all suggestions") : null,
        ready && tab === "text" && sugg ? h("button", { class: "btn", title: "Turn down every suggestion on this page: what was first transcribed stands.", onclick: () => acceptAll(true) }, sugg === 1 ? "Reject it" : `Reject all ${sugg}`) : null,
        ready ? (p.checked ? h("button", { class: "btn", onclick: () => setChecked(false) }, "Checked ✓")
          : h("button", { class: "btn go", onclick: () => setChecked(true) }, "Mark page checked")) : null));
    for (const c of Object.keys(keep)) { const e = root.querySelector("." + c); if (e) { e.scrollTop = keep[c][0]; e.scrollLeft = keep[c][1]; } }
    if (firstDraw) { firstDraw = false; const cur = root.querySelector('.prow[aria-current="true"]'); if (cur) cur.scrollIntoView({ block: "center" }); }
    markRail();
    if (wall) { const was = wallN; if (wallCols() !== was) { draw(); return; } }      // the wall now has its real width: lay it out for that
    fitSheet();
    setTimeout(() => { if (alive()) fitSheet(); }, 220);   // again once a column has finished changing width
    syncStruct();
    flowSync();
    markSearch();
    routeGuide(shownTab);
    showDrag();
    if (overlay) fitOverlay();
  }
  /* A settings panel opens far from the button that opens it. When one is opened, a coloured border runs round the
     button, then draws in to a line that leaves the button, follows the bottom of the title row and runs across the
     top of the panel. The line stays while the panel is open. */
  let guideFor = null;
  function routeGuide(k) {
    let g = document.getElementById("routeguide");
    const NS = "http://www.w3.org/2000/svg";
    const btn = (k === "config" || k === "keywords" || k === "ask") && !hideText ? root.querySelector(`[data-ctl="${k}"]`) : null, pane = root.querySelector(".pane.text"), bar = root.querySelector(".toolbar");
    if (!btn || !pane || !bar) { if (g) g.remove(); guideFor = null; return; }
    if (!g) { g = document.createElementNS(NS, "svg"); g.id = "routeguide"; for (let i = 0; i < 7; i++) g.append(document.createElementNS(NS, "path")); document.body.append(g); }
    const [left, right, tail, hook, drop, cl, cr] = g.children;
    [left, right, cl, cr].forEach(p => p.setAttribute("class", "thin"));      // a button's own border is thin; the line between the two is thick
    const close = pane.querySelector("[data-closepanel]");
    const pr = pane.getBoundingClientRect(), y = Math.round(bar.getBoundingClientRect().bottom) - 1, dropLen = 16;
    // a path along the middle of a button's border, in two halves from the middle of its top edge to the middle of its bottom edge
    const outline = el => { const q = el.getBoundingClientRect(), bw = parseFloat(getComputedStyle(el).borderTopWidth) || 1, rad = Math.max(0, (parseFloat(getComputedStyle(el).borderTopLeftRadius) || 0) - bw / 2);
      const x0 = q.left + bw / 2, x1 = q.right - bw / 2, y0 = q.top + bw / 2, y1 = q.bottom - bw / 2, cx = (x0 + x1) / 2;
      const cy = (y0 + y1) / 2;
      return { cx, cy, top: q.top, bottom: q.bottom, right: q.right,
        // the same border in two halves from the middle of its right side round to the middle of its left side
        u: `M${x1} ${cy} V${y0 + rad} A${rad} ${rad} 0 0 0 ${x1 - rad} ${y0} H${x0 + rad} A${rad} ${rad} 0 0 0 ${x0} ${y0 + rad} V${cy}`,
        d: `M${x1} ${cy} V${y1 - rad} A${rad} ${rad} 0 0 1 ${x1 - rad} ${y1} H${x0 + rad} A${rad} ${rad} 0 0 1 ${x0} ${y1 - rad} V${cy}`,
        l: `M${cx} ${y0} H${x0 + rad} A${rad} ${rad} 0 0 0 ${x0} ${y0 + rad} V${y1 - rad} A${rad} ${rad} 0 0 0 ${x0 + rad} ${y1} H${cx}`,
        r: `M${cx} ${y0} H${x1 - rad} A${rad} ${rad} 0 0 1 ${x1} ${y0 + rad} V${y1 - rad} A${rad} ${rad} 0 0 1 ${x1 - rad} ${y1} H${cx}` }; };
    const ob = outline(btn), cb = close ? outline(close) : null, pl = Math.round(pr.left) + 1, pR = Math.round(pr.right) - 1;
    left.setAttribute("d", ob.l); right.setAttribute("d", ob.r);
    // from the button the line goes to the bottom of the row, along to the panel, across its top and a little way down each
    // side; while it is drawn, the right side carries on down to the height of the button that closes the panel, turns in to
    // it from its right, and runs round it; that last piece is then taken away, and the button stands free
    tail.setAttribute("d", `M${ob.cx} ${ob.bottom} V${y} H${pl} H${pR} V${y + dropLen}`);
    hook.setAttribute("d", `M${pl} ${y} V${y + dropLen}`);
    drop.setAttribute("d", cb ? `M${pR} ${y + dropLen} V${Math.max(y + dropLen, cb.cy)} H${cb.right}` : "M0 0");
    cl.setAttribute("d", cb ? cb.u : "M0 0"); cr.setAttribute("d", cb ? cb.d : "M0 0");
    const H = left.getTotalLength(), T = tail.getTotalLength(), C = cb ? cl.getTotalLength() : 1, D = cb ? drop.getTotalLength() : 1;
    const rest = (p, shown) => { p.style.strokeDasharray = "none"; p.style.strokeDashoffset = "0"; p.style.opacity = shown ? "1" : "0"; };
    // the opening button's border is its own once it is pressed (the same thin blue line), so the drawn one is seen only while it runs
    rest(left, false); rest(right, false); rest(tail, true); rest(hook, true); rest(drop, false); rest(cl, !!cb); rest(cr, !!cb);      // (the piece to the closing button is only seen while it is drawn and taken away)
    if (guideFor !== k && tail.animate && !(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches)) {
      const t = { duration: 520, easing: "ease-out" };
      // 1: round the opening button, thin (0 to 30%); 2: the thick line to the panel and across it (30 to 70%);
      // 3: down to the closing button and round it, thin again (70 to 100%)
      for (const p of [left, right]) p.animate([{ strokeDasharray: `0 ${H + 4}`, opacity: 1 }, { strokeDasharray: `${H} ${H + 4}`, opacity: 1, offset: 0.3 }, { strokeDasharray: `${H} ${H + 4}`, opacity: 1, offset: 0.98 }, { strokeDasharray: `${H} ${H + 4}`, opacity: 0 }], t);
      tail.animate([{ strokeDasharray: `0 ${T + 4}`, opacity: 0 }, { strokeDasharray: `0 ${T + 4}`, opacity: 0, offset: 0.29 }, { strokeDasharray: `1 ${T + 4}`, opacity: 1, offset: 0.3 }, { strokeDasharray: `${T} ${T + 4}`, opacity: 1, offset: 0.7 }, { strokeDasharray: `${T} ${T + 4}`, opacity: 1 }], t);
      hook.animate([{ opacity: 0 }, { opacity: 0, offset: 0.55 }, { opacity: 1, offset: 0.65 }, { opacity: 1 }], t);
      if (cb) {
        // 4: the piece that led from the panel's edge to the closing button is taken away again, from the edge towards the
        // button (right to left), so that the button stands free with its own border (to 760 ms)
        const f = 520 / 760;
        drop.animate([{ strokeDasharray: `0 ${D + 4}`, strokeDashoffset: 0, opacity: 0 }, { strokeDasharray: `0 ${D + 4}`, strokeDashoffset: 0, opacity: 0, offset: 0.69 * f }, { strokeDasharray: `1 ${D + 4}`, strokeDashoffset: 0, opacity: 1, offset: 0.7 * f },
                      { strokeDasharray: `${D} ${D + 4}`, strokeDashoffset: 0, opacity: 1, offset: 0.78 * f }, { strokeDasharray: `${D} ${D + 4}`, strokeDashoffset: 0, opacity: 1, offset: f, easing: "ease-in-out" },
                      { strokeDasharray: `${D} ${D + 4}`, strokeDashoffset: -D, opacity: 1 }], { duration: 760, easing: "linear" });
        for (const p of [cl, cr]) p.animate([{ strokeDasharray: `0 ${C + 4}`, opacity: 0 }, { strokeDasharray: `0 ${C + 4}`, opacity: 0, offset: 0.77 }, { strokeDasharray: `1 ${C + 4}`, opacity: 1, offset: 0.78 }, { strokeDasharray: `${C} ${C + 4}`, opacity: 1 }], t);
      }
    }
    guideFor = k;
  }
  function fitOverlay() {
    /* size each line of overlaid text so it spans the written line it belongs to */
    const fit = () => root.querySelectorAll(".band .over").forEach(el => {
      const band = el.parentElement, bw = band.clientWidth, bh = band.clientHeight;
      if (!bw || !bh) return;
      el.style.fontSize = "";
      const fs = parseFloat(getComputedStyle(el).fontSize) || 13, w = el.firstElementChild.getBoundingClientRect().width || 1;
      el.style.fontSize = Math.max(8, Math.min(fs * (bw - 4) / w, bh * 1.05, 40)) + "px";
    });
    const pic = root.querySelector(".sheet img");
    if (pic && !pic.complete) pic.addEventListener("load", fit, { once: true }); else fit();
  }

  const onKey = e => {
    if (undoKey(e)) return;
    if ((e.metaKey || e.ctrlKey) && !e.altKey && (e.key === "a" || e.key === "A") && !["INPUT", "TEXTAREA", "SELECT"].includes(e.target.tagName || "") && !e.target.isContentEditable) {
      e.preventDefault();                                    // every page the list shows (with a filter on: the ones that pass it); again lets them all go
      const ns = pageView().shown.map(q => q.n), all = ns.length && ns.length === selPages.size && ns.every(k => selPages.has(k));
      selPages = all ? new Set() : new Set(ns); anchor = ns[0] || null; draw(); return;
    }
    if (poly && !["INPUT", "TEXTAREA", "SELECT"].includes(e.target.tagName || "")) {
      if (e.key === "Enter") { e.preventDefault(); endPoly(true); return; }
      if (e.key === "Escape") { e.preventDefault(); endPoly(false); return; }
      if (e.key === "Backspace") { e.preventDefault(); poly.pts.pop(); poly.cur = null; draw(); return; }
    }
    if (lineSel.size && !e.target.isContentEditable && !["INPUT", "TEXTAREA", "SELECT"].includes(e.target.tagName || "")) {
      if (e.key === "Delete" || e.key === "Backspace") { e.preventDefault(); deleteLines([...lineSel]); return; }
      if (e.key === "Escape") { lineSel = new Set(); draw(); return; }
    }
    const inField = ["INPUT", "TEXTAREA", "SELECT"].includes(e.target.tagName || "") || e.target.isContentEditable;
    if (maskSel != null && e.key === "Escape") { maskSel = null; editPts = null; draw(); return; }
    if (maskSel != null && !inField && (e.key === "Delete" || e.key === "Backspace")) {       // the chosen mask is removed
      e.preventDefault(); const k = maskSel; maskSel = null; editPts = null; setMasks((page().masks || []).filter((_x, j) => j !== k)); return; }
    if (region && !region.busy && !inField && e.key === "Escape") { e.preventDefault(); region = null; noteDraft = null; draw(); return; }   // the box drawn on the scan
    if (e.metaKey || e.ctrlKey || e.altKey || ["INPUT", "TEXTAREA", "SELECT"].includes((e.target.tagName || "")) || e.target.isContentEditable) return;
    // pages: left and right arrows (or Page Up / Page Down), Home and End, in every tab
    const N = doc.pages.length, to = { ArrowRight: n + 1, PageDown: n + 1, ArrowLeft: n - 1, PageUp: n - 1, Home: 1, End: N }[e.key];
    if (to != null) { e.preventDefault(); if (to >= 1 && to <= N && to !== n) { goPage(to); const row = root.querySelector('.prow[aria-current="true"]'); if (row) row.scrollIntoView({ block: "nearest" }); } return; }
    if (e.key === "t" || e.key === "T") { e.preventDefault(); overlay = !overlay; draw(); return; }      // the text over the scan, on and off
    if ((e.key === "f" || e.key === "F") && sum.active > 0) { e.preventDefault(); setFollow(!follow, true); return; }
    if ((e.key === "f" || e.key === "F") && aiBusy()) { e.preventDefault(); followAi(!follow); return; }   // keep up with the model, or stay here
    if (e.key === "b" || e.key === "B") { e.preventDefault(); setBookmark(n, !bmPage().bookmark); return; }                // bookmark this page, or take it off
    if (e.key === "n" || e.key === "N") { e.preventDefault(); nextFlag(); return; }                     // on to the next line waiting for review
    if (tab !== "text") return;
    const p = page();
    if (!p || p.state !== "ready" || !p.lines.length) return;
    const i = p.lines.findIndex(l => l.id === sel), l = p.lines[i];
    if (e.key === "ArrowDown" && i < p.lines.length - 1) { e.preventDefault(); select(p.lines[i + 1].id, "key"); reveal("both"); }
    else if (e.key === "ArrowUp" && i > 0) { e.preventDefault(); select(p.lines[i - 1].id, "key"); reveal("both"); }
    else if (l && (e.key === "a" || e.key === "A") && l.status === "flag" && l.suggest) act(l.id, { action: "accept" });
    else if (l && (e.key === "k" || e.key === "K") && l.status === "flag") act(l.id, { action: "keep" });
    else if (l && (e.key === "e" || e.key === "E")) { e.preventDefault(); editing = l.id; draw(); focusEdit(); }
    else if (e.key === "n" || e.key === "N") nextFlag();
  };
  document.addEventListener("keydown", onKey);
  let caretT = 0;
  const onSelChange = () => { cancelAnimationFrame(caretT); caretT = requestAnimationFrame(() => { if (alive()) flowCaret(); }); };
  document.addEventListener("selectionchange", onSelChange);
  window.addEventListener("pointermove", onMove); window.addEventListener("pointerup", onUp); window.addEventListener("pointercancel", onUp);
  let stillT = null;
  const onStir = () => { root.classList.add("stirring"); clearTimeout(stillT); stillT = setTimeout(() => root.classList.remove("stirring"), 1500); };
  window.addEventListener("mousemove", onStir);
  window.addEventListener("mousemove", onRailMove);
  const onResize = () => { if (!sizing && !drag && !dragSel) draw(); else fitSheet(); };      // the panes are sized from the window
  window.addEventListener("pointermove", selMove); window.addEventListener("pointerup", selUp); window.addEventListener("pointercancel", selUp);
  window.addEventListener("pointermove", sizeMove); window.addEventListener("pointerup", sizeUp); window.addEventListener("pointercancel", sizeUp);
  const ticker = setInterval(() => { const b = root.querySelector(".tbar > span"); if (b && doc) b.style.width = mainPct().toFixed(2) + "%"; }, 250);
  window.addEventListener("resize", onResize);
  function followNow() {
        const on = k => !!doc.jobs && !!doc.jobs[k] && doc.jobs[k].state === "working";
        const busyNow = { keywords: on("vocab") || on("types") || on("tag"), ask: on("search"), index: doc.outline.state === "working" };
        let drawn = false;
        if (followPref) {
          if (busyNow.index && !wasBusy.index && !stOpen) railShow = true;
          for (const k of ["keywords", "ask"]) if (busyNow[k] && !wasBusy[k] && tab !== k) {
            if (hideText) { hideText = false; S.hideText = false; fitW = 0; }
            if (k === "ask") { askView = "chat"; askChat = doc.jobs.search.chat || null; askEnter = true; }
            setTab(k); drawn = true; }
        }
        wasBusy = busyNow;
        if (!drawn) draw();
        const lt = root.querySelector(".livepage .livetext"); if (lt) lt.scrollTop = lt.scrollHeight;
        const rd = [...readingNow()], key = rd.length ? rd[0] + "-" + rd[rd.length - 1] + ":" + ((doc.outline.reading || {}).id || "") : "";
        // the pages being read, in the page list (the page open stays open): where the reading begins is brought to the top,
        // under the titles that stay there, so that as much of what is read as fits is in view. Done again for the next two
        // updates, because the list is laid out anew as results come in.
        if (key !== rdSeen) { rdSeen = key; rdTries = 3; }
        if (followPref && rd.length && rdTries > 0) { rdTries--; jumpTo(rd[0], null, true); }
        /* ... and, while summaries are written, the section they go under, in the index and in its editor. This is done at
           every change, not only when the model moves on: each summary added above pushes the place further down. */
        const sec = followPref && doc.outline.state === "working" && doc.outline.reading && doc.outline.reading.id;
        if (sec) {
          const toc = root.querySelector(".rail .toc"), it = toc ? toc.querySelector(`button[data-sec="${sec}"]`) : null;
          if (it) { const nx = it.nextElementSibling, held = nx && getComputedStyle(it).position === "sticky" && getComputedStyle(nx).position !== "sticky";      // (a title held at the top reports where it is held, not where it belongs)
            const top = (held ? nx.offsetTop - it.offsetHeight : it.offsetTop) - toc.offsetTop, want = Math.max(0, top - toc.clientHeight / 3); if (Math.abs(toc.scrollTop - want) > 12) toc.scrollTop = want; }
          const ta = document.getElementById("sttext"), x = sections().find(q => q.id === sec);
          if (ta && x && !stDirty) { const key = `@ ${x.page}.${lineNoOf(x.page, x.line)}`, rows = ta.value.split("\n"), at = rows.findIndex(r => r.trimStart().startsWith("#".repeat(x.level) + " ") && r.trimEnd().endsWith(key));
            if (at >= 0) { const lh = parseFloat(getComputedStyle(ta).lineHeight) || 26, want = Math.max(0, 6 + at * lh - ta.clientHeight / 3); if (Math.abs(ta.scrollTop - want) > 4) { ta.scrollTop = want; ta.scrollLeft = 0; syncStruct(); } } }
        }
  }
  const timer = setInterval(async () => {
    const busy = ["queued", "working"].includes(doc.outline.state);
    const ae = document.activeElement;
    // (the chat bar keeps the focus after a question is sent: the answer's progress must still be shown; so must the
    // index's while its editor has the focus: what is typed there is held apart from the document, and is not touched)
    const typing = ae && ae.id !== "askq" && !(ae.closest && ae.closest(".rail") && !renaming) && ((["INPUT", "SELECT", "TEXTAREA"].includes(ae.tagName) && ae.type !== "checkbox") || ae.isContentEditable);
    const jobsOn = Object.values(doc.jobs || {}).some(j => j.state === "queued" || j.state === "working");
    if (editing != null || typing || drag || poly || nodeDrag || noteDrag || dragSel || sizing || renaming || (region && region.busy) || !(sum.active > 0 || page().state !== "ready" || busy || jobsOn || groupRun)) return;
    const sig = () => JSON.stringify([doc.pages.map(q => [q.state, q.lines.length]), doc.outline.state, doc.outline.sections.length, (doc.outline.live || []).length, doc.outline.paused, doc.outline.part, doc.outline.sub, doc.outline.reading, engine && engine.state, engine && engine.message, engine && engine.live, doc.jobs, doc.vocab, doc.pages.map(q => [q.tags, q.masks, q.img || 0, q.figures]), doc.options, doc.name, doc.cover, sum.ready, sum.flags, doc.paused]);
    try { const before = sig(); await load();
      if (!(sum.active > 0) && follow !== followPref) follow = followPref;      // the run is over: back to the document's setting for the next one
      if (follow && engine && engine.doc === id && engine.page && engine.page !== n && engine.state === "working") { byModel = true; goPage(engine.page); byModel = false; return; }
      if (sig() !== before) {
        // while the index is being written, a list that stands at its end follows the new lines; one scrolled up is left where it is
        const atEnd = [...(outlineLive() && !doc.outline.scenes ? root.querySelectorAll("#sttext, .rail .toc, .rail .railin") : []),
                       ...(doc.jobs && doc.jobs.search && doc.jobs.search.state === "working" ? root.querySelectorAll(".askpanel .chat") : [])].filter(e => e.scrollHeight - e.scrollTop - e.clientHeight < 30);
        /* Following the model through its other work too (the document's Follow setting): the panel where the
           results appear is opened when such work starts (once: closed by hand, it stays closed), and the lists
           are brought to what the model is reading whenever that moves on. */
        followNow();
        atEnd.forEach(e => { if (e.isConnected) e.scrollTop = e.scrollHeight; }); if (atEnd.length) syncStruct();
      } } catch (e) { /* next tick */ }
  }, 800);
  alive.cleanup = () => { const rg = document.getElementById("routeguide"); if (rg) rg.remove(); if (window.CSS && CSS.highlights) CSS.highlights.delete("search"); clearInterval(timer); document.removeEventListener("keydown", onKey); document.removeEventListener("selectionchange", onSelChange); hidePop(); window.removeEventListener("resize", onResize); clearInterval(ticker); window.removeEventListener("mousemove", onStir); window.removeEventListener("mousemove", onRailMove); clearTimeout(stillT); root.classList.remove("stirring");
    window.removeEventListener("pointermove", selMove); window.removeEventListener("pointerup", selUp); window.removeEventListener("pointercancel", selUp);
    window.removeEventListener("pointermove", sizeMove); window.removeEventListener("pointerup", sizeUp); window.removeEventListener("pointercancel", sizeUp); document.body.classList.remove("sizing");
    window.removeEventListener("pointermove", onMove); window.removeEventListener("pointerup", onUp); window.removeEventListener("pointercancel", onUp); };
  await load();
  // ---- where to land. Still being read: a few pages across, following the model, the text as running text.
  // Finished: where this document was left, or its first page, with the whole structure listed.
  let saved = null;
  try { followPref = localStorage.getItem("traslado.follow." + id) !== "0"; } catch (e) { /* no storage here */ }
  follow = followPref;
  try { saved = JSON.parse(localStorage.getItem("traslado.view." + id) || "null"); } catch (e) { /* no storage here */ }
  if (sum.active > 0 && !doc.paused && pageArg == null) {
    pw = Math.max(pw, 372); blockText = true;      // about three pages across
    const q = mine() && engine.page ? engine.page : (doc.pages.find(x => x.state !== "ready" && x.state !== "error") || { n: 1 }).n;
    n = q;
  } else if (pageArg == null && saved && saved.n) n = Math.max(1, Math.min(doc.pages.length, saved.n));
  else if (pageArg == null) n = (doc.pages.find(x => x.lines.length) || { n: 1 }).n;      // a finished document opens on its first page with text
  draw();
  reveal("both");
}

// ---------------------------------------------------------------------------------------------- export
async function viewExport(id, fmtArg) {
  const alive = guard();
  const st = { fmt: fmtArg === "traslado" ? "traslado" : "docx", layout: "reflow", mark: true, images: false, plain: false, page: 1, prev: null, busy: false, saved: "", layer: false,
               figs: S.expFigs || "inline", figKind: S.expFigKind || "zip", index: S.expIndex !== false,
               toc: S.expToc !== false, tocLevels: new Set(Array.isArray(S.expTocLevels) ? S.expTocLevels : [1, 2, 3]) };
  // the table of contents asked for: the levels of sections it lists (none when it is left out)
  const tocAsk = () => st.toc ? [1, 2, 3].filter(l => st.tocLevels.has(l)) : [];
  const tocRows = () => { const pv = st.prev, want = tocAsk(); return pv && want.length && !["pdf", "traslado", "figs"].includes(st.fmt) ? (pv.contents || []).filter(r => want.includes(r.level)).map(r => ({ ...r, depth: want.indexOf(r.level) })) : []; };
  function setToc(patch) { Object.assign(st, patch); S.expToc = st.toc; S.expTocLevels = [...st.tocLevels]; st.saved = ""; draw();
    const sc = scroller(), t = sc && sc.querySelector("#pvtoc"); if (sc) sc.scrollTo({ top: t ? Math.max(0, sc.scrollTop + t.getBoundingClientRect().top - sc.getBoundingClientRect().top - headH() - 14) : 0, behavior: "smooth" }); }
  const FORMATS = [["docx", "Word", ".docx, editable"], ["pdf", "Searchable PDF", "The scan with the text behind it"], ["md", "Markdown", ".md, plain and portable"], ["txt", "Plain text", ".txt"],
                   ["traslado", "Traslado file", "Scans, text and history, for another Traslado user"],
                   ["figs", "Figures", "The pictures found on the pages, with their captions"]];
  const figFmt = () => st.figKind === "grid" ? "figgrid" : "figzip";      // the figures: a file each (the usual), or all on one sheet
  async function load() { st.prev = await api("GET", `/api/docs/${id}/preview?layout=${st.layout}&page=${st.page}&plain=${st.plain ? 1 : 0}&all=1&figs=${st.figs}`); }
  async function set(patch) { Object.assign(st, patch); st.saved = ""; try { await load(); } catch (e) { toast(e.message); } draw(); toPage(st.page); }
  /* The preview is the whole document in one scrolling column, a marked break before each page. The number at
     the top follows the scrolling, and typing one there (or Previous / Next) scrolls to that page. */
  const scroller = () => root.querySelector(".prev"), headH = () => { const r = root.querySelector(".prev > .row"); return r ? r.offsetHeight : 0; };
  function toPage(n, smooth) {
    const sc = scroller(), pv = st.prev;
    if (!sc || !pv) return;
    n = Math.max(1, Math.min(pv.pages, Math.round(Number(n)) || 1));
    const m = sc.querySelector(`.pbreak[data-n="${n}"]`);
    if (!m) return;
    st.page = n;
    const top = n === 1 ? 0 : m.getBoundingClientRect().top - sc.getBoundingClientRect().top + sc.scrollTop - headH() - 6;
    st.aim = n; clearTimeout(st.aimT); st.aimT = setTimeout(() => { st.aim = 0; }, smooth ? 700 : 120);
    sc.scrollTo({ top, behavior: smooth ? "smooth" : "auto" });
    showPage();
  }
  function showPage() {
    const pv = st.prev, box = root.querySelector("#pjump"), back = root.querySelector(".toolbar a.back");
    if (box && document.activeElement !== box && box.value !== String(st.page)) box.value = String(st.page);
    if (back) back.setAttribute("href", `#/review/${id}/${st.page}`);
    const [a, b] = [root.querySelector("#pprev"), root.querySelector("#pnext")];
    if (a) a.disabled = st.page <= 1;
    if (b) b.disabled = st.page >= pv.pages;
  }
  function onScroll() {
    const sc = scroller();
    if (!sc || st.aim) return;                              // on its way to a chosen page: that page stays the one shown
    const line = sc.getBoundingClientRect().top + headH() + 40;
    let n = 1;
    for (const m of sc.querySelectorAll(".pbreak")) { if (m.getBoundingClientRect().top <= line) n = +m.dataset.n; else break; }
    if (sc.scrollTop + sc.clientHeight >= sc.scrollHeight - 2) n = Math.max(n, +(sc.querySelector(".pbreak:last-of-type") || { dataset: { n } }).dataset.n);
    if (n !== st.page) { st.page = n; showPage(); }
  }
  async function run() {
    st.busy = true; st.saved = ""; draw();
    try {
      const r = await api("POST", `/api/docs/${id}/export`, { format: st.fmt === "figs" ? figFmt() : st.fmt, layout: st.layout, mark: st.mark, images: st.images, plain: st.plain, figs: st.figs, index: st.index, toc: tocAsk() });
      if (r instanceof Response) {
        const blob = await r.blob(), cd = r.headers.get("content-disposition") || "";
        const m = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(cd);
        const a = h("a", { href: URL.createObjectURL(blob), download: m ? decodeURIComponent(m[1]) : `${st.prev.name}.${st.fmt}` });
        document.body.append(a); a.click(); a.remove();
        st.saved = "Downloaded.";
      } else if (r.saved) st.saved = r.saved;
    } catch (e) { toast(e.message); }
    st.busy = false; draw();
  }
  function part(pt) { return [pt.glue, st.mark && pt.unreviewed ? h("mark", {}, pt.text) : pt.text]; }
  const figSrc = (n, fid, small) => `/api/docs/${id}/pages/${n}/figures/${fid}.jpg?t=${encodeURIComponent(T)}${small ? "&small=1" : ""}`;
  function body() {
    const pv = st.prev, pdf = st.fmt === "pdf", out = [];
    if (st.fmt === "figs") {
      // the pictures themselves, as they will be written out
      if (!pv.figures.length) return [h("p", { class: "hint" }, "No pictures have been found in this document. In the review, “Find the pictures” (Whole document) looks for them on every transcribed page.")];
      return [h("div", { class: "figgrid" + (st.figKind === "grid" ? " sheet" : "") }, pv.figures.map(f => h("figure", { "data-k": f.id },
        h("img", { src: figSrc(f.page, f.id, true), alt: f.caption || `Figure ${f.num}`, loading: "lazy" }),
        h("figcaption", {}, h("div", {}, h("b", {}, `Figure ${f.num}`), ` · page ${f.page}`), h("div", {}, f.caption || h("i", {}, "No caption")),
          st.figKind !== "grid" ? h("small", {}, `figure-${String(f.num).padStart(3, "0")}-p${f.page}….jpg · caption ${({ page: "printed on the page", model: "written by the model", you: "written by you" })[f.from] || "none"}`) : null))))];
    }
    const toc = tocRows();
    if (toc.length) { out.push(h("h3", { class: "sec l1", id: "pvtoc" }, "Contents"), h("p", { class: "pfref" }, "The numbers are pages of the original document."));
      toc.forEach((r, i) => out.push(h("div", { class: "ixrow tocrow d" + r.depth, "data-k": "toc" + i, style: `margin-left:${r.depth * 22}px` }, h("div", { class: "ixl" }, r.depth ? h("span", {}, r.title) : h("b", {}, r.title), h("span", { class: "dots" }), h("span", { class: "pg" }, r.page))))); }
    for (const sh of pv.sheets || []) {
      out.push(h("div", { class: "pbreak", "data-n": sh.n, role: "separator", "aria-label": `Page ${sh.n} begins` }, h("span", {}, `Page ${sh.n}`)));
      if (pdf) out.push(h("div", { class: "pframe", style: sh.w && sh.h ? `aspect-ratio:${sh.w}/${sh.h}` : "" },
        h("img", { class: "pscan", src: img(id, sh.n), alt: `Scan of page ${sh.n}`, loading: "lazy" }),
        st.layer ? textLayer(sh) : null));
      else if (!sh.blocks.length) out.push(h("p", { class: "hint" }, "No text on this page."));
      else out.push(sheet(sh.blocks));
    }
    const indexToo = () => { if (pdf || st.fmt === "traslado" || !st.index || !(pv.index || []).length) return;
      out.push(h("h3", { class: "sec l1" }, "Index"), h("p", { class: "pfref" }, "The numbers are pages of this document."));
      pv.index.forEach(g => { out.push(h("div", { class: "ixhead" }, g.type));
        g.rows.forEach(r => out.push(h("div", { class: "ixrow" }, h("div", { class: "ixl" }, h("b", {}, r.term), h("span", { class: "dots" }), h("span", { class: "pg" }, r.pages)), r.about ? h("div", { class: "ixa" }, r.about) : null))); }); };
    if (!pdf && st.fmt !== "traslado" && st.figs === "appendix" && pv.figures.length) {
      out.push(h("h3", { class: "sec l1" }, "Figures"));
      pv.figures.forEach(f => out.push(h("figure", { class: "pfig" }, h("img", { src: figSrc(f.page, f.id, true), alt: f.caption || `Figure ${f.num}`, loading: "lazy" }),
        h("figcaption", {}, h("b", {}, `Figure ${f.num}. `), f.caption ? h("i", {}, f.caption) : null, ` (page ${f.page})`))));
    }
    indexToo();
    return out;
  }
  function textLayer(sh) {
    /* the PDF's hidden text, made visible: each line where the export puts it, stretched to the same width, over a
       tint of the box it fills. Where it does not sit on its written line, the PDF's text does not either. */
    const H = sh.w && sh.h ? 1000 * sh.h / sh.w : 1414;
    return svgEl("svg", { class: "tlayer", viewBox: `0 0 1000 ${H.toFixed(1)}`, preserveAspectRatio: "none", "aria-label": `Text layer of page ${sh.n}` },
      (sh.layer || []).map(ln => {
        const t = H * ln.t / 1000, b = H * ln.b / 1000, size = Math.max(4, (b - t) * 0.8);
        return svgEl("g", { class: ln.placed ? "" : "unplaced" },
          svgEl("rect", { x: ln.l, y: t, width: Math.max(1, ln.r - ln.l), height: Math.max(1, b - t) }),
          svgEl("text", { x: ln.l, y: t + (b - t) * 0.8, "font-size": size.toFixed(1), textLength: Math.max(1, ln.r - ln.l).toFixed(1), lengthAdjust: "spacingAndGlyphs" }, ln.text));
      }));
  }
  function sheet(bl) {
    const out = [];
    let list = null;
    for (const b of bl) {
      if (b.type === "item") { if (!list) { list = h("ul", {}); out.push(list); } list.append(h("li", {}, b.parts.map(part))); continue; }
      list = null;
      if (b.type === "note") { out.push(h("p", { class: "fnp" }, h("sup", {}, b.n), " ", b.parts.map(part))); continue; }
      if (b.type === "figure") { out.push(h("figure", { class: "pfig" }, h("img", { src: figSrc(b.page, b.fig.id, true), alt: b.caption || `Figure ${b.num}`, loading: "lazy" }),
        h("figcaption", {}, h("b", {}, `Figure ${b.num}. `), b.caption ? h("i", {}, b.caption) : null))); continue; }
      if (b.type === "figref") { out.push(h("p", { class: "pfref" }, `[Figure ${b.num}, see the appendix]`)); continue; }
      out.push(b.type === "section" ? h("h3", { class: "sec l" + b.level }, b.parts.map(part)) : (b.type === "heading" ? h("h3", {}, b.parts.map(part)) : h("p", { class: b.type === "line" ? "l" : "" }, b.parts.map(part))));
    }
    return out;
  }
  function draw() {
    if (!alive()) return;                                  // another screen is open now
    const pv = st.prev, pdf = st.fmt === "pdf", share = st.fmt === "traslado", plain = st.fmt === "md" || st.fmt === "txt", pics = st.fmt === "figs";
    mount(
      h("div", { class: "toolbar" }, h("a", { class: "back", href: `#/review/${id}/${st.page}` }, svg(ICON.back), "Back to review"),
        h("div", { class: "title" }, h("h1", {}, share ? "Share " : "Export ", pv.name))),
      h("div", { class: "body wrap" },
        h("div", { class: "prev", onscroll: onScroll },
          h("div", { class: "row" }, h("div", { class: "caps" }, "Preview"),
            h("label", { class: "jump", for: "pjump" }, "Page",
              h("input", { id: "pjump", type: "number", min: 1, max: pv.pages, value: String(st.page), inputmode: "numeric",
                           onchange: e => { toPage(e.target.value, true); e.target.value = String(st.page); },
                           onkeydown: e => { if (e.key === "Enter") { e.preventDefault(); e.target.blur(); } } }),
              `of ${pv.pages}`),
            h("span", { class: "grow" }),
            h("button", { class: "btn small", id: "pprev", disabled: st.page <= 1, onclick: () => toPage(st.page - 1, true) }, "Previous page"),
            h("button", { class: "btn small", id: "pnext", disabled: st.page >= pv.pages, onclick: () => toPage(st.page + 1, true) }, "Next page")),
          share ? h("div", { class: "hint", style: "font-size:13px;color:var(--ink2);max-width:660px" }, "A Traslado file is opened in Traslado, not read as a document. This is the transcription that travels in it, with the scans and the history.") : null,
          pdf ? h("div", { class: "row", style: "gap:12px;align-items:flex-start;max-width:760px" },
            h("div", { class: "hint grow", style: "font-size:13px;color:var(--ink2)" }, "The PDF shows the scans themselves. The reviewed text sits invisibly on each written line, so the file can be searched and its text selected and copied."),
            h("button", { class: "btn small" + (st.layer ? " dark" : ""), "aria-pressed": String(st.layer), title: "Show the hidden text where the PDF puts it, to check that it sits on the written lines",
                          onclick: () => { st.layer = !st.layer; draw(); } }, st.layer ? "Hide the text layer" : "Show the text layer")) : null,
          h("div", { class: "doc" + (pdf ? " scans" : "") }, body()),
          !pdf && !share && !pics && st.mark && pv.unreviewed ? h("div", { class: "hint", style: "font-size:13px;color:var(--ink2)" }, "Highlighted text is on lines you have not reviewed yet.") : null),
        h("div", { class: "panel exp" },
          h("div", { class: "field" }, h("div", { class: "label", id: "fmt" }, "Format"),
            h("div", { class: "fmts", role: "radiogroup", "aria-labelledby": "fmt" }, FORMATS.filter(([k]) => k !== "figs" || pv.figures.length).map(([k, name, note]) =>
              h("button", { class: "opt", role: "radio", "aria-checked": String(st.fmt === k), onclick: () => set({ fmt: k }) }, h("b", {}, name), h("span", {}, note))))),
          pics ? h("div", { class: "field" }, h("div", { class: "label", id: "figk" }, `Figures (${pv.figures.length})`),
            h("div", { role: "radiogroup", "aria-labelledby": "figk", style: "display:flex;flex-direction:column;gap:8px" },
              h("button", { class: "opt", role: "radio", "aria-checked": String(st.figKind !== "grid"), onclick: () => { S.expFigKind = "zip"; set({ figKind: "zip" }); } },
                h("b", {}, "One file each"), h("span", {}, "A zip of JPEGs, one for each figure, with a list of them all. Each file carries its caption and where it comes from in its metadata.")),
              h("button", { class: "opt", role: "radio", "aria-checked": String(st.figKind === "grid"), onclick: () => { S.expFigKind = "grid"; set({ figKind: "grid" }); } },
                h("b", {}, "On one sheet"), h("span", {}, "One picture with every figure on it, each with its number, page and caption.")))) : null,
          pdf || share || pics || !pv.figures.length ? null : h("div", { class: "field" }, h("div", { class: "label", id: "pics" }, `Pictures (${pv.figures.length})`),
            h("div", { role: "radiogroup", "aria-labelledby": "pics", class: "segrow" }, [["inline", "In place"], ["appendix", "In an appendix"], ["off", "Leave out"]].map(([k, t]) =>
              h("button", { class: "opt slim", role: "radio", "aria-checked": String(st.figs === k), onclick: () => { S.expFigs = k; set({ figs: k }); } }, h("b", {}, t)))),
            h("div", { class: "hint" }, st.figs === "inline" ? "Each picture with its caption where it stands in the document." : st.figs === "appendix"
              ? "A reference where each picture stands, and the pictures with their captions at the end." : "No pictures. Their printed captions stay in the text."),
            plain && st.figs !== "off" ? h("div", { class: "hint" }, "A text file cannot hold pictures: it gets a reference with the caption. Export the pictures themselves with “Figures”.") : null),
          pdf || share || pics ? null : h("div", { class: "field" }, h("div", { class: "label", id: "lay" }, "Layout"),
            h("div", { role: "radiogroup", "aria-labelledby": "lay", style: "display:flex;flex-direction:column;gap:8px" },
              h("button", { class: "opt", role: "radio", "aria-checked": String(st.layout === "reflow"), onclick: () => set({ layout: "reflow" }) },
                h("b", {}, "Clean paragraphs"), h("span", {}, "Joins lines into paragraphs, headings and lists, under the document's section titles. The words are never changed.")),
              h("button", { class: "opt", role: "radio", "aria-checked": String(st.layout === "lines"), onclick: () => set({ layout: "lines" }) },
                h("b", {}, "Line for line"), h("span", {}, "Keeps every line break exactly as written on the page.")))),
          pdf || share || pics ? null : h("div", { class: "field", style: "gap:0" }, h("div", { class: "label" }, "Include"),
            h("label", { class: "check" }, h("input", { type: "checkbox", checked: st.mark, onchange: e => set({ mark: e.target.checked }) }),
              h("span", {}, "Mark lines that were not reviewed", plain ? h("div", { class: "hint" }, st.fmt === "md" ? "Wrapped in <mark> tags." : "Prefixed with [?].") : null)),
            st.fmt === "docx" ? h("label", { class: "check" }, h("input", { type: "checkbox", checked: st.images, onchange: e => set({ images: e.target.checked }) }),
              h("span", {}, "The original page image above each page's text")) : null,
            (pv.index || []).length ? h("label", { class: "check" }, h("input", { type: "checkbox", checked: st.index, onchange: e => { S.expIndex = e.target.checked; set({ index: e.target.checked }); } }),
              h("span", {}, "An index of the entities at the end", h("div", { class: "hint" }, `${pv.index.reduce((a, g) => a + g.rows.length, 0)} entities under their categories, each with its definition and its pages.`))) : null),
          // a table of contents from the index of sections, at the start: all levels unless one is switched off
          (pv.contents || []).length && !pdf && !share && !pics ? h("div", { class: "tocopt" },
            h("label", { class: "check" }, h("input", { type: "checkbox", id: "exptoc", checked: st.toc, onchange: e => setToc({ toc: e.target.checked }) }),
              h("span", {}, "A table of contents at the start", h("div", { class: "hint" }, "The document's index of sections, each with its page."))),
            st.toc ? h("div", { class: "toclv" }, [1, 2, 3].filter(l => pv.contents.some(r => r.level === l)).map(l => { const n = pv.contents.filter(r => r.level === l).length;
              return h("label", { class: "check mini", "data-k": "lv" + l }, h("input", { type: "checkbox", checked: st.tocLevels.has(l), onchange: e => { const v = new Set(st.tocLevels); e.target.checked ? v.add(l) : v.delete(l); setToc({ tocLevels: v }); } }),
                h("span", {}, ["Top level", "Second level", "Third level"][l - 1], h("small", {}, ` · ${n}`))); })) : null) : null,
          pv.period && !share && !pics ? h("label", { class: "check" }, h("input", { type: "checkbox", checked: st.plain, onchange: e => set({ plain: e.target.checked }) }),
            h("span", {}, "Write expanded abbreviations without brackets", h("div", { class: "hint" }, pdf ? "q[ue] is stored as que in the hidden text, so searches find it." : "q[ue] is written que."))) : null,
          share ? h("div", { class: "field", style: "gap:6px" }, h("div", { class: "label" }, "What is in it"),
            h("div", { class: "hint" }, `The ${plural(pv.pages, "scan")}, the transcription with its structure, the keyword list, the bookmarks and the history of ${plural(pv.changes, "change")}${pv.people.length ? " by " + pv.people.join(", ") : ""}.`),
            h("div", { class: "hint" }, "Another Traslado user opens it by dropping it on their library, and can review and edit it. When they send theirs back, drop it on your library: the two copies are merged, each line taking the latest decision, with every change kept under its author. Avoid both of you having a model transcribe the same page separately; only one of the two can be kept.")) : null,
          pv.unreviewed && !share && !pics ? h("div", { class: "warn" }, h("b", {}, `${plural(pv.unreviewed, "line is", "lines are")} still waiting for review`),
            h("p", {}, "You can export now. Those lines use the first transcription."), h("a", { href: `#/review/${id}/1`, style: "font-weight:600" }, "Review them first")) : null,
          h("div", { class: "stick" },
            st.saved ? h("div", { class: "good" }, st.saved === "Downloaded." ? "Downloaded." : ["Saved to ", st.saved, " ",
              S.app.native ? h("button", { class: "btn link small", onclick: () => api("POST", "/api/reveal", { path: st.saved }) }, S.app.mac ? "Show in Finder" : "Show in folder") : null]) : null,
            h("button", { class: "btn primary big", disabled: st.busy, onclick: run }, st.busy ? "Saving…" : share ? "Save a Traslado file…" : pics && st.figKind !== "grid" ? `Export ${plural(pv.figures.length, "figure")}…` : pics ? "Export the sheet of figures…" : `Export as ${FORMATS.find(f => f[0] === st.fmt)[1]}…`)))));
  }
  await load();
  draw();
}

go();