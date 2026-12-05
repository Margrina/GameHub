"use strict";
const { animate, spring } = Motion;
const $ = id => document.getElementById(id);
const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
const bouncy = (time = 0.38, bounce = 0.35) => ({ type: "spring", visualDuration: time * 0.8, bounce });
const esc = s => String(s).replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`);
const move = (el, frames, opts) => calm || !el ? Promise.resolve() : animate(el, frames, opts);
const wait = ms => new Promise(r => setTimeout(r, ms));
const leave = (el, frames, s) => Promise.race([move(el, frames, { duration: s, ease: "easeIn" }), wait(s * 1000 + 60)]);   // never blocks the next step
document.documentElement.dataset.theme = new URLSearchParams(location.search).get("theme") || "white";
if (!calm) document.documentElement.style.setProperty("--spring", String(spring(0.35, 0.45)));   // same bounce for CSS hovers

const ICON = {
  play: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 4.5v15a1 1 0 0 0 1.5.86l12.2-7.5a1 1 0 0 0 0-1.72L8.500 3.640A1 1 0 0 0 7 4.500z"/></svg>',
  install: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M11 3h2v9.200l3.600-3.600L18 10l-6 6-6-6 1.400-1.400 3.600 3.600zM5 18h14v2.200H5z"/></svg>',
  all: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 4h7v7H4zm9 0h7v7h-7zM4 13h7v7H4zm9 0h7v7h-7z"/></svg>',
  add: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M11 4h2v7h7v2h-7v7h-2v-7H4v-2h7z"/></svg>',
  fav: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 20.500 4.200 12.900a5 5 0 0 1 7.100-7.100l.7.700.7-.7a5 5 0 0 1 7.100 7.100z"/></svg>',
};
const VIEWS = [["all", "כל המשחקים", "all"], ["installed", "מותקנים", "play"], ["available", "אפשר להתקין", "add"],
               ["fav", "מועדפים", "fav"], ["downloads", "הורדות", "install"]];
const CUSTOM = { id: "custom", name: "משחקים שהוספתי", connected: true };

const LIMITS = [1, 2, 5, 10, 15, 20, 30, 40, 50, 75, 100, 0];       // MB/s, 0 = no limit

let S = { launchers: [], games: [], sig: "" }, D = {};
let view = "", query = "", sort = "recent", openUid = null;

/* bridge: the real window uses pywebview, a dev browser uses HTTP */
const inApp = new URLSearchParams(location.search).has("app");
const ready = inApp && !window.pywebview?.api?.state
  ? new Promise(r => addEventListener("pywebviewready", r, { once: true })) : Promise.resolve();
async function call(name, ...args) {
  await ready;
  if (inApp) return window.pywebview.api[name](...args);
  const r = await fetch("/api/" + name, { method: "POST", body: JSON.stringify(args) });
  if (!r.ok) throw new Error(name + " " + r.status);
  return r.json();
}

const launcher = id => id === "custom" ? CUSTOM : S.launchers.find(l => l.id === id) || { name: id };
const find = uid => S.games.find(g => g.uid === uid);
const put = (el, html) => { if (el.shown !== html) { el.shown = html; el.innerHTML = html; return true; } };
const hours = m => m < 60 ? `${m} דק'` : `${Math.round(m / 60).toLocaleString("he")} שעות`;
const gb = b => ltr(b > 1e9 ? `${(b / 2 ** 30).toFixed(1)} GB` : `${Math.round(b / 2 ** 20)} MB`);
const day = t => new Date(t * 1000).toLocaleDateString("he-IL", { day: "numeric", month: "long", year: "numeric" });
const busy = g => g.progress !== null;
const runs = g => g.installed || g.source === "custom";

/* pictures: each has a list of addresses, the next is tried when one fails */
const picture = (list, eager) => list.length
  ? `<img alt="" decoding="async" ${eager ? "" : 'loading="lazy"'} src="${esc(list[0])}" data-next="${esc(JSON.stringify(list.slice(1)))}">` : "";
document.addEventListener("error", e => {
  const img = e.target;
  if (img.tagName !== "IMG" || !img.dataset.next) return;
  const next = JSON.parse(img.dataset.next);
  if (!next.length) return img.remove();
  img.dataset.next = JSON.stringify(next.slice(1));
  img.src = next[0];
}, true);

function matches(g, v) {
  if (v === "all") return !g.via;                       // a Ubisoft game owned on Steam shows once
  if (v === "installed") return g.installed && !g.via;
  if (v === "available") return !g.installed && !g.via;
  if (v === "fav") return g.fav;
  return g.source === v;
}
const ORDER = {
  recent: (a, b) => b.last - a.last || b.installed - a.installed,
  title: () => 0,
  minutes: (a, b) => b.minutes - a.minutes,
  size: (a, b) => b.size - a.size,
};

function status(g) {
  if (!busy(g)) return launcher(g.source).name;
  if (D[g.via || g.uid]?.state === "paused") return "מושהה";
  return g.progress >= 100 ? "מתקין" : g.progress ? `מוריד ${Math.floor(g.progress)}%` : "מכין את ההורדה";
}
function card(g) {
  const t = esc(g.title), act = runs(g) ? "play" : "install";
  return `<article class="card ${g.installed ? "" : "off"}" data-uid="${esc(g.uid)}"><button class="cover" data-open aria-label="פרטים על ${t}">
    <span class="fallback">${t}</span>${picture(g.covers)}${busy(g) ? '<span class="progress"><i></i></span>' : ""}</button>
    <div class="meta"><div><div class="name" title="${t}">${t}</div><div class="sub">${esc(launcher(g.source).name)}</div></div>
    <button class="go ${act}" data-act="${act}" aria-label="${act === "play" ? "הפעלת" : "התקנת"} ${t}" title="${act === "play" ? "הפעלה" : "התקנה"}">${ICON[act]}</button></div></article>`;
}

/* ---- side rail */
function drawRail() {
  const n = v => v === "downloads" ? Object.keys(D).length : S.games.filter(g => matches(g, v)).length;
  const item = (id, name, icon) => `<button class="item" data-view="${id}">${icon}<span>${esc(name)}</span><span class="n">${n(id)}</span></button>`;
  put($("views"), VIEWS.map(([id, name, ic]) => item(id, name, ICON[ic])).join(""));
  const on = S.launchers.filter(l => l.connected);
  if (n("custom")) on.push(CUSTOM);
  put($("sources"), on.map(l => item(l.id, l.name, BRAND[l.id])).join(""));
  document.querySelector("nav h2").hidden = !on.length;
  mark();
}
function mark() {
  document.querySelectorAll(".item").forEach(i => i.setAttribute("aria-current", i.dataset.view === view));
  const el = document.querySelector(`.item[data-view="${view}"]`), m = $("marker");
  if (!el) { m.style.opacity = 0; return; }
  const y = el.getBoundingClientRect().top - $("nav").getBoundingClientRect().top + $("nav").scrollTop;
  const first = m.style.opacity !== "1";
  m.style.opacity = 1;
  if (m.y !== y) animate(m, { y }, first || calm ? { duration: 0 } : bouncy(0.32, 0.35));
  m.y = y;
}

/* ---- library: cards keep their place in memory, so they glide to a new position instead of being redrawn */
const nodes = new Map();
function node(g) {
  const html = card(g), old = nodes.get(g.uid);
  if (old?.html === html) return old.el;
  const t = document.createElement("template");
  t.innerHTML = html;
  const el = t.content.firstElementChild, art = String(g.covers), img = el.querySelector("img");
  const ready = old?.art === art && old.el.querySelector("img");
  if (ready && img) img.replaceWith(ready);             // the picture is already loaded, keep it
  nodes.set(g.uid, { html, art, el });
  return el;
}
function drawGrid(list, lively) {
  const grid = $("grid"), next = list.map(node), now = [...grid.children];
  if (next.length === now.length && next.every((el, i) => el === now[i])) return;
  const H = innerHeight, was = new Map();
  if (lively) for (const el of now.slice(0, 400)) {
    const r = el.getBoundingClientRect();
    if (r.top > H) break;
    if (r.bottom > 0) was.set(el.dataset.uid, r);
  }
  grid.replaceChildren(...next);
  if (!lively || calm) return;
  const seen = [];
  for (const el of next) {
    const r = el.getBoundingClientRect();
    if (r.top > H) break;
    if (r.bottom > 0) seen.push([el, r]);
  }
  let i = 0;
  for (const [el, r] of seen) {
    const a = was.get(el.dataset.uid);
    if (a) move(el, { x: [a.left - r.left, 0], y: [a.top - r.top, 0], scale: 1, opacity: 1 }, bouncy(0.42, 0.28));
    else move(el, { opacity: [0, 1], scale: [0.72, 1], x: 0, y: [24, 0] }, { ...bouncy(0.4, 0.42), delay: Math.min(i++ * 0.018, 0.3) });
  }
}
function drawResume() {
  const g = view === "all" && !query && S.games.filter(x => x.installed && x.last && x.hero.length && !x.tool).sort(ORDER.recent)[0];
  const fresh = put($("resume"), g ? `<div class="resume" data-uid="${esc(g.uid)}">${picture(g.hero, true)}
    <div class="plate"><div><strong>${esc(g.title)}</strong><p>שוחק לאחרונה ב-${day(g.last)}</p></div>
    <button class="btn primary" data-act="play">${ICON.play}להמשיך לשחק</button></div></div>` : "");
  if (fresh && g) move($("resume").querySelector(".plate"), { y: [50, 0], opacity: [0, 1] }, { ...bouncy(0.45, 0.4), delay: 0.08 });
}
function drawLibrary(lively) {
  const list = S.games.filter(g => matches(g, view) && (!query || g.title.toLowerCase().includes(query))).sort(ORDER[sort]);
  const before = lively && [...$("grid").children].length;
  $("title").textContent = (VIEWS.find(v => v[0] === view) || [0, launcher(view).name])[1];
  $("count").textContent = list.length === 1 ? "משחק אחד" : `${list.length} משחקים`;
  $("empty").hidden = list.length > 0;
  $("empty").textContent = query ? "לא נמצא משחק בשם הזה." : view === "fav"
    ? "עוד אין מועדפים. פותחים משחק ולוחצים על ״הוספה למועדפים״." : "אין כאן משחקים כרגע. אם הרגע התחברת, הרשימה תופיע בעוד רגע.";
  drawResume();
  drawGrid(list, lively || before);
  paint();
}

/* ---- downloads */
const left = eta => {
  const [sec = 0, min = 0, hour = 0] = eta.split(":").map(Number).reverse();
  return hour ? `נשארו ${hour}:${String(min).padStart(2, "0")} שעות` : min ? `נשארו ${min}:${String(sec).padStart(2, "0")} דקות` : `נשארו ${sec} שניות`;
};
function job(uid) {
  const g = find(uid), c = !g && launcher(uid.slice(7)), t = esc(g ? g.title : c.name), here = g && D[uid].here;
  const el = document.createElement("article");
  el.className = "job";
  el.dataset.uid = uid;
  el.innerHTML = `${here ? `<button class="hit" data-speed aria-expanded="false" aria-label="מהירות ההורדה של ${t}"></button>` : ""}
    <div class="cover">${g ? picture(g.covers, true) : BRAND[c.id]}</div>
    <div class="what"><div class="name">${t}</div><div class="sub"></div></div>
    ${here ? '<span class="ctl"><button class="btn" data-pause></button><button class="btn" data-cancel>ביטול</button></span>' : g ? '<button class="btn" data-steam>ניהול ב-Steam</button>' : ""}
    <div class="line"><strong class="pct"></strong><canvas data-wave="${esc(uid)}" aria-hidden="true"></canvas></div>
    ${here ? `<div class="share"><span>חלק מהמהירות</span>${seg("weight", ["מעט", "שווה", "הרבה"])}</div>` : ""}
    ${here ? `<div class="speed"><div><div class="plot"><canvas data-graph="${esc(uid)}" role="img" aria-label="גרף מהירות בדקה האחרונה"></canvas>
      <div class="tip" hidden><span><i class="key net"></i><b></b> הורדה</span><span><i class="key disk"></i><b></b> כתיבה לדיסק</span></div></div>
      <dl class="facts"><div><dt><i class="key net"></i>הורדה</dt><dd data-f="net"></dd></div><div><dt><i class="key disk"></i>כתיבה לדיסק</dt><dd data-f="disk"></dd></div>
      <div><dt>שיא</dt><dd data-f="peak"></dd></div><div><dt>ירדו עד עכשיו</dt><dd data-f="got"></dd></div></dl></div></div>` : ""}`;
  return el;
}
function drawDownloads() {
  const box = $("jobs"), ids = Object.keys(D).filter(u => find(u) || u.startsWith("client:"));
  for (const el of [...box.children]) {
    if (ids.includes(el.dataset.uid) || el.gone) continue;
    el.gone = true;
    leave(el, { opacity: 0, scale: 0.9, y: -20 }, 0.16).then(() => el.remove());
  }
  for (const uid of ids) if (![...box.children].some(el => el.dataset.uid === uid && !el.gone)) {
    const el = job(uid);
    box.append(el);
    move(el, { opacity: [0, 1], scale: [0.88, 1], y: [40, 0] }, bouncy(0.4, 0.42));
  }
  box.classList.toggle("many", ids.filter(u => D[u].here && D[u].state !== "paused").length > 1);
  $("limitChip").textContent = `מהירות מרבית: ${limitName(S.prefs?.limit)}`;
  $("idle").hidden = ids.length > 0;
  if (S.disk) put($("space"), `<span>${gb(S.disk.free)} פנויים להורדות</span><i><b style="transform:scaleX(${(1 - S.disk.free / S.disk.total).toFixed(3)})"></b></i>`);
  const row = (title, list) => list.length ? `<h2>${title}</h2><div class="grid">${list.map(card).join("")}</div>` : "";
  put($("more"), row("ירדו דרך GameHub", S.games.filter(g => g.own && !busy(g)).sort((x, y) => y.at - x.at).slice(0, 6))
    + row("אפשר להוריד עכשיו", S.games.filter(g => g.direct && !g.installed && !g.via && !g.tool && !D[g.uid]).sort(ORDER.minutes).slice(0, 18)));
  paint();
}
/* small card that follows you around while something downloads */
function drawDock() {
  const ids = Object.keys(D).filter(u => find(u) || u.startsWith("client:")), dock = $("dock");
  ids.sort((a, b) => (D[a].state === "paused") - (D[b].state === "paused"));
  const want = ids.some(u => D[u].state !== "paused") && view !== "downloads", g = find(ids[0]);
  if (want) put(dock, `<button class="dock" data-view="downloads" data-uid="${esc(ids[0])}"><span class="thumb">${g ? picture(g.covers, true) : BRAND[ids[0].slice(7)]}</span>
    <span class="grow"><span class="name"><bdi>${esc(g ? g.title : launcher(ids[0].slice(7)).name)}</bdi>${ids.length > 1 ? ` ועוד ${ids.length - 1}` : ""}</span>
    <canvas data-wave="${esc(ids[0])}" aria-hidden="true"></canvas><span class="sub"></span></span></button>`);
  if (want === !!dock.on) return;
  dock.on = want;
  if (want) { dock.hidden = false; move(dock, { y: [120, 0], scale: [0.8, 1], opacity: [0, 1] }, bouncy(0.45, 0.45)); live(); }
  else leave(dock, { y: 120, opacity: 0 }, 0.16).then(() => { if (!dock.on) dock.hidden = true; });
}
/* moves the numbers without redrawing anything; live.js moves the lines */
function paint() {
  for (const g of S.games) {
    const d = D[g.via || g.uid];
    if (!d) continue;
    g.progress = d.pct;
    const c = nodes.get(g.uid)?.el, bar = c?.querySelector(".progress i");
    if (bar) { bar.style.transform = `scaleX(${d.pct / 100})`; c.querySelector(".sub").textContent = status(g); }
  }
  document.querySelectorAll(".job, .dock").forEach(j => {
    const d = D[j.dataset.uid], g = find(j.dataset.uid), h = HIST[j.dataset.uid];
    if (!d) return;
    const pct = j.querySelector(".pct"), off = d.state === "paused", text = !g ? "מתקין את הלאנצ'ר" : off ? "מושהה" : d.pct >= 100 ? "מסיים את ההתקנה" : !d.pct ? "מכין את ההורדה" : pct ? "" : `${Math.floor(d.pct)}%`;
    j.querySelector(".sub").textContent = [text, !off && d.pct && d.pct < 100 && d.net !== undefined && rate(d.net), d.eta && d.pct < 100 && left(d.eta)].filter(Boolean).join(" · ");
    if (pct) pct.textContent = `${Math.floor(d.pct)}%`;
    const hold = j.querySelector("[data-pause]");
    if (hold) {
      hold.textContent = off ? "המשך" : "השהיה";
      hold.classList.toggle("primary", off);
      choose(j.querySelector(".seg"), d.weight > 1 ? 2 : d.weight < 1 ? 0 : 1);
    }
    if (h) j.querySelectorAll("[data-f]").forEach(f => { f.textContent = { net: rate(d.net), disk: rate(d.disk), peak: rate(h.peak), got: gb(h.got) }[f.dataset.f]; });
  });
  if (Object.keys(D).length) live();
}

/* ---- settings */
const seg = (name, options) => `<span class="seg" data-seg="${name}" style="--n:${options.length}"><i></i>${options.map((o, i) => `<button data-pick="${i}">${o}</button>`).join("")}</span>`;
const choose = (el, i) => {
  if (el.at === i) return;
  el.at = i;
  el.style.setProperty("--i", i);
  el.querySelectorAll("button").forEach((b, n) => b.setAttribute("aria-pressed", n === i));
};
const limitName = v => v ? rate(v) : "ללא הגבלה";
function drawSettings() {
  const p = S.prefs, i = LIMITS.indexOf(p.limit / 1e6);
  document.querySelectorAll(".theme").forEach(b => b.setAttribute("aria-pressed", b.dataset.look === p.theme));
  put($("unit"), seg("unit", ["MB/s", "Mbps"]));
  choose($("unit").firstChild, p.unit === "Mb" ? 1 : 0);
  $("limit").value = i < 0 ? 11 : i;
  showLimit(p.limit);
}
function showLimit(v) {
  $("limit").style.setProperty("--v", $("limit").value / 11);
  if ($("limitText").textContent === limitName(v)) return;
  $("limitText").textContent = limitName(v);
  move($("limitText"), { scale: [0.86, 1] }, bouncy(0.35, 0.6));
}
const pref = (key, value) => { S.prefs[key] = value; return call("set_pref", key, value); };
/* the new colours spread in a circle from the button that was pressed */
function paintTheme(name, from) {
  const change = () => { document.documentElement.dataset.theme = name; S.prefs.theme = name; drawSettings(); };
  call("set_pref", "theme", name);
  if (calm || !Motion.animateView) return change();
  const r = from.getBoundingClientRect(), x = r.left + r.width / 2, y = r.top + r.height / 2;
  const far = Math.hypot(Math.max(x, innerWidth - x), Math.max(y, innerHeight - y));
  Motion.animateView(change, { duration: 0.55, ease: [0.3, 0, 0.2, 1] }).new({ clipPath: [`circle(0px at ${x}px ${y}px)`, `circle(${far}px at ${x}px ${y}px)`] });
}
$("limit").addEventListener("input", e => showLimit(LIMITS[e.target.value] * 1e6));
$("limit").addEventListener("change", e => pref("limit", LIMITS[e.target.value] * 1e6));

/* ---- connect page */
function drawPorts() {
  const own = S.games.filter(g => g.source === "custom").length;
  put($("ports"), S.launchers.map(l => {
    const n = S.games.filter(g => g.source === l.id).length, lib = n === 1 ? "משחק אחד בספרייה" : `${n} משחקים בספרייה`, setup = D["client:" + l.id];
    const text = setup ? "מותקן עכשיו. ייתכן ש-Windows יבקש אישור."
      : l.error ? "מחובר, אבל לא הצלחתי לקרוא את הספרייה שלו."
      : l.signed ? `החשבון מחובר, ${lib}. מוריד בלי לאנצ'ר.`
      : l.account ? l.connected ? `${lib}. התחברות לחשבון מאפשרת להוריד בלי הלאנצ'ר.` : "מתחברים לחשבון, ואין צורך להתקין את הלאנצ'ר."
      : l.connected ? `מחובר, ${lib}.` : l.found ? "מותקן ומוכן לחיבור."
      : l.package ? "המשחקים שלו דורשים את הלאנצ'ר. ההתקנה מאשרת את תנאי השימוש." : "המשחקים שלו דורשים את הלאנצ'ר, והוא לא מותקן.";
    const off = `<button class="btn" data-link="0">ניתוק</button>`;
    const buttons = setup ? `<button class="btn" disabled>מתקין</button>`
      : l.signed ? off : l.account ? `<button class="btn primary" data-login>התחברות</button>${l.connected ? off : ""}`
      : l.connected ? `<button class="btn" data-client>פתיחה</button>${off}`
      : l.found ? `<button class="btn primary" data-link="1">חיבור</button>`
      : `<button class="btn" data-get>${l.package ? "התקנת הלאנצ'ר" : "לאתר ההורדה"}</button>`;
    return `<article class="port ${l.connected ? "on" : ""}" data-id="${l.id}"><span class="tube"><span class="light"></span></span>
      ${BRAND[l.id]}<h2>${esc(l.name)}</h2><p>${text}</p><div class="row">${buttons}</div></article>`;
  }).join("") + `<article class="port ${own ? "on" : ""}"><span class="tube"><span class="light"></span></span>${BRAND.custom}<h2>משחק מהמחשב</h2>
    <p>כל משחק אחר, גם בלי לאנצ'ר. בוחרים את הקובץ שלו.</p><div class="row"><button class="btn" data-add>הוספת משחק</button></div></article>`);
  $("connectAll").hidden = !S.launchers.some(l => l.found && !l.connected);
}
function light(ids) {
  ids.forEach((id, i) => {
    const p = document.querySelector(`.port[data-id="${id}"]`);
    if (!p) return;
    move(p.querySelector(".light"), { opacity: [0, 1, 0.15, 0.9, 0.35, 1] }, { duration: 0.5, delay: i * 0.09, times: [0, 0.1, 0.25, 0.45, 0.6, 1] });
    move(p, { scale: [0.94, 1] }, { ...bouncy(0.4, 0.55), delay: i * 0.09 });
  });
}
async function link(ids, on) {
  for (const id of ids) await call("connect", id, on);
  await refresh();
  if (on) light(ids);
}

/* ---- moving between pages */
const pageOf = v => ["connect", "downloads", "settings"].includes(v) ? v : "library";
const draw = lively => ({ connect: drawPorts, settings: drawSettings, downloads: drawDownloads, library: () => drawLibrary(lively) })[pageOf(view)]();
const place = v => [...document.querySelectorAll(".item"), $("openConnect"), $("openSettings")].findIndex(i => (i.dataset.view || i.id.slice(4).toLowerCase()) === v);
let settle = () => {};
function go(v) {
  if (v === view) return;
  settle();
  const dir = place(v) >= place(view) ? 1 : -1, main = $("main");
  const from = ["library", "downloads", "connect", "settings"].map($).find(p => !p.hidden), to = $(pageOf(v));
  view = v;
  mark();
  drawDock();
  if (from === to) {                                    // same page, other games: the cards rearrange themselves
    if (main.scrollTop > 0) main.scrollTop = 0;
    move($("title"), { y: [dir * 18, 0], opacity: [0, 1] }, bouncy(0.35, 0.4));
    return draw(true);
  }
  if (from) {                                           // the old page leaves while the new one is already coming in
    from.style.cssText = `position:absolute;inset-inline:0;top:${-main.scrollTop}px;pointer-events:none`;
    const end = settle = () => { from.hidden = true; from.removeAttribute("style"); settle = () => {}; };
    leave(from, { opacity: 0, scale: 0.97, y: dir * -34 }, 0.12).then(() => { if (settle === end) end(); });
  }
  to.hidden = false;
  main.scrollTop = 0;
  draw(false);
  move(to, { opacity: [0, 1], y: [dir * 54, 0], scale: [0.98, 1] }, { ...bouncy(0.38, 0.34), opacity: { duration: 0.12 } });
  const parts = to.querySelectorAll(to.id === "library" ? ".card" : ".port, .job, .card, .set");
  [...parts].slice(0, 18).forEach((el, i) => move(el, { scale: [0.9, 1], y: [dir * 24, 0], x: 0, opacity: 1 }, { ...bouncy(0.38, 0.42), delay: i * 0.008 }));
}

async function refresh() {
  S = await call("state");
  if (view !== "connect" && view !== "settings" && view !== "custom" && !VIEWS.some(v => v[0] === view) && !launcher(view).connected) view = "all";
  drawRail();
  draw(true);
  drawDock();
  if (openUid && $("detail").open) drawDetail();
}

/* ---- windows */
async function shut(d, value) {
  if (!d.open) return;
  await leave(d, { opacity: 0, scale: 0.9, y: 24 }, 0.13);
  d.close(value);
}
for (const d of [$("detail"), $("ask")]) {
  d.addEventListener("cancel", e => { e.preventDefault(); shut(d); });
  d.addEventListener("click", e => { if (e.target === d) shut(d); });
}
function drawDetail() {
  const g = find(openUid);
  if (!g) return shut($("detail"));
  const facts = [["חנות", launcher(g.source).name + (g.via ? " (דרך Steam)" : "")], g.minutes && ["זמן משחק", hours(g.minutes)],
    g.last && ["שוחק לאחרונה", day(g.last)], g.size && ["גודל", gb(g.size)], busy(g) && ["מצב", "בהורדה"]].filter(Boolean);
  const main = busy(g) ? `<button class="btn primary" data-view="downloads">להורדות</button>`
    : runs(g) ? `<button class="btn primary" data-act="play">${ICON.play}הפעלה</button>` : `<button class="btn primary" data-act="install">${ICON.install}התקנה</button>`;
  const extra = [`<button class="btn" data-fav>${g.fav ? "הסרה מהמועדפים" : "הוספה למועדפים"}</button>`,
    g.own && !busy(g) && '<button class="btn" data-act="install">בדיקת עדכון</button>',
    g.dir && '<button class="btn" data-act="folder">פתיחת התיקייה</button>',
    runs(g) && `<button class="btn danger" data-act="uninstall">${g.source === "custom" ? "הסרה מהרשימה" : "הסרת המשחק"}</button>`].filter(Boolean).join("");
  put($("detail"), `<div data-uid="${esc(g.uid)}"><button class="btn close" data-close>סגירה</button>
    <div class="banner">${picture(g.hero, true)}</div>
    <div class="body"><div class="cover"><span class="fallback">${esc(g.title)}</span>${picture(g.covers, true)}</div>
    <div class="info"><h1 id="dTitle">${esc(g.title)}</h1>
    <dl class="facts">${facts.map(([k, v]) => `<div><dt>${k}</dt><dd>${esc(v)}</dd></div>`).join("")}</dl>
    <div class="actions">${main}${extra}</div></div></div></div>`);
}
/* the cover travels from the grid into the window */
function openDetail(uid, from) {
  openUid = uid;
  drawDetail();
  const d = $("detail"), a = from.getBoundingClientRect();
  d.style.transform = "none";
  d.showModal();
  d.querySelector(".primary").focus({ preventScroll: true });
  const c = d.querySelector(".body .cover"), b = c.getBoundingClientRect();
  d.style.overflow = "visible";
  move(d, { opacity: [0, 1], scale: 1, y: 0 }, { duration: 0.14 });
  const fly = move(c, { x: [a.left + a.width / 2 - b.left - b.width / 2, 0], y: [a.top + a.height / 2 - b.top - b.height / 2, 0], scale: [a.width / b.width, 1], rotate: [-4, 0] }, bouncy(0.42, 0.35));
  move(d.querySelector(".banner"), { scaleY: [0.7, 1], opacity: [0, 1] }, bouncy(0.4, 0.3));
  [...d.querySelectorAll(".info h1, .facts, .actions .btn")].forEach((el, i) => move(el, { opacity: [0, 1], y: [22, 0] }, { ...bouncy(0.38, 0.45), delay: 0.06 + i * 0.03 }));
  Promise.resolve(fly).then(() => { d.style.overflow = ""; });
}

function popup(html) {
  const d = $("ask");
  d.innerHTML = html;
  d.returnValue = "";
  d.showModal();
  move(d, { opacity: [0, 1], scale: [0.8, 1], y: [40, 0] }, bouncy(0.4, 0.42));
  return new Promise(done => { d.onclose = () => done(d.returnValue === "yes"); });
}
const ask = (title, text, yes, no = "ביטול") => popup(`<h1 id="askTitle">${esc(title)}</h1><p>${esc(text)}</p>
  <div class="actions"><button class="btn primary" value="yes">${esc(yes)}</button><button class="btn" value="no">${esc(no)}</button></div>`);

let toastTimer;
function toast(text) {
  const t = $("toast"), host = [$("ask"), $("detail")].find(d => d.open) || document.body;
  host.append(t);                                       // an open window covers everything outside it
  t.textContent = text;
  t.hidden = false;
  move(t, { opacity: [0, 1], y: [-60, 0], scale: [0.8, 1] }, bouncy(0.4, 0.45));
  clearTimeout(toastTimer);
  toastTimer = setTimeout(async () => { await move(t, { opacity: 0, y: -40 }, { duration: 0.15 }); t.hidden = true; }, 4500);
}
for (const d of [$("ask"), $("detail")]) d.addEventListener("close", () => document.body.append($("toast")));
$("detail").addEventListener("close", () => { openUid = null; });

/* ---- accounts */
const qr = rows => `<svg class="qr" viewBox="0 0 ${rows.length} ${rows.length}" shape-rendering="crispEdges" role="img" aria-label="קוד QR"><path d="${
  rows.map((r, y) => r.map((on, x) => on ? `M${x} ${y}h1v1h-1z` : "").join("")).join("")}"/></svg>`;
async function steamLogin() {
  let open = true, ok = false;
  const closed = popup(`<h1 id="askTitle">התחברות ל-Steam</h1><p>פותחים את אפליקציית Steam בטלפון, בוחרים Steam Guard וסורקים את הקוד.</p>
    <div class="qrbox" id="qr"><span>מכין קוד</span></div><div class="actions"><button class="btn" value="no">ביטול</button></div>`).then(() => { open = false; });
  let r = await call("steam_qr", true), shown = "";
  while (open) {
    if (r.state === "done") { ok = true; break; }
    const html = r.state === "scan" ? qr(r.rows) : r.state === "error" ? "<span>ההתחברות נכשלה. סוגרים ומנסים שוב.</span>" : `<span>${r.state === "scanned" ? "נסרק! עוד כמה שניות וזה מחובר" : "מכין קוד"}</span>`;
    if (html !== shown && $("qr")) { $("qr").innerHTML = html; move($("qr").firstChild, { scale: [0.7, 1], opacity: [0, 1] }, bouncy(0.4, 0.45)); shown = html; }
    await wait(700);
    r = await call("steam_qr");
  }
  if (!ok) { await call("steam_qr_stop"); return false; }
  await shut($("ask"));
  await closed;
  if (!launcher("steam").found && await ask("עוד צעד אחד", "כדי להציג את הספרייה שלך, מתחברים גם בדף הרשמי של Steam.", "המשך")) await call("steam_library");
  return true;
}
async function login(id) {
  const name = launcher(id).name;
  let ok;
  if (id === "steam") ok = await steamLogin();
  else {
    if (!await ask(`התחברות ל-${name}`, `ייפתח הדף הרשמי של ${name}. GameHub לא שומר את הסיסמה.`, "התחברות")) return false;
    toast(`מחכה להתחברות ל-${name}`);
    ok = (await call("login", id)).ok;
  }
  if (ok) { await refresh(); light([id]); toast(`${name} מחובר`); } else toast(`ההתחברות ל-${name} לא הושלמה`);
  return ok;
}

/* ---- actions */
const RESULT = {
  done: t => `${t} מוכן`, notowned: t => `${t} לא נמצא בבעלות החשבון הזה.`, signin: () => "ההתחברות פגה. מתחברים שוב בדף החיבורים.",
  space: t => `אין מספיק מקום פנוי בשביל ${t}`, error: t => `ההתקנה של ${t} נעצרה. אפשר לנסות שוב בדף ההורדות.`, cancelled: t => `ההורדה של ${t} בוטלה`,
};
/* the cover jumps into "downloads", and you stay where you are */
function toss(box, g) {
  const target = document.querySelector('.item[data-view="downloads"] svg');
  if (calm || !box || !target) return;
  const b = target.getBoundingClientRect(), el = document.createElement("div"), t = 0.62;
  el.className = "toss cover";
  el.innerHTML = picture(g.covers, true);
  Object.assign(el.style, { left: box.left + "px", top: box.top + "px", width: box.width + "px" });
  document.body.append(el);
  const x = b.left + b.width / 2 - box.left - box.width / 2, y = b.top + b.height / 2 - box.top - box.height / 2;
  Promise.resolve(move(el, { x, y, scale: 0.08, rotate: 14 }, {
    x: { duration: t, ease: [0.3, 0.15, 0.7, 0.8] }, y: { duration: t, ease: [0.3, -0.6, 0.65, 0.9] }, scale: { duration: t, ease: [0.35, -0.3, 0.7, 0.8] }, rotate: { duration: t } })).then(() => {
    el.remove();
    move(document.querySelector('.item[data-view="downloads"] svg'), { scale: [1.9, 1] }, bouncy(0.4, 0.65));
  });
}
async function act(uid, what, el) {
  const g = find(uid);
  if (what === "uninstall" && g.own && !await ask(`למחוק את ${g.title}?`, "כל קובצי המשחק יימחקו מהמחשב.", "מחיקה")) return;
  let r = await call("act", uid, what);
  if (["steam", "epic", "gog", "amazon"].includes(r.need)) {
    if (!await login(r.need)) return;
    r = await call("act", uid, what);
  }
  if (r.need === "steamclient") {
    if (await ask(`${g.title} דורש את Steam`, "המשחק לא נפתח בלי התוכנה הרשמית של Steam. GameHub יתקין אותה ויפעיל אותה בלי חלון. ההתקנה מאשרת את תנאי השימוש שלה.", "התקנה")) { await call("get_client", "steam"); update(); }
    return;
  }
  if (r.need === "steamlogin") { call("open_client", "steam"); return toast("המשחק הזה דורש התחברות אחת ל-Steam עצמו. פותח אותו."); }
  if (r.changed) { await shut($("detail")); return refresh(); }
  if (r.ok && r.here && what === "install") {
    const box = ($("detail").open ? $("detail").querySelector(".body .cover") : el?.closest(".card")?.querySelector(".cover"))?.getBoundingClientRect();
    if ($("detail").open) await shut($("detail"));
    toss(box, g);
    return update();
  }
  const boss = launcher(g.via ? "steam" : g.source).name;
  if (!r.ok) return toast(what === "play" ? `${g.title} לא נפתח` : `${boss} לא הגיב. כדאי לנסות שוב.`);
  toast({ play: `מפעיל את ${g.title}`, install: `${boss} נפתח לאישור ההתקנה`, uninstall: `${boss} נפתח להסרת ${g.title}`, folder: "פותח את התיקייה" }[what]);
}

document.addEventListener("click", async e => {
  const b = e.target.closest("button");
  if (!b) return;
  if (b.closest("#ask")) return shut($("ask"), b.value);
  const uid = b.closest("[data-uid]")?.dataset.uid, port = b.closest(".port")?.dataset.id, d = b.dataset;
  if (d.view) { await shut($("detail")); go(d.view); }
  else if (b.id === "openConnect") go("connect");
  else if (b.id === "openSettings") go("settings");
  else if (d.look) d.look !== S.prefs.theme && paintTheme(d.look, b);
  else if (d.pick) {
    choose(b.parentNode, +d.pick);
    if (b.parentNode.dataset.seg === "unit") { pref("unit", +d.pick ? "Mb" : "MB"); showLimit(S.prefs.limit); }
    else { D[uid].weight = [0.4, 1, 3][d.pick]; call("weight", uid, +d.pick); }
  }
  else if ("pause" in d) {
    const off = D[uid].state === "paused";
    D[uid].state = off ? "wait" : "paused";             // answers at once, the download follows
    paint();
    await call(off ? "resume" : "pause", uid);
  }
  else if ("cancel" in d) {
    const g = find(uid);
    if (await ask(`לבטל את ההורדה של ${g.title}?`, g.own ? "המשחק עצמו יישאר מותקן." : "מה שכבר ירד יימחק מהמחשב.", "ביטול ההורדה", "להמשיך להוריד")) { await call("cancel", uid); update(); }
  }
  else if (b.id === "connectAll") link(S.launchers.filter(l => l.found && !l.connected).map(l => l.id), true);
  else if ("login" in d) login(port);
  else if (d.link) link([port], d.link === "1");
  else if ("get" in d) { const r = await call("get_client", port); toast(r.here ? `מתקין את ${launcher(port).name}` : "אתר ההורדה הרשמי נפתח בדפדפן"); update(); }
  else if ("client" in d) { call("open_client", port); toast(`פותח את ${launcher(port).name}`); }
  else if ("steam" in d) call("steam_downloads");
  else if ("speed" in d) {
    const open = b.closest(".job").classList.toggle("open");
    b.setAttribute("aria-expanded", open);
    live();
  }
  else if ("add" in d) { if ((await call("add_game")).ok) { await refresh(); go("custom"); } }
  else if ("close" in d) shut($("detail"));
  else if (d.act) act(uid, d.act, b);
  else if ("open" in d) openDetail(uid, b);
  else if ("fav" in d) {
    const g = find(uid);
    g.fav = !g.fav;
    await call("favorite", uid, g.fav);
    drawDetail(); drawRail(); draw(true);
    const f = $("detail").querySelector("[data-fav]");
    f.focus();
    move(f, { scale: [1.15, 1] }, bouncy(0.35, 0.6));
  }
});

/* every button squashes under the finger and springs back */
document.addEventListener("pointerdown", e => {
  const b = e.target.closest("button:not(.item):not(:disabled)");
  if (!b) return;
  move(b, { scale: 0.92 }, { duration: 0.08 });
  addEventListener("pointerup", () => move(b, { scale: 1 }, bouncy(0.3, 0.6)), { once: true });
});

$("q").addEventListener("input", e => { query = e.target.value.trim().toLowerCase(); drawLibrary(true); });
$("sort").addEventListener("change", e => { sort = e.target.value; drawLibrary(true); });
addEventListener("keydown", e => {
  if (e.key === "/" && !document.querySelector("dialog[open]") && !$("library").hidden && document.activeElement !== $("q")) { e.preventDefault(); $("q").focus(); }
});
addEventListener("resize", mark);

/* ---- live: progress, new games and finished installs appear on their own */
async function update() {
  const p = await call("poll"), key = () => Object.keys(D).sort().join(), before = key();
  D = p.downloads;
  record(D);
  if (p.sig !== S.sig || before !== key()) await refresh();
  paint();
  for (const n of p.notes) {
    const name = n.uid.startsWith("client:") ? launcher(n.uid.slice(7)).name : find(n.uid)?.title;
    if (RESULT[n.result] && name) toast(RESULT[n.result](name));
  }
}
async function tick() {
  try { if (S.sig) await update(); } catch { /* the next tick tries again */ }
  setTimeout(tick, Object.keys(D).length ? 500 : 1500);
}

(async () => {
  S = await call("state");
  D = (await call("poll")).downloads;
  drawRail();
  go(S.launchers.some(l => l.connected) ? "all" : "connect");
  requestIdleCallback(() => { drawDownloads(); drawPorts(); drawSettings(); warm(); });     // so the first visit opens at once
  setTimeout(tick, 1500);
})();
