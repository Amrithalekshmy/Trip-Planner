/* Search, results map and destination drawer. */
const MONTHS = ["January", "February", "March", "April", "May", "June", "July",
  "August", "September", "October", "November", "December"];
const GEM_LABELS = ["", "Popular is fine", "Mostly well-known", "A mix of both", "Mostly hidden gems", "Only true hidden gems"];
const EXAMPLES = [
  "misty mountains, cosy cafés, slow mornings, no crowds",
  "like Santorini but quieter and cheaper",
  "turquoise water, snorkelling with turtles, simple beach huts",
  "ancient ruins, street food and a bit of adventure on a budget",
  "northern lights, snow and a romantic cabin",
  "desert stars, silence and camel rides",
  "solo trip, meet people, hiking and lakes",
];
const TIER_LABEL = { budget: "Backpacker", mid: "Comfort", luxury: "Luxury" };

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const money = (n) => (n == null || isNaN(n) ? "—" : "$" + Math.round(n).toLocaleString());

const state = {
  config: { google_maps_key: null, ai: false },
  results: [],
  selected: null,
  query: null,
  cache: {},          // per-destination API results
  map: null,
  saved: JSON.parse(localStorage.getItem("ww_saved") || "[]"),
};

/* ------------------------------------------------------------------ */
/* Map: Google Maps when a key is configured, Leaflet + OSM otherwise  */
/* ------------------------------------------------------------------ */
let googleReady = null;
function loadGoogleMaps(key) {
  if (googleReady) return googleReady;
  googleReady = new Promise((resolve, reject) => {
    window.__gmapsInit = () => resolve(window.google);
    const s = document.createElement("script");
    s.src = `https://maps.googleapis.com/maps/api/js?key=${encodeURIComponent(key)}&callback=__gmapsInit&loading=async`;
    s.async = true;
    s.onerror = reject;
    document.head.appendChild(s);
  });
  return googleReady;
}

class MapView {
  constructor(el) { this.el = el; this.markers = []; this.kind = null; }

  async init() {
    if (state.config.google_maps_key) {
      try {
        const google = await loadGoogleMaps(state.config.google_maps_key);
        this.kind = "google";
        this.map = new google.maps.Map(this.el, {
          center: { lat: 20, lng: 20 }, zoom: 2, mapTypeControl: false, streetViewControl: false,
          styles: [{ featureType: "poi.business", stylers: [{ visibility: "off" }] }],
        });
        this.info = new google.maps.InfoWindow();
        return this;
      } catch (e) { console.warn("Google Maps failed, using OpenStreetMap", e); }
    }
    this.kind = "leaflet";
    this.map = L.map(this.el, { worldCopyJump: true }).setView([20, 20], 2);
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 18, attribution: "© OpenStreetMap contributors",
    }).addTo(this.map);
    return this;
  }

  clear() {
    this.markers.forEach((m) => (this.kind === "google" ? m.setMap(null) : m.remove()));
    this.markers = [];
  }

  setPoints(points, { onClick, color = "#e2725b", fit = true } = {}) {
    this.clear();
    const valid = points.filter((p) => isFinite(p.lat) && isFinite(p.lng));
    valid.forEach((p, i) => {
      const label = p.label ?? String(i + 1);
      if (this.kind === "google") {
        const m = new google.maps.Marker({
          position: { lat: p.lat, lng: p.lng }, map: this.map, title: p.title,
          label: { text: label, color: "#fff", fontSize: "12px", fontWeight: "600" },
          icon: { path: google.maps.SymbolPath.CIRCLE, scale: 13, fillColor: color, fillOpacity: 1, strokeColor: "#fff", strokeWeight: 2 },
        });
        m.addListener("click", () => {
          this.info.setContent(`<strong>${esc(p.title)}</strong>${p.sub ? "<br>" + esc(p.sub) : ""}`);
          this.info.open(this.map, m);
          onClick && onClick(p);
        });
        this.markers.push(m);
      } else {
        const icon = L.divIcon({
          className: "", iconSize: [26, 26],
          html: `<div style="background:${color};color:#fff;border:2px solid #fff;border-radius:50%;width:26px;height:26px;display:grid;place-items:center;font:600 12px Inter,sans-serif;box-shadow:0 2px 6px rgba(0,0,0,.3)">${esc(label)}</div>`,
        });
        const m = L.marker([p.lat, p.lng], { icon, title: p.title }).addTo(this.map)
          .bindPopup(`<strong>${esc(p.title)}</strong>${p.sub ? "<br>" + esc(p.sub) : ""}`);
        m.on("click", () => onClick && onClick(p));
        this.markers.push(m);
      }
    });
    if (fit && valid.length) this.fit(valid);
  }

  fit(points) {
    if (this.kind === "google") {
      const b = new google.maps.LatLngBounds();
      points.forEach((p) => b.extend({ lat: p.lat, lng: p.lng }));
      this.map.fitBounds(b, 50);
      if (points.length === 1) this.map.setZoom(12);
    } else {
      this.map.invalidateSize();  // make sure Leaflet knows the container's real size first
      this.map.fitBounds(points.map((p) => [p.lat, p.lng]), { padding: [40, 40], maxZoom: 12 });
    }
  }

  focus(lat, lng, zoom = 7) {
    if (this.kind === "google") { this.map.panTo({ lat, lng }); this.map.setZoom(zoom); }
    else this.map.flyTo([lat, lng], zoom, { duration: 0.8 });
  }

  resize() { if (this.kind === "leaflet") this.map.invalidateSize(); }

  /* Draw a line through the points in order (multi-stop trip route). */
  drawRoute(points) {
    if (this.route) { this.kind === "google" ? this.route.setMap(null) : this.route.remove(); this.route = null; }
    const path = points.filter((p) => isFinite(p.lat) && isFinite(p.lng));
    if (path.length < 2) return;
    if (this.kind === "google") {
      this.route = new google.maps.Polyline({
        path: path.map((p) => ({ lat: p.lat, lng: p.lng })), map: this.map, geodesic: true,
        strokeColor: "#0f6e64", strokeOpacity: 0.85, strokeWeight: 3,
      });
    } else {
      this.route = L.polyline(path.map((p) => [p.lat, p.lng]), { color: "#0f6e64", weight: 3, opacity: 0.85, dashArray: "6 6" }).addTo(this.map);
    }
  }
}

/* ------------------------------------------------------------------ */
/* Setup                                                               */
/* ------------------------------------------------------------------ */
async function api(path, opts = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...opts,
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });
  if (!res.ok) {
    let msg = res.statusText;
    try { const j = await res.json(); msg = j.detail ? JSON.stringify(j.detail) : msg; } catch {}
    throw new Error(msg);
  }
  return res.json();
}

async function init() {
  const nextMonth = (new Date().getMonth() + 1) % 12 + 1;
  $("#month").innerHTML = `<option value="">Flexible</option>` +
    MONTHS.map((m, i) => `<option value="${i + 1}" ${i + 1 === nextMonth ? "selected" : ""}>${m}</option>`).join("");

  $("#example-chips").innerHTML = EXAMPLES.map((e) => `<button type="button" class="chip">${esc(e)}</button>`).join("");
  $$("#example-chips .chip").forEach((c) => c.addEventListener("click", () => { $("#description").value = c.textContent; $("#description").focus(); }));

  const gem = $("#gem");
  gem.addEventListener("input", () => ($("#gem-label").textContent = GEM_LABELS[gem.value]));

  $("#search-form").addEventListener("submit", onSearch);
  $("#drawer-close").addEventListener("click", closeDrawer);
  $("#scrim").addEventListener("click", closeDrawer);
  document.addEventListener("keydown", (e) => e.key === "Escape" && closeDrawer());
  $$(".tab").forEach((t) => t.addEventListener("click", () => showTab(t.dataset.tab)));
  $("#saved-btn").addEventListener("click", showSaved);
  updateSavedCount();
  if (window.initTrips) initTrips();
  setupOffline();

  try {
    const [cfg, health] = await Promise.all([api("/api/config"), api("/api/health")]);
    state.config = cfg;
    const f = health.features;
    $("#feature-pills").innerHTML = [
      [f.ai, "AI vibe search"], [f.google_maps, "Google Maps"], [f.live_flights, "Live fares"],
    ].map(([on, label]) => `<span class="pill ${on ? "on" : ""}" title="${on ? "Live" : "Not configured: using fallback"}">${on ? "●" : "○"} ${label}</span>`).join("")
      + `<span class="pill">${health.curated_destinations} curated gems</span>`;
  } catch (e) { console.warn(e); }

  // Shareable searches: /?q=quiet+beaches&month=3&budget=budget&gem=5 runs the search on load
  const p = new URLSearchParams(location.search);
  if (p.get("q")) {
    $("#description").value = p.get("q");
    if (p.get("month")) $("#month").value = p.get("month");
    if (p.get("days")) $("#days").value = p.get("days");
    if (p.get("from")) $("#origin").value = p.get("from");
    if (p.get("gem")) { $("#gem").value = p.get("gem"); $("#gem-label").textContent = GEM_LABELS[$("#gem").value]; }
    const b = p.get("budget");
    if (["budget", "mid", "luxury"].includes(b)) $("#b-" + b).checked = true;
    state.instantScroll = true;  // opened from a shared link: jump straight to results
    $("#search-form").requestSubmit();
  }
}

/* ------------------------------------------------------------------ */
/* Search                                                              */
/* ------------------------------------------------------------------ */
/* installable app + offline support */
function setupOffline() {
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch((e) => console.warn("Service worker:", e));
  const update = () => $("#offline-bar").classList.toggle("hidden", navigator.onLine);
  window.addEventListener("online", update);
  window.addEventListener("offline", update);
  update();
}

function readForm() {
  const month = parseInt($("#month").value) || null;
  return {
    description: $("#description").value.trim(),
    month,
    budget: $("input[name=budget]:checked").value,
    hidden_gem_level: parseInt($("#gem").value),
    origin: $("#origin").value.trim() || null,
    days: parseInt($("#days").value) || 6,
    travelers: parseInt($("#travelers").value) || 2,
  };
}

async function onSearch(e) {
  e.preventDefault();
  const q = readForm();
  if (q.description.length < 3) return;
  state.query = q;
  const share = new URLSearchParams({ q: q.description, ...(q.month ? { month: q.month } : {}), days: q.days, budget: q.budget, gem: q.hidden_gem_level, ...(q.origin ? { from: q.origin } : {}) });
  history.replaceState(null, "", "?" + share);
  const btn = $("#search-btn");
  btn.disabled = true;
  btn.textContent = state.config.ai ? "Scouting the web for your places… (up to a minute)" : "Finding your places…";
  try {
    const { travelers, ...body } = q;
    const data = await api("/api/discover", { method: "POST", body });
    state.results = data.destinations;
    renderResults(data);
  } catch (err) {
    alert("Search failed: " + err.message);
  } finally {
    btn.disabled = false;
    btn.textContent = "Find my places →";
  }
}

async function renderResults(data) {
  $("#results").classList.remove("hidden");
  const it = data.interpreted || {};
  $("#interpretation").textContent = it.summary || "";
  const badge = $("#mode-badge");
  badge.className = "badge" + (data.mode === "ai" ? " ai" : "");
  badge.textContent = data.mode === "ai" ? "✦ AI + live web search" : "Curated hidden-gem engine";

  const alertHtml = data.ai_error ? `<div class="alert">AI search unavailable (${esc(data.ai_error)}). Showing curated matches instead.</div>` : "";
  $("#cards").innerHTML = alertHtml + data.destinations.map(cardHtml).join("");
  $$("#cards .card").forEach((el) => {
    const d = state.results[+el.dataset.i];
    el.addEventListener("click", (ev) => {
      if (ev.target.closest(".save-btn")) return toggleSave(d, ev.target.closest(".save-btn"));
      openDrawer(d);
    });
    el.addEventListener("mouseenter", () => state.map && state.map.focus(d.lat, d.lng, 5));
  });

  if (!state.map) { state.map = await new MapView($("#map")).init(); }
  state.map.resize();
  state.map.setPoints(data.destinations.map((d, i) => ({ lat: d.lat, lng: d.lng, title: d.name, sub: d.country, i })), {
    onClick: (p) => openDrawer(state.results[p.i]),
  });
  $("#results").scrollIntoView({ behavior: state.instantScroll ? "auto" : "smooth" });
  state.instantScroll = false;
}

function seasonStrip(d, selMonth) {
  const best = new Set(d.best_months || []), ok = new Set(d.ok_months || []);
  return `<div class="season" title="Green = best months, amber = good shoulder months">` +
    MONTHS.map((m, i) => {
      const n = i + 1;
      const cls = (best.has(n) ? "b" : ok.has(n) ? "o" : "") + (n === selMonth ? " sel" : "");
      return `<div class="${cls}">${m[0]}</div>`;
    }).join("") + `</div>`;
}

function crowdDots(c) { return "●".repeat(c) + "○".repeat(5 - c); }

function cardHtml(d, i) {
  const q = state.query || {};
  const fitText = { best: "Perfect month", ok: "Good shoulder month", "off-season": "Off-season", check: "Check season" }[d.month_fit];
  const cost = d.cost ? d.cost[q.budget || "mid"] : null;
  const saved = state.saved.some((s) => s.id === d.id);
  return `
  <article class="card" data-i="${i}">
    <button class="save-btn ${saved ? "saved" : ""}" title="Save">♥</button>
    <div>
      <h3>${i + 1}. ${esc(d.name)}</h3>
      <div class="where">${esc(d.region ? d.region + ", " : "")}${esc(d.country)}</div>
    </div>
    <p class="blurb">${esc(d.blurb)}</p>
    ${d.why ? `<p class="why">${esc(d.why)}</p>` : ""}
    ${d.why_this_month ? `<p class="muted">📅 ${esc(d.why_this_month)}</p>` : ""}
    <div class="tags">
      ${d.source === "ai" ? `<span class="tag ai">✦ AI pick</span>` : ""}
      ${d.crowd <= 2 || d.hidden_gem ? `<span class="tag gem">💎 Hidden gem</span>` : ""}
      ${d.twin_of ? `<span class="tag twin">Quieter twin of ${esc(d.twin_of)}</span>` : ""}
      ${(d.vibes || []).slice(0, 4).map((v) => `<span class="tag">${esc(v)}</span>`).join("")}
    </div>
    ${seasonStrip(d, q.month)}
    <div class="meta">
      <span>${fitText ? `<span class="fit ${esc(d.month_fit)}">${fitText}</span>` : ""}</span>
      <span title="Crowd level">Crowds <span class="crowd">${crowdDots(d.crowd || 3)}</span></span>
      <span title="Approx. per person per day">${money(cost)}/day</span>
    </div>
  </article>`;
}

/* ------------------------------------------------------------------ */
/* Drawer + tabs                                                       */
/* ------------------------------------------------------------------ */
function openDrawer(d) {
  state.selected = d;
  state.cache[d.id] = state.cache[d.id] || {};
  $$(".card").forEach((c) => c.classList.toggle("active", state.results[+c.dataset.i] === d));
  $("#drawer-head").innerHTML = `
    <div class="drawer-title"><h2>${esc(d.name)}</h2>
      <button class="small-btn primary" type="button" onclick="openAddToTrip(state.selected)">＋ Add to trip</button></div>
    <div class="where">${esc(d.region ? d.region + ", " : "")}${esc(d.country)} · nearest airport <strong>${esc(d.airport)}</strong></div>
    <p>${esc(d.blurb)}</p>
    ${seasonStrip(d, (state.query || {}).month)}
    <div class="tags" style="margin-top:10px">${(d.highlights || []).map((h) => `<span class="tag">${esc(h)}</span>`).join("")}</div>`;
  $("#drawer").classList.add("open");
  $("#drawer").setAttribute("aria-hidden", "false");
  $("#scrim").classList.add("show");
  showTab("plan");
}

function closeDrawer() {
  $("#drawer").classList.remove("open");
  $("#drawer").setAttribute("aria-hidden", "true");
  $("#scrim").classList.remove("show");
}

function showTab(name) {
  $$(".tab").forEach((t) => t.classList.toggle("active", t.dataset.tab === name));
  ({ plan: renderPlan, weather: renderWeather, stays: renderStays, flights: renderFlights, guides: renderGuides, budget: renderBudget })[name]();
}

const loading = (msg) => `<div class="loading"><div class="spinner"></div>${esc(msg)}</div>`;
const q = () => state.query || readForm();

/* ---------- Plan ---------- */
async function renderPlan() {
  const d = state.selected, c = state.cache[d.id], box = $("#tab-content");
  const days = q().days || 6;
  if (!c.plan || c.planDays !== days) {
    box.innerHTML = loading(state.config.ai ? "Building your day-by-day plan with live info…" : "Building your plan…");
    try {
      c.plan = await api("/api/itinerary", { method: "POST", body: {
        destination: d, days, month: q().month, budget: q().budget, description: q().description, travelers: q().travelers,
      } });
      c.planDays = days;
    } catch (e) { box.innerHTML = `<div class="alert">Couldn't build the plan: ${esc(e.message)}</div>`; return; }
  }
  if (state.selected !== d || !$(".tab.active[data-tab=plan]")) return;
  const p = c.plan;
  box.innerHTML = `
    ${p.ai_error ? `<div class="alert">AI unavailable (${esc(p.ai_error)}). Here's a starter plan.</div>` : ""}
    <h3 style="font-family:var(--serif);margin:0 0 6px">${esc(p.title)}</h3>
    <p>${esc(p.overview)}</p>
    <div class="link-row"><button class="small-btn" onclick="window.print()">🖨 Print / save as PDF</button>
      <span class="muted">${p.source === "ai" ? "✦ AI-generated with live web search" : "Starter plan (offline)"}</span></div>
    ${(p.days || []).map((x) => `
      <div class="day">
        <h4><small>Day ${x.day}</small>${esc(x.title)}</h4>
        <dl>
          <dt>Morning</dt><dd>${esc(x.morning)}</dd>
          <dt>Afternoon</dt><dd>${esc(x.afternoon)}</dd>
          <dt>Evening</dt><dd>${esc(x.evening)}</dd>
          <dt>Eat</dt><dd>${esc(x.food)}</dd>
          <dt>Stay</dt><dd>${esc(x.stay_area)}</dd>
        </dl>
      </div>`).join("")}
    ${p.events && p.events.length ? `<div class="box"><h4>🎉 Happening while you're there</h4><ul>${p.events.map((e) => `<li>${esc(e)}</li>`).join("")}</ul></div>` : ""}
    <div class="box"><h4>✈️ Getting there</h4>${esc(p.getting_there)}</div>
    <div class="box"><h4>🚌 Getting around</h4>${esc(p.getting_around)}</div>
    <div class="box"><h4>🧭 Guides</h4>${esc(p.guides)}</div>
    <div class="box"><h4>💡 Local tips</h4><ul>${(p.local_tips || []).map((t) => `<li>${esc(t)}</li>`).join("")}</ul></div>
    <div class="box"><h4>🎒 Pack</h4><ul>${(p.packing || []).map((t) => `<li>${esc(t)}</li>`).join("")}</ul></div>`;
}

/* ---------- Weather ---------- */
async function renderWeather() {
  const d = state.selected, c = state.cache[d.id], box = $("#tab-content");
  const month = q().month;
  const [start] = defaultDates();
  if (!c.weather) {
    box.innerHTML = loading("Checking the climate and forecast…");
    try {
      const params = { lat: d.lat, lng: d.lng, start_date: start, days: q().days || 6 };
      if (month) params.month = month;
      c.weather = await api("/api/weather?" + new URLSearchParams(params));
    } catch (e) { box.innerHTML = `<div class="alert">${esc(e.message)}</div>`; return; }
  }
  if (state.selected !== d || !$(".tab.active[data-tab=weather]")) return;
  box.innerHTML = weatherHtml(c.weather, month);
}

function weatherHtml(w, month) {
  const cl = w.climate;
  return `
    ${w.note ? `<div class="alert">${esc(w.note)}</div>` : ""}
    ${cl ? `<div class="climate">
        <div class="climate-big">${Math.round(cl.avg_high_c)}°<small>/${cl.avg_low_c != null ? Math.round(cl.avg_low_c) : "?"}°C</small></div>
        <div><strong>Typical ${esc(MONTHS[month - 1])}</strong><br>${esc(cl.verdict)}
          <div class="muted">≈ ${cl.rainy_days} rainy days · ${cl.rain_mm_month} mm rain · averaged over the last ${cl.years} years</div></div>
      </div>` : month ? "" : `<p class="muted">Pick a travel month in the search to see what the weather is usually like.</p>`}
    ${w.forecast && w.forecast.length ? `<div class="tier-title">Forecast for your dates</div>
      <div class="forecast">${w.forecast.map((f) => `<div class="fday"><div class="muted">${new Date(f.date).toLocaleDateString(undefined, { weekday: "short", day: "numeric" })}</div>
        <div class="ficon">${f.icon}</div><strong>${Math.round(f.high_c)}°</strong> <span class="muted">${Math.round(f.low_c)}°</span>
        <div class="muted">${f.rain_chance != null ? f.rain_chance + "% rain" : ""}</div></div>`).join("")}</div>`
      : `<p class="muted">A day-by-day forecast appears when your trip is within 16 days.</p>`}
    <p class="muted">Weather data: Open-Meteo.</p>`;
}

/* ---------- Stays ---------- */
function defaultDates() {
  const m = q().month;
  const now = new Date();
  let start = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 30);
  if (m) {
    const stillAhead = m - 1 > now.getMonth() || (m - 1 === now.getMonth() && now.getDate() < 10);
    const year = stillAhead ? now.getFullYear() : now.getFullYear() + 1;
    start = new Date(year, m - 1, 10);
  }
  const end = new Date(start); end.setDate(start.getDate() + Math.max(1, (q().days || 6) - 1));
  const f = (x) => `${x.getFullYear()}-${String(x.getMonth() + 1).padStart(2, "0")}-${String(x.getDate()).padStart(2, "0")}`;
  return [f(start), f(end)];
}

async function renderStays() {
  const d = state.selected, c = state.cache[d.id], box = $("#tab-content");
  const [ci, co] = c.dates || defaultDates();
  box.innerHTML = `
    <div class="controls" style="grid-template-columns:1fr 1fr auto;margin-bottom:10px">
      <label>Check-in<input type="date" id="ci" value="${ci}"></label>
      <label>Check-out<input type="date" id="co" value="${co}"></label>
      <button class="small-btn primary" id="stay-go" style="height:42px">Update</button>
    </div>
    <div id="stay-map" style="height:260px;border-radius:14px;overflow:hidden;border:1px solid var(--line)"></div>
    <div id="stay-list">${loading("Finding stays in every price range…")}</div>`;
  $("#stay-go").onclick = () => { c.dates = [$("#ci").value, $("#co").value]; c.hotels = null; renderStays(); };

  if (!c.hotels) {
    try {
      const params = new URLSearchParams({ name: d.name, country: d.country, lat: d.lat, lng: d.lng, checkin: ci, checkout: co, adults: q().travelers || 2 });
      c.hotels = await api("/api/hotels?" + params);
    } catch (e) { $("#stay-list").innerHTML = `<div class="alert">Couldn't load stays: ${esc(e.message)}</div>`; return; }
  }
  if (state.selected !== d || !$("#stay-list")) return;
  const h = c.hotels;
  const all = [...h.tiers.budget, ...h.tiers.mid, ...h.tiers.luxury];
  const colors = { budget: "#2e8b57", mid: "#0f6e64", luxury: "#d9a441" };
  const mv = await new MapView($("#stay-map")).init();
  const pts = all.filter((x) => x.lat).map((x) => ({ lat: x.lat, lng: x.lng, title: x.name, sub: TIER_LABEL[x.tier], label: x.tier[0].toUpperCase() }));
  if (pts.length) mv.setPoints(pts, { color: "#0f6e64" }); else mv.focus(d.lat, d.lng, 11);

  const tierBlock = (t, desc) => `
    <div class="tier-title" style="color:${colors[t]}">${TIER_LABEL[t]} <small>${desc}</small></div>
    <div class="list">${h.tiers[t].length ? h.tiers[t].slice(0, 8).map(hotelItem).join("") : `<div class="muted">No listings found here. Try the search links below.</div>`}</div>`;
  $("#stay-list").innerHTML = `
    ${h.note ? `<div class="alert">${esc(h.note)}</div>` : ""}
    <p class="muted">Source: ${h.source === "google" ? "Google Places" : h.source === "openstreetmap" ? "OpenStreetMap (add a Google key for ratings and more)" : "n/a"}. Booking happens on the partner site with your dates pre-filled.</p>
    <div class="link-row">${Object.entries(h.search_links).map(([k, u]) => `<a class="small-btn" target="_blank" rel="noopener" href="${esc(u)}">Search ${esc(k)} ↗</a>`).join("")}</div>
    ${tierBlock("budget", "hostels, guesthouses, homestays")}
    ${tierBlock("mid", "boutique and 3-star hotels")}
    ${tierBlock("luxury", "4-5 star, resorts, villas")}`;
}

function hotelItem(x) {
  return `<div class="item">
    <div><div class="name">${esc(x.name)}</div>
      <div class="sub2">${x.rating ? `★ ${x.rating} (${x.reviews || 0}) · ` : ""}${esc(x.type || "")}${x.address ? " · " + esc(x.address) : ""}</div></div>
    <div class="actions">
      ${x.maps_url ? `<a class="small-btn" target="_blank" rel="noopener" href="${esc(x.maps_url)}">Map</a>` : ""}
      <a class="small-btn primary" target="_blank" rel="noopener" href="${esc(x.book_url)}">Book</a>
    </div></div>`;
}

/* ---------- Flights ---------- */
async function renderFlights() {
  const d = state.selected, c = state.cache[d.id], box = $("#tab-content");
  const origin = c.origin ?? q().origin ?? "";
  box.innerHTML = `
    <div class="controls" style="grid-template-columns:1fr auto;margin-bottom:12px">
      <label>Flying from<input id="fl-origin" type="text" value="${esc(origin)}" placeholder="City or airport code"></label>
      <button class="small-btn primary" id="fl-go" style="height:42px">Search</button>
    </div>
    <div id="fl-out">${origin ? loading("Looking for the cheapest days to fly…") : `<p class="muted">Enter where you're flying from.</p>`}</div>`;
  $("#fl-go").onclick = () => { c.origin = $("#fl-origin").value.trim(); c.flights = null; renderFlights(); };
  if (!origin) return;
  if (!c.flights) {
    try {
      c.flights = await api("/api/flights?" + new URLSearchParams({ origin, destination: d.airport, ...(q().month ? { month: q().month } : {}) }));
    } catch (e) { $("#fl-out").innerHTML = `<div class="alert">${esc(e.message)}</div>`; return; }
  }
  if (state.selected !== d || !$("#fl-out")) return;
  const f = c.flights;
  const maxP = Math.max(...f.by_month.map((m) => m.price || 0), 1);
  const minP = Math.min(...f.by_month.map((m) => m.price || Infinity));
  $("#fl-out").innerHTML = `
    ${f.note ? `<div class="alert">${esc(f.note)}</div>` : ""}
    ${f.origin ? `<p><strong>${esc(f.origin.name)} (${esc(f.origin.code)})</strong> → <strong>${esc(f.destination)}</strong>${f.month ? ` in ${esc(f.month)}` : ""}</p>` : ""}
    ${f.cheapest.length ? `<div class="tier-title">Cheapest fares found <small>round trip, per person, ${esc(f.currency)}</small></div>
      <div class="list">${f.cheapest.map((t) => `
        <div class="item"><div>
          <div class="price">${money(t.price)}</div>
          <div class="sub2">${esc(t.airline || "")} ${esc(t.flight_number || "")} · ${t.departure_at ? new Date(t.departure_at).toDateString() : ""}${t.return_at ? " → " + new Date(t.return_at).toDateString() : ""} · ${t.transfers === 0 ? "direct" : (t.transfers ?? "?") + " stop(s)"}</div>
        </div>${t.book_url ? `<a class="small-btn primary" target="_blank" rel="noopener" href="${esc(t.book_url)}">View</a>` : ""}</div>`).join("")}</div>` : ""}
    ${f.by_month.length ? `<div class="tier-title">Cheapest month to fly <small>lowest fare seen per month</small></div>
      <div class="bars">${f.by_month.map((m) => `<div class="bar ${m.price === minP ? "cheapest" : ""}"><span>${esc(m.month)}</span><span><span class="fill" style="width:${(100 * (m.price || 0)) / maxP}%"></span></span><span>${money(m.price)}</span></div>`).join("")}</div>` : ""}
    <div class="tier-title">Live search <small>opens with this route filled in</small></div>
    <div class="link-row">${Object.entries(f.links || {}).map(([k, u]) => `<a class="small-btn" target="_blank" rel="noopener" href="${esc(u)}">${esc(k)} ↗</a>`).join("")}</div>
    <p class="muted">Tip: flying mid-week and booking 6-10 weeks ahead is usually cheapest for international routes.</p>`;
}

/* ---------- Guides ---------- */
async function renderGuides() {
  const d = state.selected, c = state.cache[d.id], box = $("#tab-content");
  if (!c.guides) {
    box.innerHTML = loading("Finding local guides and tour operators…");
    try { c.guides = await api("/api/guides?" + new URLSearchParams({ name: d.name, country: d.country, lat: d.lat, lng: d.lng })); }
    catch (e) { box.innerHTML = `<div class="alert">${esc(e.message)}</div>`; return; }
  }
  if (state.selected !== d || !$(".tab.active[data-tab=guides]")) return;
  const g = c.guides;
  box.innerHTML = `
    <div class="tier-title">Local guides & tour offices nearby <small>${g.source === "google" ? "Google Places" : "OpenStreetMap"}</small></div>
    <div class="list">${g.guides.length ? g.guides.map((x) => `
      <div class="item"><div><div class="name">${esc(x.name)}</div>
        <div class="sub2">${x.rating ? `★ ${x.rating} (${x.reviews || 0}) · ` : ""}${esc(x.type || "")}${x.phone ? " · " + esc(x.phone) : ""}</div></div>
        <div class="actions">${x.website ? `<a class="small-btn" target="_blank" rel="noopener" href="${esc(x.website)}">Website</a>` : ""}
        ${x.maps_url ? `<a class="small-btn" target="_blank" rel="noopener" href="${esc(x.maps_url)}">Map</a>` : ""}</div></div>`).join("")
      : `<div class="muted">No listed guide offices found nearby. Use the platforms below, or ask your guesthouse.</div>`}</div>
    <div class="tier-title">Book a guide or experience</div>
    <div class="link-row">${Object.entries(g.platforms).map(([k, u]) => `<a class="small-btn" target="_blank" rel="noopener" href="${esc(u)}">${esc(k)} ↗</a>`).join("")}</div>
    <div class="box"><h4>How to pick a good guide</h4><ul>${g.tips.map((t) => `<li>${esc(t)}</li>`).join("")}</ul></div>`;
}

/* ---------- Budget ---------- */
function renderBudget() {
  const d = state.selected, c = state.cache[d.id], box = $("#tab-content");
  const fare = c.flights && c.flights.cheapest.length ? c.flights.cheapest[0].price : "";
  box.innerHTML = `
    <div class="controls" style="grid-template-columns:repeat(4,1fr)">
      <label>Style<select id="bg-tier">${["budget", "mid", "luxury"].map((t) => `<option value="${t}" ${t === q().budget ? "selected" : ""}>${TIER_LABEL[t]}</option>`).join("")}</select></label>
      <label>Days<input id="bg-days" type="number" min="1" value="${q().days || 6}"></label>
      <label>Travellers<input id="bg-trav" type="number" min="1" value="${q().travelers || 2}"></label>
      <label>Flight / person ($)<input id="bg-fare" type="number" min="0" value="${fare}" placeholder="see Flights tab"></label>
    </div>
    <div id="bg-out" style="margin-top:16px"></div>
    <p class="muted">Daily cost = stay + food + local transport + activities, per person. It's an estimate for planning, not a quote.</p>`;
  const calc = () => {
    const tier = $("#bg-tier").value, days = +$("#bg-days").value || 1, n = +$("#bg-trav").value || 1, f = +$("#bg-fare").value || 0;
    const daily = d.cost ? d.cost[tier] : 0;
    const ground = daily * days * n, air = f * n;
    $("#bg-out").innerHTML = `<table class="budget-table">
      <tr><td>Daily spend (${TIER_LABEL[tier]}) · ${money(daily)} × ${days} days × ${n}</td><td>${money(ground)}</td></tr>
      <tr><td>Flights · ${f ? money(f) + " × " + n : "not added yet"}</td><td>${f ? money(air) : "—"}</td></tr>
      <tr><td>Contingency (10%)</td><td>${money((ground + air) * 0.1)}</td></tr>
      <tr><td>Estimated total</td><td>${money((ground + air) * 1.1)}</td></tr></table>
      <p class="muted">≈ ${money(((ground + air) * 1.1) / n)} per person.</p>`;
  };
  $$("#tab-content input, #tab-content select").forEach((el) => el.addEventListener("input", calc));
  calc();
}

/* ------------------------------------------------------------------ */
/* Saved trips (stored in your browser)                                */
/* ------------------------------------------------------------------ */
function updateSavedCount() { $("#saved-count").textContent = state.saved.length; }
function toggleSave(d, btn) {
  const i = state.saved.findIndex((s) => s.id === d.id);
  if (i >= 0) state.saved.splice(i, 1); else state.saved.push(d);
  localStorage.setItem("ww_saved", JSON.stringify(state.saved));
  btn.classList.toggle("saved", i < 0);
  updateSavedCount();
}
function showSaved() {
  if (!state.saved.length) return alert("Tap ♥ on a destination to save it here.");
  state.results = state.saved.slice();
  renderResults({ mode: "saved", interpreted: { summary: "Your saved places, stored in this browser." }, destinations: state.results });
  $("#mode-badge").textContent = "♥ Saved";
}

document.addEventListener("DOMContentLoaded", init);
