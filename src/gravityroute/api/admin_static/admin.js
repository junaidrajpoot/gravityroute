const adminAssetBase = new URL(".", document.currentScript.src);

const state = {
  config: null,
  applying: false,
  restart: null,
  fields: new Map(),
  modelOptions: [],
  modelComboboxes: new Set(),
  authPollers: new Map(),
  authStatuses: new Map(),
  providerChecks: new Map(),
  providerId: null,
  customProvider: null,
  configRefreshRequired: false,
  modelLabels: new Map(),
  localStatusRequest: null,
  startup: null,
  startupRequest: null,
  startupTimer: null,
  startupAgain: false,
  configRequest: 0,
  modelOptionsRequest: 0,
  activeView: viewFromLocation(),
};

const MASKED_SECRET = "********";
const NULL_VALUE = "__GR_NULL__";
const VIEW_GROUPS = [
  {
    id: "home",
    label: "Home",
    summary: "Which model answers for each slot, and whether Antigravity is using them.",
    icon: '<circle cx="12" cy="12" r="3"/><path d="M19.5 8.5A8.5 8.5 0 1 0 20.5 12"/><circle cx="18.6" cy="6.6" r="1.2"/>',
    sections: [],
  },
  {
    id: "providers",
    label: "Providers",
    summary: "Add a key for each service you want to use. Keys stay on this computer.",
    icon: '<circle cx="8" cy="15" r="4"/><path d="m11 12 8-8M16 7l3 3"/>',
    sections: [],
  },
  {
    id: "model_config",
    label: "Models",
    summary: "Map each slot to a model and choose what takes over when it fails.",
    icon: '<path d="M4 7h9M17 7h3M4 17h3M11 17h9"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="17" r="2"/>',
    sections: ["models"],
    containerId: "modelConfigSections",
  },
  {
    id: "integrations",
    label: "Antigravity",
    summary: "Connect once. GravityRoute then keeps the model list up to date.",
    icon: '<path d="M10 14a4 4 0 0 0 5.7 0l3-3A4 4 0 0 0 13 5.3l-1 1M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/>',
    sections: [],
  },
  {
    id: "settings",
    label: "Settings",
    summary: "Server address, access token, limits and web tools.",
    icon: '<path d="M4 6h16M4 12h16M4 18h16"/><path d="M8 4v4M16 10v4M10 16v4"/>',
    sections: ["runtime", "web_tools"],
    containerId: "settingsSections",
  },
];

// Slots in the order people read them; keys are the saved setting names.
const SLOT_ROUTES = [
  ["Default", "MODEL", "REASONING_POLICY"],
  ["Pro", "MODEL_OPUS", "REASONING_OPUS"],
  ["Flash", "MODEL_SONNET", "REASONING_SONNET"],
  ["Flash Lite", "MODEL_HAIKU", "REASONING_HAIKU"],
  ["Architect", "MODEL_FABLE", "REASONING_FABLE"],
  ["Planner", "MODEL_GPT_6_3_ASTRA", "REASONING_GPT_6_3_ASTRA"],
  ["Builder", "MODEL_GPT_6_2_ASTRA", "REASONING_GPT_6_2_ASTRA"],
  ["Coder", "MODEL_GPT_6_ASTRA", "REASONING_GPT_6_ASTRA"],
  ["Long Context", "MODEL_GPT_6_LUNA", "REASONING_GPT_6_LUNA"],
  ["Vision", "MODEL_VISION", "REASONING_VISION"],
];

function viewFromLocation() {
  return window.location.pathname.split("/")[2] || "home";
}

const byId = (id) => document.getElementById(id);

function sourceLabel(source) {
  const labels = {
    default: "default",
    managed_env: "",
    process: "set on this computer,",
  };
  return Object.prototype.hasOwnProperty.call(labels, source) ? labels[source] : source;
}

function sourceText(field) {
  const parts = [];
  const label = sourceLabel(field.source);
  if (label) {
    parts.push(label);
  }
  if (field.locked) {
    parts.push("locked");
  }
  return parts.join(" ");
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
    cache: "no-store",
  });
  if (!response.ok) {
    let detail = "";
    try {
      const payload = await response.json();
      detail = typeof payload.detail === "string" ? payload.detail : "";
    } catch {
      // The status remains useful when an upstream proxy returns a non-JSON page.
    }
    const error = new Error(detail || `${response.status} ${response.statusText}`);
    error.status = response.status;
    throw error;
  }
  return response.json();
}

function startupButton(button, loading) {
  if (button.dataset.operationBusy) return;
  button.disabled = loading;
  button.classList.toggle("startup-busy", loading);
  button.setAttribute("aria-busy", String(loading));
}

function renderStartup() {
  const startup = state.startup?.startup;
  if (!startup) return;
  document.querySelectorAll("[data-startup-provider]").forEach((button) => {
    startupButton(button, startup.providers?.[button.dataset.startupProvider] === "starting");
  });
  document.querySelectorAll("[data-startup-catalog]").forEach((button) => {
    startupButton(button, Object.values(startup.providers || {}).includes("starting"));
  });
  state.config.provider_status.forEach((provider) => {
    renderProviderCheckResult(provider.provider_id);
  });
  renderAntigravity();
}

async function refreshStartup() {
  if (!state.config || document.hidden || state.restart) return;
  if (state.startupRequest) { state.startupAgain = true; return; }
  clearTimeout(state.startupTimer);
  state.startupTimer = null;
  const request = { controller: new AbortController(), config: state.config };
  state.startupRequest = request;
  let pending = false;
  try {
    const result = await api("/admin/api/status", { signal: request.controller.signal });
    if (state.startupRequest !== request || state.config !== request.config) return;
    const previous = state.startup;
    const current = result.startup;
    if (!current) return;
    if (previous?.instance_id === result.instance_id && (
      current.generation_id < previous.startup.generation_id ||
      (current.generation_id === previous.startup.generation_id &&
       current.catalog_revision < previous.startup.catalog_revision)
    )) return;
    state.startup = result;
    renderStartup();
    refreshIntegrationUpdates(
      previous?.instance_id === result.instance_id ? previous.startup.integrations : null,
      current.integrations,
    );
    const changed = !previous || previous.instance_id !== result.instance_id ||
      JSON.stringify(previous.startup) !== JSON.stringify(current);
    if (changed) void hydrateModelOptions();
    pending = current.catalog === "starting" ||
      Object.values(current.integrations || {}).some((update) => update.state === "starting") ||
      Object.values(current.providers || {}).includes("starting");
  } catch (error) {
    if (error.name !== "AbortError") pending = true;
  } finally {
    if (state.startupRequest === request) {
      state.startupRequest = null;
      if ((pending || state.startupAgain) && !document.hidden) state.startupTimer = setTimeout(refreshStartup, 500);
      state.startupAgain = false;
    }
  }
}

document.addEventListener("visibilitychange", () => {
  clearTimeout(state.startupTimer);
  if (document.hidden) {
    state.startupRequest?.controller.abort();
    state.startupRequest = null;
  } else {
    void refreshStartup();
  }
});
window.addEventListener("pagehide", () => {
  clearTimeout(state.startupTimer);
  state.startupRequest?.controller.abort();
  state.startupRequest = null;
});

async function load({ providersOnly = false } = {}) {
  const request = ++state.configRequest;
  state.localStatusRequest = null;
  state.startupRequest?.controller.abort();
  state.startupRequest = null;
  showMessage("Loading admin config");
  const config = await api("/admin/api/config");
  if (request !== state.configRequest) return;
  config.custom_providers ||= [];
  config.provider_status.push(...config.custom_providers.map((provider) => ({ ...provider, kind: "custom", status: "configured", settings_keys: [], missing_configuration_keys: [] })));
  state.config = config;
  state.configRefreshRequired = false;
  state.startup = null;
  state.fields = new Map(config.fields.map((field) => [field.key, field]));
  if (!providersOnly) renderNav();
  state.providerChecks.clear();
  renderProviders(config.provider_status);
  if (!providersOnly) renderSections(config.sections, config.fields);
  document.querySelectorAll(".model-list-editor").forEach((element) => element.modelListEditor.refreshKeyOptions());
  byId("configPath").textContent = config.paths.managed;
  renderHome();
  void refreshLocalStatus(config);
  void refreshStartup();
  void refreshConnectedAccounts();
  void hydrateModelOptions();
  if (state.config !== config) return;
  updateDirtyState();
  showMessage("");
}

function renderNav() {
  const nav = byId("sectionNav");
  nav.innerHTML = "";
  VIEW_GROUPS.forEach((view, index) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = `nav-link${index === 0 ? " active" : ""}`;
    button.dataset.view = view.id;
    button.innerHTML = `<svg viewBox="0 0 24 24" aria-hidden="true">${view.icon}</svg>`;
    button.append(view.label);
    if (index === 0) {
      button.setAttribute("aria-current", "page");
    }
    button.addEventListener("click", () => {
      navigateToView(view.id);
    });
    nav.appendChild(button);
  });
  setActiveView(state.activeView, { scroll: false });
}

function setActiveView(viewId, { scroll = false } = {}) {
  const activeView =
    VIEW_GROUPS.find((view) => view.id === viewId) || VIEW_GROUPS[0];
  state.activeView = activeView.id;
  byId("pageTitle").textContent = activeView.label;
  byId("pageSummary").textContent = activeView.summary;
  renderStartup();
  void refreshStartup();
  document.querySelector(".action-bar").hidden = ["home", "integrations"].includes(activeView.id);

  document.querySelectorAll(".nav-link").forEach((link) => {
    const selected = link.dataset.view === activeView.id;
    link.classList.toggle("active", selected);
    if (selected) {
      link.setAttribute("aria-current", "page");
    } else {
      link.removeAttribute("aria-current");
    }
  });

  document.querySelectorAll(".admin-view").forEach((view) => {
    const selected = view.dataset.view === activeView.id;
    view.classList.toggle("active", selected);
    view.hidden = !selected;
  });

  if (scroll) {
    window.scrollTo({ top: 0, behavior: "smooth" });
  }
  if (["home", "integrations"].includes(activeView.id)) {
    refreshAntigravity();
  }
  if (activeView.id === "home") void refreshFreeModels();
  renderHome();
}

function navigateToView(viewId) {
  const target = viewId === "home" ? "/admin" : `/admin/${viewId}`;
  if (window.location.pathname + window.location.search !== target) {
    window.history.pushState({}, "", target);
  }
  setActiveView(viewId, { scroll: true });
}

function renderProviders(providerStatus) {
  const container = byId("providerGroups");
  container.replaceChildren();
  [
    ["cloud", "Cloud services"],
    ["oauth", "Sign in with an account"],
    ["local", "On this computer"],
  ].forEach(([kind, label]) => {
    const group = document.createElement("section");
    group.className = "provider-strip";
    group.dataset.providerGroup = kind;
    const heading = document.createElement("h3");
    heading.textContent = label;
    group.appendChild(heading);
    const subgroups = [
      ["configured", kind === "oauth" ? "Connected" : "Configured"],
      ["unconfigured", kind === "oauth" ? "Not connected" : "Not configured"],
    ];
    if (kind === "oauth") subgroups.unshift(["loading", "Checking account status"]);
    subgroups.forEach(([subgroupId, subgroupLabel]) => {
      const subgroup = document.createElement("div");
      subgroup.dataset.providerSubgroup = subgroupId;
      subgroup.hidden = true;
      const title = document.createElement("h4");
      title.textContent = subgroupLabel;
      title.hidden = subgroupId === "loading";
      const grid = document.createElement("div");
      grid.className = "provider-grid";
      grid.id = `providers-${kind}-${subgroupId}`;
      subgroup.append(title, grid);
      group.appendChild(subgroup);
    });
    container.appendChild(group);
  });
  const custom = document.createElement("section");
  custom.className = "provider-strip";
  custom.dataset.providerGroup = "custom";
  const heading = document.createElement("h3");
  heading.textContent = "Your own endpoints";
  const add = authButton("Add provider", () => openCustomProviderDialog(), "primary-button");
  add.id = "addCustomProvider";
  add.disabled = !!state.config.custom_providers_locked;
  const empty = document.createElement("p");
  empty.textContent = "None yet. Add any OpenAI- or Anthropic-compatible address.";
  empty.hidden = state.config.custom_providers.length > 0;
  const grid = document.createElement("div");
  grid.className = "provider-grid";
  grid.id = "providers-custom";
  const header = document.createElement("div");
  header.className = "strip-header";
  header.append(heading, add);
  custom.append(header, empty, grid);
  container.appendChild(custom);
  providerStatus.forEach(updateProviderCard);
  applyProviderSearch();
}

function searchText(value) {
  return String(value || "").toLowerCase().replace(/[_\-./]+/g, " ");
}

// Filter cards by display name and provider ID; every typed word must match.
function applyProviderSearch() {
  const input = byId("providerSearch");
  if (!input) return;
  const terms = searchText(input.value).split(/\s+/).filter(Boolean);
  const cards = [...document.querySelectorAll("#providerGroups [data-provider]")];
  let shown = 0;
  cards.forEach((card) => {
    const haystack = searchText(`${card.dataset.provider} ${card.querySelector(".provider-title")?.textContent || ""}`);
    const compact = haystack.replace(/\s+/g, "");
    const match = terms.every((term) => haystack.includes(term) || compact.includes(term));
    card.hidden = !match;
    if (match) shown += 1;
  });
  document.querySelectorAll("[data-provider-subgroup]").forEach((section) => {
    section.hidden = ![...section.querySelectorAll("[data-provider]")].some((card) => !card.hidden);
  });
  document.querySelectorAll("[data-provider-group]").forEach((group) => {
    // Without a search the custom group stays visible for its Add button.
    group.hidden = terms.length > 0 && ![...group.querySelectorAll("[data-provider]")].some((card) => !card.hidden);
  });
  byId("providerSearchCount").textContent = terms.length ? `${shown} of ${cards.length} providers` : `${cards.length} providers`;
  byId("providerSearchEmpty").hidden = !(terms.length && shown === 0);
}

const autoSet = { values: null, busy: false };

function autoSetChip(result) {
  const chip = document.createElement("span");
  chip.className = `auto-set-chip ${result?.status || "untested"}`;
  const slow = result?.status === "busy" && (result.reason || "").startsWith("slow");
  const seconds = /answered in ([\d.]+)s/.exec(result?.reason || "")?.[1];
  chip.textContent = !result ? "not tested"
    : result.status === "ok" ? (seconds ? `works · ${Math.round(Number(seconds))}s` : "works")
    : slow ? (seconds ? `slow · ${Math.round(Number(seconds))}s` : "slow to start")
    : result.status === "refused" ? "no answer"
    : result.status === "busy" ? "busy now"
    : result.reason === "needs payment" ? "needs payment" : "failed";
  if (result?.reason) chip.title = result.reason;
  return chip;
}

function autoSetModel(ref, results) {
  const item = document.createElement("span");
  item.className = "auto-set-model";
  const name = document.createElement("code");
  name.textContent = ref;
  item.append(name, autoSetChip(results[ref]));
  return item;
}

function renderAutoSetPlan(plan) {
  const container = byId("autoSetPlan");
  container.replaceChildren();
  const rows = plan.slots.filter((slot) => slot.model);
  if (!rows.length) {
    byId("autoSetStatus").textContent = "No usable models found. Add a key under Providers first, then try again.";
    byId("autoSetStatus").className = "message-area error";
    return false;
  }
  const table = document.createElement("table");
  table.className = "auto-set-table";
  const head = document.createElement("tr");
  ["Slot", "Model", "Effort", "Fallbacks, in order"].forEach((text) => {
    const cell = document.createElement("th");
    cell.textContent = text;
    head.appendChild(cell);
  });
  table.appendChild(head);
  for (const slot of rows) {
    const row = document.createElement("tr");
    const label = document.createElement("th");
    label.scope = "row";
    label.textContent = slot.label;
    const model = document.createElement("td");
    model.appendChild(autoSetModel(slot.model, plan.results));
    const effort = document.createElement("td");
    effort.textContent = slot.effort ? slot.effort[0].toUpperCase() + slot.effort.slice(1) : "From client";
    const chain = document.createElement("td");
    const list = document.createElement("ol");
    slot.fallbacks.forEach((ref) => {
      const entry = document.createElement("li");
      entry.appendChild(autoSetModel(ref, plan.results));
      list.appendChild(entry);
    });
    chain.appendChild(slot.fallbacks.length ? list : document.createTextNode("None available"));
    row.append(label, model, effort, chain);
    table.appendChild(row);
  }
  container.appendChild(table);
  const skipped = Object.entries(plan.results).filter(([, result]) => result.status === "broken");
  const details = byId("autoSetSkipped");
  details.hidden = !skipped.length;
  details.querySelector("summary").textContent = `${skipped.length} model${skipped.length === 1 ? "" : "s"} skipped because they failed the test`;
  details.querySelector("ul").replaceChildren(...skipped.map(([ref, result]) => {
    const item = document.createElement("li");
    item.textContent = `${ref}: ${result.reason || "failed"}`;
    return item;
  }));
  const providers = plan.providers.length;
  byId("autoSetStatus").textContent = `Built from ${providers} provider${providers === 1 ? "" : "s"}: ${plan.providers.join(", ")}.` + (plan.tested ? " Every model shown was tested just now." : "");
  byId("autoSetStatus").className = "message-area ok";
  return true;
}

async function openAutoSet() {
  const dialog = byId("autoSetDialog");
  if (autoSet.busy) return;
  autoSet.busy = true;
  autoSet.values = null;
  byId("autoSetPlan").replaceChildren();
  byId("autoSetSkipped").hidden = true;
  byId("applyAutoSet").disabled = true;
  byId("autoSetDirty").hidden = Object.keys(changedValues()).length === 0;
  byId("autoSetStatus").textContent = "Testing models from your providers with one tiny request each. This takes up to a minute…";
  byId("autoSetStatus").className = "message-area";
  dialog.showModal();
  try {
    const plan = await api("/admin/api/models/recommend", { method: "POST", body: JSON.stringify({ probe: true }) });
    if (renderAutoSetPlan(plan)) {
      autoSet.values = plan.values;
      byId("applyAutoSet").disabled = false;
      byId("applyAutoSet").focus();
    }
  } catch (error) {
    byId("autoSetStatus").textContent = `Could not build a recommendation: ${error.message}`;
    byId("autoSetStatus").className = "message-area error";
  } finally {
    autoSet.busy = false;
  }
}

async function applyAutoSet() {
  if (!autoSet.values) return;
  const button = byId("applyAutoSet");
  button.disabled = true;
  byId("autoSetStatus").textContent = "Applying…";
  byId("autoSetStatus").className = "message-area";
  try {
    const result = await api("/admin/api/config/apply", { method: "POST", body: JSON.stringify({ values: autoSet.values }) });
    if (!result.applied) {
      byId("autoSetStatus").textContent = `Not applied: ${(result.errors || []).join("; ") || "the settings were rejected"}`;
      byId("autoSetStatus").className = "message-area error";
      button.disabled = false;
      return;
    }
    byId("autoSetDialog").close();
    await load();
    showMessage("Saved. Every slot now has a tested model and backups.", "ok");
  } catch (error) {
    byId("autoSetStatus").textContent = `Could not apply: ${error.message}`;
    byId("autoSetStatus").className = "message-area error";
    button.disabled = false;
  }
}

function setupAutoSet() {
  const dialog = byId("autoSetDialog");
  if (!dialog) return;
  byId("applyAutoSet").addEventListener("click", applyAutoSet);
  byId("cancelAutoSet").addEventListener("click", () => dialog.close());
  byId("closeAutoSet").addEventListener("click", () => dialog.close());
}

function setupProviderSearch() {
  const input = byId("providerSearch");
  if (!input) return;
  window.ArFormControls.configure(input);
  input.addEventListener("input", applyProviderSearch);
  input.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && input.value) {
      input.value = "";
      applyProviderSearch();
      event.stopPropagation();
    }
  });
  document.addEventListener("keydown", (event) => {
    const target = event.target;
    const typing = target instanceof HTMLElement && (target.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName));
    if (event.key === "/" && !typing && !event.metaKey && !event.ctrlKey && !event.altKey && !byId("view-providers").hidden && !document.querySelector("dialog[open]")) {
      event.preventDefault();
      input.focus();
    }
  });
}

function updateProviderCard(provider) {
  const oauth = provider.kind === "connected_account";
  const status = state.authStatuses.get(provider.provider_id);
  const kind = oauth ? "oauth" : provider.kind === "local" ? "local" : "cloud";
  const configured = oauth ? status?.connected : provider.status === "configured";
  const subgroup = oauth && configured == null ? "loading" : configured ? "configured" : "unconfigured";
  const grid = byId(provider.kind === "custom" ? "providers-custom" : `providers-${kind}-${subgroup}`);
  let card = document.querySelector(`[data-provider="${provider.provider_id}"]`);
  if (!card) {
    card = document.createElement("article");
    card.className = "provider-card";
    card.dataset.provider = provider.provider_id;
  }
  const focused = card.contains(document.activeElement);
  const focusedLabel = focused ? document.activeElement.textContent : null;
  const title = document.createElement("span");
  title.className = "provider-title";
  const name = document.createElement("strong");
  name.textContent = connectedAccountName(provider);
  const website = document.createElement("a");
  website.href = provider.website_url;
  website.target = "_blank";
  website.rel = "noopener noreferrer";
  const logo = document.createElement("img");
  logo.className = "provider-logo";
  if (provider.logo_filename) logo.src = new URL(`providers/${provider.logo_filename}`, adminAssetBase);
  logo.alt = "";
  logo.width = 20;
  logo.height = 20;
  website.append(name, logo);
  title.appendChild(provider.kind === "custom" ? name : website);
  const meta = document.createElement("span");
  meta.className = "provider-meta";
  meta.hidden = !oauth;
  const result = document.createElement("span");
  result.className = "provider-check-result";
  result.dataset.providerCheckResult = provider.provider_id;
  result.hidden = true;
  const availability = document.createElement("span");
  availability.className = "provider-availability-result";
  availability.dataset.providerAvailabilityResult = provider.provider_id;
  availability.hidden = true;
  const actions = document.createElement("div");
  actions.className = "provider-actions";
  if (oauth) populateConnectedAccountActions(provider, status, actions);
  if (provider.kind === "custom" || provider.settings_keys?.length) {
    const edit = oauth || configured;
    const settings = authButton(edit ? "Edit" : "Configure", () => openProviderDialog(provider.provider_id), edit ? "secondary-button" : "primary-button");
    settings.dataset.providerSettings = "true";
    settings.setAttribute("aria-haspopup", "dialog");
    settings.setAttribute("aria-controls", "providerDialog");
    actions.appendChild(settings);
  }
  card.replaceChildren(title, meta, result, availability, actions);
  const next = [...grid.children].find((other) => other !== card &&
    connectedAccountName(provider).localeCompare(providerDisplayName(other.dataset.provider), "en", { sensitivity: "base" }) < 0);
  if (card.parentElement !== grid || card.nextElementSibling !== (next || null)) grid.insertBefore(card, next || null);
  applyProviderSearch();
  if (focused) {
    const controls = [...card.querySelectorAll("a[href], button:not(:disabled)")];
    (controls.find((control) => control.textContent === focusedLabel) || actions.querySelector("button:not(:disabled)"))?.focus({ preventScroll: true });
  }
  renderProviderCheckResult(provider.provider_id);
}

async function refreshProviderConfig() {
  if (!state.configRefreshRequired) return true;
  try { await load({ providersOnly: true }); return true; }
  catch (error) { showMessage(`Could not reload settings: ${error.message}`, "error"); return false; }
}

async function openProviderDialog(providerId) {
  if (!await refreshProviderConfig()) return;
  if (connectedAccountDescriptor(providerId)?.kind === "custom") return openCustomProviderDialog(providerId);
  state.customProvider = null;
  state.providerId = providerId;
  const provider = connectedAccountDescriptor(providerId);
  byId("providerDialogTitle").textContent = connectedAccountName(provider);
  byId("providerMessage").textContent = "";
  const fields = byId("providerFields");
  fields.replaceChildren();
  (provider.settings_keys || []).forEach((key) => {
    const field = state.fields.get(key);
    const wrapper = renderField(field);
    const shared = state.config.provider_status.filter((other) =>
      other.provider_id !== providerId && other.settings_keys?.includes(key),
    );
    if (shared.length) {
      const note = document.createElement("div");
      note.className = "field-description";
      note.textContent = `Shared with ${shared.map(connectedAccountName).join(", ")}.`;
      wrapper.appendChild(note);
    }
    fields.appendChild(wrapper);
  });
  renderProviderDialogActions(provider);
  updateDirtyState();
  if (!byId("providerDialog").open) byId("providerDialog").showModal();
  const missing = provider.missing_configuration_keys?.[0];
  const target = missing ? byId(`field-${missing}`) : null;
  const first = target?.dataset.fieldType === "api_key_list"
    ? target.closest(".api-key-editor").querySelector("input:not([type=hidden]):not(:disabled), button:not(:disabled)")
    : target || fields.querySelector("input:not([type=hidden]):not(:disabled), select:not(:disabled), textarea:not(:disabled), button:not(:disabled)");
  first?.focus();
}

const CUSTOM_LABELS = {
  provider_default: "Provider default", openai_effort: "OpenAI effort", limited_effort: "Limited effort (low / medium / high)",
  reasoning_object: "Reasoning object", thinking: "Thinking on/off", chat_template: "Chat-template thinking",
  native_responses: "Native reasoning", messages_manual: "Token-budget thinking", messages_adaptive: "Adaptive thinking",
};

async function openCustomProviderDialog(providerId = null) {
  if (!await refreshProviderConfig()) return;
  const provider = state.config.custom_providers.find((item) => item.provider_id === providerId) || {
    display_name: "", base_url: "", api_keys: { revision: null, entries: [] }, api_format: "openai_chat", reasoning_format: "provider_default", reasoning_history_format: "reasoning_content", model_ids: [],
  };
  state.providerId = providerId || "__custom_new__";
  state.customProvider = provider;
  byId("providerDialogTitle").textContent = providerId ? provider.display_name : "Add provider";
  byId("providerMessage").textContent = "";
  byId("providerDialogCheck").hidden = true;
  renderProviderCheckMessage(byId("providerDialogAvailability"), null);
  const fields = byId("providerFields");
  fields.replaceChildren();
  const formats = (state.config.custom_reasoning_formats || {})[provider.api_format] || ["provider_default"];
  const definitions = [
    ["display_name", "Name", "string", [], ""],
    ["base_url", "Base URL", "string", [], "Include the API path, for example https://gateway.example/v1."],
    ["api_keys", "API keys", "api_key_list", [], "Key 1 is used. Leave the list empty for endpoints that do not require a key."],
    ["api_format", "API format", "select", [["openai_chat", "Chat Completions"], ["openai_responses", "Responses"], ["anthropic_messages", "Anthropic Messages"]], "Select the API exposed by your endpoint."],
    ["reasoning_format", "Reasoning format", "select", formats.map((value) => [value, CUSTOM_LABELS[value]]), "How GravityRoute sends reasoning controls. Provider default leaves computation to the upstream."],
    ["reasoning_history_format", "Reasoning history format", "select", [["reasoning_content", "reasoning_content"], ["reasoning", "reasoning"]], "How previous reasoning is sent to a Chat Completions endpoint."],
    ["model_ids", "Model IDs", "textarea", [], "Optional, one upstream model ID per line. Leave empty to discover models automatically."],
  ];
  for (const [key, label, type, options, description] of definitions) {
    fields.appendChild(renderField({ key, label, type, options: options.map(([value, label]) => ({value, label})), description,
      value: key === "model_ids" ? provider.model_ids.join("\n") : key === "reasoning_history_format" && provider.api_format !== "openai_chat" ? "reasoning_content" : provider[key], nullable: key === "api_keys", secret: key === "api_keys",
      configured: key === "api_keys" && !!provider.api_keys?.entries.length, locked: !!state.config.custom_providers_locked, source: state.config.custom_providers_locked ? "process" : "managed_env" }));
  }
  const format = byId("field-api_format");
  const reasoning = byId("field-reasoning_format");
  const history = byId("field-reasoning_history_format");
  history.closest(".field").hidden = format.value !== "openai_chat";
  format.addEventListener("change", () => {
    const allowed = state.config.custom_reasoning_formats[format.value];
    const previous = reasoning.value;
    reasoning.replaceChildren(...allowed.map((value) => option(value, CUSTOM_LABELS[value])));
    reasoning.value = allowed.includes(previous) ? previous : "provider_default";
    history.closest(".field").hidden = format.value !== "openai_chat";
    updateDirtyState();
  });
  const actions = byId("providerDialogActions");
  actions.replaceChildren();
  if (providerId && !state.config.custom_providers_locked) {
    if (!provider.model_ids.length) actions.appendChild(authButton("Refresh models", (button) => testProvider(providerId, button), "secondary-button"));
    actions.appendChild(authButton("Remove provider", () => apply(providerId, "delete"), "danger-button"));
    const modelConfig = document.createElement("a");
    modelConfig.href = "/admin/model_config";
    modelConfig.textContent = "Models";
    modelConfig.addEventListener("click", (event) => { event.preventDefault(); byId("providerDialog").close(); navigateToView("model_config"); });
    actions.appendChild(modelConfig);
  }
  byId("saveProvider").hidden = false;
  updateDirtyState();
  if (!byId("providerDialog").open) byId("providerDialog").showModal();
  byId("field-display_name").focus();
}

function renderProviderDialogActions(provider) {
  if (state.customProvider) return;
  if (state.providerId !== provider.provider_id) return;
  const actions = byId("providerDialogActions");
  actions.replaceChildren();
  const oauth = provider.kind === "connected_account";
  if (!oauth && !provider.missing_configuration_keys.length) {
    const button = authButton(provider.kind === "local" ? "Test" : "Refresh models", (target) => testProvider(provider.provider_id, target), "secondary-button");
    button.dataset.startupProvider = provider.provider_id;
    if (state.providerChecks.get(provider.provider_id)?.status === "checking") {
      button.dataset.operationBusy = "true";
      button.disabled = true;
      button.textContent = "Checking...";
    }
    actions.appendChild(button);
  }
  const check = oauth ? null : providerCheckResult(provider.provider_id);
  renderProviderCheckMessage(byId("providerDialogCheck"), check);
  renderProviderCheckMessage(byId("providerDialogAvailability"), check?.availability);
  byId("saveProvider").hidden = !provider.settings_keys?.length;
  renderStartup();
}

function connectedAccountName(provider) {
  return provider.display_name || provider.provider_id;
}

function connectedAccountMeta(provider, status) {
  if (!status) return "Checking account status…";
  const providerName = connectedAccountName(provider);
  if (status.state === "connecting") {
    if (status.mode === "device" && status.user_code && status.verification_url) {
      return `Enter code ${status.user_code} at ${status.verification_url}`;
    }
    return status.message || "Finish signing in, then return to this page.";
  }
  if (status.connected) {
    return providerCheckResult(provider.provider_id)?.message || "Checking models…";
  }
  return status.message || `Connect your ${providerName} account to discover models.`;
}

function populateConnectedAccountActions(provider, status, actions) {
  const providerId = provider.provider_id;
  if (!status) {
    const loading = authButton("Loading…", () => {}, "secondary-button startup-busy");
    loading.disabled = true;
    loading.setAttribute("aria-busy", "true");
    actions.appendChild(loading);
    return;
  }
  if (status.state === "connecting") {
    const target = status.authorization_url || status.verification_url;
    if (target) {
      actions.appendChild(authButton("Open sign-in", () => window.open(target, "_blank", "noopener")));
    }
    if (status.mode === "device" && status.user_code) {
      actions.appendChild(
        authButton("Copy code", () => copyDeviceCode(status.user_code), "secondary-button"),
      );
    }
    actions.appendChild(
      authButton("Cancel sign-in", () => cancelConnectedAccountLogin(providerId), "secondary-button"),
    );
    return;
  }
  if (status.connected) {
    actions.appendChild(authButton("Disconnect", () => disconnectConnectedAccount(providerId), "danger-button"));
    return;
  }
  const modes = Array.isArray(status.supported_login_modes) ? status.supported_login_modes : [];
  const defaultMode = status.default_login_mode;
  if (!["browser", "device"].includes(defaultMode) || !modes.includes(defaultMode)) {
    actions.appendChild(authButton("Retry", () => refreshConnectedAccount(provider)));
    return;
  }
  actions.appendChild(
    authButton(
      "Connect",
      (button) => startConnectedAccountLogin(providerId, defaultMode, button),
    ),
  );
}

function authButton(label, action, className = "primary-button") {
  const button = document.createElement("button");
  button.type = "button";
  button.className = className;
  button.textContent = label;
  button.addEventListener("click", () => action(button));
  return button;
}

async function refreshConnectedAccounts() {
  const providers = (state.config?.provider_status || []).filter(
    (provider) => provider.kind === "connected_account",
  );
  await Promise.all(providers.map(refreshConnectedAccount));
}

async function refreshConnectedAccount(provider) {
  const config = state.config;
  clearConnectedAccountPoll(provider.provider_id);
  updateConnectedAccountCard(provider, null);
  try {
    const status = await api(`/admin/api/providers/${provider.provider_id}/auth`);
    if (config !== state.config) return;
    updateConnectedAccountCard(provider, status);
    if (status.state === "connecting") pollConnectedAccount(provider);
  } catch (error) {
    if (config !== state.config) return;
    updateConnectedAccountCard(provider, {
      state: "error",
      connected: null,
      message: error.message,
    });
  }
}

function updateConnectedAccountCard(provider, status) {
  if (status) void refreshStartup();
  if (JSON.stringify(state.authStatuses.get(provider.provider_id)) === JSON.stringify(status)) return;
  state.authStatuses.set(provider.provider_id, status);
  updateProviderCard(provider);
  renderProviderDialogActions(provider);
}

async function startConnectedAccountLogin(providerId, mode, button) {
  const buttons = button.closest(".provider-actions").querySelectorAll("button");
  buttons.forEach((action) => { action.disabled = true; });
  clearConnectedAccountPoll(providerId);
  const popup = mode === "browser" ? window.open("about:blank", "_blank") : null;
  if (popup) popup.opener = null;
  try {
    const status = await api(`/admin/api/providers/${providerId}/auth/login`, {
      method: "POST",
      body: JSON.stringify({ mode }),
    });
    const provider = connectedAccountDescriptor(providerId);
    updateConnectedAccountCard(provider, status);
    const target = status.authorization_url || status.verification_url;
    if (mode === "browser") {
      if (target && popup) {
        popup.location.replace(target);
      } else if (target) {
        window.open(target, "_blank", "noopener");
      } else if (popup) {
        popup.close();
      }
    }
    if (status.state === "connecting") pollConnectedAccount(provider);
    else if (status.connected) await hydrateModelOptions();
  } catch (error) {
    if (popup) popup.close();
    showMessage(error.message, true);
    buttons.forEach((action) => { action.disabled = false; });
  }
}

async function cancelConnectedAccountLogin(providerId) {
  clearConnectedAccountPoll(providerId);
  const provider = connectedAccountDescriptor(providerId);
  try {
    const status = await api(`/admin/api/providers/${providerId}/auth/cancel`, {
      method: "POST",
    });
    updateConnectedAccountCard(provider, status);
  } catch (error) {
    showMessage(error.message, true);
    pollConnectedAccount(provider);
  }
}

async function disconnectConnectedAccount(providerId) {
  const provider = connectedAccountDescriptor(providerId);
  if (!window.confirm(`Disconnect this ${connectedAccountName(provider)} account from GravityRoute?`)) return;
  clearConnectedAccountPoll(providerId);
  try {
    const status = await api(`/admin/api/providers/${providerId}/auth`, { method: "DELETE" });
    updateConnectedAccountCard(provider, status);
    await hydrateModelOptions();
  } catch (error) {
    showMessage(error.message, true);
  }
}

function pollConnectedAccount(provider) {
  const providerId = provider.provider_id;
  clearConnectedAccountPoll(providerId);
  const poller = { timer: null };
  state.authPollers.set(providerId, poller);
  const poll = async () => {
    try {
      const status = await api(`/admin/api/providers/${providerId}/auth`);
      if (state.authPollers.get(providerId) !== poller) return;
      updateConnectedAccountCard(provider, status);
      if (status.state === "connecting") {
        poller.timer = window.setTimeout(poll, 1000);
      } else {
        state.authPollers.delete(providerId);
        if (status.connected) await hydrateModelOptions();
      }
    } catch (error) {
      if (state.authPollers.get(providerId) !== poller) return;
      state.authPollers.delete(providerId);
      showMessage(error.message, true);
    }
  };
  poller.timer = window.setTimeout(poll, 1000);
}

function clearConnectedAccountPoll(providerId) {
  const poller = state.authPollers.get(providerId);
  if (poller?.timer) window.clearTimeout(poller.timer);
  state.authPollers.delete(providerId);
}

function connectedAccountDescriptor(providerId) {
  return state.config.provider_status.find(
    (provider) => provider.provider_id === providerId,
  );
}

async function copyDeviceCode(code) {
  try {
    await navigator.clipboard.writeText(code);
    showMessage("Device code copied.");
  } catch {
    showMessage(`Copy this device code: ${code}`);
  }
}

function modelCountMessage(count) {
  return `${count} model${count === 1 ? "" : "s"} available`;
}

function providerCheckResult(providerId) {
  const check = state.providerChecks.get(providerId);
  // An explicit check takes precedence over background discovery and reachability.
  if (check?.source === "manual") return check;
  const discovery = state.startup?.startup?.providers?.[providerId];
  let result;
  if (discovery === "starting") {
    result = { status: "checking", message: "Checking models…" };
  } else if (discovery === "failed") {
    result = { status: "error", message: state.startup.startup.provider_errors?.[providerId] || "Could not load models. Check the provider's settings and retry." };
  } else if (discovery === "ready") {
    result = { status: "ok", message: modelCountMessage(state.startup.cached_models[providerId]?.length || 0) };
  } else if (discovery === "unavailable") {
    return {
      status: "",
      message: "Local server unavailable",
      availability: check ? { ...check, status: "" } : undefined,
    };
  }
  // Model discovery and endpoint reachability are separate observations.
  return result ? { ...result, availability: check } : check;
}

function updateProviderCheckResult(providerId, status, message, source = "manual") {
  state.providerChecks.set(providerId, { status, message, source });
  renderProviderCheckResult(providerId);
}

function renderProviderCheckMessage(element, check) {
  for (const status of ["ok", "error", "checking"]) {
    element.classList.toggle(status, check?.status === status);
  }
  element.textContent = check?.message || "";
  element.hidden = !check?.message;
}

function renderProviderCheckResult(providerId) {
  const check = providerCheckResult(providerId);
  const { status = "" } = check || {};
  const card = document.querySelector(`[data-provider="${providerId}"]`);
  if (!card) return;
  const provider = connectedAccountDescriptor(providerId);
  if (provider.kind === "connected_account") {
    const account = state.authStatuses.get(providerId);
    const meta = card.querySelector(".provider-meta");
    meta.textContent = connectedAccountMeta(provider, account);
    meta.className = "provider-meta";
    if (account?.connected && account.state !== "connecting") {
      meta.classList.add("provider-check-result", status || "checking");
    }
    if (account?.state === "error") meta.classList.add("error");
    return;
  }
  renderProviderCheckMessage(card.querySelector(".provider-check-result"), check);
  renderProviderCheckMessage(card.querySelector(".provider-availability-result"), check?.availability);
  if (state.providerId === providerId) {
    renderProviderCheckMessage(byId("providerDialogCheck"), check);
    renderProviderCheckMessage(byId("providerDialogAvailability"), check?.availability);
  }
}

function renderSections(sections, fields) {
  state.modelComboboxes.clear();
  VIEW_GROUPS.filter((view) => view.containerId).forEach((view) => {
    byId(view.containerId).innerHTML = "";
  });

  const sectionById = new Map(sections.map((section) => [section.id, section]));
  const bySection = new Map();
  sections.forEach((section) => bySection.set(section.id, []));
  fields.forEach((field) => {
    if (!bySection.has(field.section)) bySection.set(field.section, []);
    bySection.get(field.section).push(field);
  });

  VIEW_GROUPS.forEach((view) => {
    const container = byId(view.containerId);
    view.sections.forEach((sectionId) => {
      const section = sectionById.get(sectionId);
      const sectionFields = bySection.get(sectionId) || [];
      if (!section || sectionFields.length === 0) return;

      const sectionEl = document.createElement("section");
      sectionEl.className = "settings-section";
      sectionEl.id = `section-${section.id}`;

      const heading = document.createElement("div");
      heading.className = "section-heading";
      heading.innerHTML = `<div><h3>${section.label}</h3><p>${section.description}</p></div>`;
      if (section.id === "models") {
        const autoSetButton = document.createElement("button");
        autoSetButton.type = "button";
        autoSetButton.id = "openAutoSet";
        autoSetButton.className = "primary-button";
        autoSetButton.textContent = "Pick models for me";
        autoSetButton.addEventListener("click", openAutoSet);
        heading.appendChild(autoSetButton);
        const refreshButton = document.createElement("button");
        refreshButton.type = "button";
        refreshButton.className = "secondary-button";
        refreshButton.textContent = "Refresh models";
        refreshButton.dataset.startupCatalog = "true";
        refreshButton.addEventListener("click", () => refreshModelOptions(refreshButton));
        heading.appendChild(refreshButton);
      }
      sectionEl.appendChild(heading);

      const grid = document.createElement("div");
      grid.className = "field-grid";
      if (section.id === "models") {
        renderModelRoutes(grid, sectionFields);
      } else {
        sectionFields.forEach((field) => grid.appendChild(renderField(field)));
      }
      sectionEl.appendChild(grid);

      if (sectionFields.some((field) => field.advanced)) {
        const toggle = document.createElement("button");
        toggle.type = "button";
        toggle.className = "ghost-button advanced-toggle";
        toggle.textContent = "Show advanced";
        toggle.addEventListener("click", () => {
          const showing = sectionEl.classList.toggle("show-advanced");
          toggle.textContent = showing ? "Hide advanced" : "Show advanced";
        });
        sectionEl.appendChild(toggle);
      }

      container.appendChild(sectionEl);
    });
  });
}

function renderModelRoutes(grid, fields) {
  const fieldsByKey = new Map(fields.map((field) => [field.key, field]));
  const list = document.createElement("div");
  list.className = "route-list";
  grid.appendChild(list);
  for (const [name, modelKey, effortKey] of SLOT_ROUTES) {
    if (!fieldsByKey.has(modelKey) || !fieldsByKey.has(effortKey)) continue;
    const row = document.createElement("div");
    row.className = "model-route-row";
    row.setAttribute("role", "group");
    row.setAttribute("aria-label", `${name} model and effort`);
    row.dataset.slotRow = modelKey;
    const model = renderField(fieldsByKey.get(modelKey));
    const effort = renderField(fieldsByKey.get(effortKey));
    const head = document.createElement("div");
    head.className = "route-head";
    const title = document.createElement("h4");
    title.textContent = name;
    // The slot's purpose reads as its heading's caption, not as a field hint.
    head.append(title, ...model.querySelectorAll(":scope > .field-description"));
    row.append(head, model, effort);
    // Each model's own fallback chain sits right under it, not under "Show advanced".
    // The shared chain (MODEL_FALLBACKS) stays always visible below the table.
    const fallbackKey = modelKey.replace(/^MODEL_/, "MODEL_FALLBACKS_");
    const fallbackField = modelKey === "MODEL" ? null : fieldsByKey.get(fallbackKey);
    if (fallbackField) {
      row.appendChild(renderRouteFallbacks(name, fallbackField));
      fieldsByKey.delete(fallbackKey);
    }
    list.appendChild(row);
    fieldsByKey.delete(modelKey);
    fieldsByKey.delete(effortKey);
  }
  const group = (heading, text, keys) => {
    const members = keys.filter((key) => fieldsByKey.has(key));
    if (!members.length) return;
    const section = document.createElement("div");
    section.className = "option-group";
    const title = document.createElement("h4");
    title.textContent = heading;
    const note = document.createElement("p");
    note.textContent = text;
    const fieldGrid = document.createElement("div");
    fieldGrid.className = "field-grid";
    members.forEach((key) => {
      fieldGrid.appendChild(renderField(fieldsByKey.get(key)));
      fieldsByKey.delete(key);
    });
    section.append(title, note, fieldGrid);
    grid.appendChild(section);
  };
  group("Shared backups", "Used by the Default slot and by every slot without backups of its own.", ["MODEL_FALLBACKS"]);
  group("When a model fails", "How long GravityRoute waits before it switches, and how often it tries again.", [
    "MODEL_STALL_TIMEOUT_SECONDS", "MODEL_THINKING_TIMEOUT_SECONDS", "MODEL_FALLBACK_COOLDOWN_SECONDS", "MODEL_FALLBACK_RETRY_ROUNDS",
  ]);
  group("What Antigravity sees", "These change Antigravity's model list, not how requests are routed.", [
    "ANTIGRAVITY_ALL_MODELS", "ANTIGRAVITY_CONTEXT_WINDOW",
  ]);
  group("More options", "Other model settings.", [...fieldsByKey.keys()]);
}

function fallbackCount(value) {
  try {
    const entries = JSON.parse(value || "[]");
    return Array.isArray(entries) ? entries.length : 0;
  } catch {
    return 0;
  }
}

function renderRouteFallbacks(name, field) {
  const details = document.createElement("details");
  details.className = "route-fallbacks";
  const summary = document.createElement("summary");
  const label = document.createElement("span");
  label.textContent = `${name} backups`;
  const count = document.createElement("span");
  count.className = "route-fallbacks-count";
  summary.append(label, count);
  const body = renderField({ ...field, advanced: false });
  const input = body.querySelector(`#field-${field.key}`);
  const update = () => {
    const total = fallbackCount(input?.value);
    count.textContent = total ? `${total} in order` : "uses the shared backups";
  };
  details.open = fallbackCount(field.value) > 0;
  details.append(summary, body);
  details.addEventListener("input", update);
  details.addEventListener("change", update);
  details.addEventListener("click", () => setTimeout(update));
  update();
  return details;
}

function renderField(field) {
  const wrapper = renderFieldControl(field);
  if (field.locked && field.source === "process") {
    wrapper.appendChild(lockedFieldHelp(field));
  }
  return wrapper;
}

// A computer-wide environment variable wins over Admin, often left behind by
// another tool. Say so in plain words, with the way out.
function lockedFieldHelp(field) {
  const name = () => {
    const code = document.createElement("code");
    code.textContent = field.key;
    return code;
  };
  const help = document.createElement("div");
  help.className = "field-locked-help";
  help.setAttribute("role", "note");
  const reason = document.createElement("p");
  reason.append(
    "Your computer already has a setting called ", name(),
    ", often added by another tool. GravityRoute is using it, so it can't be changed here.",
  );
  const details = document.createElement("details");
  const summary = document.createElement("summary");
  summary.textContent = "How to change it";
  const steps = document.createElement("ul");
  const step = (system, ...parts) => {
    const item = document.createElement("li");
    const strong = document.createElement("strong");
    strong.textContent = system;
    item.append(strong, " ", ...parts);
    steps.appendChild(item);
  };
  step("Windows:", "open Start, search for \u201cenvironment variables\u201d, choose \u201cEdit environment variables for your account\u201d, and delete ", name(), ". If it isn't there, look under System variables.");
  step("Mac and Linux:", "remove the line with ", name(), " from your shell file, usually .zshrc or .bashrc in your home folder.");
  const finish = document.createElement("p");
  finish.textContent = "Then quit GravityRoute, restart your computer, and open GravityRoute again. Other tools that use this setting will need it added again.";
  details.append(summary, steps, finish);
  help.append(reason, details);
  return help;
}

function renderFieldControl(field) {
  const wrapper = document.createElement("div");
  wrapper.className = `field${field.advanced ? " advanced-field" : ""}`;
  wrapper.dataset.key = field.key;

  const label = document.createElement("label");
  label.htmlFor = `field-${field.key}`;
  const labelText = document.createElement("span");
  labelText.textContent = field.label;
  label.appendChild(labelText);

  const source = sourceText(field);
  if (source) {
    const sourceEl = document.createElement("span");
    sourceEl.className = "field-source";
    sourceEl.textContent = source;
    label.appendChild(sourceEl);
  }

  if (field.type === "api_key_list") {
    label.id = `field-${field.key}-label`;
    label.removeAttribute("for");
    const editor = new window.ArApiKeyEditor(field, updateDirtyState);
    wrapper.append(label, editor.element);
    if (field.description) {
      const description = document.createElement("div");
      description.className = "field-description";
      description.textContent = field.description;
      wrapper.appendChild(description);
    }
    return wrapper;
  }

  const input = window.ArFormControls.configure(inputForField(field));
  input.id = `field-${field.key}`;
  input.dataset.key = field.key;
  input.dataset.original = comparableValue(field.value);
  input.dataset.secret = field.secret ? "true" : "false";
  input.dataset.configured = field.configured ? "true" : "false";
  input.dataset.nullable = field.nullable ? "true" : "false";
  input.dataset.remove = "false";
  input.dataset.fieldType = field.type;
  input.disabled = field.locked;
  input.addEventListener("input", updateDirtyState);
  input.addEventListener("change", updateDirtyState);
  input.addEventListener("input", () => {
    input.dataset.remove = "false";
    clearCredentialError(input);
    if (state.providerId) credentialEditors().forEach((editor) => editor.clearResults());
  });
  if (field.type === "optional_model") {
    input.addEventListener("blur", () => {
      if (!input.value.trim() || input.value.trim().toLowerCase() === "none") {
        input.value = "None";
        updateDirtyState();
      }
    });
  }

  let control = input;
  if (field.type === "model" || field.type === "optional_model") {
    control = createModelCombobox(input, field).element;
  } else if (field.type === "model_list") {
    const editor = new ModelListEditor(input, field);
    label.htmlFor = editor.inputId;
    control = editor.element;
  }
  wrapper.append(label, control);
  if (field.secret && field.nullable && field.configured && !field.locked) {
    const removeButton = document.createElement("button");
    removeButton.type = "button";
    removeButton.className = "ghost-button secret-remove";
    removeButton.textContent = "Remove";
    removeButton.addEventListener("click", () => {
      const removing = input.dataset.remove !== "true";
      input.dataset.remove = removing ? "true" : "false";
      input.readOnly = removing;
      removeButton.textContent = removing ? "Undo removal" : "Remove";
      clearCredentialError(input);
      updateDirtyState();
    });
    wrapper.appendChild(removeButton);
  }
  if (field.description) {
    const description = document.createElement("div");
    description.className = "field-description";
    description.textContent = field.description;
    wrapper.appendChild(description);
  }
  return wrapper;
}

function inputForField(field) {
  if (field.type === "textarea") { const input = document.createElement("textarea"); input.rows = 3; input.value = field.value || ""; return input; }
  if (field.type === "boolean") {
    const input = document.createElement("input");
    input.type = "checkbox";
    input.checked = String(field.value).toLowerCase() === "true";
    input.dataset.original = input.checked ? "true" : "false";
    return input;
  }

  if (field.type === "select") {
    const select = document.createElement("select");
    field.options.forEach((item) =>
      select.appendChild(option(item.value, item.label)),
    );
    select.value = field.value || field.options[0]?.value || "";
    return select;
  }

  if (field.type === "textarea") {
    const textarea = document.createElement("textarea");
    textarea.value = field.value || "";
    return textarea;
  }

  if (field.type === "model" || field.type === "optional_model") {
    const input = document.createElement("input");
    input.type = "text";
    input.value = field.value || (field.type === "optional_model" ? "None" : "");
    input.autocomplete = "off";
    return input;
  }

  if (field.type === "model_list") {
    const input = document.createElement("input");
    input.type = "hidden";
    input.value = field.value || "";
    return input;
  }

  const input = document.createElement("input");
  input.type = field.type === "number" ? "number" : "text";
  if (field.type === "secret") {
    input.setAttribute("autocapitalize", "none");
    input.spellcheck = false;
    input.setAttribute("autocorrect", "off");
    input.placeholder = field.configured
      ? "Configured - enter a new value to replace"
      : "Not configured";
    input.value = "";
    input.autocomplete = "off";
  } else {
    input.value = field.value || "";
  }
  return input;
}

function createModelCombobox(input, field) {
  return new window.ArModelCombobox(input, {
    listboxId: `model-options-${field.key}`,
    label: field.label,
    displayValue: (value) => state.modelLabels.get(value) || value,
    values: () =>
      field.type === "optional_model"
        ? ["None", ...state.modelOptions]
        : state.modelOptions,
    emptyMessage: () =>
      state.modelOptions.length
        ? "No matching models. You can still enter a custom slug."
        : "No discovered models. Refresh models or enter a custom slug.",
    registry: state.modelComboboxes,
  });
}

class ModelListEditor {
  constructor(input, field) {
    this.input = input;
    this.field = field;
    this.values = input.value ? JSON.parse(input.value) : [];
    this.inputId = `field-${field.key}-add`;
    this.rowComboboxes = [];
    this.rowKeys = [];
    this.draggedEntry = null;

    this.element = document.createElement("div");
    this.element.className = "model-list-editor";
    this.element.modelListEditor = this;

    const addRow = document.createElement("div");
    addRow.className = "model-list-add";
    const addCombobox = this.modelCombobox("", "add", "New fallback model");
    this.addInput = addCombobox.input;
    this.addEffort = this.effortSelect("inherit", "Fallback reasoning effort");
    this.addEffort.id = `field-${field.key}-effort`;
    this.addKey = this.keySelect("", 1, "Fallback API key");
    this.addProviderId = "";
    const updateAddModel = () => {
      const providerId = this.providerId(this.addInput.value);
      this.updateKeySelect(this.addKey, this.addInput.value, providerId === this.addProviderId ? Number(this.addKey.value) : 1);
      this.addProviderId = providerId;
    };
    this.addInput.addEventListener("input", updateAddModel);
    this.addInput.addEventListener("change", updateAddModel);

    this.addButton = this.actionButton("", "Add fallback", () => this.add());
    this.addButton.className = "secondary-button model-list-action";
    this.addButton.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><path d="M12 6v12M6 12h12" stroke-linecap="round"/></svg>';
    addRow.append(addCombobox.element, this.addEffort, this.addKey, this.addButton);

    this.rows = document.createElement("div");
    this.rows.className = "model-list-rows";
    this.rows.addEventListener("dragover", (event) => {
      if (!this.draggedEntry || this.field.locked) return;
      event.preventDefault();
      this.clearDropIndicators();
      const insertion = this.dropInsertion(event);
      if (this.dropDestination(insertion) === this.values.indexOf(this.draggedEntry)) {
        event.dataTransfer.dropEffect = "none";
        return;
      }
      event.dataTransfer.dropEffect = "move";
      const next = this.rows.children[insertion];
      const marker = next || this.rows.lastElementChild;
      marker.dataset.dropPosition = next ? "before" : "after";
    });
    this.rows.addEventListener("dragleave", (event) => {
      if (!this.rows.contains(event.relatedTarget)) this.clearDropIndicators();
    });
    this.rows.addEventListener("drop", (event) => {
      if (!this.draggedEntry || this.field.locked) return;
      event.preventDefault();
      const moved = this.draggedEntry;
      const destination = this.dropDestination(this.dropInsertion(event));
      this.clearDrag();
      this.move(moved, destination);
    });
    this.element.append(input, this.rows, addRow);
    this.renderRows();
  }

  add() {
    const value = this.addInput.value.trim();
    if (!value) {
      showMessage("Enter a full provider/model fallback.", "error");
      return;
    }
    const apiKeyNumber = Number(this.addKey.value);
    if (this.values.some((entry) => entry.model === value && (entry.api_key_number ?? 1) === apiKeyNumber)) {
      showMessage("That model and API key are already in the fallback list.", "error");
      return;
    }
    this.values.push({ model: value, reasoning: this.addEffort.value, api_key_number: apiKeyNumber });
    this.addInput.value = "";
    this.addEffort.value = "inherit";
    this.addProviderId = "";
    this.updateKeySelect(this.addKey, "", 1);
    showMessage("");
    this.sync();
    this.renderRows();
  }

  move(entry, destination) {
    const index = this.values.indexOf(entry);
    if (this.field.locked || destination < 0 || destination >= this.values.length || index === destination) return;
    this.values.splice(index, 1);
    this.values.splice(destination, 0, entry);
    this.sync();
    this.renderRows();
  }

  remove(index) {
    this.values.splice(index, 1);
    this.sync();
    this.renderRows();
  }

  sync() {
    this.input.value = this.values.length ? JSON.stringify(this.values) : "";
    this.input.dataset.remove = "false";
    this.input.dispatchEvent(new Event("input", { bubbles: true }));
  }

  renderRows() {
    this.rowComboboxes.forEach((combobox) => {
      combobox.close();
      state.modelComboboxes.delete(combobox);
    });
    this.rowComboboxes = [];
    this.rowKeys = [];
    this.rows.replaceChildren();

    this.values.forEach((entry, index) => {
      const row = document.createElement("div");
      row.className = "model-list-row";

      const combobox = this.modelCombobox(entry.model, `row-${index}`, `Fallback model ${index + 1}`);
      this.rowComboboxes.push(combobox);
      const effort = this.effortSelect(entry.reasoning, `Reasoning effort for ${entry.model}`);
      effort.addEventListener("change", () => {
        entry.reasoning = effort.value;
        this.sync();
      });
      const key = this.keySelect(entry.model, entry.api_key_number ?? 1, `API key for ${entry.model}`);
      this.rowKeys.push({ entry, select: key });
      key.addEventListener("change", () => {
        entry.api_key_number = Number(key.value);
        this.sync();
      });

      const handle = this.actionButton("⠿", `Move ${entry.model}`);
      handle.classList.add("model-list-drag");
      handle.draggable = !this.field.locked;
      handle.title = "Drag to reorder, or use the up and down arrow keys.";
      handle.addEventListener("keydown", (event) => {
        if (event.key !== "ArrowUp" && event.key !== "ArrowDown") return;
        event.preventDefault();
        this.move(entry, this.values.indexOf(entry) + (event.key === "ArrowUp" ? -1 : 1));
        this.rows.children[this.values.indexOf(entry)].querySelector(".model-list-drag").focus();
      });
      handle.addEventListener("dragstart", (event) => {
        this.draggedEntry = entry;
        event.dataTransfer.effectAllowed = "move";
        event.dataTransfer.setData("text/plain", entry.model);
        row.classList.add("dragging");
      });
      handle.addEventListener("dragend", () => this.clearDrag());

      const remove = this.actionButton("", `Remove ${entry.model}`, () => this.remove(index));
      remove.className = "danger-button model-list-action";
      remove.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><path d="M3 6h18M9 6V4h6v2M5 6l1 14h12l1-14M10 10v6M14 10v6" stroke-linecap="round" stroke-linejoin="round"/></svg>';
      const updateModel = () => {
        const previousProvider = this.providerId(entry.model);
        entry.model = combobox.input.value.trim();
        if (this.providerId(entry.model) !== previousProvider) entry.api_key_number = 1;
        this.updateKeySelect(key, entry.model, entry.api_key_number ?? 1);
        key.setAttribute("aria-label", `API key for ${entry.model}`);
        effort.setAttribute("aria-label", `Reasoning effort for ${entry.model}`);
        handle.setAttribute("aria-label", `Move ${entry.model}`);
        remove.setAttribute("aria-label", `Remove ${entry.model}`);
        this.sync();
      };
      combobox.input.addEventListener("input", updateModel);
      combobox.input.addEventListener("change", updateModel);

      row.append(handle, combobox.element, effort, key, remove);
      this.rows.appendChild(row);
    });
  }

  modelCombobox(value, suffix, label) {
    const input = window.ArFormControls.configure(document.createElement("input"));
    input.id = `field-${this.field.key}-${suffix}`;
    input.type = "text";
    input.autocomplete = "off";
    input.placeholder = "provider/model";
    input.disabled = this.field.locked;
    input.value = value;
    input.setAttribute("aria-label", label);
    return createModelCombobox(input, { ...this.field, key: `${this.field.key}-${suffix}`, label, type: "model" });
  }

  dropInsertion(event) {
    const index = Array.from(this.rows.children).findIndex((row) => {
      const bounds = row.getBoundingClientRect();
      return event.clientY < bounds.top + bounds.height / 2;
    });
    return index === -1 ? this.values.length : index;
  }

  dropDestination(insertion) {
    const source = this.values.indexOf(this.draggedEntry);
    return insertion - (source < insertion ? 1 : 0);
  }

  clearDropIndicators() {
    this.rows.querySelectorAll("[data-drop-position]").forEach((row) => delete row.dataset.dropPosition);
  }

  clearDrag() {
    this.draggedEntry = null;
    this.clearDropIndicators();
    this.rows.querySelectorAll(".dragging").forEach((row) => row.classList.remove("dragging"));
  }

  effortSelect(value, label) {
    const select = window.ArFormControls.configure(document.createElement("select"));
    this.field.options.forEach((item) => select.appendChild(option(item.value, item.label)));
    select.value = value;
    select.disabled = this.field.locked;
    select.setAttribute("aria-label", label);
    return select;
  }

  providerId(model) {
    return model.includes("/") ? model.trim().split("/", 1)[0] : "";
  }

  keyCount(model) {
    const providerId = this.providerId(model);
    const custom = state.config.custom_providers.find((provider) => provider.provider_id === providerId);
    if (custom) return custom.api_keys.entries.length;
    const provider = state.config.provider_status.find((item) => item.provider_id === providerId);
    const credential = provider?.settings_keys.map((key) => state.fields.get(key)).find((field) => field?.type === "api_key_list");
    return credential ? credential.value.entries.length : null;
  }

  keySelect(model, value, label) {
    const select = window.ArFormControls.configure(document.createElement("select"));
    select.setAttribute("aria-label", label);
    this.updateKeySelect(select, model, value);
    return select;
  }

  updateKeySelect(select, model, value) {
    const count = this.keyCount(model);
    select.replaceChildren();
    if (count === null) {
      select.appendChild(option(1, this.providerId(model) ? "Default authentication" : "Key 1"));
    } else {
      for (let number = 1; number <= Math.max(1, count); number++) select.appendChild(option(number, `Key ${number}`));
    }
    if (value > Math.max(1, count ?? 1)) {
      const unavailable = option(value, `Key ${value} (unavailable)`);
      unavailable.disabled = true;
      select.appendChild(unavailable);
    }
    select.value = String(value);
    select.disabled = this.field.locked || count === null || (count === 0 && value === 1);
  }

  refreshKeyOptions() {
    this.updateKeySelect(this.addKey, this.addInput.value, Number(this.addKey.value));
    this.rowKeys.forEach(({ entry, select }) => this.updateKeySelect(select, entry.model, entry.api_key_number ?? 1));
  }

  actionButton(text, label, action = null) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "ghost-button model-list-action";
    button.textContent = text;
    button.setAttribute("aria-label", label);
    button.title = label;
    button.disabled = this.field.locked;
    if (action) button.addEventListener("click", action);
    return button;
  }
}

function option(value, label) {
  const optionEl = document.createElement("option");
  optionEl.value = value;
  optionEl.textContent = label;
  return optionEl;
}

function readFieldValue(input) {
  if (input.dataset.fieldType === "api_key_list") return JSON.parse(input.value);
  if (input.type === "checkbox") return input.checked ? "true" : "false";
  if (input.dataset.remove === "true") return null;
  if (
    input.dataset.fieldType === "optional_model" &&
    input.value.trim().toLowerCase() === "none"
  ) {
    return null;
  }
  if (input.dataset.secret === "true" && input.dataset.configured === "true") {
    return input.value ? input.value : MASKED_SECRET;
  }
  if (input.dataset.nullable === "true" && !input.value.trim()) return null;
  return input.value;
}

function comparableValue(value) {
  if (value !== null && typeof value === "object") return JSON.stringify(value);
  return value === null ? NULL_VALUE : String(value);
}

function changedValues(root = byId("adminViews")) {
  const values = {};
  root.querySelectorAll("[data-key]").forEach((input) => {
    if (input.disabled || !input.matches("input, select, textarea")) return;
    const value = readFieldValue(input);
    if (comparableValue(value) !== input.dataset.original) {
      values[input.dataset.key] = value;
    }
  });
  return values;
}

function updateDirtyState() {
  const count = Object.keys(changedValues()).length;
  byId("dirtyState").textContent =
    state.restart ? "Changes saved" : count === 0 ? "No changes" : `${count} unsaved change${count === 1 ? "" : "s"}`;
  byId("applyButton").disabled = state.applying || (!state.restart && count === 0);
  byId("saveProvider").disabled = state.applying || !!state.restart || state.configRefreshRequired || !Object.keys(changedValues(byId("providerFields"))).length;
}

function clearCredentialError(input) {
  byId(`${input.id}-error`)?.remove();
  input.removeAttribute("aria-invalid");
  input.removeAttribute("aria-describedby");
}

function credentialEditors() {
  return [...byId("providerFields").querySelectorAll(".api-key-editor")].map((element) => element.apiKeyEditor);
}

function showCredentialErrors(checks, rowErrors = []) {
  let first = null;
  [...rowErrors.map((error) => ({ ...error, status: "rejected" })), ...checks].forEach((check) => {
    const editor = credentialEditors().find((editor) => editor.field.key === check.key);
    if (editor) {
      if (check.status === "rejected" || check.status === "unverified") {
        const input = editor.showResult(check.index, check.message, check.status === "rejected");
        if (check.status === "rejected") first ||= input;
      }
      return;
    }
    const input = byId(`field-${check.key}`);
    if (!input) return;
    clearCredentialError(input);
    if (check.status !== "rejected") return;
    const error = document.createElement("div");
    error.id = `${input.id}-error`;
    error.className = "field-error";
    error.textContent = check.message;
    input.closest(".field").appendChild(error);
    input.setAttribute("aria-invalid", "true");
    input.setAttribute("aria-describedby", error.id);
    first ||= input;
  });
  return first;
}

function setApplying(applying) {
  state.applying = applying;
  VIEW_GROUPS.forEach((view) => {
    byId(`view-${view.id}`).inert = applying || !!state.restart;
  });
  if (applying) state.modelComboboxes.forEach((combobox) => combobox.close());
  byId("providerDialogBody").inert = applying || !!state.restart;
  byId("closeProviderDialog").disabled = applying;
  byId("cancelProviderDialog").disabled = applying;
  byId("saveProvider").textContent = applying ? "Saving…" : "Save";
  byId("saveProvider").classList.toggle("startup-busy", applying);
  byId("saveProvider").setAttribute("aria-busy", String(applying));
  byId("applyButton").textContent = state.restart
    ? applying ? "Reconnecting…" : "Reconnect"
    : applying ? "Applying…" : "Save changes";
  updateDirtyState();
}

async function waitForRestart(restart, target) {
  const deadline = performance.now() + 30_000;
  const statusUrl = new URL("/admin/api/status", target);
  while (performance.now() < deadline) {
    try {
      const response = await fetch(statusUrl, {
        cache: "no-store",
        credentials: "omit",
        signal: AbortSignal.timeout(1500),
      });
      if (response.ok) {
        const status = await response.json();
        if (status.status === "running" && typeof status.instance_id === "string"
          && status.instance_id !== restart.instance_id) return;
      }
    } catch {
      // Closing listeners and unfinished startup are expected during a restart.
    }
    await new Promise((resolve) => setTimeout(resolve, 250));
  }
  throw new Error("The server has not reconnected yet.");
}

function appendAdminLink(target) {
  const link = document.createElement("a");
  link.href = target.href;
  link.textContent = "Open GravityRoute";
  byId("messageArea").append(document.createElement("br"), link);
}

async function reconnectAfterRestart() {
  clearTimeout(state.startupTimer);
  state.startupTimer = null;
  state.startupRequest?.controller.abort();
  state.startupRequest = null;
  state.startupAgain = false;
  const { restart, warnings, providersOnly, providerId, checks } = state.restart;
  const target = new URL(restart.admin_url || "/admin", window.location.href);
  setApplying(true);
  showMessage(["Applied. Reconnecting to the server…", ...warnings].join("\n"), warnings.length ? "warn" : "ok");
  try {
    await waitForRestart(restart, target);
    if (target.origin !== window.location.origin) {
      // Carry only the safe warning text across an address change, never edits.
      target.hash = new URLSearchParams({ "gr-applied": JSON.stringify(warnings), ...(providerId ? { "gr-provider": providerId, "gr-checks": JSON.stringify(checks) } : {}) }).toString();
      window.location.replace(target.href);
      return;
    }
    await load({ providersOnly });
    state.restart = null;
    void refreshStartup();
    showMessage(["Applied", ...warnings].join("\n"), warnings.length ? "warn" : "ok");
    if (providerId) await restoreSavedProvider(providerId, checks);
  } catch (error) {
    state.configRefreshRequired = true;
    showMessage([`Settings were saved. ${error.message} Use Reconnect to try again.`, ...warnings].join("\n"), "warn");
    appendAdminLink(target);
  } finally {
    setApplying(false);
  }
}

async function showRestartNotice() {
  const url = new URL(window.location.href);
  const fragment = new URLSearchParams(url.hash.slice(1));
  const notice = fragment.get("gr-applied");
  if (notice === null) return;
  fragment.delete("gr-applied");
  const providerId = fragment.get("gr-provider");
  const checks = fragment.get("gr-checks");
  fragment.delete("gr-provider");
  fragment.delete("gr-checks");
  url.hash = fragment.toString();
  window.history.replaceState(window.history.state, "", url);
  try {
    const warnings = JSON.parse(notice);
    if (Array.isArray(warnings) && warnings.every((warning) => typeof warning === "string")) {
      showMessage(["Applied", ...warnings].join("\n"), warnings.length ? "warn" : "ok");
      if (providerId && checks) {
        const parsed = JSON.parse(checks);
        if (Array.isArray(parsed) && parsed.every((check) => check && typeof check.key === "string" && Number.isInteger(check.index) && typeof check.message === "string" && check.status === "unverified")) await restoreSavedProvider(providerId, parsed);
      }
    }
  } catch {
    // A malformed navigation notice must not prevent normal Admin use.
  }
}

async function restoreSavedProvider(providerId, checks) {
  if (!connectedAccountDescriptor(providerId)) return;
  await openProviderDialog(providerId);
  showCredentialErrors(checks.map((check) => ({ ...check, message: `Key saved. ${check.message}` })));
  byId("providerMessage").textContent = "Saved. Some keys could not be verified.";
  byId("providerMessage").className = "message-area warn";
}

async function apply(providerId = null, customAction = null) {
  if (state.applying) return;
  if (state.restart) {
    await reconnectAfterRestart();
    return;
  }
  if (providerId && state.configRefreshRequired) return;
  const values = changedValues(providerId ? byId("providerFields") : byId("adminViews"));
  const custom = providerId && state.customProvider;
  const action = customAction || (custom?.provider_id ? "update" : "create");
  if (!Object.keys(values).length && !(custom && action === "delete")) return;
  if (providerId && action !== "delete") {
    let invalid = null;
    for (const editor of credentialEditors()) {
      const input = editor.validate();
      invalid ||= input;
      values[editor.field.key] = editor.payload();
    }
    if (invalid) {
      showMessage("Check the highlighted API key rows.", "error");
      invalid.focus();
      return;
    }
  }
  let mutation = null;
  if (custom) {
    const selectedFormat = values.api_format || custom.api_format;
    if (selectedFormat !== "openai_chat") values.reasoning_history_format = "disabled";
    else if ("api_format" in values) values.reasoning_history_format = byId("field-reasoning_history_format").value;
    if ("model_ids" in values) values.model_ids = values.model_ids.split(/\r?\n/).map((id) => id.trim()).filter(Boolean);
    mutation = { action, values: action === "delete" ? {} : values };
    if (custom.provider_id) mutation.provider_id = custom.provider_id;
  }
  const checkingKeys = credentialEditors().some((editor) => values[editor.field.key]?.entries.length);
  let rejectedField = null;
  let applied = false;
  setApplying(true);
  showMessage(checkingKeys ? "Checking API keys…" : "Applying…");
  try {
    const result = await api("/admin/api/config/apply", {
      method: "POST",
      body: JSON.stringify(mutation ? { custom_provider: mutation } : { values }),
    });
    const checks = result.credential_checks || [];
    if (!result.applied) {
      rejectedField = showCredentialErrors(checks, result.credential_row_errors || []);
      showMessage(rejectedField ? "Not applied. Check the highlighted API keys." : (result.errors || []).join("; "), "error");
      return;
    }
    applied = true;
    const warningChecks = checks.filter((check) => check.status === "unverified");
    const warnings = warningChecks.map((check) =>
      `${state.fields.get(check.key)?.label || "API keys"}, Key ${check.index + 1}: Key saved. ${check.message}`
    );
    const savedProviderId = warnings.length && providerId && mutation?.action !== "delete" ? result.custom_provider_id || providerId : null;
    if (providerId && !savedProviderId) byId("providerDialog").close();
    const restart = result.restart || {};
    if (restart.required && restart.automatic) {
      if (providerId) byId("providerDialog").close();
      state.restart = { restart, warnings, providersOnly: !!providerId, providerId: savedProviderId, checks: warningChecks };
      await reconnectAfterRestart();
      return;
    }
    const pending = restart.required ? restart.fields || [] : result.pending_fields || [];
    await load({ providersOnly: !!providerId });
    if (savedProviderId) await restoreSavedProvider(savedProviderId, warningChecks);
    const message = pending.length
      ? `Applied. Restart gr-server to use: ${pending.join(", ")}`
      : "Applied";
    showMessage([message, ...warnings].join("\n"), warnings.length ? "warn" : "ok");
    if (savedProviderId) {
      byId("providerMessage").textContent = `Saved${pending.length ? ". Restart required" : ""}. Some keys could not be verified.`;
      byId("providerMessage").className = "message-area warn";
    }
  } catch (error) {
    if (providerId && (applied || error.status === 409 || !error.status || error.status >= 500)) state.configRefreshRequired = true;
    showMessage(applied ? `Applied, but could not reload settings: ${error.message}` : `Could not apply settings: ${error.message}`, "error");
    if (providerId && state.configRefreshRequired) byId("providerMessage").append(" Close and reopen this modal to load saved settings before saving again.");
  } finally {
    setApplying(false);
    if (rejectedField) {
      if (!providerId) navigateToView("providers");
      rejectedField.closest(".settings-section")?.classList.add("show-advanced");
      rejectedField.scrollIntoView({ block: "center", behavior: "instant" });
      rejectedField.focus();
    } else if (providerId && applied && !byId("providerDialog").open) {
      const focus = mutation && mutation.action !== "update"
        ? byId("addCustomProvider")
        : document.querySelector(`[data-provider="${providerId}"] [data-provider-settings]`);
      focus?.focus({ preventScroll: true });
    }
  }
}

async function refreshLocalStatus(config) {
  const request = {
    providerIds: new Set(config.provider_status.filter((provider) =>
      provider.kind === "local" && provider.status === "configured",
    ).map((provider) => provider.provider_id)),
  };
  state.localStatusRequest = request;
  try {
    await Promise.all([...request.providerIds].map(async (providerId) => {
      try {
        const provider = await api(`/admin/api/providers/${providerId}/local-status`);
        if (state.localStatusRequest !== request || !request.providerIds.has(providerId)) return;
        if (provider.status === "missing_url") return;
        const diagnostics = [];
        if (provider.probe_path) diagnostics.push(`GET ${provider.probe_path}`);
        if (typeof provider.latency_ms === "number" && Number.isFinite(provider.latency_ms)) {
          diagnostics.push(`${provider.latency_ms} ms`);
        }
        const suffix = diagnostics.length ? ` (${diagnostics.join(", ")})` : "";
        if (provider.status === "reachable") {
          updateProviderCheckResult(providerId, "ok", `Reachable: ${provider.base_url}${suffix}`, "availability");
          return;
        }
        const detail = provider.message
          ? provider.message
          : provider.status_code
            ? `${provider.base_url} returned HTTP ${provider.status_code}`
            : "The local provider did not respond.";
        updateProviderCheckResult(providerId, "error", `Unavailable: ${detail}${suffix}`, "availability");
      } catch {
        if (state.localStatusRequest !== request || !request.providerIds.has(providerId)) return;
        updateProviderCheckResult(providerId, "error", "Availability check failed. Use Test to retry.", "availability");
      }
    }));
  } finally {
    if (state.localStatusRequest === request) state.localStatusRequest = null;
  }
}

async function testProvider(providerId, button) {
  const config = state.config;
  state.localStatusRequest?.providerIds.delete(providerId);
  const original = button.textContent;
  button.dataset.operationBusy = "true";
  button.disabled = true;
  button.textContent = "Checking...";
  updateProviderCheckResult(providerId, "checking", "Checking...");
  try {
    const result = await api(`/admin/api/providers/${providerId}/test`, {
      method: "POST",
      body: "{}",
    });
    if (config !== state.config) return;
    if (result.ok) {
      updateProviderCheckResult(
        providerId,
        "ok",
        modelCountMessage(result.models.length),
      );
      void hydrateModelOptions();
    } else {
      updateProviderCheckResult(
        providerId,
        "error",
        `Unavailable: ${result.message || "Provider check failed."}`,
      );
    }
  } catch {
    if (config !== state.config) return;
    updateProviderCheckResult(
      providerId,
      "error",
      "Provider check could not be completed.",
    );
  } finally {
    delete button.dataset.operationBusy;
    button.disabled = false;
    button.textContent = original;
    if (config === state.config) renderProviderDialogActions(connectedAccountDescriptor(providerId));
    void refreshStartup();
    renderStartup();
  }
}

async function hydrateModelOptions() {
  try {
    await loadModelOptions();
  } catch {
    // Model fields remain editable when optional catalog hydration is unavailable.
  }
}

async function loadModelOptions(refresh = false) {
  const request = ++state.modelOptionsRequest;
  const config = state.config;
  const result = await api("/admin/api/models" + (refresh ? "/refresh" : ""), {
    method: refresh ? "POST" : "GET",
  });
  if (request === state.modelOptionsRequest && config === state.config) { state.modelLabels = new Map(Object.entries(result.model_labels || {})); setModelOptions(result.models); }
  return result;
}

async function refreshModelOptions(button) {
  const original = button.textContent;
  button.dataset.operationBusy = "true";
  button.disabled = true;
  button.textContent = "Refreshing";
  try {
    const result = await loadModelOptions(true);
    const failedProviders = result.failed_providers || [];
    if (failedProviders.length) {
      const labels = failedProviders.map(providerDisplayName).join(", ");
      showMessage(
        `${state.modelOptions.length} models available; could not refresh ${labels}`,
        "warn",
      );
    } else {
      showMessage(`${state.modelOptions.length} models available`, "ok");
    }
  } catch (error) {
    showMessage(`Could not refresh models: ${error.message}`, "error");
  } finally {
    delete button.dataset.operationBusy;
    button.disabled = false;
    button.textContent = original;
    void refreshStartup();
    renderStartup();
  }
}

function providerDisplayName(providerId) {
  const provider = state.config?.provider_status?.find(
    (candidate) => candidate.provider_id === providerId,
  );
  return provider?.display_name || providerId;
}

function setModelOptions(models) {
  state.modelOptions = Array.from(
    new Set(models.filter((model) => typeof model === "string" && model.trim())),
  );
  state.modelComboboxes.forEach((combobox) => {
    if (combobox.isOpen) combobox.render(combobox.query);
  });
}

function showMessage(message, kind = "") {
  const area = byId("messageArea");
  area.textContent = message;
  area.className = `message-area ${kind}`.trim();
  if (byId("providerDialog").open) {
    byId("providerMessage").textContent = message;
    byId("providerMessage").className = area.className;
  }
}

byId("applyButton").addEventListener("click", () => apply());
byId("saveProvider").addEventListener("click", () => apply(state.providerId));
byId("closeProviderDialog").addEventListener("click", () => byId("providerDialog").close());
byId("cancelProviderDialog").addEventListener("click", () => byId("providerDialog").close());
byId("providerDialog").addEventListener("cancel", (event) => {
  if (state.applying) event.preventDefault();
});
byId("providerDialog").addEventListener("click", (event) => {
  if (event.target !== event.currentTarget || state.applying) return;
  const rect = event.currentTarget.getBoundingClientRect();
  if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) event.currentTarget.close();
});
byId("providerDialog").addEventListener("close", () => {
  if (byId("providerDialog").open) return;
  const providerId = state.providerId;
  const wasCustom = !!state.customProvider;
  state.customProvider = null;
  state.providerId = null;
  byId("providerFields").replaceChildren();
  updateDirtyState();
  document.querySelector(`[data-provider="${providerId}"] [data-provider-settings]`)?.focus({ preventScroll: true });
});
document.addEventListener("pointerdown", (event) => {
  state.modelComboboxes.forEach((combobox) => {
    if (combobox.isOpen && !combobox.element.contains(event.target)) combobox.close();
  });
});

window.addEventListener("popstate", () => {
  const viewId = viewFromLocation();
  setActiveView(viewId, { scroll: false });
});

function integrationMessage(id, message, error = false) {
  const element = byId(id);
  element.textContent = message;
  element.hidden = !message;
  element.classList.toggle("error", error);
}

function integrationUpdating(integration, id) {
  return integration.update?.state === "starting" ||
    state.startup?.startup?.integrations?.[id]?.state === "starting";
}

function beginIntegrationCheck(integration) {
  if (integration.busy && (!integration.checkRequest || integration.checkRequest.config === state.config)) return null;
  const request = { config: state.config };
  integration.checkRequest = request;
  integration.busy = true;
  return request;
}

function currentIntegrationCheck(integration, request) {
  return integration.checkRequest === request && request.config === state.config;
}

function finishIntegrationCheck(integration, request, render) {
  if (integration.checkRequest !== request) return;
  integration.checkRequest = null;
  integration.busy = false;
  render();
  if (request.config === state.config && integration.update?.state === "starting") void refreshStartup();
}

function refreshIntegrationUpdates(previous, current) {
  if (state.activeView !== "integrations") return;
  for (const [id, integration, refresh, messageId, message] of [
    ["antigravity", antigravity, refreshAntigravity, "antigravityMessage", "Model list updated. Reopen Antigravity to see it."],
  ]) {
    const phase = current?.[id]?.state;
    // Successful actions clear update metadata, not the last observed state.
    const observedPhase = integration.update?.state ?? previous?.[id]?.state;
    // Polling can miss a short update. Reconcile state independently of notices.
    if (phase && phase !== "starting" && (
      previous?.[id]?.state === "starting" || observedPhase !== phase
    )) {
      if (integration.busy) state.startupAgain = true;
      else void refresh(false, { background: true });
    }
    if (previous?.[id]?.state === "starting" && phase === "ready" && current[id].changed === true) {
      integrationMessage(messageId, message);
    }
  }
}

const antigravityDialog = byId("antigravityDialog");
const antigravity = { connected: null, busy: false, paths: null, models: [], update: null };
const antigravityPath = "/admin/api/integrations/antigravity";

function renderAntigravity() {
  const { connected, paths, models } = antigravity;
  const busy = antigravity.busy || integrationUpdating(antigravity, "antigravity");
  const action = connected ? "Disconnect" : "Connect";
  const open = byId("openAntigravity");
  open.textContent = busy ? "Loading…" : connected === null ? "Retry" : action;
  open.disabled = busy;
  open.setAttribute("aria-busy", String(busy));
  open.className = connected && !busy ? "danger-button" : "primary-button";
  const confirm = byId("confirmAntigravity");
  confirm.textContent = busy ? "Saving…" : action;
  confirm.disabled = busy || connected === null;
  confirm.className = connected ? "danger-button" : "primary-button";
  const status = byId("antigravityStatus");
  status.textContent = connected === null ? "Checking" : connected ? "Connected" : "Not connected";
  status.className = connected ? "status-pill ok" : "status-pill";
  byId("antigravityDescription").textContent = connected
    ? "Put Antigravity's earlier gateway and model settings back. Its built-in models return after you restart it."
    : "While connected, Antigravity shows these models instead of its built-in ones. Your current settings are kept and come back when you disconnect.";
  const files = byId("antigravityFiles");
  files.replaceChildren();
  if (paths) {
    const item = document.createElement("li");
    const code = document.createElement("code");
    code.textContent = paths.antigravity_config;
    item.append(code);
    files.append(item);
  }
  byId("antigravityModelsHeading").textContent = connected
    ? "Models in Antigravity"
    : "Models Antigravity will show";
  byId("antigravityModels").replaceChildren(...models.map((name) => {
    const item = document.createElement("li");
    const split = name.indexOf(": ");
    if (split > 0) {
      const slot = document.createElement("b");
      slot.textContent = name.slice(0, split);
      item.append(slot, name.slice(split + 2));
    } else {
      item.textContent = name;
    }
    return item;
  }));
  renderHome();
}

async function refreshAntigravity(retry = false, { background = false } = {}) {
  if (!background) integrationMessage("antigravityMessage", "");
  const request = beginIntegrationCheck(antigravity);
  if (!request) return;
  renderAntigravity();
  try {
    if (retry) await api(`${antigravityPath}/refresh`, { method: "POST" });
    const result = await api(antigravityPath);
    if (!currentIntegrationCheck(antigravity, request)) return;
    antigravity.connected = result.connected;
    antigravity.paths = result.paths;
    antigravity.models = result.models || [];
    antigravity.app = result.app;
    antigravity.update = result.update;
    if (result.update?.state === "failed") integrationMessage("antigravityMessage", result.update.message, true);
    else if (byId("antigravityMessage").classList.contains("error")) integrationMessage("antigravityMessage", "");
  } catch (error) {
    if (!currentIntegrationCheck(antigravity, request)) return;
    antigravity.connected = null;
    antigravity.update = null;
    integrationMessage("antigravityMessage", error.message, true);
  } finally {
    finishIntegrationCheck(antigravity, request, renderAntigravity);
  }
}

byId("openAntigravity").addEventListener("click", () => {
  if (antigravity.connected === null) {
    refreshAntigravity(antigravity.update?.state === "failed");
    return;
  }
  integrationMessage("antigravityDialogMessage", "");
  antigravityDialog.showModal();
});
byId("confirmAntigravity").addEventListener("click", async () => {
  if (byId("confirmAntigravity").disabled) return;
  const disconnect = antigravity.connected;
  antigravity.busy = true;
  renderAntigravity();
  integrationMessage("antigravityDialogMessage", "");
  integrationMessage("antigravityMessage", "");
  try {
    const result = await api(`${antigravityPath}/${disconnect ? "disconnect" : "connect"}`, { method: "POST" });
    antigravity.connected = result.connected;
    antigravity.models = result.models || [];
    antigravity.update = null;
    antigravityDialog.close();
    integrationMessage("antigravityMessage", disconnect
      ? "Settings restored. Quit and reopen Antigravity to finish."
      : "Connected. Quit and reopen Antigravity, then pick a model.");
  } catch (error) {
    integrationMessage("antigravityDialogMessage", error.message, true);
    integrationMessage("antigravityMessage", error.message, true);
  } finally {
    antigravity.busy = false;
    renderAntigravity();
  }
});
byId("closeAntigravity").addEventListener("click", () => antigravityDialog.close());
antigravityDialog.addEventListener("click", (event) => {
  if (event.target !== antigravityDialog) return;
  const bounds = antigravityDialog.getBoundingClientRect();
  if (event.clientX < bounds.left || event.clientX > bounds.right || event.clientY < bounds.top || event.clientY > bounds.bottom) {
    antigravityDialog.close();
  }
});

// Keep footer clearance exact when messages wrap or a view hides the bar.
new ResizeObserver(([entry]) => {
  document.documentElement.style.setProperty(
    "--action-bar-height",
    `${entry.target.getBoundingClientRect().height}px`,
  );
}).observe(document.querySelector(".action-bar"), { box: "border-box" });

// ---- Home ----

function savedSlots() {
  return SLOT_ROUTES.map(([name, modelKey, effortKey]) => {
    const value = state.fields.get(modelKey)?.value || "";
    const backups = modelKey === "MODEL" ? "MODEL_FALLBACKS" : modelKey.replace(/^MODEL_/, "MODEL_FALLBACKS_");
    const effort = state.fields.get(effortKey);
    const choice = effort?.options?.find((entry) => (entry.value ?? entry) === effort.value);
    return {
      name,
      modelKey,
      model: value === NULL_VALUE || value === "None" ? "" : value,
      effort: choice?.label ?? effort?.value ?? "",
      backups: fallbackCount(state.fields.get(backups)?.value),
    };
  });
}

function openSlot(modelKey) {
  navigateToView("model_config");
  document.querySelectorAll(".model-route-row.targeted").forEach((row) => row.classList.remove("targeted"));
  const row = document.querySelector(`[data-slot-row="${modelKey}"]`);
  if (!row) return;
  row.classList.add("targeted");
  row.scrollIntoView({ block: "center" });
  row.querySelector("input")?.focus({ preventScroll: true });
}

function renderHome() {
  if (!state.config) return;
  const slots = savedSlots();
  const connected = antigravity.connected === true;
  renderOrbit(slots.filter((slot) => !["Default", "Vision"].includes(slot.name)), connected);
  renderFreeModels();
  renderSource();

  const ready = state.config.provider_status.filter((provider) => provider.kind === "connected_account"
    ? state.authStatuses.get(provider.provider_id)?.connected
    : provider.kind !== "local" && provider.status === "configured").length;
  const mapped = slots.filter((slot) => slot.model && !["Default", "Vision"].includes(slot.name)).length;
  const steps = [
    ["Providers", ready > 0,
      ready ? `${ready} ready to use.` : "Add at least one key so GravityRoute has models to offer.",
      ready ? "Manage keys" : "Add a key", "providers"],
    ["Models", mapped > 0,
      mapped === 8 ? "All 8 slots are mapped." : mapped ? `${mapped} of 8 slots mapped. The others stay out of Antigravity's list.` : "Only the Default model is set. Map a few slots to get a choice in Antigravity.",
      "Choose models", "model_config"],
    ["Antigravity", connected,
      connected ? "Connected. Keep GravityRoute running while you work." : antigravity.connected === null ? "Checking the connection." : "Not connected yet, so Antigravity still uses its own models.",
      connected ? "View connection" : "Connect", "integrations"],
  ];
  byId("homeSteps").replaceChildren(...steps.map(([title, done, text, action, view]) => {
    const item = document.createElement("li");
    item.className = `home-step${done ? " done" : ""}`;
    const mark = document.createElement("span");
    mark.className = "home-step-mark";
    mark.setAttribute("role", "img");
    mark.setAttribute("aria-label", done ? "Done" : "To do");
    const heading = document.createElement("h3");
    heading.textContent = title;
    const note = document.createElement("p");
    note.textContent = text;
    const button = document.createElement("button");
    button.type = "button";
    button.className = done ? "secondary-button" : "primary-button";
    button.textContent = action;
    button.setAttribute("aria-label", `${action}: ${title}`);
    button.addEventListener("click", () => navigateToView(view));
    item.append(mark, heading, note, button);
    return item;
  }));

  byId("homeRoutes").replaceChildren(...slots.map((slot) => {
    const row = document.createElement("tr");
    const name = document.createElement("th");
    name.scope = "row";
    name.textContent = slot.name;
    const model = document.createElement("td");
    if (slot.model) {
      const [provider, ...rest] = slot.model.split("/");
      const source = document.createElement("small");
      source.textContent = providerDisplayName(provider);
      model.append(rest.join("/").replace(/^models\//, ""), source);
    } else {
      model.className = "unset";
      model.textContent = slot.name === "Vision" ? "Images go to the model you picked" : "Not mapped";
    }
    const effort = document.createElement("td");
    effort.textContent = slot.model ? slot.effort : "";
    const backups = document.createElement("td");
    backups.textContent = !slot.model ? "" : slot.backups ? String(slot.backups) : slot.name === "Default" ? "None" : "Shared";
    row.append(name, model, effort, backups);
    return row;
  }));
}

// ---- Which models Antigravity uses ----

const source = { target: null, busy: false };

function renderSource() {
  const { connected } = antigravity;
  const unknown = connected === null;
  for (const [id, chosen] of [["useGravityRoute", connected === true], ["useBuiltIn", connected === false]]) {
    byId(id).setAttribute("aria-pressed", String(chosen));
    byId(id).disabled = unknown || source.busy;
  }
  byId("sourceNote").textContent = unknown ? "Checking the connection."
    : connected ? "Your slots answer. Google's own models are hidden until you switch back."
    : "Google's models and your Antigravity plan are in use. GravityRoute is standing by.";
}

function askSource(target) {
  if ((antigravity.connected === true) === (target === "gravityroute")) return;
  source.target = target;
  const own = target === "builtin";
  const running = antigravity.app?.running || [];
  const offer = !!antigravity.app?.can_restart && running.length > 0;
  byId("sourceDialogTitle").textContent = own ? "Use Antigravity's own models?" : "Use GravityRoute's models?";
  byId("sourceDialogText").textContent = (own
    ? "GravityRoute disconnects and Antigravity's earlier settings come back. Your keys and slots stay saved here."
    : "Antigravity shows your slots instead of Google's own models.")
    + (offer || !running.length && antigravity.app?.can_restart ? "" : " Quit and reopen Antigravity afterwards.");
  byId("sourceRestartRow").hidden = !offer;
  byId("sourceRestart").checked = offer;
  integrationMessage("sourceDialogMessage", "");
  byId("sourceDialog").showModal();
}

async function switchSource() {
  if (source.busy) return;
  const own = source.target === "builtin";
  const restart = !byId("sourceRestartRow").hidden && byId("sourceRestart").checked;
  source.busy = true;
  byId("confirmSource").disabled = true;
  byId("confirmSource").textContent = restart ? "Restarting…" : "Switching…";
  integrationMessage("sourceDialogMessage", "");
  try {
    const result = await api(`${antigravityPath}/${own ? "disconnect" : "connect"}`, { method: "POST" });
    antigravity.connected = result.connected;
    antigravity.models = result.models || [];
    antigravity.app = result.app;
    antigravity.update = null;
    let message = result.app?.running?.length ? "Saved. Quit and reopen Antigravity to finish." : "Saved. Antigravity uses this the next time you open it.";
    let failed = false;
    if (restart) {
      try {
        await api(`${antigravityPath}/restart`, { method: "POST" });
        message = "Done. Antigravity was restarted.";
      } catch (error) {
        message = error.message;
        failed = true;
      }
    }
    byId("sourceDialog").close();
    integrationMessage("sourceMessage", message, failed);
  } catch (error) {
    integrationMessage("sourceDialogMessage", error.message, true);
  } finally {
    source.busy = false;
    byId("confirmSource").disabled = false;
    byId("confirmSource").textContent = "Switch";
    renderAntigravity();
  }
}

function setupSource() {
  byId("useGravityRoute").addEventListener("click", () => askSource("gravityroute"));
  byId("useBuiltIn").addEventListener("click", () => askSource("builtin"));
  byId("confirmSource").addEventListener("click", switchSource);
  byId("cancelSource").addEventListener("click", () => byId("sourceDialog").close());
  byId("closeSource").addEventListener("click", () => byId("sourceDialog").close());
}

// ---- Free Gemini models ----

const freeModels = { data: null, request: 0 };

async function refreshFreeModels() {
  const request = ++freeModels.request;
  try {
    const data = await api("/admin/api/free-models");
    if (request !== freeModels.request) return;
    freeModels.data = data;
    renderFreeModels();
  } catch {
    // Home stays useful without this list; the next visit tries again.
  }
}

const QUICK_FREE_BACKUP = "gemini/models/gemini-3.5-flash-lite";

// Free models are often busy, so what the slot used before stays right behind.
function draftBackups(modelKey, previous, next) {
  const list = byId(`field-${modelKey.replace(/^MODEL_/, "MODEL_FALLBACKS_")}`);
  const editor = list?.closest(".model-list-editor")?.modelListEditor;
  if (!editor || list.disabled) return;
  const before = previous && previous !== "None" ? previous : state.fields.get("MODEL")?.value;
  const kept = editor.values.filter((entry) => ![before, QUICK_FREE_BACKUP].includes(entry.model));
  const first = [before, QUICK_FREE_BACKUP].filter((ref, index, all) => ref && all.indexOf(ref) === index)
    .map((model) => ({ model, reasoning: "inherit", api_key_number: 1 }));
  editor.values = [...first, ...kept].filter((entry) => entry.model !== next);
  editor.sync();
  editor.renderRows();
  const section = editor.element.closest("details");
  if (section) section.open = true;
}

// Fill the Models form without saving, so the person reviews it first.
function draftModels(values, { withBackups = false } = {}) {
  navigateToView("model_config");
  for (const [key, ref] of Object.entries(values)) {
    const input = byId(`field-${key}`);
    if (!input || input.disabled) continue;
    if (withBackups) draftBackups(key, input.value, ref);
    input.value = ref;
    input.dispatchEvent(new Event("input", { bubbles: true }));
  }
  document.dispatchEvent(new PointerEvent("pointerdown"));
  updateDirtyState();
  const count = Object.keys(changedValues()).length;
  showMessage(count ? "Check the slots, then choose Save changes." : "These slots already use these models.");
}

function renderFreeModels() {
  const { data } = freeModels;
  if (!data || !state.config) return;
  const hasKey = state.config.provider_status.some((provider) => provider.provider_id === "gemini" && provider.status === "configured");
  byId("freeModelsNote").textContent = hasKey
    ? "Your Gemini key is saved. Put any of these in a slot; when a free limit runs out, that slot's backups take over."
    : "One free key from Google AI Studio unlocks all of these. No payment card needed.";
  const actions = [];
  if (hasKey) {
    actions.push(authButton("Fill my slots", () => draftModels(Object.fromEntries(
      data.models.filter((model) => model.available !== false).flatMap((model) => model.slots.map((slot) => [slot, model.ref])),
    ), { withBackups: true })));
  } else {
    const link = document.createElement("a");
    link.className = "secondary-button";
    link.href = "https://aistudio.google.com/apikey";
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.textContent = "Get a free key";
    actions.push(link, authButton("Add Gemini key", () => {
      navigateToView("providers");
      void openProviderDialog("gemini");
    }));
  }
  byId("freeModelsActions").replaceChildren(...actions);
  const slots = SLOT_ROUTES.filter(([name]) => name !== "Vision");
  byId("freeModels").replaceChildren(...data.models.map((model) => {
    const item = document.createElement("li");
    item.className = "free-model";
    const name = document.createElement("strong");
    name.textContent = model.name;
    const id = document.createElement("code");
    id.textContent = model.ref.split("/").pop();
    const purpose = document.createElement("span");
    purpose.textContent = model.good_for;
    item.append(name, id, purpose);
    const used = SLOT_ROUTES.filter(([, key]) => state.fields.get(key)?.value === model.ref).map(([slot]) => slot);
    if (used.length) {
      const status = document.createElement("span");
      status.className = "free-model-used";
      status.textContent = `Used by ${used.join(", ")}`;
      item.append(status);
    }
    const pick = document.createElement("select");
    pick.setAttribute("aria-label", `Use ${model.name} in a slot`);
    const blocked = !hasKey ? "Needs a key" : model.available === false ? "Not on your key" : "";
    pick.disabled = !!blocked;
    pick.append(option("", blocked || "Use in slot"), ...slots.map(([slot, key]) => option(key, slot)));
    pick.addEventListener("change", () => {
      const key = pick.value;
      if (!key) return;
      pick.value = "";
      draftModels({ [key]: model.ref }, { withBackups: key !== "MODEL" });
      document.querySelector(`[data-slot-row="${key}"]`)?.scrollIntoView({ block: "center" });
    });
    item.append(pick);
    return item;
  }));
  const source = byId("freeModelsSource");
  const link = document.createElement("a");
  link.href = data.pricing_url;
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  link.textContent = "Google's pricing page";
  source.replaceChildren(`Checked ${data.checked_on} on `, link, ". Limits are per Google project, and Google may use free prompts to improve its products, so avoid private code.");
}

function renderOrbit(slots, connected) {
  const orbit = byId("homeOrbit");
  const focused = document.activeElement?.dataset?.orbitSlot;
  const core = document.createElement("div");
  core.className = `orbit-core${connected ? " linked" : ""}`;
  const label = document.createElement("strong");
  label.textContent = "Antigravity";
  const status = document.createElement("span");
  status.textContent = connected ? "Connected" : antigravity.connected === null ? "Checking" : "Not connected";
  core.append(label, status);
  const nodes = slots.map((slot, index) => {
    const angle = ((index + 0.5) / slots.length) * 2 * Math.PI - Math.PI / 2;
    const node = document.createElement("button");
    node.type = "button";
    node.className = `orbit-slot${slot.model ? " mapped" : ""}`;
    node.dataset.orbitSlot = slot.modelKey;
    node.style.left = `${50 + 37 * Math.cos(angle)}%`;
    node.style.top = `${48 + 36 * Math.sin(angle)}%`;
    node.textContent = slot.name;
    node.title = slot.model || "Not mapped";
    node.setAttribute("aria-label", `Edit ${slot.name}: ${slot.model || "not mapped"}`);
    node.addEventListener("click", () => openSlot(slot.modelKey));
    return node;
  });
  orbit.innerHTML = '<svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true"><ellipse cx="50" cy="48" rx="37" ry="36"/><ellipse cx="50" cy="48" rx="24" ry="25"/></svg>';
  orbit.append(core, ...nodes);
  if (focused) nodes.find((node) => node.dataset.orbitSlot === focused)?.focus({ preventScroll: true });
}

// ---- Appearance ----

function setupTheme() {
  const buttons = [...document.querySelectorAll("[data-theme-choice]")];
  const show = () => {
    const current = document.documentElement.dataset.theme || "auto";
    buttons.forEach((button) => button.setAttribute("aria-pressed", String(button.dataset.themeChoice === current)));
  };
  buttons.forEach((button) => button.addEventListener("click", () => {
    const choice = button.dataset.themeChoice;
    if (choice === "auto") delete document.documentElement.dataset.theme;
    else document.documentElement.dataset.theme = choice;
    try {
      localStorage.setItem("gr-theme", choice);
    } catch {
      // The choice still applies to this page when storage is blocked.
    }
    show();
  }));
  show();
}

setupProviderSearch();
setupAutoSet();
setupTheme();
setupSource();

load().then(showRestartNotice).catch((error) => {
  showMessage(error.message, "error");
});
