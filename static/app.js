const scanBtn = document.getElementById("scan-btn");
const addColumnBtn = document.getElementById("add-column-btn");
const scanStatus = document.getElementById("scan-status");
const emptyState = document.getElementById("empty-state");
const results = document.getElementById("results");
const findingsBody = document.getElementById("findings-body");
const findingsCount = document.getElementById("findings-count");
const selectedCount = document.getElementById("selected-count");
const selectAll = document.getElementById("select-all");
const applyBtn = document.getElementById("apply-btn");
const applyStatus = document.getElementById("apply-status");
const previewBody = document.getElementById("preview-body");
const connDot = document.getElementById("conn-dot");
const connText = document.getElementById("conn-text");
const dbTitle = document.getElementById("db-title");
const dbSubtitle = document.getElementById("db-subtitle");
const connectionList = document.getElementById("connection-list");
const addConnectionBtn = document.getElementById("add-connection-btn");
const addConnectionModal = document.getElementById("add-connection-modal");
const addConnectionForm = document.getElementById("add-connection-form");
const addConnectionError = document.getElementById("add-connection-error");
const scanIcon = document.getElementById("scan-icon");
const toastStack = document.getElementById("toast-stack");
const confirmDialog = document.getElementById("confirm-dialog");
const confirmDialogList = document.getElementById("confirm-dialog-list");
const confirmDialogAck = document.getElementById("confirm-dialog-ack");
const confirmDialogOk = document.getElementById("confirm-dialog-ok");
const confirmDialogCancel = document.getElementById("confirm-dialog-cancel");
const closeConfirmDialogBtn = document.getElementById("close-confirm-dialog");
const jobProgress = document.getElementById("job-progress");
const jobProgressLabel = document.getElementById("job-progress-label");
const jobProgressPct = document.getElementById("job-progress-pct");
const jobProgressFill = document.getElementById("job-progress-fill");

let findings = [];
let connectionsList = [];
let activeConnectionId = null;

const ENGINE_LABELS = { mysql: "MySQL", oracle: "Oracle", mongodb: "MongoDB" };

const CATEGORY_BADGE = {
  SSN: "badge-red",
  NAME: "badge-purple",
  EMAIL: "badge-blue",
  PHONE: "badge-blue",
  DOB: "badge-orange",
  CLINICAL_DATE: "badge-orange",
  MRN: "badge-teal",
  DIAGNOSIS: "badge-pink",
  ADDRESS: "badge-green",
  ZIP: "badge-green",
  INSURANCE_ID: "badge-yellow",
  ACCOUNT_NUMBER: "badge-yellow",
  LICENSE_NUMBER: "badge-teal",
  VEHICLE_ID: "badge-gray",
  DEVICE_ID: "badge-gray",
  URL: "badge-blue",
  IP_ADDRESS: "badge-gray",
  CREDIT_CARD: "badge-red",
  BIOMETRIC: "badge-red",
  TAX_ID: "badge-yellow",
  MEMBER_ID: "badge-teal",
  MEDICARE_ID: "badge-orange",
  NPI: "badge-teal",
  SALARY: "badge-yellow",
  GENDER: "badge-gray",
};

function categoryBadgeClass(cat) {
  return CATEGORY_BADGE[cat] || "badge-gray";
}

function confidenceClass(c) {
  if (c >= 0.8) return "conf-high";
  if (c >= 0.6) return "conf-mid";
  return "conf-low";
}

function escapeHtml(s) {
  const div = document.createElement("div");
  div.textContent = s;
  return div.innerHTML;
}

// ---------------------------------------------------------------------
// Toast
// ---------------------------------------------------------------------

function toast(message, { error = false } = {}) {
  const el = document.createElement("div");
  el.className = "toast" + (error ? " toast-error" : "");
  el.textContent = message;
  toastStack.appendChild(el);
  setTimeout(() => {
    el.classList.add("toast-out");
    setTimeout(() => el.remove(), 200);
  }, 4000);
}

// ---------------------------------------------------------------------
// Theme toggle
// ---------------------------------------------------------------------

const themeToggleBtn = document.getElementById("theme-toggle");
if (themeToggleBtn) {
  themeToggleBtn.addEventListener("click", () => {
    const next = document.documentElement.dataset.theme === "light" ? "dark" : "light";
    if (next === "light") document.documentElement.dataset.theme = "light";
    else delete document.documentElement.dataset.theme;
    localStorage.setItem("eclipse_theme", next);
  });
}

// Day/night auto theme: only while no manual preference is saved (the toggle above
// sets one, which then wins permanently). Re-checked periodically so a tab left open
// across dawn/dusk actually flips instead of freezing at whatever loaded first.
function applyAutoTheme() {
  if (localStorage.getItem("eclipse_theme")) return;
  const hour = new Date().getHours();
  const isDay = hour >= 6 && hour < 18;
  if (isDay) document.documentElement.dataset.theme = "light";
  else delete document.documentElement.dataset.theme;
}
setInterval(applyAutoTheme, 5 * 60 * 1000);

// ---------------------------------------------------------------------
// Ribbon height -- measured, not guessed. The floating/pinned sidebar and its
// reveal button offset themselves from the ribbon via --ribbon-h; the ribbon's
// actual height shifts with content (org name wrapping on narrow screens, etc.),
// so a hardcoded px offset drifts out of sync and the sidebar ends up tucked
// under the ribbon instead of flush below it.
// ---------------------------------------------------------------------

function syncRibbonHeight() {
  const ribbon = document.querySelector(".org-ribbon");
  if (ribbon) document.documentElement.style.setProperty("--ribbon-h", ribbon.offsetHeight + "px");
}
syncRibbonHeight();
window.addEventListener("resize", syncRibbonHeight);

// ---------------------------------------------------------------------
// Sidebar pin / unpin
// ---------------------------------------------------------------------

const sidebar = document.getElementById("sidebar");
const sidebarPinBtn = document.getElementById("sidebar-pin-btn");
const sidebarReveal = document.getElementById("sidebar-reveal");
const sidebarBackdrop = document.getElementById("sidebar-backdrop");
const PIN_KEY = "eclipse_sidebar_pinned";

function syncSidebarBackdrop() {
  const open = !sidebarPinned && !sidebar.classList.contains("sidebar-hidden");
  sidebarBackdrop.classList.toggle("visible", open);
}

function applySidebarPinState(pinned) {
  sidebar.classList.toggle("sidebar-floating", !pinned);
  const label = pinned ? "Unpin sidebar" : "Pin sidebar";
  sidebarPinBtn.title = label;
  sidebarPinBtn.setAttribute("aria-label", label);
  sidebarPinBtn.classList.toggle("active", !pinned);
  if (pinned) {
    sidebar.classList.remove("sidebar-hidden");
    sidebarReveal.classList.add("hidden");
  } else {
    sidebar.classList.add("sidebar-hidden");
    sidebarReveal.classList.remove("hidden");
  }
  syncSidebarBackdrop();
}

let sidebarPinned = localStorage.getItem(PIN_KEY) !== "false";
applySidebarPinState(sidebarPinned);

sidebarPinBtn.addEventListener("click", () => {
  sidebarPinned = !sidebarPinned;
  localStorage.setItem(PIN_KEY, String(sidebarPinned));
  applySidebarPinState(sidebarPinned);
});

sidebarReveal.addEventListener("click", () => {
  sidebar.classList.remove("sidebar-hidden");
  sidebarReveal.classList.add("hidden");
  syncSidebarBackdrop();
});

sidebarBackdrop.addEventListener("click", () => {
  sidebar.classList.add("sidebar-hidden");
  sidebarReveal.classList.remove("hidden");
  syncSidebarBackdrop();
});

// Clicking outside an unpinned, currently-open sidebar floats it back away.
document.addEventListener("click", (e) => {
  if (sidebarPinned) return;
  if (sidebar.classList.contains("sidebar-hidden")) return;
  if (sidebar.contains(e.target) || sidebarReveal.contains(e.target) || sidebarBackdrop.contains(e.target)) return;
  sidebar.classList.add("sidebar-hidden");
  sidebarReveal.classList.remove("hidden");
  syncSidebarBackdrop();
});

// ---------------------------------------------------------------------
// Connections
// ---------------------------------------------------------------------

async function loadConnections() {
  const r = await fetch("/api/connections");
  const j = await r.json();
  connectionsList = j.connections || [];
  activeConnectionId = j.active_id;

  renderConnectionList();

  const active = connectionsList.find((c) => c.id === activeConnectionId);
  if (active) {
    dbTitle.textContent = active.name;
    const engineLabel = ENGINE_LABELS[active.db_type] || ENGINE_LABELS.mysql;
    dbSubtitle.innerHTML = `<code class="subtitle-path">${escapeHtml(connSubLabel(active))}</code> · ${engineLabel}`;
    scanBtn.disabled = false;
    addColumnBtn.disabled = false;
  } else {
    dbTitle.textContent = "No connection selected";
    dbSubtitle.textContent = "Add a connection to get started.";
    scanBtn.disabled = true;
    addColumnBtn.disabled = true;
  }

  resetFindingsView();
  await checkConnection();
}

function connSubLabel(c) {
  return c.type === "direct" ? `${c.host} / ${c.database}` : c.vault_path;
}

// Sidebar rows are narrow and truncate with an end-ellipsis -- two connections that
// share a common vault path prefix would both truncate to the same-looking text,
// hiding the one part that actually tells them apart. Show just the last path
// segment there instead; the full path is still available as a tooltip and in the
// page subtitle once a connection is active.
function connSubLabelShort(c) {
  if (c.type === "direct") return `${c.host} / ${c.database}`;
  const parts = c.vault_path.split("/");
  return parts[parts.length - 1] || c.vault_path;
}

function renderConnectionList() {
  connectionList.innerHTML = "";

  if (connectionsList.length === 0) {
    const empty = document.createElement("div");
    empty.className = "sidebar-empty";
    empty.textContent = "No connections yet.";
    connectionList.appendChild(empty);
    return;
  }

  connectionsList.forEach((c) => {
    // Keep the sub-label exactly as before for the common (MySQL) case -- only
    // append the engine name once a connection is something other than the default,
    // so existing MySQL-only setups see no visual change.
    const engineSuffix = c.db_type && c.db_type !== "mysql" ? ` · ${ENGINE_LABELS[c.db_type] || c.db_type}` : "";
    const row = document.createElement("div");
    row.className = "conn-row" + (c.id === activeConnectionId ? " active" : "");
    row.title = connSubLabel(c);
    row.setAttribute("role", "button");
    row.tabIndex = 0;
    row.innerHTML = `
      <span class="conn-row-dot"></span>
      <span class="conn-row-text">
        <span class="conn-row-name">${escapeHtml(c.name)}</span>
        <span class="conn-row-sub">${escapeHtml(connSubLabelShort(c) + engineSuffix)}</span>
      </span>
      <button type="button" class="conn-row-edit" aria-label="Edit connection">
        <svg class="icon" viewBox="0 0 20 20" fill="none"><path d="M13.5 3.5 16.5 6.5 7 16H4v-3l9.5-9.5Z" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"/></svg>
      </button>
    `;
    row.addEventListener("click", () => activateConnection(c.id));
    row.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") activateConnection(c.id);
    });
    row.querySelector(".conn-row-edit").addEventListener("click", (e) => {
      e.stopPropagation();
      openConnectionModal("edit", c);
    });
    connectionList.appendChild(row);
  });
}

async function activateConnection(id) {
  if (id === activeConnectionId) return;
  await fetch(`/api/connections/${id}/activate`, { method: "POST" });
  await loadConnections();
}

function resetFindingsView() {
  findings = [];
  results.classList.add("hidden");
  emptyState.classList.remove("hidden");
  scanStatus.classList.add("hidden");
}

const connTypeButtons = document.querySelectorAll(".conn-type-btn");
const vaultFields = document.getElementById("vault-fields");
const directFields = document.getElementById("direct-fields");
const connEngineSelect = document.getElementById("conn-engine-select");
const engineDatabaseHint = document.getElementById("engine-database-hint");
const oracleDsnToggle = document.getElementById("oracle-dsn-toggle");
const databaseFieldLabel = document.getElementById("database-field-label");
const mongoAuthSourceField = document.getElementById("mongo-auth-source-field");
const dsnTypeButtons = document.querySelectorAll("[data-dsn-type]");

const ENGINE_DEFAULT_PORTS = { mysql: 3306, oracle: 1521, mongodb: 27017 };
const ENGINE_DATABASE_HINTS = {
  mysql: "Stored locally in connections.json, plaintext — fine for local dev/testing. Use Vault instead for a real deployment.",
  oracle: "Stored locally in connections.json, plaintext — fine for local dev/testing. Use Vault instead for a real deployment.",
  mongodb:
    "Stored locally in connections.json, plaintext — fine for local dev/testing. Use Vault instead for a real deployment. " +
    'Set Auth Source below only if credentials are defined elsewhere (e.g. Atlas-style "admin").',
};
const DSN_TYPE_LABELS = { service_name: "Service Name", sid: "SID" };

function updateEngineHint(dbType) {
  engineDatabaseHint.textContent = ENGINE_DATABASE_HINTS[dbType] || ENGINE_DATABASE_HINTS.mysql;
}

function setDsnType(dsnType) {
  dsnTypeButtons.forEach((b) => b.classList.toggle("active", b.dataset.dsnType === dsnType));
  addConnectionForm.oracle_dsn_type.value = dsnType;
  if (connEngineSelect.value === "oracle") {
    databaseFieldLabel.textContent = DSN_TYPE_LABELS[dsnType] || DSN_TYPE_LABELS.service_name;
  }
}

function updateEngineFields(dbType) {
  oracleDsnToggle.classList.toggle("hidden", dbType !== "oracle");
  mongoAuthSourceField.classList.toggle("hidden", dbType !== "mongodb");
  databaseFieldLabel.textContent = dbType === "oracle"
    ? (DSN_TYPE_LABELS[addConnectionForm.oracle_dsn_type.value] || DSN_TYPE_LABELS.service_name)
    : "Database";
}

dsnTypeButtons.forEach((btn) => {
  btn.addEventListener("click", () => setDsnType(btn.dataset.dsnType));
});

connEngineSelect.addEventListener("change", () => {
  const dbType = connEngineSelect.value;
  addConnectionForm.db_type.value = dbType;
  addConnectionForm.port.value = ENGINE_DEFAULT_PORTS[dbType] || 3306;
  updateEngineHint(dbType);
  updateEngineFields(dbType);
});

function setConnType(type) {
  connTypeButtons.forEach((b) => b.classList.toggle("active", b.dataset.type === type));
  addConnectionForm.type.value = type;
  if (type === "vault") {
    vaultFields.classList.remove("hidden");
    directFields.classList.add("hidden");
    addConnectionForm.vault_path.required = true;
    ["host", "port", "user", "password", "database"].forEach((f) => (addConnectionForm[f].required = false));
  } else {
    vaultFields.classList.add("hidden");
    directFields.classList.remove("hidden");
    addConnectionForm.vault_path.required = false;
    ["host", "port", "user", "password", "database"].forEach((f) => (addConnectionForm[f].required = true));
  }
}

// Editing a "direct" connection leaves password blank = keep the current one (the
// real password never round-trips to the browser). That only makes sense while the
// type stays "direct" -- switch types mid-edit (e.g. vault -> direct) and there's no
// existing password to keep, so it becomes required again like a fresh add.
function refreshPasswordRequirement() {
  if (addConnectionForm.type.value !== "direct") return;
  const keepsExistingPassword = editingConnection && editingConnection.type === "direct";
  addConnectionForm.password.required = !keepsExistingPassword;
  addConnectionForm.password.placeholder = keepsExistingPassword ? "Leave blank to keep current password" : "";
}

connTypeButtons.forEach((btn) => {
  btn.addEventListener("click", () => {
    setConnType(btn.dataset.type);
    refreshPasswordRequirement();
  });
});

const addConnectionTitle = document.getElementById("add-connection-title");
const addConnectionSubmit = document.getElementById("add-connection-submit");

let editingConnection = null;

function openConnectionModal(mode, conn) {
  editingConnection = mode === "edit" ? conn : null;
  addConnectionForm.reset();
  addConnectionError.classList.add("hidden");

  if (mode === "edit") {
    addConnectionTitle.textContent = "Edit Connection";
    addConnectionSubmit.textContent = "Test & Save Changes";
    setConnType(conn.type);
    const dbType = conn.db_type || "mysql";
    connEngineSelect.value = dbType;
    addConnectionForm.db_type.value = dbType;
    updateEngineHint(dbType);
    updateEngineFields(dbType);
    setDsnType(conn.oracle_dsn_type || "service_name");
    addConnectionForm.mongo_auth_source.value = conn.mongo_auth_source || "";
    addConnectionForm.name.value = conn.name;
    if (conn.type === "vault") {
      addConnectionForm.vault_path.value = conn.vault_path;
    } else {
      addConnectionForm.host.value = conn.host;
      addConnectionForm.port.value = conn.port;
      addConnectionForm.user.value = conn.user;
      addConnectionForm.database.value = conn.database;
    }
  } else {
    addConnectionTitle.textContent = "Add Connection";
    addConnectionSubmit.textContent = "Test & Save";
    setConnType("vault");
    connEngineSelect.value = "mysql";
    addConnectionForm.db_type.value = "mysql";
    updateEngineHint("mysql");
    updateEngineFields("mysql");
    setDsnType("service_name");
  }
  refreshPasswordRequirement();

  addConnectionModal.classList.remove("hidden");
}

addConnectionBtn.addEventListener("click", () => openConnectionModal("add"));
document.getElementById("close-add-connection").addEventListener("click", () => {
  addConnectionModal.classList.add("hidden");
});
addConnectionModal.addEventListener("click", (e) => {
  if (e.target === addConnectionModal) addConnectionModal.classList.add("hidden");
});

addConnectionForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const fd = new FormData(addConnectionForm);
  const body = Object.fromEntries(fd.entries());
  const submitBtn = addConnectionSubmit;
  const isEdit = editingConnection !== null;
  submitBtn.disabled = true;
  submitBtn.textContent = "Testing…";
  addConnectionError.classList.add("hidden");
  try {
    const url = isEdit ? `/api/connections/${editingConnection.id}` : "/api/connections";
    const r = await fetch(url, {
      method: isEdit ? "PUT" : "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const j = await r.json();
    if (!j.ok) {
      addConnectionError.textContent = j.error;
      addConnectionError.classList.remove("hidden");
      return;
    }
    if (!isEdit) await fetch(`/api/connections/${j.connection.id}/activate`, { method: "POST" });
    addConnectionModal.classList.add("hidden");
    await loadConnections();
    toast(isEdit ? "Connection updated." : "Connection added.");
  } catch (err) {
    addConnectionError.textContent = "Error: " + err;
    addConnectionError.classList.remove("hidden");
  } finally {
    submitBtn.disabled = false;
    submitBtn.textContent = isEdit ? "Test & Save Changes" : "Test & Save";
  }
});

async function checkConnection() {
  if (!activeConnectionId) {
    connDot.className = "dot";
    connText.textContent = "no connection";
    return;
  }
  try {
    const r = await fetch("/api/test-connection");
    const j = await r.json();
    connDot.className = "dot " + (j.ok ? "ok" : "bad");
    connText.textContent = j.ok ? "connected" : "connection failed";
    connText.title = j.ok ? "" : j.error || "";
  } catch (e) {
    connDot.className = "dot bad";
    connText.textContent = "connection failed";
  }
}

// ---------------------------------------------------------------------
// Findings table -- compact rows, click anywhere on a row to open detail
// ---------------------------------------------------------------------

function renderFindings() {
  // Rows are rebuilt from scratch below, which would otherwise silently uncheck
  // every selection -- fine for a fresh scan, not fine when this runs mid-session
  // (e.g. after recategorizing one row while others are already selected for apply).
  const checkedIdxs = new Set();
  document.querySelectorAll(".sel:checked").forEach((cb) => checkedIdxs.add(cb.dataset.idx));

  findingsBody.innerHTML = "";

  findings.forEach((f, idx) => {
    if (!f.strategy) f.strategy = f.strategies[0];

    const maskable = f.maskable !== false;
    const tr = document.createElement("tr");
    tr.className = "row-clickable" + (maskable ? "" : " row-disabled");

    const samples = f.sample_preview
      .slice(0, 2)
      .map((s) => `<code class="chip">${escapeHtml(s)}</code>`)
      .join("");

    const strategyCell = maskable
      ? `<span class="row-strategy" data-idx="${idx}">${escapeHtml(f.strategy)}</span>`
      : `<span class="unmaskable-tag" title="${escapeHtml(f.unmaskable_reason || "")}">no PK</span>`;

    tr.innerHTML = `
      <td class="col-check"><input type="checkbox" class="sel" data-idx="${idx}" ${maskable ? "" : "disabled"}></td>
      <td>
        <div class="col-cell-main">${escapeHtml(f.table)}.${escapeHtml(f.column)}</div>
        <div class="col-cell-sub">${escapeHtml(f.data_type)}</div>
      </td>
      <td><span class="badge ${categoryBadgeClass(f.category)}">${f.category}</span></td>
      <td><span class="conf-pill ${confidenceClass(f.confidence)}">${Math.round(f.confidence * 100)}%</span></td>
      <td>${samples}</td>
      <td>${strategyCell}</td>
      <td class="col-chevron">
        <svg class="icon" viewBox="0 0 20 20" fill="none"><path d="M7.5 4.5 13 10l-5.5 5.5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>
      </td>
    `;

    tr.addEventListener("click", (e) => {
      if (e.target.closest(".col-check")) return;
      openDetailModal(idx);
    });

    findingsBody.appendChild(tr);
  });

  document.querySelectorAll(".sel").forEach((cb) => {
    if (checkedIdxs.has(cb.dataset.idx)) cb.checked = true;
    cb.addEventListener("change", updateSelectedCount);
  });
  updateSelectedCount();
}

function updateSelectedCount() {
  const n = document.querySelectorAll(".sel:checked").length;
  selectedCount.textContent = `${n} selected`;
  applyBtn.disabled = n === 0;
}

selectAll.addEventListener("change", () => {
  document.querySelectorAll(".sel:not(:disabled)").forEach((cb) => (cb.checked = selectAll.checked));
  updateSelectedCount();
});

// ---------------------------------------------------------------------
// Column detail modal -- everything about one finding: full samples,
// strategy picker, on-demand preview, and whether it's in the selection.
// ---------------------------------------------------------------------

const detailModal = document.getElementById("detail-modal");
const detailTitle = document.getElementById("detail-title");
const detailBadge = document.getElementById("detail-badge");
const detailConfidence = document.getElementById("detail-confidence");
const detailType = document.getElementById("detail-type");
const detailSamplesList = document.getElementById("detail-samples-list");
const detailUnmaskable = document.getElementById("detail-unmaskable");
const detailControls = document.getElementById("detail-controls");
const detailCategorySelect = document.getElementById("detail-category-select");
const detailStrategySelect = document.getElementById("detail-strategy-select");
const detailPreviewBtn = document.getElementById("detail-preview-btn");
const detailPreviewResult = document.getElementById("detail-preview-result");
const detailPreviewCount = document.getElementById("detail-preview-count");
const detailIncludeRow = document.getElementById("detail-include-row");
const detailIncludeCheckbox = document.getElementById("detail-include-checkbox");

let currentDetailIdx = null;

async function openDetailModal(idx) {
  currentDetailIdx = idx;
  const f = findings[idx];
  const maskable = f.maskable !== false;

  detailTitle.textContent = `${f.table}.${f.column}`;
  detailBadge.className = `badge ${categoryBadgeClass(f.category)}`;
  detailBadge.textContent = f.category;
  detailConfidence.className = `conf-pill ${confidenceClass(f.confidence)}`;
  detailConfidence.textContent = `${Math.round(f.confidence * 100)}% confidence`;
  detailType.textContent = f.data_type;
  detailSamplesList.innerHTML = f.sample_preview.map((s) => `<code class="chip">${escapeHtml(s)}</code>`).join("");

  detailPreviewResult.classList.add("hidden");
  previewBody.innerHTML = "";

  if (maskable) {
    detailUnmaskable.classList.add("hidden");
    detailControls.classList.remove("hidden");
    detailIncludeRow.classList.remove("hidden");
    const categories = await loadCategories();
    detailCategorySelect.innerHTML = categories
      .map((c) => `<option value="${escapeHtml(c)}" ${c === f.category ? "selected" : ""}>${escapeHtml(c)}</option>`)
      .join("");
    detailStrategySelect.innerHTML = f.strategies
      .map((s) => `<option value="${s}" ${s === f.strategy ? "selected" : ""}>${s}</option>`)
      .join("");
    const rowCheckbox = document.querySelector(`.sel[data-idx="${idx}"]`);
    detailIncludeCheckbox.checked = rowCheckbox ? rowCheckbox.checked : false;
  } else {
    detailUnmaskable.textContent = f.unmaskable_reason || "This column cannot be masked.";
    detailUnmaskable.classList.remove("hidden");
    detailControls.classList.add("hidden");
    detailIncludeRow.classList.add("hidden");
  }

  detailModal.classList.remove("hidden");
}

// Re-categorizing goes through the same endpoint "Pick a column" uses to add a
// finding -- it's the one place that knows how to recompute strategies/maskability/
// samples for the new category, so re-run it instead of just patching category
// client-side and leaving the rest of the finding stale.
detailCategorySelect.addEventListener("change", async () => {
  if (currentDetailIdx === null) return;
  const f = findings[currentDetailIdx];
  const newCategory = detailCategorySelect.value;
  if (newCategory === f.category) return;

  detailCategorySelect.disabled = true;
  try {
    const r = await fetch("/api/findings/add", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ table: f.table, column: f.column, category: newCategory }),
    });
    const j = await r.json();
    if (!j.ok) {
      toast(j.error, { error: true });
      detailCategorySelect.value = f.category; // revert the select
      return;
    }
    findings[currentDetailIdx] = j.finding;
    renderFindings();
    await openDetailModal(currentDetailIdx);
    toast(`Recategorized as ${newCategory}.`);
  } catch (e) {
    toast("Error: " + e, { error: true });
    detailCategorySelect.value = f.category;
  } finally {
    detailCategorySelect.disabled = false;
  }
});

detailStrategySelect.addEventListener("change", () => {
  if (currentDetailIdx === null) return;
  findings[currentDetailIdx].strategy = detailStrategySelect.value;
  const rowStrategyEl = document.querySelector(`.row-strategy[data-idx="${currentDetailIdx}"]`);
  if (rowStrategyEl) rowStrategyEl.textContent = detailStrategySelect.value;
  detailPreviewResult.classList.add("hidden"); // stale once strategy changes
});

detailIncludeCheckbox.addEventListener("change", () => {
  if (currentDetailIdx === null) return;
  const rowCheckbox = document.querySelector(`.sel[data-idx="${currentDetailIdx}"]`);
  if (rowCheckbox) {
    rowCheckbox.checked = detailIncludeCheckbox.checked;
    updateSelectedCount();
  }
});

detailPreviewBtn.addEventListener("click", async () => {
  if (currentDetailIdx === null) return;
  const f = findings[currentDetailIdx];
  detailPreviewBtn.disabled = true;
  detailPreviewBtn.textContent = "Loading…";
  try {
    const r = await fetch("/api/preview", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ table: f.table, column: f.column, strategy: f.strategy }),
    });
    const j = await r.json();
    if (!j.ok) {
      toast(j.error, { error: true });
      return;
    }
    const countLabel = j.total_is_estimate ? `~${j.total_rows.toLocaleString()} (approx.)` : j.total_rows.toLocaleString();
    detailPreviewCount.textContent = `${countLabel} non-null rows total — showing ${j.preview.length}`;
    previewBody.innerHTML = j.preview
      .map(
        (p) =>
          `<tr><td class="sample">${escapeHtml(p.pk)}</td><td>${escapeHtml(p.original ?? "")}</td><td class="sample">&rarr;</td><td>${escapeHtml(p.masked ?? "")}</td></tr>`
      )
      .join("");
    detailPreviewResult.classList.remove("hidden");
  } catch (e) {
    toast("Error: " + e, { error: true });
  } finally {
    detailPreviewBtn.disabled = false;
    detailPreviewBtn.textContent = "Preview changes";
  }
});

document.getElementById("close-detail").addEventListener("click", () => detailModal.classList.add("hidden"));
detailModal.addEventListener("click", (e) => {
  if (e.target === detailModal) detailModal.classList.add("hidden");
});

// ---------------------------------------------------------------------
// Scan
// ---------------------------------------------------------------------

scanBtn.addEventListener("click", async () => {
  scanBtn.disabled = true;
  scanIcon.classList.add("spinning");
  scanStatus.classList.remove("hidden", "error");
  scanStatus.textContent = "Scanning schema…";
  results.classList.add("hidden");
  try {
    const r = await fetch("/api/scan", { method: "POST" });
    const j = await r.json();
    if (!j.ok) {
      scanStatus.textContent = "Error: " + j.error;
      scanStatus.classList.add("error");
      return;
    }
    findings = j.findings;
    scanStatus.classList.add("hidden");
    findingsCount.textContent = `${findings.length} column${findings.length === 1 ? "" : "s"}`;
    renderFindings();
    emptyState.classList.add("hidden");
    results.classList.remove("hidden");
    toast(`Scan complete — ${findings.length} column${findings.length === 1 ? "" : "s"} flagged.`);
  } catch (e) {
    scanStatus.textContent = "Error: " + e;
    scanStatus.classList.add("error");
  } finally {
    scanBtn.disabled = false;
    scanIcon.classList.remove("spinning");
  }
});

// ---------------------------------------------------------------------
// Pick a column manually -- browse any table/column instead of relying only
// on what the scanner's heuristics flagged, with a live analysis (suggested
// category, confidence, sample values) to inform the choice, not replace it.
// ---------------------------------------------------------------------

const addColumnModal = document.getElementById("add-column-modal");
const addColumnForm = document.getElementById("add-column-form");
const pickTableSelect = document.getElementById("pick-table-select");
const pickColumnSelect = document.getElementById("pick-column-select");
const pickAnalysis = document.getElementById("pick-analysis");
const pickAnalysisType = document.getElementById("pick-analysis-type");
const pickAnalysisSuggestion = document.getElementById("pick-analysis-suggestion");
const pickAnalysisSamples = document.getElementById("pick-analysis-samples");
const pickCategorySelect = document.getElementById("pick-category-select");
const pickColumnError = document.getElementById("pick-column-error");
const pickColumnSubmit = document.getElementById("pick-column-submit");

let categoriesList = [];

async function loadCategories(forceReload) {
  if (categoriesList.length && !forceReload) return categoriesList;
  const r = await fetch("/api/categories");
  const j = await r.json();
  categoriesList = j.categories || [];
  return categoriesList;
}

const customCategoryInput = document.getElementById("custom-category-input");
const addCustomCategoryBtn = document.getElementById("add-custom-category-btn");

addCustomCategoryBtn.addEventListener("click", async () => {
  const name = customCategoryInput.value.trim();
  if (!name) return;
  addCustomCategoryBtn.disabled = true;
  try {
    const r = await fetch("/api/categories/custom", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name }),
    });
    const j = await r.json();
    if (!j.ok) {
      toast(j.error, { error: true });
      return;
    }
    await loadCategories(true);
    pickCategorySelect.innerHTML = categoriesList.map((c) => `<option value="${escapeHtml(c)}">${escapeHtml(c)}</option>`).join("");
    pickCategorySelect.value = j.category;
    customCategoryInput.value = "";
    toast(`Custom category "${j.category}" added.`);
  } catch (e) {
    toast("Error: " + e, { error: true });
  } finally {
    addCustomCategoryBtn.disabled = false;
  }
});

addColumnBtn.addEventListener("click", async () => {
  pickColumnError.classList.add("hidden");
  pickAnalysis.classList.add("hidden");
  pickColumnSubmit.disabled = true;
  pickColumnSelect.innerHTML = "";
  pickColumnSelect.disabled = true;
  pickTableSelect.innerHTML = `<option>Loading…</option>`;
  addColumnModal.classList.remove("hidden");

  try {
    const [tablesRes] = await Promise.all([fetch("/api/tables"), loadCategories()]);
    const tj = await tablesRes.json();
    if (!tj.ok) throw new Error(tj.error);
    pickTableSelect.innerHTML = tj.tables.map((t) => `<option value="${escapeHtml(t)}">${escapeHtml(t)}</option>`).join("");
    pickCategorySelect.innerHTML = categoriesList.map((c) => `<option value="${escapeHtml(c)}">${escapeHtml(c)}</option>`).join("");
    if (tj.tables.length) await loadColumnsForTable(tj.tables[0]);
  } catch (e) {
    pickColumnError.textContent = "Error: " + e.message;
    pickColumnError.classList.remove("hidden");
  }
});

async function loadColumnsForTable(table) {
  pickColumnSelect.disabled = true;
  pickColumnSelect.innerHTML = `<option>Loading…</option>`;
  pickAnalysis.classList.add("hidden");
  pickColumnSubmit.disabled = true;
  const r = await fetch(`/api/tables/${encodeURIComponent(table)}/columns`);
  const j = await r.json();
  if (!j.ok) {
    pickColumnError.textContent = j.error;
    pickColumnError.classList.remove("hidden");
    return;
  }
  pickColumnSelect.innerHTML = j.columns
    .map((c) => `<option value="${escapeHtml(c.name)}" data-type="${escapeHtml(c.data_type)}">${escapeHtml(c.name)}</option>`)
    .join("");
  pickColumnSelect.disabled = false;
  if (j.columns.length) await analyzeColumn(table, j.columns[0].name);
}

async function analyzeColumn(table, column) {
  pickAnalysis.classList.add("hidden");
  pickColumnSubmit.disabled = true;
  try {
    const r = await fetch(`/api/tables/${encodeURIComponent(table)}/columns/${encodeURIComponent(column)}/analyze`);
    const j = await r.json();
    if (!j.ok) throw new Error(j.error);
    const a = j.analysis;
    pickAnalysisType.textContent = a.data_type;
    if (a.category) {
      pickAnalysisSuggestion.textContent = `looks like ${a.category} (${Math.round(a.confidence * 100)}% confidence)`;
      pickCategorySelect.value = a.category;
    } else {
      pickAnalysisSuggestion.textContent = "no PHI pattern detected — pick a category yourself if you still want to mask it";
    }
    pickAnalysisSamples.innerHTML = a.sample_preview.length
      ? a.sample_preview.map((s) => `<code class="chip">${escapeHtml(s)}</code>`).join("")
      : `<span class="sample">no sample values</span>`;
    pickAnalysis.classList.remove("hidden");
    pickColumnSubmit.disabled = false;
    if (!a.maskable) {
      pickColumnError.textContent = "This table has no single-column primary key — it can be added but can't be masked.";
      pickColumnError.classList.remove("hidden");
    } else {
      pickColumnError.classList.add("hidden");
    }
  } catch (e) {
    pickColumnError.textContent = "Error: " + e.message;
    pickColumnError.classList.remove("hidden");
  }
}

pickTableSelect.addEventListener("change", () => loadColumnsForTable(pickTableSelect.value));
pickColumnSelect.addEventListener("change", () => analyzeColumn(pickTableSelect.value, pickColumnSelect.value));

document.getElementById("close-add-column").addEventListener("click", () => addColumnModal.classList.add("hidden"));
addColumnModal.addEventListener("click", (e) => {
  if (e.target === addColumnModal) addColumnModal.classList.add("hidden");
});

addColumnForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const table = pickTableSelect.value;
  const column = pickColumnSelect.value;
  const category = pickCategorySelect.value;
  pickColumnSubmit.disabled = true;
  pickColumnSubmit.textContent = "Adding…";
  pickColumnError.classList.add("hidden");
  try {
    const r = await fetch("/api/findings/add", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ table, column, category }),
    });
    const j = await r.json();
    if (!j.ok) {
      pickColumnError.textContent = j.error;
      pickColumnError.classList.remove("hidden");
      return;
    }
    const key = `${table}.${column}`;
    const existingIdx = findings.findIndex((f) => `${f.table}.${f.column}` === key);
    if (existingIdx >= 0) findings[existingIdx] = j.finding;
    else findings.push(j.finding);

    findingsCount.textContent = `${findings.length} column${findings.length === 1 ? "" : "s"}`;
    renderFindings();
    emptyState.classList.add("hidden");
    results.classList.remove("hidden");
    addColumnModal.classList.add("hidden");
    toast(`Added ${key} (${category}) to findings.`);
  } catch (err) {
    pickColumnError.textContent = "Error: " + err;
    pickColumnError.classList.remove("hidden");
  } finally {
    pickColumnSubmit.disabled = false;
    pickColumnSubmit.textContent = "Add to findings";
  }
});

// ---------------------------------------------------------------------
// Apply -- one consolidated confirm dialog: list + type-CONFIRM + Apply,
// instead of a page input plus a separate dialog asking again.
// ---------------------------------------------------------------------

applyBtn.addEventListener("click", () => {
  const selections = [];
  document.querySelectorAll(".sel:checked").forEach((cb) => {
    const idx = parseInt(cb.dataset.idx);
    const f = findings[idx];
    selections.push({ table: f.table, column: f.column, strategy: f.strategy });
  });

  if (selections.length === 0) {
    toast("Select at least one column.", { error: true });
    return;
  }
  openApplyConfirm(selections);
});

function openApplyConfirm(selections) {
  confirmDialogList.innerHTML = selections
    .map(
      (s) =>
        `<li><code class="chip">${escapeHtml(s.table)}.${escapeHtml(s.column)}</code><span class="confirm-list-strategy">${escapeHtml(s.strategy)}</span></li>`
    )
    .join("");
  confirmDialogAck.checked = false;
  confirmDialogOk.disabled = true;
  confirmIncrementalCheckbox.checked = false;
  confirmDialog.classList.remove("hidden");

  const onAck = () => {
    confirmDialogOk.disabled = !confirmDialogAck.checked;
  };
  const onOk = () => {
    cleanup();
    // The checkbox is the user-facing gate; the literal "CONFIRM" string is just
    // this request's payload for the server-side check in api_apply.
    runApply(selections, "CONFIRM", confirmIncrementalCheckbox.checked);
  };
  const onCancel = () => cleanup();
  const onOverlay = (e) => {
    if (e.target === confirmDialog) cleanup();
  };

  function cleanup() {
    confirmDialog.classList.add("hidden");
    confirmDialogAck.removeEventListener("change", onAck);
    confirmDialogOk.removeEventListener("click", onOk);
    confirmDialogCancel.removeEventListener("click", onCancel);
    closeConfirmDialogBtn.removeEventListener("click", onCancel);
    confirmDialog.removeEventListener("click", onOverlay);
  }

  confirmDialogAck.addEventListener("change", onAck);
  confirmDialogOk.addEventListener("click", onOk);
  confirmDialogCancel.addEventListener("click", onCancel);
  closeConfirmDialogBtn.addEventListener("click", onCancel);
  confirmDialog.addEventListener("click", onOverlay);
}

async function runApply(selections, confirmText, incrementalFlag) {
  applyStatus.classList.add("hidden");
  jobProgress.classList.remove("hidden");
  jobProgressFill.style.width = "0%";
  jobProgressPct.textContent = "0%";
  jobProgressLabel.textContent = "Starting…";

  try {
    const r = await fetch("/api/apply", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ selections, confirm: confirmText, incremental: !!incrementalFlag }),
    });
    const j = await r.json();
    if (!j.ok) {
      jobProgress.classList.add("hidden");
      applyStatus.classList.remove("hidden", "error");
      applyStatus.textContent = "Error: " + j.error;
      applyStatus.classList.add("error");
      return;
    }
    const job = await pollJob(j.job_id);
    jobProgress.classList.add("hidden");
    renderJobResults(job);
  } catch (e) {
    jobProgress.classList.add("hidden");
    applyStatus.classList.remove("hidden", "error");
    applyStatus.textContent = "Error: " + e;
    applyStatus.classList.add("error");
  } finally {
    updateSelectedCount();
  }
}

async function pollJob(jobId) {
  while (true) {
    const r = await fetch(`/api/jobs/${jobId}`);
    const j = await r.json();
    if (!j.ok) {
      toast(j.error, { error: true });
      return null;
    }
    const job = j.job;
    const cols = Object.values(job.columns);
    const totalRows = cols.reduce((s, c) => s + (c.total || 0), 0);
    const doneRows = cols.reduce((s, c) => s + (c.rows_done || 0), 0);
    const pct = totalRows > 0 ? Math.min(100, Math.round((doneRows / totalRows) * 100)) : 100;
    jobProgressFill.style.width = pct + "%";
    jobProgressPct.textContent = pct + "%";
    jobProgressLabel.textContent = `${doneRows.toLocaleString()} / ${totalRows.toLocaleString()} rows masked`;

    if (job.status === "done") return job;
    await new Promise((res) => setTimeout(res, 700));
  }
}

function renderJobResults(job) {
  if (!job) return;
  applyStatus.classList.remove("hidden", "error");
  const entries = Object.entries(job.columns);
  applyStatus.textContent = entries
    .map(([key, c]) => (c.error ? `${key}: ${c.error}` : `${key}: ${c.rows_updated} rows masked`))
    .join(" · ");
  const failed = entries.filter(([, c]) => c.status === "error").length;
  toast(failed ? `Applied with ${failed} error(s) — see details below.` : "Masking applied successfully.", { error: failed > 0 });
}

// ---------------------------------------------------------------------
// Incremental masking settings
// ---------------------------------------------------------------------

const confirmIncrementalCheckbox = document.getElementById("confirm-incremental-checkbox");
const openIncrementalSettingsBtn = document.getElementById("open-incremental-settings");
const incrementalModal = document.getElementById("incremental-modal");
const incrementalTableSelect = document.getElementById("incremental-table-select");
const incrementalModeButtons = document.querySelectorAll(".incremental-mode-btn");
const incrementalTimestampField = document.getElementById("incremental-timestamp-field");
const incrementalTimestampSelect = document.getElementById("incremental-timestamp-select");
const incrementalTimestampHint = document.getElementById("incremental-timestamp-hint");
const incrementalStatus = document.getElementById("incremental-status");
const incrementalError = document.getElementById("incremental-error");
const incrementalSaveBtn = document.getElementById("incremental-save-btn");
const incrementalResetBtn = document.getElementById("incremental-reset-btn");

let incrementalMode = "pk";

function setIncrementalMode(mode) {
  incrementalMode = mode;
  incrementalModeButtons.forEach((b) => b.classList.toggle("active", b.dataset.mode === mode));
  incrementalTimestampField.classList.toggle("hidden", mode !== "timestamp");
}
incrementalModeButtons.forEach((btn) => btn.addEventListener("click", () => setIncrementalMode(btn.dataset.mode)));

function distinctScannedTables() {
  return [...new Set(findings.map((f) => f.table))];
}

async function loadIncrementalConfig(table) {
  incrementalError.classList.add("hidden");
  incrementalStatus.textContent = "Loading…";
  try {
    const r = await fetch(`/api/incremental/config?table=${encodeURIComponent(table)}`);
    const j = await r.json();
    if (!j.ok) {
      incrementalError.textContent = j.error;
      incrementalError.classList.remove("hidden");
      return;
    }
    incrementalTimestampSelect.innerHTML = j.timestamp_columns
      .map((c) => `<option value="${escapeHtml(c)}">${escapeHtml(c)}</option>`)
      .join("");
    incrementalTimestampHint.textContent =
      j.timestamp_columns.length === 0 ? "No DATETIME/TIMESTAMP/DATE columns found on this table." : "";

    setIncrementalMode(j.config.mode);
    if (j.config.timestamp_column) incrementalTimestampSelect.value = j.config.timestamp_column;

    // Show current checkpoint progress for the first tracked column on this table, if any.
    const cols = findings.filter((f) => f.table === table);
    if (cols.length) {
      const sr = await fetch(
        `/api/incremental/status?table=${encodeURIComponent(table)}&column=${encodeURIComponent(cols[0].column)}`
      );
      const sj = await sr.json();
      incrementalStatus.textContent =
        sj.ok && sj.checkpoint
          ? `Last checkpoint (${table}.${cols[0].column}): ${sj.checkpoint.rows_masked} row(s) masked, ${new Date(sj.checkpoint.last_run_at).toLocaleString()}`
          : "No incremental run yet for this table.";
    } else {
      incrementalStatus.textContent = "";
    }
  } catch (e) {
    incrementalError.textContent = "Error: " + e;
    incrementalError.classList.remove("hidden");
  }
}

function openIncrementalModal() {
  const tables = distinctScannedTables();
  if (tables.length === 0) {
    toast("Run a scan first.", { error: true });
    return;
  }
  incrementalTableSelect.innerHTML = tables.map((t) => `<option value="${escapeHtml(t)}">${escapeHtml(t)}</option>`).join("");
  loadIncrementalConfig(incrementalTableSelect.value);
  incrementalModal.classList.remove("hidden");
}

incrementalTableSelect.addEventListener("change", () => loadIncrementalConfig(incrementalTableSelect.value));

openIncrementalSettingsBtn.addEventListener("click", () => {
  confirmDialog.classList.add("hidden"); // step out of the confirm dialog while configuring
  openIncrementalModal();
});

document.getElementById("close-incremental-modal").addEventListener("click", () => incrementalModal.classList.add("hidden"));
incrementalModal.addEventListener("click", (e) => {
  if (e.target === incrementalModal) incrementalModal.classList.add("hidden");
});

incrementalSaveBtn.addEventListener("click", async () => {
  const table = incrementalTableSelect.value;
  const body = { table, mode: incrementalMode };
  if (incrementalMode === "timestamp") {
    if (!incrementalTimestampSelect.value) {
      incrementalError.textContent = "Pick a timestamp column.";
      incrementalError.classList.remove("hidden");
      return;
    }
    body.timestamp_column = incrementalTimestampSelect.value;
  }
  try {
    const r = await fetch("/api/incremental/config", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const j = await r.json();
    if (!j.ok) {
      incrementalError.textContent = j.error;
      incrementalError.classList.remove("hidden");
      return;
    }
    toast(`Incremental tracking for ${table} saved.`);
    incrementalModal.classList.add("hidden");
  } catch (e) {
    incrementalError.textContent = "Error: " + e;
    incrementalError.classList.remove("hidden");
  }
});

incrementalResetBtn.addEventListener("click", async () => {
  const table = incrementalTableSelect.value;
  await fetch("/api/incremental/reset", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ table }),
  });
  toast(`Checkpoint reset for ${table} — next incremental run masks everything.`);
  loadIncrementalConfig(table);
});

// ---------------------------------------------------------------------
// Schedules
// ---------------------------------------------------------------------

const schedulesModal = document.getElementById("schedules-modal");
const schedulesList = document.getElementById("schedules-list");
const scheduleForm = document.getElementById("schedule-form");
const scheduleFormError = document.getElementById("schedule-form-error");
const scheduleConnectionSelect = document.getElementById("schedule-connection-select");
const scheduleFrequencySelect = document.getElementById("schedule-frequency-select");
const scheduleDayField = document.getElementById("schedule-day-field");
const scheduleTimeField = document.getElementById("schedule-time-field");
const scheduleMinuteField = document.getElementById("schedule-minute-field");

function scheduleCadenceLabel(s) {
  const hh = String(s.hour).padStart(2, "0");
  const mm = String(s.minute).padStart(2, "0");
  if (s.frequency === "hourly") return `Hourly at :${mm}`;
  if (s.frequency === "weekly") {
    const days = { mon: "Mon", tue: "Tue", wed: "Wed", thu: "Thu", fri: "Fri", sat: "Sat", sun: "Sun" };
    return `Weekly, ${days[s.day_of_week] || s.day_of_week} ${hh}:${mm}`;
  }
  return `Daily at ${hh}:${mm}`;
}

function updateScheduleFormFields() {
  const freq = scheduleFrequencySelect.value;
  scheduleDayField.classList.toggle("hidden", freq !== "weekly");
  scheduleTimeField.classList.toggle("hidden", freq === "hourly");
  scheduleMinuteField.classList.toggle("hidden", freq !== "hourly");
}
scheduleFrequencySelect.addEventListener("change", updateScheduleFormFields);

async function loadSchedules() {
  const r = await fetch("/api/schedules");
  const j = await r.json();
  const scheds = j.schedules || [];
  schedulesList.innerHTML = "";
  if (scheds.length === 0) {
    const empty = document.createElement("div");
    empty.className = "schedule-empty";
    empty.textContent = "No schedules yet.";
    schedulesList.appendChild(empty);
  }
  scheds.forEach((s) => {
    const conn = connectionsList.find((c) => c.id === s.connection_id);
    const row = document.createElement("div");
    row.className = "schedule-item";
    const statusText = s.last_run_at
      ? `Last run ${new Date(s.last_run_at).toLocaleString()} — ${s.last_run_summary || ""}`
      : "Never run yet";
    row.innerHTML = `
      <div class="schedule-item-main">
        <div class="schedule-item-name">${escapeHtml(s.name)}${s.enabled ? "" : " (disabled)"}</div>
        <div class="schedule-item-sub">${escapeHtml(conn ? conn.name : "unknown connection")} &middot; ${escapeHtml(scheduleCadenceLabel(s))}${s.incremental ? " &middot; incremental" : ""}</div>
        <div class="schedule-item-status ${escapeHtml(s.last_run_status || "")}">${escapeHtml(statusText)}</div>
      </div>
      <div class="schedule-item-actions">
        <button type="button" class="btn btn-ghost-light schedule-run-now">Run now</button>
        <button type="button" class="btn btn-ghost-light schedule-toggle">${s.enabled ? "Disable" : "Enable"}</button>
        <button type="button" class="icon-btn schedule-delete" aria-label="Delete schedule">&times;</button>
      </div>
    `;
    row.querySelector(".schedule-run-now").addEventListener("click", async () => {
      await fetch(`/api/schedules/${s.id}/run-now`, { method: "POST" });
      toast(`${s.name} started.`);
    });
    row.querySelector(".schedule-toggle").addEventListener("click", async () => {
      await fetch(`/api/schedules/${s.id}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ enabled: !s.enabled }),
      });
      loadSchedules();
    });
    row.querySelector(".schedule-delete").addEventListener("click", async () => {
      await fetch(`/api/schedules/${s.id}`, { method: "DELETE" });
      loadSchedules();
    });
    schedulesList.appendChild(row);
  });
}

function populateScheduleConnectionSelect() {
  scheduleConnectionSelect.innerHTML = connectionsList
    .map((c) => `<option value="${escapeHtml(c.id)}">${escapeHtml(c.name)}</option>`)
    .join("");
}

document.getElementById("open-schedules-btn").addEventListener("click", () => {
  populateScheduleConnectionSelect();
  loadSchedules();
  updateScheduleFormFields();
  schedulesModal.classList.remove("hidden");
});
document.getElementById("close-schedules-modal").addEventListener("click", () => schedulesModal.classList.add("hidden"));
schedulesModal.addEventListener("click", (e) => {
  if (e.target === schedulesModal) schedulesModal.classList.add("hidden");
});

scheduleForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  scheduleFormError.classList.add("hidden");
  const fd = new FormData(scheduleForm);
  const freq = fd.get("frequency");
  let hour = 2;
  let minute = 0;
  if (freq === "hourly") {
    minute = parseInt(fd.get("minute_only") || "0", 10);
  } else {
    const [h, m] = (fd.get("time") || "02:00").split(":");
    hour = parseInt(h, 10);
    minute = parseInt(m, 10);
  }
  const body = {
    name: fd.get("name"),
    connection_id: fd.get("connection_id"),
    frequency: freq,
    day_of_week: fd.get("day_of_week"),
    hour,
    minute,
    incremental: fd.get("incremental") === "on",
    enabled: true,
  };
  const submitBtn = scheduleForm.querySelector("button[type=submit]");
  submitBtn.disabled = true;
  try {
    const r = await fetch("/api/schedules", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const j = await r.json();
    if (!j.ok) {
      scheduleFormError.textContent = j.error;
      scheduleFormError.classList.remove("hidden");
      return;
    }
    scheduleForm.reset();
    updateScheduleFormFields();
    toast(`Schedule "${body.name}" created.`);
    loadSchedules();
  } catch (err) {
    scheduleFormError.textContent = "Error: " + err;
    scheduleFormError.classList.remove("hidden");
  } finally {
    submitBtn.disabled = false;
  }
});

loadConnections();
