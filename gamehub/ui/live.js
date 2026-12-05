"use strict";
/* Everything that moves while a game downloads: the wave and the speed graph, drawn in one loop that stops when nothing is shown. */
const SPAN = 60, LAG = 1.1;                     // seconds on the graph; drawn slightly late so new points slide in
const LOOK = {
  white: { net: "#00a0c4", disk: "#4636c4", track: "#dbe8ed", wave: "#00dcff", side: "#8cecff", side2: "#5b8dff", grid: "#e3eef2", text: "#4c6b77", ring: "#ffffff", cross: "#9bbac5", fill: "0,220,255" },
  glass: { net: "#1fa3c4", disk: "#a06be8", track: "rgba(255,255,255,.2)", wave: "#f2f7fa", side: "#7cc9de", side2: "#aab5be", grid: "rgba(255,255,255,.12)", text: "#dde3e7", ring: "#33383e", cross: "#c3ccd3", fill: "31,163,196" },
};
const look = () => LOOK[S.prefs?.theme] || LOOK.white;
const bits = () => S.prefs?.unit === "Mb";
const HIST = {};                                // uid -> {points: [{t, net, disk}], peak, got}
const ltr = s => `⁦${s}⁩`;               // keeps "60 MB/s" in order inside Hebrew text
const rate = v => ltr(bits() ? `${Math.round(v * 8 / 1e6)} Mbps` : v >= 1e6 ? `${(v / 1e6).toFixed(1)} MB/s` : `${Math.round(v / 1e3)} KB/s`);

function record(downloads) {
  const t = performance.now() / 1000;
  for (const uid in HIST) if (!downloads[uid]) delete HIST[uid];
  for (const [uid, d] of Object.entries(downloads)) {
    if (d.net === undefined) continue;
    const h = HIST[uid] ||= { points: [], peak: 0, got: 0 }, last = h.points.at(-1);
    if (last) h.got += d.net * (t - last.t);
    h.peak = Math.max(h.peak, d.net);
    h.points.push({ t, net: d.net, disk: d.disk });
    while (h.points.length > 2 && h.points[1].t < t - SPAN - 5) h.points.shift();
  }
}

/* canvas in css pixels, sharp on every screen */
function sheet(c) {
  const r = devicePixelRatio || 1, w = c.clientWidth, h = c.clientHeight, g = c.getContext("2d");
  if (c.width !== Math.round(w * r) || c.height !== Math.round(h * r)) { c.width = Math.round(w * r); c.height = Math.round(h * r); }
  g.setTransform(r, 0, 0, r, 0, 0);
  g.clearRect(0, 0, w, h);
  return [g, w, h];
}

/* progress runs from right to left; the faster the download, the higher the waves and the quicker the dots flying in */
function wave(c, dt) {
  const d = D[c.dataset.wave], s = c.live ||= { pct: d?.pct || 0, power: 0, phase: 0 };
  if (!d) return;
  const L = look(), off = d.state === "paused", [g, w, h] = sheet(c), mid = h / 2, peak = HIST[c.dataset.wave]?.peak || 1;
  s.pct += (d.pct - s.pct) * (calm ? 1 : 1 - Math.exp(-dt * 3));
  s.power += ((off ? 0 : d.net ? 0.25 + 0.75 * d.net / peak : 0.2) - s.power) * (1 - Math.exp(-dt * 2));
  if (!calm && !off) s.phase += dt * (1 + s.power * 2.2);
  const pad = 9, x0 = w - pad, head = x0 - (w - pad * 2) * s.pct / 100, len = x0 - head;
  g.lineCap = "round";
  g.strokeStyle = L.track;
  g.lineWidth = 3;
  g.beginPath(); g.moveTo(pad, mid); g.lineTo(head, mid); g.stroke();
  for (let i = 0; i < 9 && head > 40 && !off; i++) {    // data on its way in
    const p = (s.phase * 0.33 + i * 0.618) % 1, x = pad + (head - pad) * p * p;
    g.globalAlpha = p * 0.85;
    g.fillStyle = L.net;
    g.beginPath(); g.arc(x, mid + Math.sin(i * 2.4) * (h / 2 - 5) * (1 - p), 1 + p * 1.6, 0, 7); g.fill();
  }
  const line = (k, speed, amp, width, color, alpha) => {
    g.globalAlpha = alpha; g.strokeStyle = color; g.lineWidth = width;
    g.beginPath();
    for (let x = head; x <= x0 + 1; x += 3) {
      const u = len ? (x - head) / len : 0, calmEnds = Math.min(1, (x - head) / 26, (x0 - x) / 26);
      g.lineTo(x, mid + Math.sin(x * k + s.phase * speed) * amp * (h / 2 - 5) * Math.max(0, calmEnds) * (0.55 + 0.45 * (1 - u)));
    }
    g.stroke();
  };
  const a = off ? s.power : 0.25 + s.power * 0.75;
  g.save();
  if (off) g.filter = "opacity(.55)";
  line(0.021, 3.1, a * 0.95, 2, L.side, 0.9);
  line(0.034, 4.3, a * 0.7, 2, L.side2, 0.5);
  line(0.027, 3.7, a * 0.6, 11, L.wave, 0.2);
  line(0.027, 3.7, a * 0.6, 4, L.wave, 1);
  g.restore();
  const beat = off ? 1 : (s.phase * 0.5) % 1;
  g.fillStyle = L.wave;
  g.globalAlpha = 0.4 * (1 - beat); g.beginPath(); g.arc(head, mid, 5 + beat * 9, 0, 7); g.fill();
  g.globalAlpha = 1; g.beginPath(); g.arc(head, mid, 6, 0, 7); g.fill();
  g.fillStyle = L.ring; g.beginPath(); g.arc(head, mid, 2.5, 0, 7); g.fill();
}

const nice = v => { const p = 10 ** Math.floor(Math.log10(v)); return [1, 2, 3, 5, 10].find(n => n * p >= v) * p; };
function graph(c, dt) {
  const L = look(), k = bits() ? 8 : 1, hist = HIST[c.dataset.graph]?.points, [g, w, h] = sheet(c), s = c.live ||= { top: 0 };
  if (!hist?.length) return;
  const now = performance.now() / 1000 - LAG, left = 62, right = w - 10, top = 12, base = h - 10;
  const goal = nice(Math.max(5e6, ...hist.map(p => Math.max(p.net, p.disk))) * 1.05 * k) / k;
  s.top += (goal - s.top) * (s.top && !calm ? 1 - Math.exp(-dt * 5) : 1);
  const span = Math.min(SPAN, Math.max(8, now - hist[0].t));       // a short download still fills the graph
  const X = t => right - (now - t) / span * (right - left), Y = v => base - v / s.top * (base - top);
  g.font = '12px "Segoe UI", sans-serif'; g.textAlign = "left"; g.textBaseline = "middle"; g.direction = "ltr";
  g.lineWidth = 1;
  for (const part of [0, 0.5, 1]) {
    const y = Math.round(base - part * (base - top)) + 0.5;
    g.strokeStyle = L.grid; g.beginPath(); g.moveTo(left, y); g.lineTo(right, y); g.stroke();
    g.fillStyle = L.text; g.fillText(part ? `${+(goal * part * k / 1e6).toFixed(1)} ${bits() ? "Mbps" : "MB/s"}` : "0", 0, y);
  }
  g.save();
  g.beginPath(); g.rect(left, 0, right - left, h); g.clip();
  const trace = key => {
    g.beginPath(); g.moveTo(X(hist[0].t), Y(hist[0][key]));
    for (let i = 1; i < hist.length; i++) {     // rounded through the middle of every two measurements
      const p = hist[i - 1], q = hist[i];
      g.quadraticCurveTo(X(p.t), Y(p[key]), (X(p.t) + X(q.t)) / 2, (Y(p[key]) + Y(q[key])) / 2);
    }
    g.lineTo(X(hist.at(-1).t), Y(hist.at(-1)[key]));
  };
  trace("net");
  g.lineTo(X(hist.at(-1).t), base); g.lineTo(X(hist[0].t), base);
  const fill = g.createLinearGradient(0, top, 0, base);
  fill.addColorStop(0, `rgba(${L.fill},.32)`); fill.addColorStop(1, `rgba(${L.fill},0)`);
  g.fillStyle = fill; g.fill();
  g.lineWidth = 2; g.lineJoin = "round";
  trace("disk"); g.strokeStyle = L.disk; g.stroke();
  trace("net"); g.strokeStyle = L.net; g.stroke();
  const tip = c.nextElementSibling;
  tip.hidden = c.mouse === undefined;
  if (!tip.hidden) {
    const p = hist.reduce((a, b) => Math.abs(X(b.t) - c.mouse) < Math.abs(X(a.t) - c.mouse) ? b : a), x = X(p.t);
    g.strokeStyle = L.cross; g.lineWidth = 1; g.beginPath(); g.moveTo(x, top); g.lineTo(x, base); g.stroke();
    for (const [key, color] of [["disk", L.disk], ["net", L.net]]) {
      g.fillStyle = L.ring; g.beginPath(); g.arc(x, Y(p[key]), 6, 0, 7); g.fill();
      g.fillStyle = color; g.beginPath(); g.arc(x, Y(p[key]), 4, 0, 7); g.fill();
    }
    const [net, disk] = tip.querySelectorAll("b");
    net.textContent = rate(p.net); disk.textContent = rate(p.disk);
    tip.style.transform = `translateX(${Math.max(0, Math.min(w - tip.offsetWidth, x < w / 2 ? x + 14 : x - tip.offsetWidth - 14))}px)`;
  }
  g.restore();
}
document.addEventListener("pointermove", e => {
  document.querySelectorAll("canvas[data-graph]").forEach(c => { c.mouse = c === e.target ? e.offsetX : undefined; });
});

let looping = false, before = 0;
function live() {
  if (looping) return;
  looping = true;
  before = performance.now();
  requestAnimationFrame(function frame(t) {
    const dt = Math.min(0.1, Math.max(0, (t - before) / 1000)), on = [...document.querySelectorAll("canvas[data-wave],canvas[data-graph]")].filter(c => c.clientWidth && c.clientHeight);
    before = t;
    for (const c of on) (c.dataset.wave ? wave : graph)(c, dt);
    looping = on.length > 0;
    if (looping) requestAnimationFrame(frame);
  });
}

/* the first large canvas makes the browser start its graphics drawing, which would be felt as a hitch */
function warm() {
  const c = document.createElement("canvas"), g = c.getContext("2d");
  c.width = 900; c.height = 200;
  c.style.cssText = "position:fixed;opacity:.01;pointer-events:none";
  document.body.append(c);
  const f = g.createLinearGradient(0, 0, 0, 200);
  f.addColorStop(0, LOOK.white.net); f.addColorStop(1, "#fff");
  g.fillStyle = f; g.lineCap = "round";
  g.beginPath(); g.arc(90, 90, 40, 0, 7); g.fill();
  g.beginPath(); g.moveTo(0, 0); g.quadraticCurveTo(300, 200, 900, 0); g.lineWidth = 4; g.stroke();
  setTimeout(() => c.remove(), 400);
}
