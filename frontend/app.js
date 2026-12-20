"use strict";
const API = window.BLANKET_API || "";
const $ = (s) => document.querySelector(s);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const ROAD = 1.35;

let S = null;               // latest full state
let seq = null;
let view = "volunteer";
let lastEventSk = null;
let clockSkew = 0;
let plan = null;            // current proposed run
let reportPin = null;       // {lat,lng} for a street report
let pushMode = false;
const choice = {};          // bundleId -> chosen target, survives re-renders
const sims = {};            // claimId -> interval id for simulated drives
const codeOpen = {};        // claimId -> true when the code box is open

// ---------- identity: who is acting on this screen ----------
const me = () => $("#volName").value.trim();
function actor(forView = view) {
  if (forView === "volunteer") return me() ? `volunteer:${me()}` : "";
  if (forView === "shelter") return `shelter:${$("#caretakerOf").value || "S1"}`;
  return "coordinator:hq";
}

// ---------- api ----------
async function api(path, body, who = actor()) {
  const headers = { "content-type": "application/json" };
  if (who) headers["x-actor"] = who;
  const res = await fetch(API + path, body === undefined ? { headers } : { method: "POST", headers, body: JSON.stringify(body) });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) { const e = new Error(data.message || res.statusText); e.data = data; e.status = res.status; throw e; }
  return data;
}

function toast(html, kind = "", ms = 5000) {
  const el = document.createElement("div");
  el.className = `toast ${kind}`;
  el.innerHTML = html;
  $("#toasts").appendChild(el);
  setTimeout(() => el.remove(), ms);
  return el;
}

async function act(fn, okMsg) {
  try {
    const out = await fn();
    if (okMsg) toast(typeof okMsg === "function" ? okMsg(out) : okMsg, "good", 3000);
    return out;
  } catch (e) { conflictToast(e); } finally { await poll(true); }
}

function conflictToast(e) {
  const d = e.data || {};
  if (d.error === "denied") {
    toast(`<b>🛡️ Blocked by a Cedar policy</b><div class="sub">${esc(d.message)}</div>`, "bad", 8000);
    return;
  }
  let html = `<b>${esc(e.message)}</b>`;
  if (d.alternatives && d.alternatives.length) {
    if (d.error === "bundle_taken") {
      html += `<div class="sub">Same item, nearest first:</div><div class="alts">` + d.alternatives.map((a) =>
        `<button class="btn small" data-alt-bundle="${esc(a.bundleId)}">${esc(a.bundleId)} · ${a.qty} at ${esc(a.pointName)} (${a.km} km)</button>`).join("") + "</div>";
    } else {
      html += `<div class="sub">These still need it, coldest first:</div><div class="alts">` + d.alternatives.map((a) =>
        `<div class="sub">${esc(a.name)} · needs ${a.open} · feels ${a.feelsMinC ?? a.minTempC ?? "?"}°C</div>`).join("") + "</div>";
    }
  }
  if (d.failedBundle || d.failedShelter) html += `<div class="alts"><button class="btn small warm" data-replan="1">Plan again</button></div>`;
  const el = toast(html, "bad", 9000);
  el.querySelectorAll("[data-alt-bundle]").forEach((b) => b.addEventListener("click", () => { el.remove(); claimBundle(b.dataset.altBundle); }));
  el.querySelectorAll("[data-replan]").forEach((b) => b.addEventListener("click", () => { el.remove(); planRun(); }));
}

// ---------- live sync: server push, with polling as the fallback ----------
let failing = 0;
async function poll(force = false) {
  try {
    const data = await api(`/api/state${!force && seq !== null ? `?since=${seq}` : ""}`, undefined, actor());
    failing = 0;
    setLive(true);
    if (data.unchanged) return;
    seq = data.seq;
    clockSkew = data.serverTime * 1000 - Date.now();
    S = data;
    render();
  } catch (e) {
    if (++failing > 1) setLive(false);
  }
}
function setLive(on) {
  $("#live").className = `live ${on ? "on" : "off"}`;
  const backend = S?.backend ? ` · ${S.backend === "memory" ? "in-memory" : S.backend}` : "";
  $("#liveText").textContent = on ? `${pushMode ? "live push" : "live"} · #${seq ?? 0}${backend}` : "offline, retrying";
}
let streamFailures = 0;
function startStream() {
  // Server push where the host supports it (local server). Behind API Gateway there is no
  // stream, so after a few misses we stay on polling, which is always running anyway.
  if (!window.EventSource || streamFailures > 3) return;
  const es = new EventSource(API + "/api/stream");
  es.onopen = () => { pushMode = true; streamFailures = 0; setLive(true); };
  es.onmessage = (m) => {
    try { const d = JSON.parse(m.data); if (d.seq !== seq) poll(true); } catch { /* ignore */ }
  };
  es.onerror = () => { pushMode = false; streamFailures += 1; es.close(); setTimeout(startStream, 5000); };
}

// ---------- helpers ----------
const nowS = () => (Date.now() + clockSkew) / 1000;
const point = (id) => S.points.find((p) => p.id === id);
const target = (id) => S.shelters.find((s) => s.id === id);
const ITEMS = () => S.items;
const feels = (s) => s?.feelsMinC ?? s?.minTempC;
const tempColour = (t) => (t == null ? "#4c9bf5" : t <= 2 ? "#a04df0" : t <= 4 ? "#7d5cf0" : t <= 7 ? "#5d7cf2" : "#4c9bf5");
function km(a, b) {
  const R = 6371, r = (x) => (x * Math.PI) / 180;
  const dLat = r(b.lat - a.lat), dLng = r(b.lng - a.lng);
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(r(a.lat)) * Math.cos(r(b.lat)) * Math.sin(dLng / 2) ** 2;
  return 2 * R * Math.asin(Math.sqrt(h));
}
const mmss = (sec) => { sec = Math.max(0, Math.floor(sec)); return `${Math.floor(sec / 60)}:${String(sec % 60).padStart(2, "0")}`; };
const hhmm = (ts) => new Date(ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
function position(c) {
  if (c.lastLat != null) return { lat: c.lastLat, lng: c.lastLng };
  const p = point(c.pointId);
  return p ? { lat: p.lat, lng: p.lng } : null;
}
function etaMin(c) {
  const pos = position(c), t = target(c.shelterId);
  if (!pos || !t) return null;
  const speed = S.vehicles[c.vehicle || $("#vehicle").value || "scooter"]?.kmh || 20;
  return Math.max(1, Math.round((km(pos, t) * ROAD / speed) * 60));
}
const live = (c) => ["active", "picked"].includes(c.status);
const kindIcon = (t) => (t?.kind === "street" ? "🛏️" : "🏠");

// ---------- map ----------
const map = L.map("map", { zoomControl: true }).setView([28.64, 77.22], 11);
L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
  attribution: "&copy; OpenStreetMap contributors", maxZoom: 18, className: "soft-tiles",
}).addTo(map);
const layer = L.layerGroup().addTo(map);
const planLayer = L.layerGroup().addTo(map);
const pinLayer = L.layerGroup().addTo(map);

function drawMap() {
  layer.clearLayers();
  for (const p of S.points) {
    const avail = S.bundles.filter((b) => b.pointId === p.id && b.status === "available");
    const qty = avail.reduce((n, b) => n + b.qty, 0);
    L.marker([p.lat, p.lng], { icon: L.divIcon({ className: "", html: `<div class="pin pt">${qty}</div>`, iconSize: [30, 30] }) })
      .bindPopup(`<b>${esc(p.name)}</b><br>${avail.length} bundles, ${qty} items waiting`).addTo(layer);
  }
  for (const s of S.shelters) {
    const open = Object.values(s.open).reduce((a, b) => a + b, 0);
    if (s.kind === "street") {
      L.marker([s.lat, s.lng], { icon: L.divIcon({ className: "", html: `<div class="pin st ${open ? "" : "done"}">${s.people}</div>`, iconSize: [28, 28] }) })
        .bindPopup(`<b>${esc(s.name)}</b><br>${s.people} people sleeping outside${s.children ? `, ${s.children} children` : ""}<br>Feels ${feels(s) ?? "?"}°C · reported by ${esc(s.reportedBy)}<br>${open ? `Still needs ${open} items` : "Covered"} · report expires ${hhmm(s.expiresAt)}`).addTo(layer);
      continue;
    }
    const size = 26 + Math.min(22, open / 4);
    L.marker([s.lat, s.lng], { icon: L.divIcon({ className: "", html: `<div class="pin sh" style="width:${size}px;height:${size}px;background:${tempColour(feels(s))}">${feels(s) ?? "?"}°</div>`, iconSize: [size, size] }) })
      .bindPopup(`<b>${esc(s.name)}</b><br>Feels ${feels(s) ?? "?"}°C tonight${s.coldClass ? ` · ${esc(s.coldClass)}` : ""}${s.fogClass ? ` · ${esc(s.fogClass)}` : ""}<br>Still needs ${open} items`).addTo(layer);
  }
  for (const c of S.claims.filter(live)) {
    const p = point(c.pointId), t = target(c.shelterId);
    if (!p || !t) continue;
    L.polyline([[p.lat, p.lng], [t.lat, t.lng]], { color: c.redirect ? "#e5484d" : "#ff9020", weight: c.volunteer === me() ? 4 : 2.5, dashArray: "6 7", opacity: 0.85 })
      .bindTooltip(`${esc(c.volunteer)}: ${c.qty} × ${ITEMS()[c.item]}`).addTo(layer);
    if (c.lastLat != null) {
      const eta = etaMin(c);
      L.marker([c.lastLat, c.lastLng], { icon: L.divIcon({ className: "", html: `<div class="pin vol ${c.overdue ? "late" : ""}">${esc(c.volunteer.slice(0, 1).toUpperCase())}</div>`, iconSize: [24, 24] }), zIndexOffset: 1000 })
        .bindTooltip(`${esc(c.volunteer)} → ${esc(t.name)} · ETA ${eta} min`, { permanent: c.volunteer === me(), direction: "top", offset: [0, -10] }).addTo(layer);
    }
  }
}

function drawPlan() {
  planLayer.clearLayers();
  if (!plan || !plan.path) return;
  const pts = plan.path.map((p) => [p.lat, p.lng]);
  L.polyline(pts, { color: "#6a4fe0", weight: 5, opacity: 0.9, dashArray: "2 9", lineCap: "round" }).addTo(planLayer);
  pts.slice(1).forEach((p, i) => L.marker(p, { icon: L.divIcon({ className: "", html: `<div class="pin step">${i === 0 ? "P" : i}</div>`, iconSize: [22, 22] }) }).addTo(planLayer));
  map.fitBounds(L.latLngBounds(pts).pad(0.25));
}

map.on("click", (e) => {
  if ($("#reportForm").classList.contains("hidden")) return;
  setPin(e.latlng.lat, e.latlng.lng, "pinned on map");
});
function setPin(lat, lng, how) {
  reportPin = { lat, lng };
  pinLayer.clearLayers();
  L.marker([lat, lng], { icon: L.divIcon({ className: "", html: `<div class="pin st">?</div>`, iconSize: [28, 28] }) }).addTo(pinLayer);
  $("#rpWhere").textContent = `${lat.toFixed(4)}, ${lng.toFixed(4)} (${how})`;
  $("#rpSend").disabled = false;
  $("#mapNote").classList.add("hidden");
}

// ---------- render ----------
function render() {
  if (!S) return;
  $("#leaseMins").textContent = Math.round(S.leaseSeconds / 60);
  fillVehicles();
  drawMap();
  renderTonight();
  renderVolunteer();
  renderShelter();
  renderCoord();
  setLive(true);
}

function fillVehicles() {
  const sel = $("#vehicle");
  if (sel.options.length) return;
  sel.innerHTML = Object.entries(S.vehicles).map(([k, v]) => `<option value="${k}">${v.label} · up to ${v.capacity} items</option>`).join("");
  sel.value = localStorage.getItem("br.vehicle") || "scooter";
}

function renderTonight() {
  const places = S.shelters.filter((s) => feels(s) != null && !s.expired);
  if (!places.length) { $("#tonight").innerHTML = ""; return; }
  const coldest = places.reduce((a, b) => (feels(a) <= feels(b) ? a : b));
  const fog = places.filter((s) => s.fogClass).map((s) => s.fogClass);
  const worstFog = ["very dense fog", "dense fog", "moderate fog", "shallow fog"].find((f) => fog.includes(f));
  const sample = places.some((s) => !s.weatherAt);
  $("#tonight").innerHTML = `<span class="pill cold">❄ feels ${feels(coldest)}°C at ${esc(coldest.name)}</span>
    ${coldest.coldClass ? `<span class="pill bad">${esc(coldest.coldClass)}</span>` : ""}
    ${worstFog ? `<span class="pill fog">🌫 ${esc(worstFog)} tonight</span>` : ""}
    ${sample ? `<span class="sub" title="Press 'Refresh tonight's weather' for live Open-Meteo data">sample weather</span>` : `<span class="sub">Open-Meteo</span>`}`;
}

function targetOptions(item, qty, selected) {
  const opts = S.shelters.filter((s) => !s.expired && s.open[item] >= qty).sort((a, b) => b.urgency - a.urgency);
  if (!opts.length) return null;
  const sel = opts.some((s) => s.id === selected) ? selected : opts[0].id;
  return opts.map((s) => `<option value="${s.id}" ${s.id === sel ? "selected" : ""}>${kindIcon(s)} ${esc(s.name)} · needs ${s.open[item]} · feels ${feels(s) ?? "?"}°C</option>`).join("");
}

function renderVolunteer() {
  const name = me();
  const mine = S.claims.filter((c) => c.volunteer === name && live(c));
  const done = S.claims.filter((c) => c.volunteer === name && c.status === "delivered").length;
  if (!name) {
    $("#myRuns").innerHTML = `<p class="hint">Add your name above to plan or claim a run.</p>`;
  } else if (!mine.length) {
    $("#myRuns").innerHTML = done
      ? `<p class="hint">Nothing on the road. You delivered ${done} bundle${done > 1 ? "s" : ""} tonight, thank you. Plan another run?</p>`
      : `<p class="hint">No runs yet. Press <b>Plan my run</b> or pick a bundle below.</p>`;
  } else {
    const groups = {};
    for (const c of mine) (groups[c.runId || c.id] ||= []).push(c);
    $("#myRuns").innerHTML = Object.entries(groups).map(([gid, list]) => runCard(gid, list)).join("");
  }

  const groups = {};
  for (const b of S.bundles) (groups[b.pointId] ||= []).push(b);
  $("#bundleList").innerHTML = Object.entries(groups).map(([pid, list]) => {
    const p = point(pid);
    return `<div class="group-h">${esc(p?.name)}</div>` + list.sort((a, b) => a.id.localeCompare(b.id)).map((b) => {
      if (b.status !== "available") {
        return `<div class="card slim"><div class="row"><div class="grow"><div class="title">${b.qty} × ${ITEMS()[b.item]}</div>
          <div class="sub">${b.id} · ${b.status === "delivered" ? "delivered" : `with ${esc(b.holder)}`}</div></div>
          <span class="pill ${b.status}">${b.status}</span></div></div>`;
      }
      const opts = targetOptions(b.item, b.qty, choice[b.id]);
      return `<div class="card slim"><div class="row"><div class="grow"><div class="title">${b.qty} × ${ITEMS()[b.item]}</div><div class="sub">${b.id}${b.donor ? ` · from ${esc(b.donor)}` : ""}</div></div>
        <span class="pill">available</span></div>
        ${opts ? `<div class="claimrow"><select data-choice="${b.id}" aria-label="Deliver to">${opts}</select>
          <button class="btn small warm" data-claim="${b.id}" ${name ? "" : "disabled"}>Claim</button></div>`
          : `<div class="sub">Nobody needs this right now.</div>`}</div>`;
    }).join("");
  }).join("");
}

function itemsText(list) {
  const sum = {};
  for (const l of list) sum[l.item] = (sum[l.item] || 0) + l.qty;
  return Object.entries(sum).map(([k, q]) => `${q} × ${ITEMS()[k]}`).join(", ");
}

function stopOrder(from, ids) {
  const out = [], left = ids.slice();
  let cur = from;
  while (left.length) {
    left.sort((a, b) => km(cur, target(a) || cur) - km(cur, target(b) || cur));
    const nxt = left.shift();
    out.push(nxt);
    cur = target(nxt) || cur;
  }
  return out;
}

function runCard(gid, list) {
  const p = point(list[0].pointId);
  const active = list.filter((c) => c.status === "active");
  const picked = list.filter((c) => c.status === "picked");
  const lease = active.find((c) => c.leaseUntil)?.leaseUntil;
  const stops = {};
  for (const c of list) (stops[c.shelterId] ||= []).push(c);
  const here = picked[0] ? position(picked[0]) : p;
  const order = stopOrder(here || p, Object.keys(stops));
  const overdue = list.filter((c) => c.overdue);
  const vehicle = S.vehicles[list[0].vehicle]?.label;
  const title = list[0].runId ? `Run ${esc(gid)}` : `Bundle ${esc(list[0].bundleId)}`;
  const drive = picked.length && !active.length
    ? (sims[gid] ? `<button class="btn small ghost" data-stopsim="${esc(gid)}">⏸ Stop drive</button>`
      : `<button class="btn small ghost" data-sim="${esc(gid)}" title="Demo: move along the route and share the position">▶ Simulate drive</button>`) : "";
  return `<div class="card mine"><div class="row"><div class="grow">
      <div class="title">${title} · pick up at ${esc(p?.name)}</div>
      <div class="sub">${active.length ? `Held for you for <span class="timer" data-until="${lease}">${mmss(lease - nowS())}</span>. Pick up before it runs out.` : "On the road"}${vehicle ? ` · ${esc(vehicle)}` : ""}</div></div>
      ${active.length ? `<button class="btn small ok" data-pickup-all="${active.map((c) => c.id).join(",")}">Picked up${active.length > 1 ? " all" : ""}</button>` : drive}</div>
    ${overdue.length ? `<div class="redirect-box">No update from you for a while. Are you OK? <button class="btn small ok" data-checkin="${overdue.map((c) => c.id).join(",")}">I'm safe</button></div>` : ""}
    ${order.map((sid) => stopBlock(gid, sid, stops[sid])).join("")}</div>`;
}

function stopBlock(gid, sid, claims) {
  const t = target(sid);
  const street = t?.kind === "street";
  const key = `${gid}:${sid}`;
  const ids = claims.map((c) => c.id).join(",");
  const eta = etaMin(claims[0]);
  const allPicked = claims.every((c) => c.status === "picked");
  const redirects = claims.filter((c) => c.redirect).map((c) => `<div class="redirect-box">⚠ ${esc(c.redirect.reason)} (${c.qty} × ${ITEMS()[c.item]}).
      ${c.redirect.suggestName ? `Take it to <b>${esc(c.redirect.suggestName)}</b> instead?` : "No other place needs it right now."}
      <div class="claimrow">${c.redirect.suggestName ? `<button class="btn small warm" data-redirect="${c.id}">Reroute</button>` : ""}<span class="sub">or deliver as planned</span></div></div>`).join("");
  let actions;
  if (!allPicked) {
    actions = `<button class="btn small ghost" data-release="${ids}">Release${claims.length > 1 ? " these" : ""}</button>`;
  } else if (street) {
    actions = `<button class="btn small ok" data-deliver="${ids}" data-key="${esc(key)}" data-street="1">Handed over</button>`;
  } else if (codeOpen[key]) {
    actions = `<input class="code" maxlength="4" inputmode="numeric" placeholder="Code" data-code-for="${esc(key)}" data-ids="${ids}" aria-label="Handoff code from the caretaker">
      <button class="btn small ok" data-deliver="${ids}" data-key="${esc(key)}">Confirm handoff</button><button class="btn small ghost" data-cancel-code="${esc(key)}">Cancel</button>
      <span class="sub">Ask the caretaker for tonight's 4-digit code.</span>`;
  } else {
    actions = `<button class="btn small ok" data-deliver="${ids}" data-key="${esc(key)}">Deliver here</button>`;
  }
  return `<div class="leg ${claims.some((c) => c.redirect) ? "alert" : ""}">
    <div class="title">→ ${kindIcon(t)} ${esc(t?.name)} <span class="pill ${allPicked ? "picked" : "claimed"}">${allPicked ? "on the way" : "claimed"}</span></div>
    <div class="sub">${itemsText(claims)}${eta ? ` · ETA ${eta} min` : ""}${feels(t) != null ? ` · feels ${feels(t)}°C` : ""}${street && t.children ? ` · ${t.children} children` : ""}</div>
    ${t?.fogClass ? `<div class="sub fogline">🌫 ${esc(t.fogClass)} expected here tonight: ride slowly, lights on.</div>` : ""}
    ${redirects}
    <div class="claimrow">${actions}</div></div>`;
}

function renderShelter() {
  const real = S.shelters.filter((s) => s.kind !== "street").sort((a, b) => a.name.localeCompare(b.name));
  const ct = $("#caretakerOf"), pick = $("#shelterPick");
  const ctVal = ct.value || localStorage.getItem("br.caretaker") || real[0]?.id;
  ct.innerHTML = real.map((s) => `<option value="${s.id}" ${s.id === ctVal ? "selected" : ""}>${esc(s.name)}</option>`).join("");
  const showVal = pick.value || ctVal;
  pick.innerHTML = real.map((s) => `<option value="${s.id}" ${s.id === showVal ? "selected" : ""}>${esc(s.name)}</option>`).join("");
  const s = target(pick.value);
  if (!s) return;
  const own = s.id === ct.value;
  const ranked = S.shelters.filter((x) => !x.expired).sort((a, b) => b.urgency - a.urgency);
  const rank = ranked.findIndex((x) => x.id === s.id) + 1;
  const rankText = rank === 1 ? "most urgent place tonight" : `#${rank} of ${ranked.length} by urgency tonight`;
  $("#shelterHead").innerHTML = `<div class="card ${own ? "" : "warnbox"}"><div class="row"><div class="grow">
    <div class="title">${esc(s.name)}</div><div class="sub">${own ? "Your shelter" : "Not your shelter: you can look, but Cedar policy lets only its own caretaker change it"} · ${rankText}</div></div>
    <span class="pill cold">feels ${feels(s) ?? "?"}°C</span></div>
    ${s.coldClass || s.fogClass ? `<div class="sub">${[s.coldClass, s.fogClass].filter(Boolean).map(esc).join(" · ")} tonight</div>` : ""}</div>`;
  $("#codeBox").innerHTML = s.handoffCode
    ? `<div class="card codecard"><div class="row"><div class="grow"><div class="sub">Handoff code tonight: tell it to the driver in person</div>
        <div class="bigcode">${esc(s.handoffCode)}</div></div><button class="btn small ghost" data-rotate="${s.id}">New code</button></div></div>`
    : `<div class="card slim"><div class="sub">🛡️ This shelter's handoff code is hidden from you (Cedar policy: only its caretaker and coordinators can see it).</div></div>`;
  const incoming = {};
  for (const c of S.claims.filter((c) => c.shelterId === s.id && live(c))) (incoming[c.runId || c.id] ||= []).push(c);
  $("#incoming").innerHTML = Object.values(incoming).length ? Object.values(incoming).map((list) => {
    const c = list[0];
    const eta = etaMin(c);
    const onRoad = list.every((x) => x.status === "picked");
    return `<div class="card slim"><div class="row"><div class="grow"><div class="title">${esc(c.volunteer)} · ${itemsText(list)}</div>
      <div class="sub">${onRoad ? `On the road${c.lastLat != null ? " · live location" : ""}` : "Claimed, not picked up yet"}${list.some((x) => x.redirect) ? " · offered a reroute" : ""}</div></div>
      ${onRoad && eta ? `<span class="pill picked">ETA ${eta} min</span>` : ""}</div></div>`;
  }).join("") : `<p class="hint">Nobody is on the way yet.</p>`;
  if (!$("#needsTable").contains(document.activeElement)) {
    $("#needsTable").innerHTML = `<tr><th>Item</th><th>Need</th><th>Coming</th><th>Got</th><th>Open</th><th></th></tr>` +
      Object.keys(ITEMS()).map((k) => `<tr><td>${ITEMS()[k]}</td>
        <td><input type="number" min="0" max="2000" value="${s.needs[k]}" data-need="${k}" aria-label="Need for ${ITEMS()[k]}"></td>
        <td class="num">${s.pledged[k]}</td><td class="num">${s.delivered[k]}</td><td class="num"><b>${s.open[k]}</b></td>
        <td><button class="btn small" data-save="${k}">Save</button></td></tr>`).join("");
  }
}

function renderCoord() {
  let delivered = 0, inflight = 0, open = 0;
  for (const s of S.shelters) for (const k in s.open) { delivered += s.delivered[k]; inflight += s.pledged[k]; open += s.open[k]; }
  const conflicts = S.events.filter((e) => e.kind === "conflict").length;
  const denied = S.events.filter((e) => e.kind === "denied").length;
  const verified = S.claims.filter((c) => c.status === "delivered" && c.verified).length;
  const streets = S.shelters.filter((s) => s.kind === "street" && !s.expired).length;
  const overdue = S.claims.filter((c) => c.overdue).length;
  $("#kpis").innerHTML = `
    <div class="kpi warm"><b>${delivered}</b><span>items delivered · ${verified} verified handoffs</span></div>
    <div class="kpi"><b>${inflight}</b><span>items on the road</span></div>
    <div class="kpi"><b>${open}</b><span>still needed tonight</span></div>
    <div class="kpi"><b>${conflicts}</b><span>double claims stopped</span></div>
    <div class="kpi"><b>${streets}</b><span>street reports open</span></div>
    <div class="kpi ${overdue ? "alarm" : ""}"><b>${overdue}</b><span>runs gone quiet</span></div>
    <div class="kpi"><b>${denied}</b><span>actions blocked by Cedar</span></div>
    <div class="kpi"><b>${S.claims.filter(live).length}</b><span>live claims</span></div>`;
  const store = { localstack: "LocalStack", "dynamodb-local": "Amazon DynamoDB local", memory: "in-memory emulator" }[S.backend] || "Amazon DynamoDB";
  $("#stack").innerHTML = `<span><b>Under the hood</b></span>
    <span>Data: DynamoDB API · ${esc(store)} · transactions with condition expressions</span>
    <span>Access: Cedar policies · ${denied} blocked tonight</span>
    <span>Dispatcher: Strands Agents</span>`;
  $("#shelterBoard").innerHTML = S.shelters.map((s) => {
    const need = Object.values(s.needs).reduce((a, b) => a + b, 0) || 1;
    const d = Object.values(s.delivered).reduce((a, b) => a + b, 0);
    const p = Object.values(s.pledged).reduce((a, b) => a + b, 0);
    const o = Object.values(s.open).reduce((a, b) => a + b, 0);
    const gaps = Object.keys(s.open).filter((k) => s.open[k] > 0).map((k) => `${s.open[k]} ${ITEMS()[k].toLowerCase()}`).join(", ");
    const quiet = S.claims.filter((c) => c.shelterId === s.id && c.overdue).map((c) => c.volunteer);
    return `<div class="card slim ${s.kind === "street" ? "street" : ""}"><div class="row"><div class="grow"><div class="title">${kindIcon(s)} ${esc(s.name)}</div>
      <div class="sub">${s.kind === "street" ? `${s.people} people outside · expires ${hhmm(s.expiresAt)} · ` : ""}${gaps || "fully covered"}</div>
      ${quiet.length ? `<div class="sub late">⚠ No update from ${quiet.map(esc).join(", ")}: call them</div>` : ""}</div>
      <span class="pill cold">${feels(s) ?? "?"}°C</span>${s.fogClass ? `<span class="pill fog">🌫</span>` : ""}<span class="pill">${o} open</span></div>
      <div class="bar"><i class="d" style="width:${(100 * d) / need}%"></i><i class="p" style="width:${(100 * p) / need}%"></i></div></div>`;
  }).join("");
  const top = S.events[0]?.sk;
  $("#ledger").innerHTML = S.events.map((e) => `<li class="${lastEventSk && e.sk > lastEventSk ? "fresh" : ""}">
    <time>${hhmm(e.at)}</time><span class="k ${e.kind}">${e.kind}</span><span>${esc(e.message)}</span></li>`).join("");
  lastEventSk = top;
  const pt = $("#inPoint"), it = $("#inItem");
  if (!pt.options.length) {
    pt.innerHTML = S.points.map((p) => `<option value="${p.id}">${esc(p.name)}</option>`).join("");
    it.innerHTML = Object.entries(ITEMS()).map(([k, v]) => `<option value="${k}">${v}</option>`).join("");
  }
}

// ---------- volunteer actions ----------
function claimBundle(bundleId) {
  if (!me()) { toast("Add your name first", "bad"); $("#volName").focus(); return; }
  const b = S.bundles.find((x) => x.id === bundleId);
  const sel = document.querySelector(`[data-choice="${bundleId}"]`);
  const shelterId = sel?.value || S.shelters.filter((s) => !s.expired && s.open[b.item] >= b.qty).sort((a, c) => c.urgency - a.urgency)[0]?.id;
  if (!shelterId) { toast("Nobody needs that bundle right now", "bad"); return; }
  act(() => api("/api/claims", { bundleId, shelterId }), `Claimed ${bundleId}. It's held for you.`);
}

let myPos = null;
async function planRun() {
  if (!me()) { toast("Add your name first", "bad"); $("#volName").focus(); return; }
  const body = { vehicle: $("#vehicle").value };
  if (myPos) Object.assign(body, myPos);
  try {
    plan = await api("/api/plan", body);
  } catch (e) { conflictToast(e); return; }
  if (!plan.legs?.length) { $("#planOut").innerHTML = `<p class="hint">${esc(plan.message)}</p>`; plan = null; drawPlan(); return; }
  $("#planOut").innerHTML = `<div class="card plan"><div class="title">Your run</div><p class="sub">${esc(plan.why)}</p>
    <ol class="stops"><li><b>Pick up</b> at ${esc(plan.pointName)}: ${itemsText(plan.legs)} (${plan.legs.length} bundle${plan.legs.length > 1 ? "s" : ""})</li>
    ${plan.stops.map((s) => `<li>${s.kind === "street" ? "🛏️" : "🏠"} <b>${esc(s.name)}</b> (feels ${s.feelsMinC ?? "?"}°C): ${itemsText(s.items)}</li>`).join("")}</ol>
    <div class="row gap"><button class="btn warm" id="claimRun">Claim whole run</button><button class="btn ghost" id="dropPlan">Not now</button></div>
    <p class="hint">All bundles are claimed together or none are, so you never set out for half a run.</p></div>`;
  drawPlan();
  $("#dropPlan").onclick = () => { plan = null; $("#planOut").innerHTML = ""; drawPlan(); };
  $("#claimRun").onclick = () => act(async () => {
    const out = await api("/api/runs", { vehicle: plan.vehicle, legs: plan.legs.map((l) => ({ bundleId: l.bundleId, shelterId: l.shelterId })) });
    plan = null; $("#planOut").innerHTML = ""; drawPlan();
    return out;
  }, (out) => out ? `Run ${esc(out.runId)} claimed: ${out.claimIds.length} bundles held for you.` : "");
}

function simulate(gid) {
  const inRun = () => S.claims.filter((c) => (c.runId || c.id) === gid && c.status === "picked");
  const first = inRun();
  if (!first.length) return;
  const from = position(first[0]);
  const to = stopOrder(from, [...new Set(first.map((c) => c.shelterId))]).map(target)[0];
  if (!from || !to) return;
  let step = 0;
  const steps = 16;
  sims[gid] = setInterval(async () => {
    step += 1;
    const f = step / steps;
    const pos = { lat: from.lat + (to.lat - from.lat) * f, lng: from.lng + (to.lng - from.lng) * f };
    await Promise.all(inRun().map((c) => api(`/api/claims/${c.id}/location`, pos, actor("volunteer")).catch(() => {})));
    if (step >= steps) {
      clearInterval(sims[gid]); delete sims[gid];
      toast(`Arrived at ${esc(to.name)}. ${to.kind === "street" ? "Hand the bundles over, then press Handed over." : "Ask the caretaker for tonight's handoff code."}`, "good", 6000);
      if (to.kind !== "street") codeOpen[`${gid}:${to.id}`] = true;
      render();
    }
  }, 900);
  render();
}

async function deliver(btn) {
  const key = btn.dataset.key, ids = btn.dataset.deliver.split(",");
  if (!btn.dataset.street && !codeOpen[key]) { codeOpen[key] = true; render(); document.querySelector(`[data-code-for="${CSS.escape(key)}"]`)?.focus(); return; }
  const code = document.querySelector(`[data-code-for="${CSS.escape(key)}"]`)?.value?.trim();
  if (!btn.dataset.street && !/^\d{4}$/.test(code || "")) { toast("Enter the 4-digit code the caretaker gives you", "bad"); return; }
  let verified = false;
  await act(async () => {
    for (const id of ids) {
      const out = await api(`/api/claims/${id}/deliver`, { code });
      verified = verified || !!out.verified;
    }
    delete codeOpen[key];
    return true;
  }, () => verified ? "Delivered and confirmed with the shelter's code. Someone sleeps warmer tonight." : "Handed over. Thank you.");
}

// share live location while on a run
let watchId = null, lastSent = 0;
$("#shareLoc").addEventListener("change", (ev) => {
  if (!ev.target.checked) { if (watchId !== null) navigator.geolocation.clearWatch(watchId); watchId = null; return; }
  if (!navigator.geolocation) { toast("This browser can't share location", "bad"); ev.target.checked = false; return; }
  watchId = navigator.geolocation.watchPosition((pos) => {
    myPos = { lat: pos.coords.latitude, lng: pos.coords.longitude };
    if (Date.now() - lastSent < 10000 || !S) return;
    lastSent = Date.now();
    for (const c of S.claims.filter((x) => x.volunteer === me() && x.status === "picked")) {
      api(`/api/claims/${c.id}/location`, myPos, actor("volunteer")).catch(() => {});
    }
  }, () => { toast("Location permission was refused", "bad"); ev.target.checked = false; }, { enableHighAccuracy: true });
});

// ---------- clicks ----------
document.addEventListener("click", (ev) => {
  const t = ev.target.closest("button");
  if (!t) return;
  const d = t.dataset;
  if (d.view) {
    view = d.view;
    document.querySelectorAll(".tabs button").forEach((b) => b.classList.toggle("active", b === t));
    document.querySelectorAll(".view").forEach((v) => v.classList.toggle("hidden", v.id !== `view-${view}`));
    if (view === "coord") agentStatus();
    poll(true);
  } else if (d.claim) claimBundle(d.claim);
  else if (d.pickupAll) act(async () => { for (const id of d.pickupAll.split(",")) await api(`/api/claims/${id}/pickup`, {}); }, "All bundles picked up. Drive safe.");
  else if (d.deliver) deliver(t);
  else if (d.cancelCode) { delete codeOpen[d.cancelCode]; render(); }
  else if (d.release) act(async () => { for (const id of d.release.split(",")) await api(`/api/claims/${id}/release`, {}); }, "Released back to stock");
  else if (d.redirect) act(() => api(`/api/claims/${d.redirect}/redirect`, {}), "Rerouted");
  else if (d.checkin) act(async () => { for (const id of d.checkin.split(",")) await api(`/api/claims/${id}/checkin`, {}); }, "Thanks. The coordinator can see you're safe.");
  else if (d.sim) simulate(d.sim);
  else if (d.stopsim) { clearInterval(sims[d.stopsim]); delete sims[d.stopsim]; render(); }
  else if (d.rotate) act(() => api(`/api/shelters/${d.rotate}/code`, {}), "New handoff code issued");
  else if (d.q) { $("#agentQ").value = d.q; askAgent(); }
  else if (d.save) {
    const input = document.querySelector(`[data-need="${d.save}"]`);
    act(async () => {
      const r = await api(`/api/shelters/${$("#shelterPick").value}/needs`, { item: d.save, need: Number(input.value) });
      if (r.redirects?.length) toast(`${r.redirects.length} run(s) on the way were offered a new destination.`, "", 6000);
      return r;
    }, "Need updated");
    input.blur();
  }
});

document.addEventListener("change", (ev) => {
  if (ev.target.dataset.choice) choice[ev.target.dataset.choice] = ev.target.value;
  if (ev.target.id === "caretakerOf") { localStorage.setItem("br.caretaker", ev.target.value); $("#shelterPick").value = ev.target.value; poll(true); }
  if (ev.target.id === "shelterPick") { $("#parsePreview").innerHTML = ""; render(); }
  if (ev.target.id === "vehicle") localStorage.setItem("br.vehicle", ev.target.value);
});
document.addEventListener("keydown", (ev) => {
  if (ev.key === "Enter" && ev.target.dataset?.codeFor) {
    const btn = document.querySelector(`[data-key="${CSS.escape(ev.target.dataset.codeFor)}"][data-deliver]`);
    if (btn) deliver(btn);
  }
  if (ev.key === "Enter" && ev.target.id === "agentQ") askAgent();
});

const savedName = localStorage.getItem("br.name");
if (savedName) $("#volName").value = savedName;
$("#volName").addEventListener("change", () => { localStorage.setItem("br.name", me()); poll(true); });
$("#volName").addEventListener("input", () => localStorage.setItem("br.name", me()));
$("#planBtn").addEventListener("click", planRun);

// ---------- street reports ----------
$("#reportBtn").addEventListener("click", () => {
  $("#reportForm").classList.toggle("hidden");
  const open = !$("#reportForm").classList.contains("hidden");
  $("#mapNote").classList.toggle("hidden", !open || !!reportPin);
  if (!open) { pinLayer.clearLayers(); reportPin = null; }
});
$("#rpCancel").addEventListener("click", () => { $("#reportForm").classList.add("hidden"); $("#mapNote").classList.add("hidden"); pinLayer.clearLayers(); reportPin = null; $("#rpSend").disabled = true; });
$("#rpHere").addEventListener("click", () => {
  if (!navigator.geolocation) { toast("This browser can't share location", "bad"); return; }
  navigator.geolocation.getCurrentPosition((pos) => setPin(pos.coords.latitude, pos.coords.longitude, "your location"), () => toast("Location permission was refused. Click the map instead.", "bad"));
});
$("#rpSend").addEventListener("click", () => act(async () => {
  const out = await api("/api/street", {
    lat: reportPin.lat, lng: reportPin.lng, people: Number($("#rpPeople").value), children: Number($("#rpKids").value),
    landmark: $("#rpPlace").value, jackets: $("#rpJackets").checked, reporter: me() || "anonymous",
  }, actor("volunteer"));
  $("#reportForm").classList.add("hidden"); pinLayer.clearLayers(); reportPin = null; $("#rpSend").disabled = true; $("#rpPlace").value = "";
  return out;
}, "Reported. Drivers nearby can see it now, coldest first."));

// ---------- shelter: messages ----------
$("#parseBtn").addEventListener("click", async () => {
  const text = $("#msg").value;
  const s = target($("#shelterPick").value);
  $("#parsePreview").innerHTML = `<p class="hint">Reading…</p>`;
  try {
    const r = await api(`/api/shelters/${s.id}/parse`, { text, ai: true });
    const entries = Object.entries(r.items);
    if (!entries.length) { $("#parsePreview").innerHTML = `<p class="hint">Couldn't find any items in that message. Edit the table above instead.</p>`; return; }
    const changes = entries.map(([k, q]) => ({ item: k, from: s.needs[k], to: r.mode === "set" ? q : s.needs[k] + q }));
    $("#parsePreview").innerHTML = `<div class="card"><div class="sub">Read by ${esc(r.parsedBy)}${r.warning ? ` · ${esc(r.warning)}` : ""}${r.note ? ` · “${esc(r.note)}”` : ""}</div>
      ${changes.map((c) => `<div>${ITEMS()[c.item]}: <b>${c.from} → ${c.to}</b></div>`).join("")}
      <div class="claimrow"><button class="btn small warm" id="applyParse">Apply</button><button class="btn small ghost" id="discardParse">Discard</button></div></div>`;
    $("#discardParse").onclick = () => ($("#parsePreview").innerHTML = "");
    $("#applyParse").onclick = () => act(async () => {
      let redirects = 0;
      for (const c of changes) {
        const out = await api(`/api/shelters/${s.id}/needs`, { item: c.item, need: c.to, source: "message" });
        redirects += out.redirects?.length || 0;
      }
      $("#parsePreview").innerHTML = "";
      $("#msg").value = "";
      if (redirects) toast(`${redirects} run(s) on the way were offered a new destination.`, "", 6000);
    }, "Needs updated from the message");
  } catch (e) { $("#parsePreview").innerHTML = ""; conflictToast(e); }
});

// ---------- coordinator ----------
$("#raceBtn").addEventListener("click", async () => {
  try {
    const r = await api("/api/demo/race", {});
    if (r.error) { toast(esc(r.message), "bad"); return; }
    $("#raceOut").innerHTML = `<p class="hint">Two claims on <b>${esc(r.bundleId)}</b> for ${esc(r.shelter)}, fired at the same instant:</p><div class="race">` +
      Object.entries(r.results).map(([who, res]) => `<div class="card ${res.ok ? "win" : "lose"}"><div class="title">${esc(who)}</div>
        <div class="sub">${res.ok ? `✔ won · ${esc(res.claimId)}` : `✖ ${esc(res.message)}${res.alternatives?.length ? ` Offered ${esc(res.alternatives[0].bundleId)} instead.` : ""}`}</div></div>`).join("") + "</div>";
  } catch (e) { conflictToast(e); }
  poll(true);
});
$("#resetBtn").addEventListener("click", () => act(() => api("/api/demo/reset", {}), "Demo reset"));
$("#weatherBtn").addEventListener("click", () => act(async () => {
  const r = await api("/api/weather/refresh", {});
  toast(r.updated ? `Live weather for ${r.updated} places from Open-Meteo` : "Weather service unreachable; kept the last readings", r.updated ? "good" : "bad");
}));
$("#digestBtn").addEventListener("click", async () => {
  try {
    const r = await api(`/api/digest?base=${encodeURIComponent(location.origin)}`);
    try { await navigator.clipboard.writeText(r.text); toast("WhatsApp update copied. Paste it in the group.", "good"); } catch { toast("Select the text below and copy it.", ""); }
    $("#raceOut").innerHTML = `<pre class="digest">${esc(r.text)}</pre>`;
  } catch (e) { conflictToast(e); }
});
$("#intake").addEventListener("submit", (ev) => {
  ev.preventDefault();
  act(async () => {
    const out = await api("/api/bundles", { pointId: $("#inPoint").value, item: $("#inItem").value, qty: Number($("#inQty").value), donor: $("#inDonor").value });
    const link = `${location.origin}${location.pathname}#track/${out.bundleId}`;
    $("#intakeOut").innerHTML = `<div class="card slim"><div class="sub">Give the donor this link to follow their bundle tonight:</div>
      <div class="row gap"><a href="#track/${esc(out.bundleId)}">${esc(link)}</a></div></div>`;
    $("#inDonor").value = "";
    return out;
  }, (out) => out ? `Bundle ${esc(out.bundleId)} logged` : "");
});

async function agentStatus() {
  try {
    const s = await api("/api/agent/status");
    $("#agentStatus").textContent = s.ready ? `Strands Agents · ${s.detail} · reads and plans, never acts on its own` : `Strands Agents · ${s.detail}`;
    $("#agentStatus").classList.toggle("late", !s.ready);
  } catch { $("#agentStatus").textContent = "Strands Agents · status unavailable"; }
}
async function askAgent() {
  const q = $("#agentQ").value.trim();
  if (!q) return;
  $("#agentAsk").disabled = true;
  $("#agentOut").innerHTML = `<p class="hint">Thinking with live data… (a model on a laptop CPU can take half a minute)</p>`;
  try {
    const r = await api("/api/agent", { question: q });
    if (!r.ok) { $("#agentOut").innerHTML = `<p class="hint late">${esc(r.message)}</p>`; return; }
    $("#agentOut").innerHTML = `<div class="answer">${esc(r.answer).replace(/\n/g, "<br>")}</div>
      <div class="sub">Tools used: ${r.tools.length ? r.tools.map((t) => `<code>${esc(t)}</code>`).join(" ") : "none"} · ${esc(r.model)}</div>`;
  } catch (e) { $("#agentOut").innerHTML = ""; conflictToast(e); } finally { $("#agentAsk").disabled = false; }
}
$("#agentAsk").addEventListener("click", askAgent);

// ---------- donor tracking page ----------
async function showTrack() {
  const m = location.hash.match(/^#track\/([\w-]+)$/);
  if (!m) { $("#trackView").classList.add("hidden"); return; }
  $("#trackView").classList.remove("hidden");
  $("#trackBody").innerHTML = `<p class="hint">Finding your bundle…</p>`;
  try {
    const t = await api(`/api/track/${m[1]}`, undefined, "");
    const names = { available: "Waiting at the drop point", claimed: "A volunteer has claimed it", picked: "On its way", delivered: "Delivered" };
    $("#trackBody").innerHTML = `<h2 id="trackTitle">Where is bundle ${esc(t.bundle.id)}?</h2>
      <p class="sub">${t.bundle.qty} × ${esc(S?.items?.[t.bundle.item] || t.bundle.item)}${t.bundle.donor ? `, given by ${esc(t.bundle.donor)}` : ""}, dropped at ${esc(t.point.name)}</p>
      <div class="bigstatus ${esc(t.bundle.status)}">${names[t.bundle.status] || esc(t.bundle.status)}</div>
      ${t.target ? `<p>${t.target.kind === "street" ? "For people sleeping outside at" : "Going to"} <b>${esc(t.target.name)}</b>, where it feels ${t.target.feelsMinC ?? t.target.minTempC ?? "?"}°C tonight${t.target.coldClass ? ` (${esc(t.target.coldClass)})` : ""}.</p>` : ""}
      ${t.verified ? `<p class="good">✔ The shelter confirmed it with their handoff code.</p>` : ""}
      <ol class="timeline">${t.timeline.map((e) => `<li><time>${hhmm(e.at)}</time> ${esc(e.message)}</li>`).join("") || "<li>Logged and waiting for a driver.</li>"}</ol>`;
  } catch (e) { $("#trackBody").innerHTML = `<p class="hint">${esc(e.message)}</p>`; }
}
$("#trackClose").addEventListener("click", () => { history.replaceState(null, "", location.pathname); showTrack(); });
window.addEventListener("hashchange", showTrack);

// lease countdowns tick locally between syncs
setInterval(() => {
  document.querySelectorAll("[data-until]").forEach((el) => { el.textContent = mmss(Number(el.dataset.until) - nowS()); });
}, 1000);

poll(true).then(showTrack);
startStream();
setInterval(() => { if (!pushMode) poll(); }, 2000);
setInterval(() => poll(), 15000); // belt and braces
