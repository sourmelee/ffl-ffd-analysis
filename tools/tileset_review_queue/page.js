"use strict";

const el = id => document.getElementById(id);
const data = JSON.parse(el("review-data").textContent);
const rows = new Map(data.rows.map(row => [row.id, row]));
const labels = {
  pending: "Pending", stale: "Preview changed", approved: "Approved", changes: "Needs changes",
  rejected: "Keep Android", unavailable: "Unavailable"
};
const verdicts = new Set(["approved", "changes", "rejected"]);
const storageName = "fforacle-tileset-queue-v1";
const format = "fforacle-tileset-review";
const colors = { fallback: "#ffad33", gap: "#ff63dd", retained: "#ffd87c", motion: "#58e3ff" };
const images = new Map();
const decisions = new Map();
let active = null;
let excerpt = null;
let sceneRevision = 0;
let unavailable = false;
let fillCells = new Set();
let retainedCells = new Set();
let playback = null;

function restore(payload) {
  if (payload?.format !== format || payload.version !== 1 || !Array.isArray(payload.decisions)) {
    throw new Error("This is not a tileset decision export.");
  }
  for (const decision of payload.decisions) {
    const row = rows.get(decision?.id);
    if (row && verdicts.has(decision.verdict) && typeof decision.note === "string"
        && /^[a-f0-9]{64}$/.test(decision.revision) && decision.target === row.target) {
      if (decisions.get(row.id)?.revision === row.revision && decision.revision !== row.revision) continue;
      decisions.set(row.id, decision);
    }
  }
}

function documentOfDecisions() {
  return {format, version: 1, decisions: [...decisions.values()]};
}

function persist() {
  try {
    localStorage.setItem(storageName, JSON.stringify(documentOfDecisions()));
    return true;
  } catch {
    return false;
  }
}

function status(row) {
  if (!row.revision) return "unavailable";
  const saved = decisions.get(row.id);
  return !saved ? "pending" : saved.revision === row.revision ? saved.verdict : "stale";
}

function qualifies(row) {
  const query = el("search").value.trim().toLowerCase();
  const filter = el("filter").value;
  return [row.target, row.source.slot, row.source.entry, row.note].join(" ").toLowerCase().includes(query)
    && (filter === "all" || filter === status(row) || (filter === "pending" && status(row) === "stale")
        || (filter === "animated" && row.usage?.animated)
        || (filter === "fallback" && (row.fallback?.length || row.retained?.length)));
}

function refreshQueue() {
  const filtered = data.rows.filter(qualifies);
  if (!filtered.some(row => row === active)) selectRow(filtered[0] ?? null);
  const queue = el("queue");
  queue.replaceChildren(...filtered.map(row => {
    const button = document.createElement("button");
    const badge = document.createElement("small");
    button.type = "button";
    button.append(row.target, badge);
    badge.textContent = labels[status(row)];
    if (row === active) button.setAttribute("aria-current", "true");
    button.onclick = () => { selectRow(row); refreshQueue(); };
    return button;
  }));
  const approved = data.rows.filter(row => status(row) === "approved").length;
  el("summary").textContent = `${filtered.length} of ${rows.size} candidates shown · ${approved} approved for promotion`;
}

function showDecision() {
  const decision = decisions.get(active.id);
  const valid = decision?.revision === active.revision && !!decision;
  el("verdict").value = valid ? decision.verdict : "";
  el("review-note").value = decision?.note || "";
  el("decision-status").textContent = status(active) === "stale"
    ? "The preview changed. Review it again before recording a new decision." : labels[status(active)];
  el("save").disabled = !active.revision || unavailable;
}

function stopPlayback() {
  if (playback !== null) cancelAnimationFrame(playback);
  playback = null;
  el("play").textContent = "Play";
}

function selectRow(row) {
  stopPlayback();
  active = row;
  excerpt = null;
  sceneRevision++;
  unavailable = false;
  el("empty").hidden = !!row;
  el("details").hidden = !row;
  if (!row) return;
  el("target").textContent = row.target;
  el("source").textContent = `${row.source.slot} · ${row.source.pack} ${row.source.entry} · palette ${row.source.palette ?? 0}`;
  el("recipe-note").textContent = row.note;
  el("error").hidden = !row.error;
  el("error").textContent = row.error ?? "";
  el("preview").hidden = !row.draft;
  el("review").hidden = !row.draft;
  el("coverage").textContent = row.usage
    ? `${row.usage.used} maps with placements · ${row.usage.animated} with animation · ${row.usage.fallback} using missing or retained cells in some phase`
      + (row.usage.animation_unknown ? ` · Animation data incomplete for ${row.usage.animation_unknown} maps` : "")
    : "";
  showDecision();
  if (!row.draft) return;
  fillCells = new Set(row.fallback);
  retainedCells = new Set(row.retained);
  el("scene").replaceChildren(...row.contexts.map((context, i) => {
    const option = document.createElement("option");
    option.value = i;
    option.textContent = context.map.split("/").slice(1).filter((_, j) => j % 2).join(":") +
      ` · ${context.focus.join(", ")}`;
    return option;
  }));
  const animated = row.contexts.findIndex(context => context.focus.includes("animation"));
  if (animated >= 0) el("scene").value = String(animated);
  el("map-panel").hidden = !row.contexts.length;
  el("sheet-panel").open = !row.contexts.length;
  el("cell-list").textContent = `Backfill candidates (${row.fallback.length}): ${row.fallback.join(", ") || "none"}.`
    + ` Retained Android (${row.retained.length}): ${row.retained.join(", ") || "none"}.`;
  if (!row.contexts.length) el("coverage").textContent = "No indexed placements for this sheet. Full-sheet review only.";
  selectExcerpt();
}

function imageOf(url) {
  if (!url) return Promise.resolve(null);
  if (!images.has(url)) {
    const image = new Image();
    const promise = new Promise((resolve, reject) => {
      image.onload = () => resolve(image);
      image.onerror = () => reject(new Error("A preview image could not be loaded. Keep the atlases folder beside this page."));
    });
    image.src = url;
    images.set(url, promise);
  }
  return images.get(url);
}

function cycleLength(draws) {
  const gcd = (a, b) => b ? gcd(b, a % b) : a;
  const periods = draws.filter(draw => draw[3]).map(draw => draw[3] * draw[4].length);
  if (!periods.length) return 1;
  let length = 1;
  for (const period of periods) {
    length = length / gcd(length, period) * period;
    if (length > 1800) return Math.max(240, ...periods);
  }
  return length;
}

async function selectExcerpt() {
  stopPlayback();
  const generation = ++sceneRevision;
  const row = active;
  const view = row.contexts[Number(el("scene").value)] ?? null;
  excerpt = null;
  unavailable = true;
  el("error").hidden = true;
  el("save").disabled = true;
  el("play").disabled = true;
  el("step").disabled = true;
  el("tick").disabled = true;
  el("tick").value = 0;
  el("time").value = "0";
  if (view) el("scene-info").textContent = `Crop at (${view.rect[0]}, ${view.rect[1]}) · ${view.rect[2]} × ${view.rect[3]} tiles`;
  for (const id of ["map-before", "map-after", "sheet-before", "sheet-after"]) el(id).width = 0;
  const urls = new Set([row.original, row.draft]);
  if (view) for (const draw of view.draws) urls.add(draw[1]);
  try {
    const loaded = new Map(await Promise.all([...urls].map(async url => [url, await imageOf(url)])));
    if (sceneRevision !== generation) return;
    excerpt = {view, loaded, length: cycleLength(view?.draws || [])};
    el("tick").max = excerpt.length - 1;
    el("play").disabled = el("step").disabled = el("tick").disabled = excerpt.length === 1;
    unavailable = false;
    el("save").disabled = false;
    drawAll();
  } catch (error) {
    if (sceneRevision !== generation) return;
    el("error").textContent = error.message;
    el("error").hidden = false;
  }
}

function canvas(id, width, height) {
  const surface = el(id);
  if (surface.width !== width) surface.width = width;
  if (surface.height !== height) surface.height = height;
  surface.style.width = `${width * Number(el("zoom").value)}px`;
  const context = surface.getContext("2d");
  context.clearRect(0, 0, width, height);
  context.imageSmoothingEnabled = false;
  return context;
}

function tile(ctx, image, cell, x, y) {
  if (image) ctx.drawImage(image, (cell % 16) * 32, Math.floor(cell / 16) * 32, 32, 32, x, y, 32, 32);
}

function outline(ctx, placement, columns, color, inset) {
  const x = placement % columns * 32, y = Math.floor(placement / columns) * 32;
  ctx.strokeStyle = color;
  ctx.lineWidth = 2;
  ctx.strokeRect(x + inset, y + inset, 32 - inset * 2, 32 - inset * 2);
}

function drawMap(tick) {
  const {view, loaded} = excerpt;
  if (!view) return;
  const [, , width, height] = view.rect;
  const before = canvas("map-before", width * 32, height * 32);
  const after = canvas("map-after", width * 32, height * 32);
  const marks = [], motion = new Set();
  for (const [pos, url, target, hold, frames] of view.draws) {
    const frame = frames[hold ? Math.floor(tick / hold) % frames.length : 0];
    const x = (pos % width) * 32, y = Math.floor(pos / width) * 32;
    const original = loaded.get(url);
    const backfill = target && fillCells.has(frame);
    tile(before, original, frame, x, y);
    tile(after, target && !(backfill && el("fill").checked) ? loaded.get(active.draft) : original, frame, x, y);
    if (target && hold) motion.add(pos);
    if (backfill) marks.push([pos, el("fill").checked ? "fallback" : "gap"]);
    else if (target && retainedCells.has(frame)) marks.push([pos, "retained"]);
  }
  if (el("marks").checked) {
    for (const [pos, kind] of marks) outline(after, pos, width, colors[kind], kind === "retained" ? 5 : 2);
    for (const pos of motion) outline(after, pos, width, colors.motion, 8);
  }
  el("time").value = String(tick);
}

function drawAll() {
  if (!excerpt) return;
  drawMap(Number(el("tick").value));
  const before = canvas("sheet-before", 512, 512), after = canvas("sheet-after", 512, 512);
  const original = excerpt.loaded.get(active.original);
  before.drawImage(original, 0, 0);
  after.drawImage(excerpt.loaded.get(active.draft), 0, 0);
  for (const cell of fillCells) {
    if (el("fill").checked) tile(after, original, cell, cell % 16 * 32, Math.floor(cell / 16) * 32);
    if (el("marks").checked) outline(after, cell, 16, el("fill").checked ? colors.fallback : colors.gap, 2);
  }
  if (el("marks").checked) for (const cell of retainedCells) outline(after, cell, 16, colors.retained, 5);
}

el("play").onclick = () => {
  if (playback !== null) { stopPlayback(); return; }
  const start = performance.now(), initial = Number(el("tick").value);
  el("play").textContent = "Pause";
  function advance(now) {
    const tick = (initial + Math.floor(Math.max(0, now - start) * 30 / 1000)) % excerpt.length;
    if (tick !== Number(el("tick").value)) {
      el("tick").value = tick;
      drawMap(tick);
    }
    playback = requestAnimationFrame(advance);
  }
  playback = requestAnimationFrame(advance);
};
el("step").onclick = () => {
  stopPlayback();
  el("tick").value = (Number(el("tick").value) + 1) % excerpt.length;
  drawMap(Number(el("tick").value));
};
el("tick").oninput = () => { stopPlayback(); drawMap(Number(el("tick").value)); };
el("scene").onchange = selectExcerpt;
for (const id of ["fill", "marks", "zoom"]) el(id).onchange = drawAll;
el("search").oninput = refreshQueue;
el("filter").onchange = refreshQueue;

el("review").onsubmit = event => {
  event.preventDefault();
  const verdict = el("verdict").value;
  if (!active?.revision || unavailable || !verdicts.has(verdict)) return;
  decisions.set(active.id, {
    id: active.id, target: active.target, revision: active.revision, verdict,
    note: el("review-note").value.trim(), androidFallbackPreview: el("fill").checked,
    viewedMap: excerpt?.view?.map ?? null, savedAt: new Date().toISOString()
  });
  el("feedback").textContent = persist() ? "Decision saved. Export a copy to share it."
    : "Decision is held in this tab. Export a copy before closing it.";
  showDecision();
  refreshQueue();
};

el("export").onclick = () => {
  const url = URL.createObjectURL(new Blob([JSON.stringify(documentOfDecisions(), null, 2) + "\n"], {type: "application/json"}));
  const link = document.createElement("a");
  link.href = url;
  link.download = "tileset-review-decisions.json";
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
};
el("import").onchange = async event => {
  const file = event.target.files[0];
  if (!file) return;
  try {
    restore(JSON.parse(await file.text()));
    el("feedback").textContent = persist() ? "Decisions imported." : "Decisions imported into this tab. Export them to keep a copy.";
    refreshQueue();
    if (active) showDecision();
  } catch (error) {
    el("feedback").textContent = error.message;
  } finally {
    event.target.value = "";
  }
};

try {
  const stored = localStorage.getItem(storageName);
  if (stored) restore(JSON.parse(stored));
} catch {
  el("feedback").textContent = "Browser storage is unavailable or invalid. Import saved decisions or export new ones before closing.";
}
refreshQueue();
