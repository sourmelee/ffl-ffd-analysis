"use strict";

const el = id => document.getElementById(id);
const assets = JSON.parse(el("review-data").textContent).assets;
const feedback = new Map();
const key = (asset, candidate) => JSON.stringify([asset, candidate]);
const storageKey = "fforacle-unified-review-v2";
const pageSize = 48;
const collator = new Intl.Collator(undefined, {numeric: true});
const decisions = ["confirm", "revise", "keep-android"];
const picker = el("option"), viewPicker = el("view"), dialog = el("inspector");
let page = 0, active = null, option = null, point = null, sourcePin = null, targetPin = null;
let returnFocus, noticeTimer, storageAvailable = true;

function node(tag, text, cls) {
  const value = document.createElement(tag);
  if (text !== undefined) value.textContent = text;
  if (cls) value.className = cls;
  return value;
}

function notice(text) {
  const bar = el("notice");
  bar.textContent = text;
  bar.hidden = false;
  clearTimeout(noticeTimer);
  noticeTimer = setTimeout(() => { bar.hidden = true; }, 6500);
}

function entries() {
  return [...feedback.values()].filter(r => r.decision || r.instructions || r.directions.length);
}

function counters() {
  const count = entries().length;
  el("feedback-count").textContent = count ? count + " with feedback" : "";
  el("export").disabled = !count;
}

function save() {
  try { localStorage.setItem(storageKey, JSON.stringify(entries())); }
  catch {
    if (storageAvailable) notice("Browser storage unavailable. Export feedback before closing.");
    storageAvailable = false;
  }
  counters();
  scheduleFolderSave();
}

// Folder auto-save: pick a folder once (Chromium browsers); every change then rewrites one JSON file there.
const folderSupported = typeof window.showDirectoryPicker === "function";
const autosaveName = storageKey + ".json";
// var: save() can run during start-up, before this line executes.
var folder = null, pendingHandle = null, autosaveTimer = null, lastSaved = null;

function handleStore(mode, action) {
  return new Promise((resolve, reject) => {
    const open = indexedDB.open("fforacle-review", 1);
    open.onupgradeneeded = () => open.result.createObjectStore("handles");
    open.onerror = () => reject(open.error);
    open.onsuccess = () => {
      const tx = open.result.transaction("handles", mode), request = action(tx.objectStore("handles"));
      tx.oncomplete = () => resolve(request.result);
      tx.onerror = () => reject(tx.error);
    };
  });
}

function exportData() {
  return {format: "fforacle-asset-review", version: 2, page: document.title,
          saved: new Date().toISOString(), assets: entries()};
}

function autosaveStatus(problem) {
  const status = el("autosave-status"), button = el("autosave");
  if (!folderSupported) {
    button.hidden = true;
    status.textContent = "Folder auto-save needs Chrome or Edge; use Export feedback.";
    return;
  }
  if (problem) status.textContent = problem;
  else if (folder) status.textContent = "Auto-saving to " + folder.name + "/" + autosaveName +
    (lastSaved ? " · last saved " + lastSaved.toLocaleTimeString() : "");
  else status.textContent = pendingHandle ? "Auto-save paused until you resume it." : "Not auto-saving.";
  button.textContent = folder ? "Change folder…" : pendingHandle ? "Resume auto-save" : "Save to folder…";
}

async function writeFolder() {
  if (!folder) return;
  try {
    const file = await folder.getFileHandle(autosaveName, {create: true});
    const writer = await file.createWritable();
    await writer.write(JSON.stringify(exportData(), null, 2) + "\n");
    await writer.close();
    lastSaved = new Date();
    autosaveStatus();
  } catch (error) {
    pendingHandle = folder; folder = null;
    autosaveStatus("Auto-save stopped (" + error.message + "). Choose Resume auto-save.");
  }
}

function scheduleFolderSave() {
  if (!folder) return;
  clearTimeout(autosaveTimer);
  autosaveTimer = setTimeout(writeFolder, 500);
}

async function connectFolder(handle) {
  folder = handle; pendingHandle = null;
  try {
    const file = await (await handle.getFileHandle(autosaveName)).getFile();
    const data = JSON.parse(await file.text());
    if (data.format === "fforacle-asset-review" && Array.isArray(data.assets)) {
      importRows(data.assets);
      try { localStorage.setItem(storageKey, JSON.stringify(entries())); } catch {}
      counters(); renderCards();
    }
  } catch {}
  await writeFolder();
}

el("autosave").addEventListener("click", async () => {
  try {
    if (pendingHandle && !folder && await pendingHandle.requestPermission({mode: "readwrite"}) === "granted") {
      await connectFolder(pendingHandle);
      notice("Auto-save resumed.");
      return;
    }
    const handle = await window.showDirectoryPicker({id: "fforacle-review", mode: "readwrite"});
    await handleStore("readwrite", store => store.put(handle, storageKey));
    await connectFolder(handle);
    notice("Decisions now save automatically to " + handle.name + "/" + autosaveName + ".");
  } catch (error) {
    if (error.name !== "AbortError") notice("Could not use that folder. " + error.message);
  }
});

(async () => {
  if (folderSupported) {
    try {
      const handle = await handleStore("readonly", store => store.get(storageKey));
      if (handle) {
        if (await handle.queryPermission({mode: "readwrite"}) === "granted") await connectFolder(handle);
        else pendingHandle = handle;
      }
    } catch {}
  }
  autosaveStatus();
})();

function legacyRecord(asset, note) {
  return {asset, candidate: "legacy-feedback", label: "Earlier feedback", decision: "",
    instructions: typeof note.instructions === "string" ? note.instructions : "",
    directions: Array.isArray(note.references) ? note.references.map(reference => ({
      action: "inspect", text: "Earlier image reference", legacyReference: reference
    })) : []};
}

function importRows(rows) {
  if (!Array.isArray(rows)) throw new Error("Expected a feedback list.");
  const validated = rows.map(r => {
    if (!r || typeof r.asset !== "string" || typeof r.candidate !== "string" ||
        !Array.isArray(r.directions) || r.directions.some(d => !d || typeof d !== "object")) {
      throw new Error("A feedback entry is missing its asset, candidate, or directions.");
    }
    return {...r, instructions: typeof r.instructions === "string" ? r.instructions : "",
            decision: decisions.includes(r.decision) ? r.decision : ""};
  });
  for (const row of validated) {
    const k = key(row.asset, row.candidate), existing = feedback.get(k);
    if (!existing) {
      feedback.set(k, row);
      continue;
    }
    const unique = new Map([...existing.directions, ...row.directions].map(d => [JSON.stringify(d), d]));
    feedback.set(k, {...row, ...existing,
      instructions: [...new Set([existing.instructions, row.instructions].filter(Boolean))].join("\n\n"),
      decision: existing.decision || row.decision, directions: [...unique.values()]});
  }
}

try {
  const saved = localStorage.getItem(storageKey);
  if (saved) importRows(JSON.parse(saved));
  else {
    for (const previous of ["fforacle-unified-review-v1", "fforacle-tileset-expansion-review-20261121",
                            "fforacle-tileset-candidate-review-20261122"]) {
      const old = JSON.parse(localStorage.getItem(previous) || "{}");
      if (Array.isArray(old.notes)) importRows(old.notes
        .filter(pair => Array.isArray(pair) && typeof pair[0] === "string" && pair[1])
        .map(([asset, note]) => legacyRecord(asset, note)));
    }
    if (entries().length) save();
  }
} catch { storageAvailable = false; }

function selectOption(select, value, label) {
  const item = node("option", label);
  item.value = value;
  select.append(item);
}

assets.sort((a, b) => collator.compare(a.group, b.group) || collator.compare(a.id, b.id));
for (const group of new Set(assets.map(a => a.group))) selectOption(el("category"), group, group);
const searchIndex = new Map(assets.map(a => [a.id, [
  a.id, a.group, a.note, ...a.options.flatMap(o => [o.label, o.recipe, o.source, o.note, ...o.origins])
].join(" ").toLowerCase()]));

function imageElement(pic, label, lazy = false) {
  const image = node("img");
  image.src = pic.src;
  image.alt = label;
  if (lazy) image.loading = "lazy";
  image.decoding = "async";
  return image;
}

function unresolved(asset, candidate) {
  const record = feedback.get(key(asset.id, candidate.id));
  const revision = candidate.image?.revision || asset.original?.revision;
  if (record?.decision) return (record.decisionRevision || record.revision) !== revision;
  return candidate.status !== "Approved";
}

function matchingAssets() {
  const filter = el("filter").value, group = el("category").value;
  const query = el("search").value.trim().toLowerCase().split(/\s+/);
  const reviewed = new Set(entries().map(record => record.asset));
  return assets.filter(a => (!group || a.group === group) &&
    query.every(word => searchIndex.get(a.id).includes(word)) &&
    (filter === "all" || (filter === "candidates" && a.options.length > 0) ||
     (filter === "missing" && !a.options.length) || (filter === "feedback" && reviewed.has(a.id)) ||
     (filter === "unresolved" && a.options.some(o => unresolved(a, o))) || a.options.some(o => o.status === filter)));
}

function renderCards() {
  const filter = el("filter").value;
  const reviewed = new Set(entries().map(record => record.asset));
  const matches = matchingAssets();
  const count = Math.max(1, Math.ceil(matches.length / pageSize));
  page = Math.min(page, count - 1);
  el("page").textContent = (page + 1) + " / " + count;
  el("prev").disabled = !page;
  el("next").disabled = page + 1 >= count;
  el("result").textContent = matches.length.toLocaleString() + " matching assets";
  const cards = matches.slice(page * pageSize, (page + 1) * pageSize).map(asset => {
    const preferred = (filter === "unresolved" && asset.options.find(o => unresolved(asset, o))) ||
      asset.options.find(o => o.status === filter && o.image) ||
      asset.options.find(o => o.status === filter) || asset.options.find(o => o.image) || asset.options[0];
    const card = node("button", undefined, "card");
    const thumbs = node("span", undefined, "thumbs");
    for (const [pic, label] of [[asset.original, "Android"], [preferred?.image, "Candidate"]]) {
      const pane = node("span", undefined, "checker");
      pane.append(pic ? imageElement(pic, label, true) : node("small", label === "Android" ? "No original" : "No preview"));
      thumbs.append(pane);
    }
    const info = node("span", undefined, "card-info");
    const status = preferred?.status || "Without candidates";
    const tag = node("span", status, "tag");
    tag.dataset.status = status;
    info.append(node("strong", asset.id, "asset-id"), node("small", asset.group + " · " + asset.options.length + " options"), tag);
    if (reviewed.has(asset.id)) info.append(node("small", "Has feedback"));
    card.append(thumbs, info);
    card.addEventListener("click", () => openAsset(asset, preferred?.id));
    return card;
  });
  el("cards").replaceChildren(...cards);
}

function currentRecord() {
  return feedback.get(key(active.id, option.id)) || {
    asset: active.id, category: active.group, candidate: option.id, label: option.label,
    recipe: option.recipe || null, source: option.source || null, origins: option.origins || [],
    revision: option.image?.revision || active.original?.revision || null,
    decision: "", instructions: "", directions: []
  };
}

function updateRecord(changes) {
  const record = {...currentRecord(), ...changes};
  feedback.set(key(record.asset, record.candidate), record);
  save();
}

function describePin(pin) {
  const location = pin.side + " · (" + pin.x + ", " + pin.y + ")";
  return [location, pin.tile === null ? "" : "Tile " + pin.tile, ...pin.regions].filter(Boolean).join(" · ");
}

function drawFeedback() {
  const record = currentRecord();
  el("notes").value = record.instructions;
  for (const button of el("decisions").querySelectorAll("button")) {
    button.setAttribute("aria-pressed", String(Boolean(record.decision) && button.dataset.decision === record.decision));
    button.disabled = button.dataset.decision === "confirm" && !option.image;
  }
  const warning = el("revision-warning");
  const revision = option.image?.revision || active.original?.revision;
  warning.hidden = !record.revision || record.revision === revision;
  warning.textContent = "This preview changed since feedback was first saved. Check the recorded coordinates.";
  const directions = record.directions.map((d, index) => {
    const li = node("li", [d.action, d.source?.label, d.target?.label, d.text,
                           d.legacyReference?.replacement].filter(Boolean).join(" · "));
    const remove = node("button", "Remove");
    remove.setAttribute("aria-label", "Remove direction " + (index + 1));
    remove.addEventListener("click", () => {
      updateRecord({directions: currentRecord().directions.filter((_, i) => i !== index)});
      drawFeedback();
    });
    li.append(remove);
    return li;
  });
  const visible = new Set(active.options.map(o => o.id));
  for (const older of entries().filter(row => row.asset === active.id && row.candidate !== option.id && !visible.has(row.candidate))) {
    const details = node("details");
    details.append(node("summary", "Earlier feedback · " + older.label),
                   node("p", [older.decision, older.instructions].filter(Boolean).join(" · ")));
    for (const d of older.directions) {
      details.append(node("p", [d.action, d.source?.label, d.target?.label, d.text,
                                d.legacyReference?.replacement].filter(Boolean).join(" · ")));
    }
    const li = node("li", undefined, "muted");
    li.append(details);
    directions.push(li);
  }
  el("directions").replaceChildren(...directions);
  const templates = new Map();
  for (const entry of entries().reverse()) {
    for (const d of [...entry.directions].reverse()) {
      if (!d.action || d.legacyReference) continue;
      const source = d.source?.pin ? "" : d.source?.label || "";
      const target = d.target?.pin ? "" : d.target?.label || "";
      if (!d.text && !source && !target) continue;
      const value = JSON.stringify([d.action, source, target, d.text || ""]);
      if (!templates.has(value)) templates.set(value, [d.action, source, target, d.text].filter(Boolean).join(" · "));
    }
  }
  const reuse = el("reuse");
  reuse.replaceChildren();
  selectOption(reuse, "", "Choose a previous direction");
  for (const [value, label] of templates) selectOption(reuse, value, label);
  reuse.disabled = !templates.size;
}

function pane(pic, side, useGrid, viewLabel) {
  const figure = node("figure"), wrapper = node("div", undefined, "picture-wrap checker");
  figure.append(wrapper, node("figcaption", side));
  if (!pic) {
    wrapper.append(node("span", "Preview unavailable", "muted"));
    return figure;
  }
  const box = node("div", undefined, "picture-box"), image = imageElement(pic, side);
  const marker = node("span", undefined, "marker");
  marker.hidden = true;
  box.append(image);
  if (useGrid && el("grid").checked) box.append(node("span", undefined, "tile-grid"));
  box.append(marker);
  wrapper.append(box);
  image.addEventListener("click", event => {
    const bounds = image.getBoundingClientRect(), [width, height] = pic.size;
    const fx = (event.clientX - bounds.left) / bounds.width, fy = (event.clientY - bounds.top) / bounds.height;
    const x = Math.max(0, Math.min(width - 1, Math.floor(fx * width)));
    const y = Math.max(0, Math.min(height - 1, Math.floor(fy * height)));
    const regions = (pic.regions || []).filter(r => x >= r[1] && y >= r[2] && x < r[1] + r[3] && y < r[2] + r[4]);
    point = {side, view: viewLabel, revision: pic.revision, x, y, width, height,
             tile: useGrid ? Math.floor(16 * y / height) * 16 + Math.floor(16 * x / width) : null,
             regions: regions.map(r => r[0])};
    for (const previous of el("panes").querySelectorAll(".marker")) previous.hidden = true;
    marker.style.left = (100 * fx) + "%";
    marker.style.top = (100 * fy) + "%";
    marker.hidden = false;
    el("cursor").textContent = describePin(point);
    el("pin-source").disabled = el("pin-target").disabled = false;
  });
  return figure;
}

function renderPanes() {
  const view = option.views?.[Number(viewPicker.value) - 1];
  const pictures = view?.pictures || [
    {label: "Android original", picture: active.original},
    {label: "Selected candidate", picture: option.image},
    ...(option.donor ? [{label: "Mobile source", picture: option.donor}] : [])
  ];
  const tiles = !view && active.group === "Tilesets";
  const overlay = el("overlay");
  overlay.hidden = Boolean(view) || !active.original || !option.image ||
    !active.original.size.every((value, i) => value === option.image.size[i]);
  el("overlay-images").replaceChildren();
  if (overlay.open && !overlay.hidden) drawOverlay();
  el("grid").disabled = !tiles;
  el("panes").replaceChildren(...pictures.map(p => pane(p.picture, p.label, tiles, view?.label || "Sheets")));
  const notes = [option.status, option.source, option.note, option.error, ...(option.render_notes || []),
                 option.origins?.length ? "From " + option.origins.join(", ") : "", view?.note];
  const metrics = option.metrics;
  if (metrics && Number.isInteger(metrics.occupied) && Number.isInteger(metrics.missing)) {
    notes.push(metrics.missing + " unresolved cells out of " + metrics.occupied + " occupied cells");
  }
  el("option-info").replaceChildren(...notes.filter(Boolean).map(text => node("p", text)));
  point = null;
  el("pin-source").disabled = el("pin-target").disabled = true;
  el("cursor").textContent = "Click an image to select a pixel.";
}

function setOpacity() {
  const value = Number(el("opacity").value);
  const images = el("overlay-images").children;
  if (images.length === 2) {
    images[0].style.opacity = String(1 - value / 100);
    images[1].style.opacity = String(value / 100);
  }
  el("opacity-value").textContent = value + "%";
}

function drawOverlay() {
  const box = el("overlay-images");
  if (!active || !option || !el("overlay").open || el("overlay").hidden) {
    box.replaceChildren();
    return;
  }
  const candidate = imageElement(option.image, "Candidate overlay");
  candidate.className = "overlay-top";
  box.replaceChildren(imageElement(active.original, "Android overlay"), candidate);
  setOpacity();
}

el("overlay").addEventListener("toggle", drawOverlay);
el("opacity").addEventListener("input", setOpacity);

function resetDirection() {
  sourcePin = targetPin = null;
  for (const id of ["source", "target", "direction"]) el(id).value = "";
}

function switchOption() {
  option = active.options.find(o => o.id === picker.value) ||
    {id: "android-original", label: "Android original", status: "Without candidates", origins: [], image: null};
  viewPicker.replaceChildren();
  selectOption(viewPicker, "0", "Sheets");
  for (const [index, detail] of (option.views || []).entries()) selectOption(viewPicker, String(index + 1), detail.label);
  if (option.detail_only && option.views?.length) viewPicker.value = "1";
  viewPicker.disabled = !option.views?.length;
  resetDirection();
  renderPanes();
  drawFeedback();
}

function openAsset(asset, candidate) {
  active = asset;
  if (!dialog.open) returnFocus = document.activeElement;
  el("asset-title").textContent = asset.id;
  el("asset-group").textContent = asset.group;
  picker.replaceChildren();
  for (const o of asset.options) selectOption(picker, o.id, [
    o.label, o.source || o.origins[0], o.status === "Approved" ? "" : o.status
  ].filter(Boolean).join(" · "));
  if (!asset.options.length) selectOption(picker, "android-original", "Android original");
  if (candidate) picker.value = candidate;
  if (!dialog.open) dialog.showModal();
  switchOption();
}

function nextUnresolved() {
  if (["source", "target", "direction"].some(id => el(id).value.trim())) {
    notice("Add or clear the direction before moving to another candidate.");
    return;
  }
  const filter = el("filter").value;
  const eligible = new Set(matchingAssets().map(a => a.id));
  // Keep the current position even after its last pending decision removes it from the filter.
  const queue = assets.filter(a => eligible.has(a.id) || a === active)
    .flatMap(a => a.options.map(o => [a, o]));
  const start = queue.findIndex(([a, o]) => a === active && o === option);
  for (let step = 1; step <= queue.length; step++) {
    const [a, o] = queue[(start + step) % queue.length];
    if (!eligible.has(a.id) || (a === active && o === option) || !unresolved(a, o)) continue;
    if (["Draft", "Approved", "Saved option"].includes(filter) && o.status !== filter) continue;
    openAsset(a, o.id);
    return;
  }
  notice("No other unresolved candidate matches the current filters.");
}

el("advance").addEventListener("click", nextUnresolved);
el("reuse").addEventListener("change", event => {
  if (!event.target.value) return;
  if (["source", "target", "direction"].some(id => el(id).value.trim())) {
    notice("Add or clear the current direction before reusing another.");
  } else {
    const [action, source, target, text] = JSON.parse(event.target.value);
    resetDirection();
    el("action").value = action;
    el("source").value = source;
    el("target").value = target;
    el("direction").value = text;
    el("direction").focus();
  }
  event.target.value = "";
});

dialog.addEventListener("keydown", event => {
  if (event.repeat || event.ctrlKey || event.altKey || event.metaKey || event.shiftKey ||
      event.target.closest("input, textarea, select, [contenteditable=true]")) return;
  const shortcut = event.key.toLowerCase();
  if (shortcut === "n") { event.preventDefault(); nextUnresolved(); return; }
  const decision = {c: "confirm", r: "revise", k: "keep-android"}[shortcut];
  if (!decision) return;
  const button = el("decisions").querySelector('[data-decision="' + decision + '"]');
  if (!button.disabled) { event.preventDefault(); button.click(); }
});

for (const id of ["search", "category", "filter"]) el(id).addEventListener("input", () => { page = 0; renderCards(); });
el("prev").addEventListener("click", () => { page--; renderCards(); });
el("next").addEventListener("click", () => { page++; renderCards(); });
el("close").addEventListener("click", () => dialog.close());
dialog.addEventListener("close", () => {
  active = option = null;
  renderCards();
  if (returnFocus?.isConnected) returnFocus.focus();
});
picker.addEventListener("change", switchOption);
viewPicker.addEventListener("change", renderPanes);
el("grid").addEventListener("change", renderPanes);
el("notes").addEventListener("input", event => updateRecord({instructions: event.target.value}));
el("decisions").addEventListener("click", event => {
  const decision = event.target.closest("button")?.dataset.decision;
  if (decision === undefined) return;
  updateRecord({decision, decisionRevision: option.image?.revision || active.original?.revision || null});
  drawFeedback();
});
for (const side of ["source", "target"]) {
  el("pin-" + side).addEventListener("click", () => {
    if (!point) return;
    el(side).value = describePin(point);
    if (side === "source") sourcePin = point;
    else targetPin = point;
  });
}
el("add-direction").addEventListener("click", () => {
  const readPin = (id, pin) => {
    const label = el(id).value.trim();
    return label ? {label, pin: pin && label === describePin(pin) ? pin : null} : null;
  };
  const direction = {action: el("action").value, source: readPin("source", sourcePin),
    target: readPin("target", targetPin), text: el("direction").value.trim(),
    revision: option.image?.revision || null};
  if (!(direction.source || direction.target || direction.text)) {
    el("direction").focus();
    return;
  }
  updateRecord({directions: [...currentRecord().directions, direction]});
  resetDirection();
  drawFeedback();
});

el("import").addEventListener("click", () => el("feedback-file").click());
el("feedback-file").addEventListener("change", async event => {
  const file = event.target.files[0];
  if (!file) return;
  try {
    const data = JSON.parse(await file.text());
    if (data.format !== "fforacle-asset-review" || ![1, 2].includes(data.version) || !Array.isArray(data.assets)) {
      throw new Error("Expected an FFOracle feedback export.");
    }
    const records = data.version === 2 ? data.assets : data.assets.map(row => legacyRecord(row.asset, row));
    importRows(records);
    save();
    renderCards();
    notice(records.length + " feedback entries imported.");
  } catch (error) { notice("Import failed. " + error.message); }
  finally { event.target.value = ""; }
});
el("export").addEventListener("click", () => {
  const data = exportData();
  const link = node("a");
  link.href = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2) + "\n"], {type: "application/json"}));
  link.download = storageKey + "-" + new Date().toISOString().slice(0, 10) + ".json";
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
});
counters();
renderCards();
