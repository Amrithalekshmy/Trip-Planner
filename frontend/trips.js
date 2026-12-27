/* Accounts, saved trips, expenses, collaborators and sharing.
 * Views: #trips, #trip/<id>, ?shared=<token> */
const CATEGORY_ICON = { stay: "🏨", food: "🍜", transport: "🚌", flights: "✈️", activities: "🎟", shopping: "🛍", other: "•" };
const tripState = { trip: null, tab: "route", map: null, currencies: null };

/* format an amount in the trip's currency (or another one) */
function tripMoney(n, cur = tripState.trip?.currency || "USD") {
  if (n == null || isNaN(n)) return "—";
  try {
    return new Intl.NumberFormat(undefined, { style: "currency", currency: cur, maximumFractionDigits: Math.abs(n) >= 100 ? 0 : 2 }).format(n);
  } catch { return `${cur} ${Math.round(n).toLocaleString()}`; }
}

async function loadCurrencies() {
  if (!tripState.currencies) {
    try { tripState.currencies = await api("/api/currencies"); } catch { tripState.currencies = ["USD", "EUR", "GBP", "INR"]; }
  }
  return tripState.currencies;
}

function currencyOptions(selected) {
  const list = tripState.currencies || [];
  return (list.includes(selected) ? list : [selected, ...list]).map((c) => `<option ${c === selected ? "selected" : ""}>${c}</option>`).join("");
}

/* ---------------- setup ---------------- */
async function initTrips() {
  $("#trips-btn").addEventListener("click", () => requireLogin(() => (location.hash = "#trips")));
  $("#account-btn").addEventListener("click", onAccountClick);
  $("#modal").addEventListener("click", (e) => e.target.id === "modal" && closeModal());
  window.addEventListener("hashchange", route);
  // pick up collaborators' changes when coming back to the tab
  document.addEventListener("visibilitychange", () => document.visibilityState === "visible" && refreshTrip());
  try { state.user = await api("/api/auth/me"); } catch { state.user = null; }
  updateAccountButton();
  route();
}

function route() {
  const shared = new URLSearchParams(location.search).get("shared");
  const h = location.hash;
  if (shared) return showShared(shared);
  if (h === "#trips") return requireLogin(showTripsList, showHome);
  const m = h.match(/^#trip\/(\d+)$/);
  if (m) return requireLogin(() => showTrip(+m[1]), showHome);
  showHome();
}

function setView(name) {
  const home = name === "home";
  $(".hero").classList.toggle("hidden", !home);
  $("#results").classList.toggle("hidden", !home || !state.results.length);
  $("#trips-view").classList.toggle("hidden", home);
  document.body.classList.toggle("trip-mode", !home);
  if (!home) { closeDrawer(); window.scrollTo(0, 0); }
}
function showHome() { setView("home"); if (state.map) state.map.resize(); }

function toast(msg, html = "") {
  let t = $("#toast");
  if (!t) { t = document.createElement("div"); t.id = "toast"; t.className = "toast"; document.body.appendChild(t); }
  t.innerHTML = esc(msg) + html;
  t.classList.add("show");
  clearTimeout(t._timer);
  t._timer = setTimeout(() => t.classList.remove("show"), 4000);
}

/* ---------------- modal + accounts ---------------- */
function openModal(html) { $("#modal-body").innerHTML = html; $("#modal").classList.remove("hidden"); }
function closeModal() { $("#modal").classList.add("hidden"); }

function updateAccountButton() {
  $("#account-btn").textContent = state.user ? `👤 ${state.user.name}` : "Sign in";
}

async function onAccountClick() {
  if (!state.user) return openAuth();
  if (confirm(`Signed in as ${state.user.email}.\n\nSign out?`)) {
    await api("/api/auth/logout", { method: "POST" });
    if (window.caches) await caches.delete("trips-data");  // don't leave trips readable offline after sign-out
    state.user = null;
    updateAccountButton();
    location.hash = "";
    showHome();
  }
}

/* Run `fn` now if signed in, otherwise after a successful sign-in. */
function requireLogin(fn, otherwise) {
  if (state.user) return fn();
  openAuth(fn);
  if (otherwise) otherwise();
}

function openAuth(after, mode = "login") {
  const signup = mode === "signup";
  openModal(`
    <h3 class="modal-title">${signup ? "Create your account" : "Welcome back"}</h3>
    <p class="muted">${signup ? "Save trips, plan multi-stop routes, track expenses and share with friends." : "Sign in to see your trips."}</p>
    <form id="auth-form" class="form-stack">
      ${signup ? `<label>Name<input name="name" required maxlength="60" autocomplete="name"></label>` : ""}
      <label>Email<input name="email" type="email" required autocomplete="email"></label>
      <label>Password<input name="password" type="password" required minlength="${signup ? 8 : 1}" autocomplete="${signup ? "new-password" : "current-password"}">
        ${signup ? `<span class="muted">At least 8 characters</span>` : ""}</label>
      <div id="auth-error" class="error"></div>
      <button class="primary-btn" type="submit">${signup ? "Create account" : "Sign in"}</button>
    </form>
    <p class="muted center">${signup ? "Already have an account?" : "New here?"}
      <a href="#" id="auth-switch">${signup ? "Sign in" : "Create an account"}</a></p>`);
  $("#auth-switch").onclick = (e) => { e.preventDefault(); openAuth(after, signup ? "login" : "signup"); };
  $("#auth-form").onsubmit = async (e) => {
    e.preventDefault();
    const body = Object.fromEntries(new FormData(e.target));
    try {
      state.user = await api(`/api/auth/${signup ? "signup" : "login"}`, { method: "POST", body });
      updateAccountButton();
      closeModal();
      toast(signup ? `Welcome, ${state.user.name}!` : "Signed in");
      if (after) after();
    } catch (err) {
      $("#auth-error").textContent = friendlyError(err);
    }
  };
  setTimeout(() => $("#auth-form input")?.focus(), 50);
}

function friendlyError(err) {
  try {
    const d = JSON.parse(err.message);
    if (Array.isArray(d)) return d.map((x) => `${x.loc?.slice(-1)[0]}: ${x.msg}`).join(". ");
    return String(d);
  } catch { return err.message.replace(/^"|"$/g, ""); }
}

/* ---------------- add a destination to a trip ---------------- */
function openAddToTrip(dest) {
  requireLogin(async () => {
    openModal(loading("Loading your trips…"));
    const trips = await api("/api/trips");
    const nights = Math.max(1, Math.min(q().days || 3, 14));
    openModal(`
      <h3 class="modal-title">Add ${esc(dest.name)} to…</h3>
      <div class="list">${trips.map((t) => `
        <button class="item pick" data-id="${t.id}" type="button">
          <div><div class="name">${esc(t.title)}</div><div class="sub2">${t.stops.length} stop(s)${t.stops.length ? ": " + esc(t.stops.join(" → ")) : ""}</div></div>
          <span class="small-btn">Add</span>
        </button>`).join("") || `<p class="muted">You don't have any trips yet.</p>`}</div>
      <form id="new-trip-form" class="form-stack" style="margin-top:16px">
        <label>Or start a new trip<input name="title" required maxlength="120" value="${esc(dest.name)} trip"></label>
        <button class="primary-btn" type="submit">Create trip with ${esc(dest.name)}</button>
      </form>`);
    const add = async (tripId) => {
      await api(`/api/trips/${tripId}/stops`, { method: "POST", body: { destination: dest, nights } });
      closeModal();
      toast(`${dest.name} added`, ` <a href="#trip/${tripId}">Open trip →</a>`);
    };
    $$(".pick").forEach((b) => (b.onclick = () => add(+b.dataset.id)));
    $("#new-trip-form").onsubmit = async (e) => {
      e.preventDefault();
      const query = state.query || {};
      const trip = await api("/api/trips", { method: "POST", body: {
        title: e.target.title.value, travelers: query.travelers || 2, budget_tier: query.budget || "mid",
        start_date: defaultDates()[0],
      } });
      await add(trip.id);
    };
  });
}

/* ---------------- my trips ---------------- */
async function showTripsList() {
  setView("trips");
  const box = $("#trips-view");
  box.innerHTML = loading("Loading your trips…");
  const trips = await api("/api/trips");
  box.innerHTML = `
    <div class="trips-head"><h2>My trips</h2>
      <button class="primary-btn inline" id="new-trip" type="button">＋ New trip</button></div>
    ${trips.length ? `<div class="trip-grid">${trips.map((t) => `
      <a class="trip-card" href="#trip/${t.id}">
        <h3>${esc(t.title)}</h3>
        ${t.role === "editor" ? `<span class="shared-badge">👥 Shared by ${esc(t.owner_name)}</span>` : ""}
        <div class="muted">${t.start_date ? new Date(t.start_date).toDateString() + " · " : ""}${t.total_nights} nights · ${t.travelers} traveller(s)</div>
        <div class="route-line">${t.stops.length ? t.stops.map(esc).join(" → ") : "No stops yet"}</div>
        ${t.cover ? `<p class="blurb">${esc(t.cover)}</p>` : ""}
      </a>`).join("")}</div>`
    : `<div class="empty"><p>No trips yet.</p><p class="muted">Search for places on the home page and press <strong>＋ Add to trip</strong>, or start an empty trip.</p></div>`}`;
  $("#new-trip").onclick = async () => {
    const title = prompt("Trip name", "My next adventure");
    if (!title) return;
    const t = await api("/api/trips", { method: "POST", body: { title } });
    location.hash = `#trip/${t.id}`;
  };
}

/* ---------------- one trip ---------------- */
async function showTrip(id) {
  setView("trip");
  $("#trips-view").innerHTML = loading("Opening trip…");
  try { [tripState.trip] = await Promise.all([api(`/api/trips/${id}`), loadCurrencies()]); }
  catch { $("#trips-view").innerHTML = `<div class="alert">Trip not found.</div>`; return; }
  renderTrip();
}

async function showShared(token) {
  setView("trip");
  $("#trips-view").innerHTML = loading("Opening shared trip…");
  try { tripState.trip = await api(`/api/shared/${encodeURIComponent(token)}`); }
  catch { $("#trips-view").innerHTML = `<div class="alert">This share link is invalid or was turned off.</div>`; return; }
  tripState.tab = "route";
  renderTrip();
}

/* reload the open trip if someone else changed it (skipped while the user is typing) */
async function refreshTrip() {
  const t = tripState.trip;
  if (!t || t.read_only || !location.hash.startsWith("#trip/") || !$("#modal").classList.contains("hidden")) return;
  if ($("#trips-view").contains(document.activeElement) && document.activeElement.matches("input, textarea, select")) return;
  try {
    const fresh = await api(`/api/trips/${t.id}`);
    if (fresh.updated_at !== t.updated_at) { tripState.trip = fresh; renderTrip(); }
  } catch { location.hash = "#trips"; }  // access was removed
}

/* send a change to the server and redraw with the result */
async function tripCall(path, method = "POST", body) {
  try {
    const t = await api(`/api/trips/${tripState.trip.id}${path}`, { method, body });
    const optimized = t.optimized;
    tripState.trip = t;
    renderTrip();
    return optimized;
  } catch (e) { toast("Couldn't save: " + friendlyError(e)); }
}

function stopDates(trip) {
  if (!trip.start_date) return [];
  let d = new Date(trip.start_date + "T00:00:00");
  return trip.stops.map((s) => {
    const from = new Date(d);
    d.setDate(d.getDate() + s.nights);
    const fmt = (x) => x.toLocaleDateString(undefined, { month: "short", day: "numeric" });
    return `${fmt(from)} – ${fmt(d)}`;
  });
}

function renderTrip() {
  const t = tripState.trip, ro = !!t.read_only, box = $("#trips-view"), owner = t.role === "owner";
  box.innerHTML = `
    ${ro ? `<div class="alert">👀 You're viewing a shared trip (read-only).</div>` : `<a class="back" href="#trips">← My trips</a>`}
    <div class="trip-header">
      ${ro ? `<h2>${esc(t.title)}</h2>` : `<input class="title-input" id="t-title" value="${esc(t.title)}" maxlength="120" aria-label="Trip name">`}
      <div class="trip-stats">
        <span><strong>${t.stops.length}</strong> stops</span>
        <span><strong>${t.total_nights}</strong> nights</span>
        <span><strong>${Math.round(t.total_km).toLocaleString()}</strong> km</span>
        <span>≈ <strong>${tripMoney(t.planned_cost)}</strong> planned</span>
      </div>
      ${ro ? "" : `<div class="trip-actions">
        <button class="small-btn" id="t-opt" type="button" ${t.stops.length < 3 ? "disabled title='Needs 3+ stops'" : ""}>🧭 Optimise route</button>
        <button class="small-btn" id="t-people" type="button">👥 People${t.collaborators.length ? ` (${t.collaborators.length + 1})` : ""}</button>
        ${owner ? `<button class="small-btn" id="t-share" type="button">🔗 ${t.share_token ? "Copy share link" : "Share"}</button>` : ""}
        ${owner && t.share_token ? `<button class="small-btn" id="t-unshare" type="button">Stop sharing</button>` : ""}
        <button class="small-btn" type="button" onclick="window.print()">🖨 Print</button>
        ${owner ? `<button class="small-btn danger" id="t-del" type="button">Delete</button>` : ""}
      </div>`}
    </div>
    ${ro ? "" : `<div class="controls trip-settings">
      <label>Start date<input type="date" id="t-start" value="${t.start_date || ""}"></label>
      <label>Travellers<input type="number" id="t-trav" min="1" max="20" value="${t.travelers}"></label>
      <label>Currency<select id="t-cur">${currencyOptions(t.currency)}</select></label>
      <label>Style<select id="t-tier">${["budget", "mid", "luxury"].map((x) => `<option value="${x}" ${x === t.budget_tier ? "selected" : ""}>${TIER_LABEL[x]}</option>`).join("")}</select></label>
      <label>Who's going (comma separated)<input id="t-members" value="${esc(t.members.join(", "))}"></label>
    </div>`}
    <div class="trip-grid-2">
      <div>
        <nav class="tabs">
          <button class="tab ${tripState.tab === "route" ? "active" : ""}" data-ttab="route" type="button">🗺 Route & plan</button>
          ${ro ? "" : `<button class="tab ${tripState.tab === "expenses" ? "active" : ""}" data-ttab="expenses" type="button">💸 Expenses</button>
          <button class="tab ${tripState.tab === "visa" ? "active" : ""}" data-ttab="visa" type="button">🛂 Visa & safety</button>
          <button class="tab ${tripState.tab === "notes" ? "active" : ""}" data-ttab="notes" type="button">📝 Notes</button>`}
        </nav>
        <div id="trip-tab"></div>
      </div>
      <div class="map-wrap trip-map"><div id="trip-map"></div></div>
    </div>`;

  $$("[data-ttab]").forEach((b) => (b.onclick = () => { tripState.tab = b.dataset.ttab; renderTrip(); }));
  if (!ro) bindTripHeader(t);
  ({ route: renderRouteTab, expenses: renderExpensesTab, visa: renderVisaTab, notes: renderNotesTab })[ro ? "route" : tripState.tab]();
  drawTripMap(t);
}

function bindTripHeader(t) {
  $("#t-title").onchange = (e) => tripCall("", "PATCH", { title: e.target.value });
  $("#t-start").onchange = (e) => tripCall("", "PATCH", { start_date: e.target.value || null });
  $("#t-trav").onchange = (e) => tripCall("", "PATCH", { travelers: +e.target.value || 1 });
  $("#t-tier").onchange = (e) => tripCall("", "PATCH", { budget_tier: e.target.value });
  $("#t-cur").onchange = async (e) => {
    await tripCall("", "PATCH", { currency: e.target.value });
    if (tripState.trip.expenses?.length) toast(`Expenses converted to ${tripState.trip.currency}`);
  };
  $("#t-members").onchange = (e) => tripCall("", "PATCH", { members: e.target.value.split(",") });
  $("#t-opt").onclick = async () => {
    const r = await tripCall("/optimize");
    if (r) toast(r.saved_km > 1 ? `Route optimised: ${Math.round(r.saved_km).toLocaleString()} km shorter` : "Your route was already the shortest");
  };
  $("#t-people").onclick = openPeople;
  if (t.role !== "owner") return;
  $("#t-share").onclick = async () => {
    let token = t.share_token;
    if (!token) {
      token = (await api(`/api/trips/${t.id}/share`, { method: "POST" })).share_token;
      tripState.trip.share_token = token;
    }
    const url = `${location.origin}/?shared=${token}`;
    try { await navigator.clipboard.writeText(url); toast("Share link copied. Anyone with it can view (not edit) this trip."); }
    catch { prompt("Copy this link:", url); }
    renderTrip();
  };
  if ($("#t-unshare")) $("#t-unshare").onclick = async () => { await api(`/api/trips/${t.id}/share`, { method: "DELETE" }); tripState.trip.share_token = null; renderTrip(); toast("Sharing turned off"); };
  $("#t-del").onclick = async () => {
    if (!confirm(`Delete "${t.title}"? This can't be undone.`)) return;
    await api(`/api/trips/${t.id}`, { method: "DELETE" });
    location.hash = "#trips";
  };
}

/* ---------- collaborators ---------- */
function openPeople() {
  const t = tripState.trip, owner = t.role === "owner";
  const person = (name, sub, action = "") => `<div class="item"><div><div class="name">${esc(name)}</div><div class="sub2">${esc(sub)}</div></div>${action}</div>`;
  openModal(`
    <h3 class="modal-title">People on this trip</h3>
    <p class="muted">Collaborators can edit stops, expenses and notes. Only the owner can share or delete the trip.</p>
    <div class="list">
      ${person(t.owner.name + (owner ? " (you)" : ""), "Owner")}
      ${t.collaborators.map((c) => person(c.name + (c.id === state.user.id ? " (you)" : ""), c.email,
        owner ? `<button class="small-btn" data-remove="${c.id}" type="button">Remove</button>` : "")).join("")}
    </div>
    ${owner ? `<form id="invite-form" class="form-stack" style="margin-top:16px">
      <label>Invite by email<input name="email" type="email" required placeholder="friend@example.com"></label>
      <span class="muted">They need a Wanderwise account first.</span>
      <div id="invite-error" class="error"></div>
      <button class="primary-btn" type="submit">Invite</button>
    </form>` : `<button class="small-btn danger" id="leave-trip" type="button" style="margin-top:16px">Leave this trip</button>`}`);

  $$("[data-remove]").forEach((b) => (b.onclick = async () => {
    await tripCall(`/collaborators/${b.dataset.remove}`, "DELETE");
    openPeople();
  }));
  if (owner) {
    $("#invite-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        tripState.trip = await api(`/api/trips/${t.id}/collaborators`, { method: "POST", body: { email: e.target.email.value } });
        renderTrip();
        openPeople();
        toast("Invited. The trip now shows up in their trip list.");
      } catch (err) { $("#invite-error").textContent = friendlyError(err); }
    };
  } else {
    $("#leave-trip").onclick = async () => {
      if (!confirm(`Leave "${t.title}"? You'll lose access until the owner invites you again.`)) return;
      await api(`/api/trips/${t.id}/collaborators/${state.user.id}`, { method: "DELETE" });
      closeModal();
      location.hash = "#trips";
      toast("You left the trip");
    };
  }
}

async function drawTripMap(t) {
  tripState.map = await new MapView($("#trip-map")).init();
  const pts = t.stops.map((s, i) => ({ lat: s.lat, lng: s.lng, title: s.name, sub: `${s.nights} nights`, label: String(i + 1) }));
  if (pts.length) { tripState.map.setPoints(pts, { color: "#0f6e64" }); tripState.map.drawRoute(pts); }
}

/* ---------- route tab ---------- */
function renderRouteTab() {
  const t = tripState.trip, ro = !!t.read_only, dates = stopDates(t);
  if (!t.stops.length) {
    $("#trip-tab").innerHTML = `<div class="empty"><p>No stops yet.</p><p class="muted"><a href="#" onclick="location.hash='';return false;">Find places</a> on the home page and press <strong>＋ Add to trip</strong>.</p></div>`;
    return;
  }
  $("#trip-tab").innerHTML = t.stops.map((s, i) => `
    <div class="stop">
      <div class="stop-num">${i + 1}</div>
      <div class="stop-body">
        <div class="stop-top">
          <div><div class="name">${esc(s.name)}</div><div class="sub2">${esc(s.country)}${dates[i] ? " · " + dates[i] : ""}</div></div>
          ${ro ? `<span class="muted">${s.nights} nights</span>` : `<div class="stop-ctrls">
            <button class="icon-btn" data-act="nights-" data-id="${s.id}" title="One night less" type="button">−</button>
            <span class="nights">${s.nights} night${s.nights === 1 ? "" : "s"}</span>
            <button class="icon-btn" data-act="nights+" data-id="${s.id}" title="One more night" type="button">+</button>
            <button class="icon-btn" data-act="up" data-id="${s.id}" ${i === 0 ? "disabled" : ""} title="Move up" type="button">↑</button>
            <button class="icon-btn" data-act="down" data-id="${s.id}" ${i === t.stops.length - 1 ? "disabled" : ""} title="Move down" type="button">↓</button>
            <button class="icon-btn" data-act="remove" data-id="${s.id}" title="Remove" type="button">✕</button>
          </div>`}
        </div>
        ${s.itinerary ? itineraryHtml(s.itinerary) : ro ? "" : `<button class="small-btn" data-act="plan" data-id="${s.id}" type="button">🗓 Plan ${Math.max(s.nights, 1)} day(s) here</button>`}
      </div>
    </div>
    ${s.next_leg_km != null ? `<div class="leg">↓ ${Math.round(s.next_leg_km).toLocaleString()} km · ${esc(s.next_leg_hint)}</div>` : ""}`).join("");

  if (ro) return;
  $$("#trip-tab [data-act]").forEach((b) => (b.onclick = () => stopAction(b.dataset.act, +b.dataset.id, b)));
}

function itineraryHtml(p) {
  return `<details class="stop-plan"><summary>🗓 ${esc(p.title || "Day-by-day plan")}</summary>
    ${(p.days || []).map((x) => `<div class="mini-day"><strong>Day ${x.day}: ${esc(x.title)}</strong><br>
      <span class="muted">Morning</span> ${esc(x.morning)}<br><span class="muted">Afternoon</span> ${esc(x.afternoon)}<br><span class="muted">Evening</span> ${esc(x.evening)}</div>`).join("")}
  </details>`;
}

async function stopAction(act, id, btn) {
  const t = tripState.trip, idx = t.stops.findIndex((s) => s.id === id), s = t.stops[idx];
  if (act === "nights+") return tripCall(`/stops/${id}`, "PATCH", { nights: s.nights + 1 });
  if (act === "nights-") return tripCall(`/stops/${id}`, "PATCH", { nights: Math.max(0, s.nights - 1) });
  if (act === "up") return tripCall(`/stops/${id}`, "PATCH", { position: idx - 1 });
  if (act === "down") return tripCall(`/stops/${id}`, "PATCH", { position: idx + 1 });
  if (act === "remove") return confirm(`Remove ${s.name} from this trip?`) && tripCall(`/stops/${id}`, "DELETE");
  if (act === "plan") {
    btn.disabled = true;
    btn.textContent = "Planning…";
    const month = t.start_date ? new Date(t.start_date).getMonth() + 1 : (q().month || null);
    try {
      const plan = await api("/api/itinerary", { method: "POST", body: {
        destination: { ...s.data, name: s.name, country: s.country, lat: s.lat, lng: s.lng, airport: s.airport },
        days: Math.max(1, Math.min(s.nights, 21)), month, budget: t.budget_tier, travelers: t.travelers,
        description: q().description || "",
      } });
      await tripCall(`/stops/${id}`, "PATCH", { itinerary: plan });
    } catch (e) { toast("Couldn't build the plan: " + friendlyError(e)); btn.disabled = false; }
  }
}

/* ---------- expenses tab ---------- */
function renderExpensesTab() {
  const t = tripState.trip, s = t.expense_summary;
  const maxCat = Math.max(...Object.values(s.by_category), 1);
  const pct = s.planned ? Math.min(100, (100 * s.total) / s.planned) : 0;
  $("#trip-tab").innerHTML = `
    <div class="stat-row">
      <div class="stat"><div class="muted">Spent</div><div class="price">${tripMoney(s.total)}</div></div>
      <div class="stat"><div class="muted">Planned</div><div class="price muted-price">${tripMoney(s.planned)}</div></div>
      <div class="stat"><div class="muted">${s.remaining >= 0 ? "Left" : "Over budget"}</div><div class="price ${s.remaining < 0 ? "over" : ""}">${tripMoney(Math.abs(s.remaining ?? 0))}</div></div>
    </div>
    ${s.planned ? `<div class="progress"><span style="width:${pct}%" class="${pct >= 100 ? "over" : ""}"></span></div>` : ""}

    <form id="exp-form" class="exp-form">
      <input name="title" placeholder="What was it? (e.g. Dinner at the night market)" required maxlength="120">
      <div class="amount-field"><input name="amount" type="number" step="0.01" min="0.01" placeholder="Amount" required aria-label="Amount">
        <select name="currency" aria-label="Currency">${currencyOptions(tripState.lastCurrency || t.currency)}</select></div>
      <select name="category">${t.categories.map((c) => `<option value="${c}">${CATEGORY_ICON[c] || ""} ${c}</option>`).join("")}</select>
      <select name="paid_by" aria-label="Paid by">${t.members.map((m) => `<option>${esc(m)}</option>`).join("")}</select>
      <div class="split">Split between: ${t.members.map((m) => `<label><input type="checkbox" name="split" value="${esc(m)}" checked> ${esc(m)}</label>`).join("")}</div>
      <button class="small-btn primary" type="submit">Add expense</button>
    </form>

    ${Object.keys(s.by_category).length ? `<div class="tier-title">By category</div>
      <div class="bars">${Object.entries(s.by_category).map(([c, v]) => `<div class="bar"><span>${CATEGORY_ICON[c] || ""} ${esc(c)}</span><span><span class="fill" style="width:${(100 * v) / maxCat}%"></span></span><span>${tripMoney(v)}</span></div>`).join("")}</div>` : ""}

    ${t.members.length > 1 ? `<div class="tier-title">Settle up</div>
      ${s.settle_up.length ? `<div class="list">${s.settle_up.map((p) => `<div class="item"><div><strong>${esc(p.from)}</strong> pays <strong>${esc(p.to)}</strong></div><div class="price">${tripMoney(p.amount)}</div></div>`).join("")}</div>`
      : `<p class="muted">Everyone is square.</p>`}` : `<p class="muted">Add travel companions under "Who's going" to split costs.</p>`}

    <div class="tier-title">All expenses</div>
    <div class="list">${t.expenses.length ? t.expenses.slice().reverse().map((e) => `
      <div class="item"><div><div class="name">${CATEGORY_ICON[e.category] || ""} ${esc(e.title)}</div>
        <div class="sub2">${esc(e.paid_by)} paid · split ${e.split_between.length} way${e.split_between.length === 1 ? "" : "s"}${e.currency !== t.currency ? ` · ${tripMoney(e.amount, e.currency)}` : ""}</div></div>
        <div class="actions"><strong>${tripMoney(e.amount_converted)}</strong><button class="icon-btn" data-del="${e.id}" title="Delete" type="button">✕</button></div></div>`).join("")
      : `<p class="muted">Nothing logged yet.</p>`}</div>`;

  $("#exp-form").onsubmit = (e) => {
    e.preventDefault();
    const f = new FormData(e.target);
    tripState.lastCurrency = f.get("currency");  // keep it selected for the next expense
    tripCall("/expenses", "POST", { title: f.get("title"), amount: +f.get("amount"), category: f.get("category"),
      currency: f.get("currency"), paid_by: f.get("paid_by"), split_between: f.getAll("split") });
  };
  $$("[data-del]").forEach((b) => (b.onclick = () => tripCall(`/expenses/${b.dataset.del}`, "DELETE")));
}

/* ---------- visa & safety tab ---------- */
const VISA_STYLE = { free: "ok", home: "ok", easy: "warn", required: "bad", blocked: "bad", unknown: "" };
const ADVISORY_STYLE = { 1: "ok", 2: "warn", 3: "bad", 4: "bad" };

async function renderVisaTab() {
  const t = tripState.trip, box = $("#trip-tab");
  const countries = [...new Set(t.stops.map((s) => s.country).filter(Boolean))];
  if (!countries.length) { box.innerHTML = `<div class="empty"><p>Add some stops to see visa rules and safety levels.</p></div>`; return; }
  if (!tripState.passports) tripState.passports = await api("/api/passports").catch(() => []);
  const passport = localStorage.getItem("passport") || "";
  box.innerHTML = `
    <div class="controls visa-controls"><label>Your passport
      <select id="passport"><option value="">Choose a country…</option>${tripState.passports.map((p) =>
        `<option value="${p.code}" ${p.code === passport ? "selected" : ""}>${esc(p.name)}</option>`).join("")}</select></label></div>
    <div id="visa-list">${passport ? loading("Checking entry rules…") : `<p class="muted">Pick your passport to see what you need for each country.</p>`}</div>`;
  $("#passport").onchange = (e) => { localStorage.setItem("passport", e.target.value); renderVisaTab(); };
  if (!passport) return;

  const params = new URLSearchParams({ passport });
  countries.forEach((c) => params.append("countries", c));
  let info;
  try { info = await api(`/api/travel-info?${params}`); }
  catch { $("#visa-list").innerHTML = `<div class="alert">Couldn't load entry rules right now.</div>`; return; }
  if (tripState.tab !== "visa") return;  // user switched tabs while loading

  $("#visa-list").innerHTML = `
    ${info.notes.map((n) => `<div class="alert">${esc(n)}</div>`).join("")}
    <div class="list">${info.countries.map((c) => `
      <div class="item visa-item">
        <div class="name">${esc(c.country)}</div>
        <div class="visa-tags">
          <span class="tag-status ${VISA_STYLE[c.visa?.kind] ?? ""}">🛂 ${c.visa ? esc(c.visa.label) : "No visa data"}</span>
          ${c.advisory ? `<a class="tag-status ${ADVISORY_STYLE[c.advisory.level]}" href="${esc(c.advisory.link)}" target="_blank" rel="noopener"
              title="US State Department advisory, updated ${esc(c.advisory.updated)}">⚠️ Level ${c.advisory.level}: ${esc(c.advisory.label)}</a>`
            : `<span class="tag-status">No advisory listed</span>`}
        </div>
      </div>`).join("")}</div>
    <p class="muted">Visa rules: Passport Index dataset. Safety levels: US State Department (written for US citizens).
      Rules change, so confirm with the embassy or your government's travel advice before booking.</p>`;
}

/* ---------- notes tab ---------- */
function renderNotesTab() {
  const t = tripState.trip;
  $("#trip-tab").innerHTML = `
    <textarea id="t-notes" rows="14" placeholder="Booking references, visa reminders, packing list, ideas…">${esc(t.notes)}</textarea>
    <p class="muted">Saved automatically when you click away. Notes are private: they're never included in share links.</p>`;
  $("#t-notes").onchange = (e) => tripCall("", "PATCH", { notes: e.target.value }).then(() => toast("Notes saved"));
}
