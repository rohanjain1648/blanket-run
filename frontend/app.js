"use strict";
const API = window.BLANKET_API || "";
const ITEMS = {
  blanket_adult: "Adult blanket", blanket_child: "Child blanket",
  jacket_adult: "Adult jacket", jacket_child: "Child jacket", thermal: "Thermal set",
};
const $ = (s) => document.querySelector(s);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

let S = null;            // latest full state
let seq = null;
let view = "volunteer";
let lastEventSk = null;
const choice = {};       // bundleId -> chosen shelterId, survives re-renders
let clockSkew = 0;

// ---------- api ----------
async function api(path, body) {
  const res = await fetch(API + path, body === undefined ? {} : {
    method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) { const e = new Error(data.message || res.statusText); e.data = data; throw e; }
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
    await fn();
    if (okMsg) toast(okMsg, "good", 2500);
  } catch (e) { conflictToast(e); }
  await poll(true);
}

function conflictToast(e) {
  const d = e.data || {};
  let html = `<b>${esc(e.message)}</b>`;
  if (d.alternatives && d.alternatives.length) {
    if (d.error === "bundle_taken") {
      html += `<div class="sub">Same item, nearest first:</div><div class="alts">` + d.alternatives.map((a) =>
        `<button class="btn small" data-alt-bundle="${esc(a.bundleId)}">${esc(a.bundleId)} · ${a.qty} at ${esc(a.pointName)} (${a.km} km)</button>`).join("") + "</div>";
    } else {
      html += `<div class="sub">These still need it, coldest first:</div><div class="alts">` + d.alternatives.map((a) =>
        `<div class="sub">${esc(a.name)} · needs ${a.open} · ${a.minTempC ?? "?"}°C tonight</div>`).join("") + "</div>";
    }
  }
  const el = toast(html, "bad", 9000);
  el.querySelectorAll("[data-alt-bundle]").forEach((b) => b.addEventListener("click", () => {
    el.remove();
    claimBundle(b.dataset.altBundle);
  }));
}

// ---------- live sync ----------
let failing = 0;
async function poll(force = false) {
  try {
    const data = await api(`/api/state${!force && seq !== null ? `?since=${seq}` : ""}`);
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
  $("#liveText").textContent = on ? `live · #${seq ?? 0}` : "offline, retrying";
}

// ---------- helpers ----------
const me = () => $("#volName").value.trim();
const nowS = () => (Date.now() + clockSkew) / 1000;
const point = (id) => S.points.find((p) => p.id === id);
const shelter = (id) => S.shelters.find((s) => s.id === id);
const tempColour = (t) => (t == null ? "#7cc4ff" : t <= 4 ? "#b388ff" : t <= 7 ? "#8f9bff" : "#7cc4ff");
function km(a, b) {
  const R = 6371, r = (x) => (x * Math.PI) / 180;
  const dLat = r(b.lat - a.lat), dLng = r(b.lng - a.lng);
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(r(a.lat)) * Math.cos(r(b.lat)) * Math.sin(dLng / 2) ** 2;
  return 2 * R * Math.asin(Math.sqrt(h));
}
function mmss(sec) {
  sec = Math.max(0, Math.floor(sec));
  return `${Math.floor(sec / 60)}:${String(sec % 60).padStart(2, "0")}`;
}
function hhmm(ts) { return new Date(ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" }); }

// ---------- map ----------
const map = L.map("map", { zoomControl: true }).setView([28.63, 77.22], 11);
L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
  attribution: "&copy; OpenStreetMap contributors", maxZoom: 18, className: "night-tiles",
}).addTo(map);
const layer = L.layerGroup().addTo(map);

function drawMap() {
  layer.clearLayers();
  for (const p of S.points) {
    const avail = S.bundles.filter((b) => b.pointId === p.id && b.status === "available");
    const qty = avail.reduce((n, b) => n + b.qty, 0);
    L.marker([p.lat, p.lng], { icon: L.divIcon({ className: "", html: `<div class="pin pt" style="width:30px;height:30px">${qty}</div>`, iconSize: [30, 30] }) })
      .bindPopup(`<b>${esc(p.name)}</b><br>${avail.length} bundles, ${qty} items ready`).addTo(layer);
  }
  for (const s of S.shelters) {
    const open = Object.values(s.open).reduce((a, b) => a + b, 0);
    const size = 26 + Math.min(22, open / 4);
    L.marker([s.lat, s.lng], { icon: L.divIcon({ className: "", html: `<div class="pin sh" style="width:${size}px;height:${size}px;background:${tempColour(s.minTempC)}">${s.minTempC ?? "?"}°</div>`, iconSize: [size, size] }) })
      .bindPopup(`<b>${esc(s.name)}</b><br>Tonight ${s.minTempC ?? "?"}°C · still needs ${open} items`).addTo(layer);
  }
  for (const c of S.claims) {
    if (!["active", "picked"].includes(c.status)) continue;
    const p = point(c.pointId), s = shelter(c.shelterId);
    if (!p || !s) continue;
    L.polyline([[p.lat, p.lng], [s.lat, s.lng]], {
      color: c.redirect ? "#ff6b6b" : "#ffb347", weight: c.volunteer === me() ? 4 : 2.5, dashArray: "6 7", opacity: 0.9,
    }).bindTooltip(`${esc(c.volunteer)}: ${c.qty} × ${ITEMS[c.item]}`).addTo(layer);
  }
}

// ---------- render ----------
function render() {
  if (!S) return;
  $("#leaseMins").textContent = Math.round(S.leaseSeconds / 60);
  drawMap();
  renderVolunteer();
  renderShelter();
  renderCoord();
}

function shelterOptions(item, qty, selected) {
  const opts = S.shelters
    .filter((s) => s.open[item] >= qty)
    .sort((a, b) => b.urgency - a.urgency);
  if (!opts.length) return null;
  const sel = opts.some((s) => s.id === selected) ? selected : opts[0].id;
  return opts.map((s) => `<option value="${s.id}" ${s.id === sel ? "selected" : ""}>${esc(s.name)} · needs ${s.open[item]} · ${s.minTempC ?? "?"}°C</option>`).join("");
}

function renderVolunteer() {
  const name = me();
  const mine = S.claims.filter((c) => c.volunteer === name && ["active", "picked"].includes(c.status));
  const done = S.claims.filter((c) => c.volunteer === name && c.status === "delivered").length;
  $("#myRuns").innerHTML = !name ? `<p class="hint">Add your name above to claim a bundle.</p>`
    : !mine.length ? `<p class="hint">No runs yet${done ? ` · ${done} delivered tonight, thank you` : ""}. Pick a bundle below.</p>`
    : mine.map((c) => {
      const p = point(c.pointId), s = shelter(c.shelterId);
      const left = c.leaseUntil ? c.leaseUntil - nowS() : null;
      const redirect = c.redirect ? `<div class="redirect-box">⚠ ${esc(c.redirect.reason)}.
        ${c.redirect.suggestName ? `Take it to <b>${esc(c.redirect.suggestName)}</b> instead?` : "No other shelter needs it right now."}
        <div class="claimrow">${c.redirect.suggestName ? `<button class="btn small warm" data-redirect="${c.id}">Reroute</button>` : ""}
        <span class="sub">or deliver as planned</span></div></div>` : "";
      return `<div class="card mine ${c.redirect ? "alert" : ""}">
        <div class="row"><div class="grow">
          <div class="title">${c.qty} × ${ITEMS[c.item]} <span class="pill ${c.status === "active" ? "claimed" : "picked"}">${c.status === "active" ? "claimed" : "on the way"}</span></div>
          <div class="sub">${esc(p?.name)} → <b>${esc(s?.name)}</b> · ${p && s ? km(p, s).toFixed(1) : "?"} km · ${c.bundleId}</div>
          ${left !== null ? `<div class="sub">Hold expires in <span class="timer" data-until="${c.leaseUntil}">${mmss(left)}</span></div>` : ""}
        </div></div>
        ${redirect}
        <div class="claimrow">
          ${c.status === "active" ? `<button class="btn small ok" data-pickup="${c.id}">Picked up</button><button class="btn small ghost" data-release="${c.id}">Release</button>`
          : `<button class="btn small ok" data-deliver="${c.id}">Delivered</button>`}
        </div></div>`;
    }).join("");

  const groups = {};
  for (const b of S.bundles) (groups[b.pointId] ||= []).push(b);
  $("#bundleList").innerHTML = Object.entries(groups).map(([pid, list]) => {
    const p = point(pid);
    return `<div class="group-h">${esc(p?.name)}</div>` + list.sort((a, b) => a.id.localeCompare(b.id)).map((b) => {
      if (b.status !== "available") {
        return `<div class="card"><div class="row"><div class="grow"><div class="title">${b.qty} × ${ITEMS[b.item]}</div>
          <div class="sub">${b.id} · ${b.status === "delivered" ? "delivered" : `with ${esc(b.holder)}`}</div></div>
          <span class="pill ${b.status}">${b.status}</span></div></div>`;
      }
      const opts = shelterOptions(b.item, b.qty, choice[b.id]);
      return `<div class="card"><div class="row"><div class="grow"><div class="title">${b.qty} × ${ITEMS[b.item]}</div><div class="sub">${b.id}</div></div>
        <span class="pill">available</span></div>
        ${opts ? `<div class="claimrow"><select data-choice="${b.id}" aria-label="Deliver to">${opts}</select>
          <button class="btn small warm" data-claim="${b.id}" ${name ? "" : "disabled"}>Claim</button></div>`
          : `<div class="sub">No shelter needs this right now.</div>`}</div>`;
    }).join("");
  }).join("");
}

function renderShelter() {
  const pick = $("#shelterPick");
  const current = pick.value || S.shelters[0]?.id;
  pick.innerHTML = [...S.shelters].sort((a, b) => a.name.localeCompare(b.name))
    .map((s) => `<option value="${s.id}" ${s.id === current ? "selected" : ""}>${esc(s.name)}</option>`).join("");
  const s = shelter(pick.value);
  if (!s) return;
  const incoming = S.claims.filter((c) => c.shelterId === s.id && ["active", "picked"].includes(c.status));
  $("#shelterHead").innerHTML = `<div class="card"><div class="row"><div class="grow">
    <div class="title">${esc(s.name)}</div><div class="sub">${incoming.length} runs on the way · urgency ${s.urgency}</div></div>
    <span class="pill cold">${s.minTempC ?? "?"}°C tonight</span></div></div>`;
  if ($("#needsTable").contains(document.activeElement)) return; // don't wipe what they are typing
  $("#needsTable").innerHTML = `<tr><th>Item</th><th>Need</th><th>Coming</th><th>Got</th><th>Open</th><th></th></tr>` +
    Object.keys(ITEMS).map((k) => `<tr><td>${ITEMS[k]}</td>
      <td><input type="number" min="0" max="2000" value="${s.needs[k]}" data-need="${k}" aria-label="Need for ${ITEMS[k]}"></td>
      <td class="num">${s.pledged[k]}</td><td class="num">${s.delivered[k]}</td><td class="num"><b>${s.open[k]}</b></td>
      <td><button class="btn small" data-save="${k}">Save</button></td></tr>`).join("");
}

function renderCoord() {
  let delivered = 0, inflight = 0, open = 0;
  for (const s of S.shelters) for (const k in ITEMS) { delivered += s.delivered[k]; inflight += s.pledged[k]; open += s.open[k]; }
  const conflicts = S.events.filter((e) => e.kind === "conflict").length;
  $("#kpis").innerHTML = `
    <div class="kpi warm"><b>${delivered}</b><span>warm items delivered</span></div>
    <div class="kpi"><b>${inflight}</b><span>on the road</span></div>
    <div class="kpi"><b>${open}</b><span>still needed tonight</span></div>
    <div class="kpi"><b>${conflicts}</b><span>double claims stopped</span></div>`;
  $("#shelterBoard").innerHTML = S.shelters.map((s) => {
    const need = Object.values(s.needs).reduce((a, b) => a + b, 0) || 1;
    const d = Object.values(s.delivered).reduce((a, b) => a + b, 0);
    const p = Object.values(s.pledged).reduce((a, b) => a + b, 0);
    const o = Object.values(s.open).reduce((a, b) => a + b, 0);
    const gaps = Object.keys(ITEMS).filter((k) => s.open[k] > 0).map((k) => `${s.open[k]} ${ITEMS[k].toLowerCase()}`).join(", ");
    return `<div class="card"><div class="row"><div class="grow"><div class="title">${esc(s.name)}</div>
      <div class="sub">${gaps || "fully covered"}</div></div><span class="pill cold">${s.minTempC ?? "?"}°C</span>
      <span class="pill">${o} open</span></div>
      <div class="bar"><i class="d" style="width:${(100 * d) / need}%"></i><i class="p" style="width:${(100 * p) / need}%"></i></div></div>`;
  }).join("");
  const top = S.events[0]?.sk;
  $("#ledger").innerHTML = S.events.map((e) => `<li class="${lastEventSk && e.sk > lastEventSk ? "fresh" : ""}">
    <time>${hhmm(e.at)}</time><span class="k ${e.kind}">${e.kind}</span><span>${esc(e.message)}</span></li>`).join("");
  lastEventSk = top;
  const pt = $("#inPoint"), it = $("#inItem");
  if (!pt.options.length) {
    pt.innerHTML = S.points.map((p) => `<option value="${p.id}">${esc(p.name)}</option>`).join("");
    it.innerHTML = Object.entries(ITEMS).map(([k, v]) => `<option value="${k}">${v}</option>`).join("");
  }
}

// ---------- actions ----------
function claimBundle(bundleId) {
  if (!me()) { toast("Add your name first", "bad"); $("#volName").focus(); return; }
  const b = S.bundles.find((x) => x.id === bundleId);
  const sel = document.querySelector(`[data-choice="${bundleId}"]`);
  const shelterId = sel?.value || S.shelters.filter((s) => s.open[b.item] >= b.qty).sort((a, c) => c.urgency - a.urgency)[0]?.id;
  if (!shelterId) { toast("No shelter needs that bundle right now", "bad"); return; }
  act(() => api("/api/claims", { bundleId, shelterId, volunteer: me() }), `Claimed ${bundleId}. It's held for you.`);
}

document.addEventListener("click", (ev) => {
  const t = ev.target.closest("button");
  if (!t) return;
  const d = t.dataset;
  if (d.view) {
    view = d.view;
    document.querySelectorAll(".tabs button").forEach((b) => b.classList.toggle("active", b === t));
    document.querySelectorAll(".view").forEach((v) => v.classList.toggle("hidden", v.id !== `view-${view}`));
  } else if (d.claim) claimBundle(d.claim);
  else if (d.pickup) act(() => api(`/api/claims/${d.pickup}/pickup`, { volunteer: me() }), "Marked as picked up");
  else if (d.deliver) act(() => api(`/api/claims/${d.deliver}/deliver`, { volunteer: me() }), "Delivered. Someone sleeps warmer tonight.");
  else if (d.release) act(() => api(`/api/claims/${d.release}/release`, { volunteer: me() }), "Released back to stock");
  else if (d.redirect) act(() => api(`/api/claims/${d.redirect}/redirect`, { volunteer: me() }), "Rerouted");
  else if (d.save) {
    const input = document.querySelector(`[data-need="${d.save}"]`);
    act(async () => {
      const r = await api(`/api/shelters/${$("#shelterPick").value}/needs`, { item: d.save, need: Number(input.value) });
      if (r.redirects?.length) toast(`${r.redirects.length} run(s) on the way were offered a new shelter.`, "", 6000);
    }, "Need updated");
    input.blur();
  }
});

document.addEventListener("change", (ev) => {
  if (ev.target.dataset.choice) choice[ev.target.dataset.choice] = ev.target.value;
  if (ev.target.id === "shelterPick") { $("#parsePreview").innerHTML = ""; render(); }
});

const savedName = localStorage.getItem("br.name");
if (savedName) $("#volName").value = savedName;
$("#volName").addEventListener("input", () => { localStorage.setItem("br.name", me()); render(); });

$("#parseBtn").addEventListener("click", async () => {
  const text = $("#msg").value;
  const s = shelter($("#shelterPick").value);
  try {
    const r = await api("/api/parse", { text });
    const entries = Object.entries(r.items);
    if (!entries.length) { $("#parsePreview").innerHTML = `<p class="hint">Couldn't find any items in that message. Edit the table above instead.</p>`; return; }
    const changes = entries.map(([k, q]) => ({ item: k, from: s.needs[k], to: r.mode === "set" ? q : s.needs[k] + q }));
    $("#parsePreview").innerHTML = `<div class="card"><div class="sub">Read by ${esc(r.parsedBy)}${r.warning ? ` · ${esc(r.warning)}` : ""}${r.note ? ` · “${esc(r.note)}”` : ""}</div>
      ${changes.map((c) => `<div>${ITEMS[c.item]}: <b>${c.from} → ${c.to}</b></div>`).join("")}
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
      if (redirects) toast(`${redirects} run(s) on the way were offered a new shelter.`, "", 6000);
    }, "Needs updated from message");
  } catch (e) { conflictToast(e); }
});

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
  toast(r.updated ? `Updated ${r.updated} shelters from Open-Meteo` : "Weather service unreachable; kept last readings", r.updated ? "good" : "bad");
}));
$("#intake").addEventListener("submit", (ev) => {
  ev.preventDefault();
  act(() => api("/api/bundles", { pointId: $("#inPoint").value, item: $("#inItem").value, qty: Number($("#inQty").value) }), "Bundle logged");
});

// lease countdowns tick locally between syncs
setInterval(() => {
  document.querySelectorAll("[data-until]").forEach((el) => { el.textContent = mmss(Number(el.dataset.until) - nowS()); });
}, 1000);

poll(true);
setInterval(poll, 2500);
