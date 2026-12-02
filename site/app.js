"use strict";

const DATA = "data/";
const state = { shop: null, rangeH: 720, group: null, chgType: "all", charts: {} };
let latest, history, changes, status;

const tz = "Europe/Berlin";
const fmtDT = new Intl.DateTimeFormat("de-DE", { timeZone: tz, day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" });
const fmtShort = new Intl.DateTimeFormat("de-DE", { timeZone: tz, day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
const eur = (c) => (c == null ? "–" : (c / 100).toLocaleString("de-DE", { style: "currency", currency: "EUR" }));
const cssVar = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();

function el(tag, attrs = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") e.className = v;
    else if (k === "text") e.textContent = v;
    else e.setAttribute(k, v);
  }
  for (const k of kids) if (k != null) e.append(k);
  return e;
}

async function getJSON(name, fallback) {
  try {
    const r = await fetch(DATA + name + "?t=" + Date.now());
    if (!r.ok) throw new Error(r.status);
    return await r.json();
  } catch {
    return fallback;
  }
}

/* ---------------------------------------------------------------- status */
function renderStatus() {
  const box = document.getElementById("status");
  box.textContent = "";
  if (!status) {
    box.append("Kein Prüfstatus vorhanden");
    return;
  }
  box.append(el("div", { text: "Letzte Prüfung: " + fmtDT.format(new Date(status.checked_at)) }));
  if (latest?.updated_at) box.append(el("div", { text: "Letzte Datenänderung: " + fmtDT.format(new Date(latest.updated_at)) }));
  const line = el("div");
  for (const [id, s] of Object.entries(status.shops || {})) {
    const name = latest?.shops_cfg?.[id]?.name || id;
    const cls = s.ok === true ? "ok" : s.ok === false ? "err" : "";
    const mark = s.ok === true ? "✓" : s.ok === false ? "✕" : "–";
    const span = el("span", { class: cls, title: s.message || "", text: `${name} ${mark}` });
    if (line.childNodes.length) line.append(" · ");
    line.append(span);
  }
  box.append(line);
}

/* ---------------------------------------------------------------- helpers */
const shopData = () => latest?.shops?.[state.shop];
const item = (pzn) => shopData()?.items?.[pzn];
const family = (id) => shopData()?.families?.[id];
const shortName = (n) => (n || "").replace(/[®™]/g, "").split(/ [–-] /)[0].trim();

function seriesKey(kind, id) { return `${state.shop}|${kind}|${id}`; }

/* ---------------------------------------------------------------- group cards */
function renderGroups() {
  const wrap = document.getElementById("groups");
  wrap.textContent = "";
  const sd = shopData();
  const cfg = latest?.shops_cfg?.[state.shop];
  document.getElementById("catinfo").textContent = sd
    ? `Kategorie: ${cfg?.category || ""} · ${sd.total} Produkte gelistet. Δ = Preisabstand zu Espumisan (positiv = Wettbewerber teurer).`
    : "Für diese Apotheke liegen noch keine Daten vor.";
  if (!sd) return;

  for (const g of latest.groups) {
    const own = item(g.own);
    const card = el("div", { class: "card" }, el("h3", { text: g.name }));
    const t = el("table");
    t.append(el("thead", {}, el("tr", {},
      el("th", { text: "Produkt" }), el("th", { class: "num", text: "VK" }),
      el("th", { class: "num", text: "Δ VK" }), el("th", { class: "num", text: "Platz" }))));
    const tb = el("tbody");
    [g.own, ...g.compare].forEach((pzn, i) => {
      const it = item(pzn);
      const tr = el("tr", { class: i === 0 ? "own" : "" });
      const key = el("span", { class: "key" });
      key.style.background = cssVar(`--series-${i + 1}`);
      if (!it) {
        tr.append(el("td", { class: "name" }, key, `PZN ${pzn}`), el("td", { colspan: "3", class: "muted", text: "nicht in Kategorie gefunden" }));
        tb.append(tr);
        return;
      }
      const fam = family(it.family);
      let delta = "";
      let dcls = "";
      if (i > 0 && own?.price != null && it.price != null) {
        const d = it.price - own.price;
        delta = (d > 0 ? "+" : "") + eur(d);
        dcls = d > 0 ? "down" : d < 0 ? "up" : "";
      }
      const nameCell = el("td", { class: "name" }, key);
      if (fam?.url) nameCell.append(el("a", { href: fam.url, target: "_blank", rel: "noopener", text: shortName(it.name) }));
      else nameCell.append(shortName(it.name));
      nameCell.append(el("div", { class: "muted small", text: [it.pack, it.base_price, "PZN " + pzn].filter(Boolean).join(" · ") }));
      tr.append(
        nameCell,
        el("td", { class: "num" },
          it.available ? eur(it.price) : "n. lieferbar",
          it.strike != null ? el("div", { class: "muted small", text: "AVP " + eur(it.strike) }) : null),
        el("td", { class: "num " + dcls, text: i === 0 ? "" : delta || "–" }),
        el("td", { class: "num", text: fam?.position ?? "–" }),
      );
      tb.append(tr);
    });
    t.append(tb);
    card.append(el("div", { class: "tablewrap", style: "padding:0" }, t));
    wrap.append(card);
  }
}

/* ---------------------------------------------------------------- charts */
const crosshair = {
  id: "crosshair",
  afterDraw(chart) {
    const a = chart.tooltip?.getActiveElements?.();
    if (!a || !a.length) return;
    const x = a[0].element.x;
    const { top, bottom } = chart.chartArea;
    const ctx = chart.ctx;
    ctx.save();
    ctx.strokeStyle = cssVar("--text-secondary");
    ctx.globalAlpha = 0.5;
    ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(x, top); ctx.lineTo(x, bottom); ctx.stroke();
    ctx.restore();
  },
};

function buildSeries(kind, ids) {
  // gemeinsame Zeitachse (Union aller Änderungszeitpunkte) + Forward-Fill
  const raw = ids.map((id) => (history?.series?.[seriesKey(kind, id)] || []).map(([t, v]) => [Date.parse(t), v]));
  const end = status?.checked_at ? Date.parse(status.checked_at) : Date.now();
  const from = state.rangeH ? end - state.rangeH * 3600e3 : -Infinity;
  const xs = new Set([end]);
  raw.forEach((pts) => pts.forEach(([t]) => { if (t >= from) xs.add(t); }));
  if (Number.isFinite(from)) xs.add(Math.max(from, Math.min(...raw.flat().map((p) => p[0]).filter(Number.isFinite), end)));
  const X = [...xs].sort((a, b) => a - b);
  return {
    X,
    Y: raw.map((pts) => X.map((x) => {
      let v = null;
      for (const [t, val] of pts) { if (t <= x) v = val; else break; }
      return v;
    })),
  };
}

function legendFor(id, labels) {
  const box = document.getElementById(id);
  box.textContent = "";
  labels.forEach((l, i) => {
    const k = el("span", { class: "key" });
    k.style.background = cssVar(`--series-${i + 1}`);
    box.append(el("span", {}, k, l));
  });
}

function drawChart(canvasId, kind, ids, labels, opts) {
  if (state.charts[canvasId]) state.charts[canvasId].destroy();
  const { X, Y } = buildSeries(kind, ids);
  const text2 = cssVar("--text-secondary");
  const grid = cssVar("--grid");
  const datasets = Y.map((ys, i) => ({
    label: labels[i],
    data: X.map((x, j) => ({ x, y: ys[j] == null ? null : opts.map(ys[j]) })),
    borderColor: cssVar(`--series-${i + 1}`),
    backgroundColor: cssVar(`--series-${i + 1}`),
    borderWidth: 2,
    stepped: true,
    pointRadius: 0,
    pointHoverRadius: 4,
    pointHoverBorderWidth: 2,
    pointHoverBorderColor: cssVar("--surface-1"),
    spanGaps: false,
  }));
  const span = X[X.length - 1] - X[0];
  state.charts[canvasId] = new Chart(document.getElementById(canvasId), {
    type: "line",
    data: { datasets },
    plugins: [crosshair],
    options: {
      responsive: true,
      maintainAspectRatio: false,
      animation: false,
      interaction: { mode: "index", intersect: false },
      plugins: {
        legend: { display: false },
        tooltip: {
          backgroundColor: cssVar("--surface-1"),
          titleColor: text2,
          bodyColor: cssVar("--text-primary"),
          borderColor: cssVar("--border"),
          borderWidth: 1,
          padding: 10,
          boxWidth: 12, boxHeight: 2, usePointStyle: false,
          callbacks: {
            title: (it) => fmtDT.format(new Date(it[0].parsed.x)),
            label: (c) => ` ${c.parsed.y == null ? "–" : opts.fmt(c.parsed.y)}   ${c.dataset.label}`,
          },
        },
      },
      scales: {
        x: {
          type: "linear",
          min: X[0], max: X[X.length - 1],
          grid: { color: grid, drawTicks: false },
          border: { display: false },
          ticks: {
            color: text2, maxTicksLimit: 6, padding: 6, maxRotation: 0,
            callback: (v) => (span > 3 * 86400e3
              ? new Intl.DateTimeFormat("de-DE", { timeZone: tz, day: "2-digit", month: "2-digit" }).format(new Date(v))
              : fmtShort.format(new Date(v))),
          },
        },
        y: {
          reverse: !!opts.reverse,
          grace: opts.reverse ? 0 : "8%",
          beginAtZero: false,
          grid: { color: grid, drawTicks: false },
          border: { display: false },
          ticks: { color: text2, padding: 6, precision: opts.precision, callback: (v) => opts.fmt(v) },
          ...(opts.reverse ? { min: 1, suggestedMax: Math.max(10, ...Y.flat().filter((v) => v != null)) + 3 } : {}),
        },
      },
    },
  });
}

function renderGroupTabs() {
  const tabs = document.getElementById("grouptabs");
  tabs.textContent = "";
  latest.groups.forEach((g) => {
    const b = el("button", { text: g.name.split(" /")[0], class: g.id === state.group ? "on" : "" });
    b.addEventListener("click", () => { state.group = g.id; renderGroupTabs(); renderCharts(); });
    tabs.append(b);
  });
}

function renderCharts() {
  const g = latest.groups.find((x) => x.id === state.group);
  const pzns = [g.own, ...g.compare];
  const labels = pzns.map((p) => { const it = item(p); return it ? `${shortName(it.name)} ${it.pack || ""}` : `PZN ${p}`; });
  legendFor("legend-price", labels);
  legendFor("legend-pos", labels);
  drawChart("c-price", "price", pzns, labels, {
    map: (c) => c / 100, fmt: (v) => v.toLocaleString("de-DE", { style: "currency", currency: "EUR" }), precision: 2,
  });
  const fams = pzns.map((p) => item(p)?.family ?? "_none");
  drawChart("c-pos", "pos", fams, labels, { map: (v) => v, fmt: (v) => `Platz ${v}`, precision: 0, reverse: true });
}

/* ---------------------------------------------------------------- families table */
function renderFamilies() {
  const t = document.getElementById("families");
  t.textContent = "";
  const sd = shopData();
  if (!sd) return;
  t.append(el("thead", {}, el("tr", {},
    el("th", { class: "num", text: "Platz" }), el("th", { text: "Produktfamilie" }), el("th", { text: "Marke" }),
    el("th", { class: "num", text: "Packungen" }), el("th", { class: "num", text: "ab VK" }),
    el("th", { class: "num", text: "Veränderung (Zeitraum)" }), el("th", { text: "Anzeige" }))));
  const tb = el("tbody");
  const end = status?.checked_at ? Date.parse(status.checked_at) : Date.now();
  const from = state.rangeH ? end - state.rangeH * 3600e3 : -Infinity;
  const fams = Object.entries(sd.families).sort((a, b) => (a[1].position ?? 1e9) - (b[1].position ?? 1e9));
  for (const [id, f] of fams) {
    const prices = f.pzns.map((p) => sd.items[p]?.price).filter((x) => x != null);
    const pts = history?.series?.[seriesKey("pos", id)] || [];
    let before = null;
    for (const [ts, v] of pts) if (Date.parse(ts) <= from) before = v;
    if (before == null && pts.length && !Number.isFinite(from)) before = pts[0][1];
    let chg = "–", cls = "";
    if (before != null && f.position != null && before !== f.position) {
      const d = before - f.position;
      chg = (d > 0 ? "▲ " : "▼ ") + Math.abs(d) + ` (von ${before})`;
      cls = d > 0 ? "down" : "up";
    } else if (before != null) chg = "unverändert";
    const name = el("td", { class: "name" });
    if (f.url) name.append(el("a", { href: f.url, target: "_blank", rel: "noopener", text: shortName(f.name) }));
    else name.append(shortName(f.name));
    tb.append(el("tr", { class: f.own ? "own" : "" },
      el("td", { class: "num", text: f.position ?? "–" }),
      name,
      el("td", { text: f.brand }),
      el("td", { class: "num", text: f.pzns.length }),
      el("td", { class: "num", text: prices.length ? eur(Math.min(...prices)) : "–" }),
      el("td", { class: "num " + cls, text: chg }),
      el("td", {}, f.ad_slots?.length ? el("span", { class: "badge ad", text: "Anzeige Platz " + f.ad_slots.join(", ") }) : ""),
    ));
  }
  t.append(tb);
}

/* ---------------------------------------------------------------- changes */
function renderChanges() {
  const t = document.getElementById("changes");
  t.textContent = "";
  const end = status?.checked_at ? Date.parse(status.checked_at) : Date.now();
  const from = state.rangeH ? end - state.rangeH * 3600e3 : -Infinity;
  const rows = (changes || []).filter((c) => c.shop === state.shop && Date.parse(c.ts) >= from &&
    (state.chgType === "all" || c.type === state.chgType || (state.chgType === "price" && ["new", "gone"].includes(c.type))));
  if (!rows.length) {
    t.append(el("tbody", {}, el("tr", {}, el("td", { class: "empty", text: "Keine Änderungen im gewählten Zeitraum. Änderungen werden ab der zweiten Prüfung protokolliert." }))));
    return;
  }
  t.append(el("thead", {}, el("tr", {}, el("th", { text: "Zeit" }), el("th", { text: "Marke" }), el("th", { text: "Produkt" }), el("th", { text: "Art" }), el("th", { text: "Änderung" }))));
  const tb = el("tbody");
  const typeName = { price: "Preis", position: "Position", new: "Neu", gone: "Entfernt" };
  for (const c of rows.slice(0, 300)) {
    let cls = "";
    if (c.type === "price" && c.old != null && c.new != null) cls = c.new > c.old ? "up" : "down";
    if (c.type === "position" && c.old != null && c.new != null) cls = c.new < c.old ? "down" : "up";
    const own = c.brand === latest.product;
    tb.append(el("tr", { class: own ? "own" : "" },
      el("td", { text: fmtDT.format(new Date(c.ts)) }),
      el("td", { text: c.brand }),
      el("td", { class: "name", text: shortName(c.name) + (c.pzn ? ` (PZN ${c.pzn})` : "") }),
      el("td", { text: typeName[c.type] || c.type }),
      el("td", { class: cls, text: c.text }),
    ));
  }
  t.append(tb);
}

/* ---------------------------------------------------------------- wiring */
function renderAll() {
  renderStatus();
  renderGroups();
  if (shopData()) { renderGroupTabs(); renderCharts(); }
  renderFamilies();
  renderChanges();
}

function initControls() {
  const sel = document.getElementById("shop");
  for (const [id, s] of Object.entries(latest.shops_cfg)) {
    const o = el("option", { value: id, text: s.name + (latest.shops[id] ? "" : " (noch keine Daten)") });
    if (!latest.shops[id]) o.disabled = true;
    sel.append(o);
  }
  state.shop = Object.keys(latest.shops)[0] || Object.keys(latest.shops_cfg)[0];
  sel.value = state.shop;
  sel.addEventListener("change", () => { state.shop = sel.value; renderAll(); });
  state.group = latest.groups[0].id;

  document.querySelectorAll("#range button").forEach((b) => b.addEventListener("click", () => {
    document.querySelectorAll("#range button").forEach((x) => x.classList.toggle("on", x === b));
    state.rangeH = +b.dataset.h;
    renderAll();
  }));
  document.querySelectorAll("#chgfilter button").forEach((b) => b.addEventListener("click", () => {
    document.querySelectorAll("#chgfilter button").forEach((x) => x.classList.toggle("on", x === b));
    state.chgType = b.dataset.t;
    renderChanges();
  }));
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", renderAll);
}

async function load() {
  [latest, history, changes, status] = await Promise.all([
    getJSON("latest.json", null), getJSON("history.json", { series: {} }),
    getJSON("changes.json", []), getJSON("status.json", null),
  ]);
}

(async () => {
  await load();
  if (!latest) {
    document.getElementById("status").textContent = "Noch keine Daten – erster Lauf ausstehend.";
    return;
  }
  initControls();
  renderAll();
  // alle 5 Minuten neu laden (Seite bleibt offen auf Monitor/TV)
  setInterval(async () => { await load(); renderAll(); }, 5 * 60e3);
})();
