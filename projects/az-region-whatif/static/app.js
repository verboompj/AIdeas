(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const token = document.querySelector('meta[name="session-token"]').content;
  const state = {
    status: null, authBusy: false, authVersion: 0,
    subscriptionsLoading: false, subscriptionsVersion: 0, locationsLoading: false, locationsVersion: 0,
    sourceId: null, sourceBusy: false, sourceVersion: 0, inventoryReady: false, inventory: null,
    regionVersion: 0, regionTimer: null, regionBusy: false, configuredRegion: null,
    configuredSource: "", regionError: "", regionManual: false, overrideRegion: "",
    jobId: null, jobBusy: false, jobVersion: 0, jobTimer: null, run: null, results: []
  };
  const regionIds = ["region", "alternative-one", "alternative-two"];

  async function api(path, body) {
    const serialized = body === undefined ? undefined : JSON.stringify(body);
    if (serialized && new TextEncoder().encode(serialized).byteLength > 12 * 1024 * 1024) {
      throw new Error("The request exceeds 12 MiB, including JSON encoding. Choose fewer or smaller files, or inspect a local path instead.");
    }
    let response;
    try {
      response = await fetch(path, {
        method: body === undefined ? "GET" : "POST",
        headers: { "X-Session-Token": token, ...(body === undefined ? {} : { "Content-Type": "application/json" }) },
        credentials: "same-origin", cache: "no-store",
        ...(body === undefined ? {} : { body: serialized })
      });
    } catch {
      throw new Error("Cannot reach the local app. Check that the server is running, then retry.");
    }
    let data;
    try {
      data = await response.json();
    } catch {
      throw new Error(`The server returned an unreadable response (HTTP ${response.status}). Refresh the page or retry.`);
    }
    if (!response.ok) throw new Error(typeof data.error === "string" ? data.error : `Request failed (HTTP ${response.status}).`);
    return data;
  }

  function message(id, text) {
    $(id).textContent = text || "";
    $(id).hidden = !text;
  }

  function options(id, placeholder, entries) {
    const select = $(id);
    select.replaceChildren(new Option(placeholder, ""));
    entries.forEach(([value, label]) => select.add(new Option(label, value)));
  }

  function warnings(element, items) {
    element.replaceChildren();
    for (const text of items || []) {
      const item = document.createElement("li");
      item.textContent = text;
      element.append(item);
    }
    element.hidden = !element.childElementCount;
  }

  function applyConfiguredRegion() {
    const desired = state.regionManual ? state.overrideRegion : state.configuredRegion;
    const offered = Array.from($("region").options).some((option) => option.value === desired);
    $("region").value = desired && offered ? desired : "";
  }

  function regionHint() {
    $("use-configured-region").disabled = state.regionBusy || !state.configuredRegion;
    if (state.regionManual) {
      const configuration = state.regionBusy ? " Reading the configured region…"
        : state.regionError ? " Unable to infer a configured region because inventory could not be read."
          : state.configuredRegion ? ` Configuration: ${state.configuredRegion}.`
            : state.inventoryReady ? " Unable to infer a configured region from these inputs." : "";
      return `Manual override: ${state.overrideRegion || "choose a region"}.${configuration}`;
    }
    if (state.regionBusy) return "Reading the configured region… You can still choose a manual override.";
    if (state.regionError) return "Unable to infer a configured region because inventory could not be read. Choose a target region manually; see the inventory error.";
    if (state.inventoryReady && !state.configuredRegion) return "Unable to infer a configured region from these inputs. Choose a target region manually; this does not invalidate source inspection.";
    if (!state.configuredRegion) return "Choose a template and parameter file to read the configured region, or select a manual override.";
    const source = state.configuredSource === "parameterFile" ? "parameter file" : "template default";
    const unavailable = $("region").options.length > 1 && !$("region").value
      ? " This region is not offered in the selected subscription; choose an override." : "";
    return `From ${source}: ${state.configuredRegion}.${unavailable}`;
  }

  function clearInventory(resetManual = false) {
    clearTimeout(state.regionTimer);
    state.regionVersion++;
    state.regionBusy = false;
    state.inventoryReady = false;
    state.inventory = null;
    state.configuredRegion = null;
    state.configuredSource = "";
    state.regionError = "";
    if (resetManual) {
      state.regionManual = false;
      state.overrideRegion = "";
    }
    applyConfiguredRegion();
    $("inventory-services").replaceChildren();
    $("inventory-table-container").hidden = true;
    $("inventory-status").textContent = "Choose a template to list its services, SKUs, sizes and configured locations.";
    message("inventory-error", "");
    warnings($("inventory-warnings"), []);
  }

  function renderInventory(inventory) {
    state.inventory = inventory;
    const services = inventory.services || [];
    const body = $("inventory-services");
    body.replaceChildren();
    for (const service of services) {
      const row = node("tr");
      for (const key of ["service", "sku", "size", "location", "source"]) {
        const cell = node(key === "service" ? "th" : "td", "", key === "sku" ? skuLabel(service) : inventoryValue(service[key]));
        if (key === "service") cell.scope = "row";
        row.append(cell);
      }
      body.append(row);
      if (service.notes?.length) {
        const notesRow = node("tr", "inventory-notes");
        const cell = node("td");
        cell.colSpan = 5;
        const list = node("ul");
        warnings(list, service.notes);
        cell.append(list);
        notesRow.append(cell);
        body.append(notesRow);
      }
    }
    $("inventory-table-container").hidden = !services.length;
    $("inventory-status").textContent = services.length
      ? `${services.length} service${services.length === 1 ? "" : "s"} found. Values below are configured locations, not the comparison target. Missing or unresolved values remain unknown.`
      : "No services could be inventoried from these inputs. Availability remains unknown; review any notes or select another entrypoint.";
    warnings($("inventory-warnings"), inventory.warnings);
  }

  async function loadInventory() {
    clearInventory();
    const version = state.regionVersion;
    if (!state.sourceId || !$("template").value) {
      updateControls();
      return;
    }
    state.regionBusy = true;
    $("inventory-status").textContent = "Reading service, SKU, size and location inputs without executing source…";
    updateControls();
    try {
      const result = await api("/api/inventory", {
        sourceId: state.sourceId, template: $("template").value,
        parametersFile: $("parameters").value || null,
        locationParameter: $("location-parameter").value.trim() || "location"
      });
      if (version !== state.regionVersion) return;
      state.inventoryReady = true;
      state.configuredRegion = result.region || null;
      state.configuredSource = result.regionSource;
      renderInventory(result);
      applyConfiguredRegion();
    } catch (error) {
      if (version !== state.regionVersion) return;
      state.regionError = error.message;
      message("inventory-error", error.message);
      $("inventory-status").textContent = "Inventory could not be read. Choose a target region manually to try catalogue checks, or adjust the source and retry.";
    } finally {
      if (version === state.regionVersion) {
        state.regionBusy = false;
        updateControls();
      }
    }
  }

  function checkIssue() {
    if (!state.status?.signedIn) return "Run az login in a terminal on this machine, then refresh the connection.";
    if (state.authBusy) return "Wait for the connection check to finish.";
    if (!state.sourceId || !$("template").value) return "Inspect a source and choose a template entrypoint.";
    if (state.sourceBusy) return "Wait for source inspection to finish.";
    if (state.subscriptionsLoading || state.locationsLoading) return "Wait for Azure subscriptions and regions to load.";
    if (state.regionBusy && !state.regionManual) return "Reading the configured region, or choose a manual override.";
    if (!$("subscription").value) return "Choose a target subscription.";
    if (!$("region").value) return "Choose a target region.";
    const regions = regionIds.map((id) => $(id).value).filter(Boolean);
    if (new Set(regions).size !== regions.length) return "Choose distinct target and alternative regions.";
    if (state.jobBusy) return "Catalogue checks are running. Results update automatically.";
    return "";
  }

  function updateControls() {
    const status = state.status;
    const authLocked = state.authBusy;
    $("refresh-status").disabled = state.authBusy;
    $("subscription").disabled = !status?.signedIn || authLocked || state.subscriptionsLoading;
    $("inspect-path").disabled = state.sourceBusy || !$("source-path").value.trim();
    $("upload-files").disabled = state.sourceBusy;
    $("upload-folder").disabled = state.sourceBusy;
    $("template").disabled = !state.sourceId || state.sourceBusy;
    $("parameters").disabled = !state.sourceId || state.sourceBusy;
    const locationsLocked = !status?.signedIn || authLocked || state.subscriptionsLoading || state.locationsLoading || !$("subscription").value;
    $("region-origin").textContent = regionHint();
    $("inventory-panel").setAttribute("aria-busy", String(state.regionBusy));
    regionIds.forEach((id) => { $(id).disabled = locationsLocked || $(id).options.length < 2; });
    const issue = checkIssue();
    $("check-hint").textContent = issue || "Ready. Only service/SKU and region identifiers are queried; source files stay local.";
    $("check-regions").disabled = Boolean(issue);
    $("check-regions").textContent = state.jobBusy ? "Checking support and quota…" : "Check support + available quota →";
    $("results-panel").setAttribute("aria-busy", String(state.jobBusy));
    renderDashboard();
  }

  function clearLocations() {
    state.locationsVersion++;
    state.locationsLoading = false;
    options("region", "Choose a subscription first", []);
    options("alternative-one", "None", []);
    options("alternative-two", "None", []);
    message("locations-error", "");
  }

  function stopJob() {
    clearTimeout(state.jobTimer);
    state.jobVersion++;
    state.jobId = null;
    state.jobBusy = false;
    $("retry-job").hidden = true;
  }

  async function loadSubscriptions() {
    const version = ++state.subscriptionsVersion;
    state.subscriptionsLoading = true;
    options("subscription", "Loading subscriptions…", []);
    message("subscription-error", "");
    updateControls();
    try {
      const data = await api("/api/subscriptions");
      if (version !== state.subscriptionsVersion) return;
      const subscriptions = data.subscriptions || [];
      options("subscription", subscriptions.length ? "Choose a subscription" : "No subscriptions available", subscriptions.map((sub) => [
        sub.id, `${sub.name} · ${sub.id}${sub.state && sub.state !== "Enabled" ? ` (${sub.state})` : ""}`
      ]));
      if (!subscriptions.length) message("subscription-error", "No subscriptions were returned. Confirm this account has Azure access, then refresh the connection.");
    } catch (error) {
      if (version !== state.subscriptionsVersion) return;
      options("subscription", "Could not load subscriptions", []);
      message("subscription-error", error.message);
    } finally {
      if (version === state.subscriptionsVersion) {
        state.subscriptionsLoading = false;
        updateControls();
      }
    }
  }

  function renderStatus(status) {
    const previous = state.status;
    state.status = status;
    const identityChanged = previous?.signedIn !== status.signedIn || previous?.account?.id !== status.account?.id;
    $("auth-badge").textContent = status.signedIn ? "Cached sign-in found" : "No cached sign-in";
    $("auth-badge").classList.toggle("connected", Boolean(status.signedIn));
    $("account-status").textContent = !status.cliAvailable
      ? "Azure CLI was not found. Install Azure CLI on this computer, then refresh the connection."
      : status.signedIn
        ? `Cached CLI account: ${status.account?.user?.name || status.account?.name || "Azure account"}. Session validity and access are checked by Azure requests.`
        : "No cached Azure CLI account found. Run az login in a terminal on this machine, then choose Refresh connection.";
    if (!status.cliAvailable) $("auth-badge").textContent = "CLI unavailable";
    message("auth-error", "");
    if (identityChanged) {
      if (state.jobBusy || state.jobId) {
        stopJob();
        $("job-status").textContent = "Connection changed. Run a new preflight for the current account.";
      }
      clearLocations();
      state.subscriptionsVersion++;
      state.subscriptionsLoading = false;
      options("subscription", "Run az login, then refresh connection", []);
      if (status.signedIn) void loadSubscriptions();
    }
    updateControls();
  }

  async function checkStatus() {
    const version = ++state.authVersion;
    state.authBusy = true;
    updateControls();
    try {
      const status = await api("/api/status");
      if (version !== state.authVersion) return;
      renderStatus(status);
    } catch (error) {
      if (version === state.authVersion) {
        message("auth-error", error.message);
        $("account-status").textContent = "Connection check failed. Use Refresh connection to retry.";
        $("auth-badge").textContent = "Check failed";
        $("auth-badge").classList.toggle("connected", false);
      }
    } finally {
      if (version === state.authVersion) {
        state.authBusy = false;
        updateControls();
      }
    }
  }

  async function loadLocations() {
    clearLocations();
    const subscription = $("subscription").value;
    if (!subscription) { updateControls(); return; }
    const version = state.locationsVersion;
    state.locationsLoading = true;
    options("region", "Loading regions…", []);
    updateControls();
    const query = `?subscription=${encodeURIComponent(subscription)}`;
    try {
      const data = await api(`/api/locations${query}`);
      if (version !== state.locationsVersion) return;
      const list = (data.locations || []).map((location) => [location.name, `${location.displayName} (${location.name})`]);
      options("region", list.length ? "Choose a target region" : "No regions available", list);
      options("alternative-one", "None", list);
      options("alternative-two", "None", list);
      applyConfiguredRegion();
      if (!list.length) message("locations-error", "No regions were returned for this subscription. Select another subscription or refresh the connection.");
    } catch (error) {
      if (version !== state.locationsVersion) return;
      options("region", "Could not load regions", []);
      message("locations-error", `${error.message} Select the subscription again or refresh the connection to retry.`);
    } finally {
      if (version === state.locationsVersion) {
        state.locationsLoading = false;
        updateControls();
      }
    }
  }

  function resetSource() {
    state.sourceVersion++;
    state.sourceId = null;
    clearInventory(true);
    options("template", "Inspect a source first", []);
    options("parameters", "No parameter file", []);
    warnings($("source-warnings"), []);
    message("source-error", "");
    updateControls();
  }

  async function inspect(makePayload, label) {
    resetSource();
    const version = state.sourceVersion;
    state.sourceBusy = true;
    $("source-status").textContent = `Inspecting ${label}…`;
    updateControls();
    try {
      const { payload, skipped = 0 } = await makePayload();
      if (version !== state.sourceVersion) return;
      const data = await api("/api/inspect", payload);
      if (version !== state.sourceVersion) return;
      const templates = data.templates || [];
      warnings($("source-warnings"), [...(data.warnings || []), ...(skipped ? [`Skipped ${skipped} file(s) other than .bicep, .bicepparam and .json. Terraform is not supported.`] : [])]);
      if (!data.sourceId || !templates.length) throw new Error("No supported template entrypoints were found. Choose a Bicep or ARM JSON source.");
      state.sourceId = data.sourceId;
      options("template", "Choose a template entrypoint", templates.map((path) => [path, path]));
      if (templates.length === 1) $("template").value = templates[0];
      else if (templates.includes("main.bicep")) $("template").value = "main.bicep";
      options("parameters", "No parameter file", (data.parameterFiles || []).map((path) => [path, path]));
      $("source-status").textContent = `${templates.length} template${templates.length === 1 ? "" : "s"} found in ${label}.`;
      void loadInventory();
    } catch (error) {
      if (version !== state.sourceVersion) return;
      message("source-error", error.message);
      $("source-status").textContent = "Source inspection failed. Adjust the source and retry.";
    } finally {
      if (version === state.sourceVersion) {
        state.sourceBusy = false;
        updateControls();
      }
    }
  }

  function upload(event) {
    const selected = Array.from(event.target.files || []);
    event.target.value = "";
    if (!selected.length) return;
    void inspect(async () => {
      const supported = selected.filter((file) => /\.(bicep|bicepparam|json)$/i.test(file.name));
      if (!supported.length) throw new Error("Select .bicep, .bicepparam or .json files, including a template entry point. Terraform is not supported.");
      if (supported.length > 500) throw new Error("Uploads support at most 500 matching files. Choose a smaller folder or inspect a local path instead.");
      if (supported.reduce((total, file) => total + file.size, 0) > 12 * 1024 * 1024) {
        throw new Error("The selected source files exceed the 12 MiB request limit. Choose fewer files or inspect a local path instead.");
      }
      const files = [];
      for (const file of supported) {
        let content;
        try {
          content = new TextDecoder("utf-8", { fatal: true }).decode(await file.arrayBuffer());
        } catch {
          throw new Error(`Could not read ${file.name} as UTF-8. Choose a UTF-8 Bicep or JSON source.`);
        }
        files.push({ path: file.webkitRelativePath || file.name, content });
      }
      return { payload: { files }, skipped: selected.length - supported.length };
    }, selected.length === 1 ? selected[0].name : `${selected.length} selected files`);
  }

  function node(tag, className, text) {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (text !== undefined) element.textContent = text;
    return element;
  }

  function inventoryValue(value) {
    return value === null || value === undefined || value === "" ? "Not specified / unresolved" : String(value);
  }

  function skuLabel(service) {
    const name = inventoryValue(service.sku);
    const sku = service.skuTier ? `${name} (${service.skuTier} tier)` : name;
    return service.platform ? `${sku} · ${service.platform} workers` : sku;
  }

  function statusKind(status) {
    return ["passed", "blocked"].includes(status) ? status : "unknown";
  }

  function statusBadge(status) {
    const kind = statusKind(status);
    return node("span", `result-badge ${kind}`, kind === "passed" ? "PASS" : kind === "blocked" ? "BLOCKED" : "UNKNOWN");
  }

  function serviceKey(service) {
    return JSON.stringify(["service", "sku", "skuTier", "size", "location", "source", "kind", "platform", "zoneRedundant"].map((key) => service[key] ?? null));
  }

  function runMatchesInputs() {
    const run = state.run;
    return Boolean(run && run.sourceId === state.sourceId && run.template === $("template").value
      && run.parametersFile === ($("parameters").value || null)
      && run.subscription === $("subscription").value && run.region === $("region").value
      && run.locationParameter === ($("location-parameter").value.trim() || "location")
      && JSON.stringify(run.alternatives) === JSON.stringify([$("alternative-one").value, $("alternative-two").value].filter(Boolean)));
  }

  function catalogueChecks(service) {
    const checks = node("ul", "catalogue-checks");
    for (const check of service.checks || []) {
      const item = node("li");
      const heading = node("div", "card-heading");
      const label = { service: "Service", sku: "SKU", size: "Size", inventory: "Inventory" }[check.kind] || "Availability";
      heading.append(node("strong", "", label), statusBadge(check.status));
      item.append(heading, node("p", "check-message", check.message || "No explanation was returned."));
      const evidence = check.evidence;
      const text = evidence === null || evidence === undefined || evidence === ""
        ? "Not reported" : typeof evidence === "string" ? evidence : JSON.stringify(evidence);
      item.append(node("p", "check-evidence", `Evidence: ${text}`));
      const documentation = check.documentation;
      if (typeof documentation?.url === "string" && documentation.url.startsWith("https://learn.microsoft.com/")) {
        const source = node("p", "documentation-source");
        const link = node("a", "", "Microsoft Learn source");
        link.href = documentation.url;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        source.append(link, node("span", "", ` · Rule reviewed ${documentation.reviewedAt || "date not reported"}`));
        item.append(source);
      }
      checks.append(item);
    }
    return checks;
  }

  function assessedKind(service) {
    if (!service?.checks?.length) return "unknown";
    const support = statusKind(service.supportStatus ?? service.status);
    if (support === "blocked" || service.quota?.status === "blocked") return "blocked";
    return support;
  }

  function quotaSummary(quota, checked) {
    const section = node("div", `quota-summary ${quota?.status || "unknown"}`);
    const label = quota ? { passed: "Headroom reported", blocked: "Exhausted", unknown: "Not verified" }[quota.status] || "Not verified"
      : checked ? "Not verified" : "Not checked";
    section.append(node("strong", "quota-heading", label === "Not verified" ? "Quota not verified" : `Available quota · ${label}`));
    for (const metric of quota?.metrics || []) {
      const line = node("div", `quota-metric ${statusKind(metric.status)}`);
      const format = (value) => typeof value === "number" && Number.isFinite(value) ? value.toLocaleString() : "Unknown";
      line.append(
        node("span", "quota-available", `${format(metric.available)} ${metric.unit || "(unit unverified)"} available`),
        node("small", "", `${metric.label || metric.name || "Quota counter"} · Used ${format(metric.used)} / Limit ${format(metric.limit)}`)
      );
      section.append(line);
    }
    return section;
  }

  function zonalRemarks(service) {
    const restrictions = (service?.checks || []).flatMap((check) => check.zonalRestrictions || []);
    if (!restrictions.length) return null;
    const section = node("div", "zonal-remark");
    section.append(node("strong", "", "Zonal restriction"));
    const list = node("ul");
    const remarks = new Set(restrictions.map((restriction) => {
      const zones = restriction.zones?.length ? `Zones ${restriction.zones.join(", ")}` : "Affected zones not reported";
      return `${zones} · ${restriction.reasonCode || "Reason not reported"}`;
    }));
    for (const remark of remarks) list.append(node("li", "", remark));
    section.append(list, node("p", "", "Regional support only. Requested-zone placement and zonal capacity are not verified."));
    return section;
  }

  function dashboardCell(service, checked, result, region, currentRun) {
    const kind = assessedKind(checked);
    const support = checked ? statusKind(checked.supportStatus ?? checked.status) : "unknown";
    const zonal = zonalRemarks(checked);
    const passedLabel = zonal ? "Regional support" : checked?.quota?.status === "passed" ? "Support + quota headroom" : "Supported";
    const label = checked ? kind === "passed" ? passedLabel
      : kind === "blocked" ? support === "blocked" ? "Unavailable" : "Quota exhausted" : "Unverified"
      : result ? "Unknown" : state.jobBusy && currentRun ? "Checking" : "Not checked";
    const cell = node("td", `availability-cell ${kind}`);
    const details = node("details", "service-evidence");
    const summary = node("summary");
    const badge = node("span", `service-state ${kind}`, label);
    summary.setAttribute("aria-label", `${region || "Target region"}: ${label}. Show evidence for ${service.service}.`);
    summary.append(badge);
    if (checked?.checks?.some((check) => check.basis === "documentation")) {
      summary.append(node("small", "evidence-basis", "CLI + Microsoft docs"));
    }
    details.append(summary);
    if (checked?.checks?.length) details.append(catalogueChecks(checked));
    else details.append(node("p", "hint", result
      ? "No catalogue evidence was returned for this configuration."
      : "Run an availability check for this selection. No availability has been confirmed yet."));
    if (checked?.quota) {
      const evidence = node("div", "quota-evidence");
      evidence.append(
        node("strong", "", "Quota evidence"),
        node("p", "check-message", checked.quota.message || "Available quota is unverified."),
        node("p", "check-evidence", `Scope: ${checked.quota.scope || "Unverified"}`),
        node("p", "check-evidence", checked.quota.evidence || "No quota query evidence was returned.")
      );
      details.append(evidence);
    }
    const notes = node("ul", "warnings service-notes");
    warnings(notes, (checked || service).notes);
    details.append(notes);
    cell.append(details);
    if (checked) cell.append(node("small", "support-status", `Catalogue: ${{ passed: "Supported", blocked: "Unavailable", unknown: "Unverified" }[support]}`));
    if (zonal) cell.append(zonal);
    cell.append(quotaSummary(checked?.quota, Boolean(checked)));
    return cell;
  }

  function renderDashboard() {
    const currentRun = runMatchesInputs();
    const results = currentRun ? state.results : [];
    const services = [...new Map([
      ...(state.inventory?.services || []), ...results.flatMap((result) => result.details?.services || [])
    ].map((service) => [serviceKey(service), service])).values()];
    const target = $("region").value;
    const regions = [target, ...new Set([$("alternative-one").value, $("alternative-two").value].filter((region) => region && region !== target))];
    const lookups = regions.map((region) => {
      const result = results.find((entry) => entry.region === region);
      return { result, services: new Map((result?.details?.services || []).map((service) => [serviceKey(service), service])) };
    });
    const totals = { passed: 0, blocked: 0, unknown: 0 };
    const header = node("tr");
    for (const label of ["Service / source", "SKU / tier", "Size"]) {
      const cell = node("th", "", label);
      cell.scope = "col";
      header.append(cell);
    }
    regions.forEach((region, index) => {
      const cell = node("th", index === 0 ? "target-column" : "");
      cell.scope = "col";
      cell.append(node("span", "region-role", index === 0 ? "Target region" : "Alternative"), node("span", "dashboard-region", region || "Choose a target"));
      header.append(cell);
    });
    $("dashboard-columns").replaceChildren(header);
    const body = document.createDocumentFragment();
    for (const service of services) {
      const key = serviceKey(service);
      const kind = assessedKind(lookups[0].services.get(key));
      totals[kind]++;
      const row = node("tr");
      const heading = node("th", "dashboard-service");
      heading.scope = "row";
      heading.append(node("span", "", inventoryValue(service.service)), node("small", "service-source", inventoryValue(service.source)));
      const location = node("details", "source-location");
      location.append(node("summary", "", "Source location"), node("p", "hint", `Configured in source: ${inventoryValue(service.location)}. Availability is checked for the region in each column, not this source value.`));
      heading.append(location);
      row.append(heading, node("td", "", skuLabel(service)), node("td", "", inventoryValue(service.size)));
      lookups.forEach((lookup, index) => row.append(dashboardCell(service, lookup.services.get(key), lookup.result, regions[index], currentRun)));
      body.append(row);
    }
    $("dashboard-services").replaceChildren(body);
    $("total-services").textContent = String(services.length);
    for (const kind of ["passed", "blocked", "unknown"]) $("total-" + kind).textContent = String(totals[kind]);
    $("results-empty").hidden = services.length > 0;
    $("dashboard-table-container").hidden = !services.length;
    $("region-evidence").hidden = !results.length;
    if ($("run-context")) $("run-context").hidden = !currentRun;
    $("dashboard-caption").textContent = `One row per discovered service configuration. Totals refer to ${target || "the target region"} only. Expand a status for evidence.`;
    $("dashboard-status").textContent = state.run && !currentRun
      ? "Inputs changed. These selections have not been checked; previous results are not applied. Run a new availability check."
      : results.length ? `${services.length} service configurations. Green = regionally supported (see remarks); orange = support unverified; red = regionally unavailable or quota exhausted.`
        : state.jobBusy && currentRun ? "Checking discovered services and regional available quota. Pending checks remain orange."
          : services.length ? "Services discovered. Orange means not checked yet; choose your regions and run an availability check."
            : "No services discovered yet. Inspect a source below to populate this dashboard.";
    warnings($("dashboard-warnings"), [...new Set([
      ...(state.inventory?.warnings || []), ...results.flatMap((result) => result.warnings || [])
    ])]);
  }

  function renderResults(results) {
    state.results = results;
    $("results").replaceChildren();
    $("results-empty").hidden = results.length > 0;
    for (const result of results) {
      const kind = statusKind(result.status);
      const card = node("article", `region-card ${kind}`);
      const heading = node("div", "card-heading");
      const title = node("div");
      title.append(node("span", "region-role", result.region === state.run?.region ? "Target region" : "Chosen alternative"), node("h3", "", result.region));
      heading.append(title, statusBadge(result.status));
      card.append(heading, node("p", "region-summary", result.summary || "No summary was returned."));
      if (kind === "passed") card.append(node("p", "result-disclaimer", "Green confirms regional support, not zonal placement or quota availability. Review zonal remarks, quota counters and any 'Quota not verified' remark. Requested quantities and live deployment capacity are not established."));
      const coverage = node("dl", "coverage");
      for (const [label, value] of [
        ["Catalogue", result.coverage?.catalogue || "Not reported"],
        ["Available quota", result.coverage?.quota || "Not checked"],
        ["Live capacity", result.coverage?.liveCapacity || "Not checked"]
      ]) {
        const row = node("div");
        row.append(node("dt", "", label), node("dd", "", value));
        coverage.append(row);
      }
      card.append(coverage);
      const list = node("ul", "warnings");
      warnings(list, result.warnings);
      card.append(list);
      const date = result.checkedAt ? new Date(result.checkedAt) : null;
      card.append(node("p", "checked-at", date && !Number.isNaN(date.getTime()) ? `Checked ${date.toLocaleString()}` : "Check time not reported"));
      if (result.details !== null && result.details !== undefined) {
        const details = node("details");
        const pre = node("pre", "", JSON.stringify(result.details, null, 2));
        pre.tabIndex = 0;
        details.append(node("summary", "", "View raw catalogue details"), pre);
        card.append(details);
      }
      $("results").append(card);
    }
  }

  async function pollJob(version) {
    if (version !== state.jobVersion || !state.jobId) return;
    try {
      const job = await api(`/api/jobs/${encodeURIComponent(state.jobId)}`);
      if (version !== state.jobVersion) return;
      renderResults(job.results || []);
      message("job-error", job.status === "failed" ? job.error || "Catalogue checks failed. Review the error and try again." : "");
      $("retry-job").hidden = true;
      if (job.status === "running") {
        $("job-status").textContent = `Checking ${state.run.regions.length} region(s). You can leave this page open for updates.`;
        state.jobTimer = setTimeout(() => { void pollJob(version); }, 1800);
      } else {
        state.jobBusy = false;
        $("job-status").textContent = job.status === "completed" ? "Support and available-quota checks complete. Results are a snapshot; shared quota may change." : "Support/quota checks failed.";
        if (job.status !== "completed" && job.status !== "failed") message("job-error", "The server returned an unrecognized job status. Run a new check.");
      }
    } catch (error) {
      if (version !== state.jobVersion) return;
      state.jobBusy = false;
      message("job-error", error.message);
      $("job-status").textContent = "Result checks paused. The server job may still be running.";
      $("retry-job").hidden = false;
    }
    updateControls();
  }

  async function checkRegions() {
    if (checkIssue()) return;
    stopJob();
    const version = state.jobVersion;
    state.jobBusy = true;
    const payload = {
      sourceId: state.sourceId, template: $("template").value,
      parametersFile: $("parameters").value || null,
      subscription: $("subscription").value,
      region: $("region").value,
      alternatives: [$("alternative-one").value, $("alternative-two").value].filter(Boolean),
      locationParameter: $("location-parameter").value.trim() || "location"
    };
    state.run = { ...payload, regions: [payload.region, ...payload.alternatives] };
    state.results = [];
    $("results").replaceChildren();
    $("results-empty").hidden = true;
    const context = node("p", "hint", `Checked inputs: ${payload.subscription} · ${payload.template} · parameters: ${payload.parametersFile || "none"} · location parameter: ${payload.locationParameter} · regions: ${state.run.regions.join(", ")}`);
    context.id = "run-context";
    $("run-context")?.remove();
    $("results").before(context);
    message("job-error", "");
    $("job-status").textContent = "Starting service support and available-quota checks…";
    updateControls();
    $("results-panel").scrollIntoView({ block: "start" });
    try {
      const job = await api("/api/check", payload);
      if (version !== state.jobVersion) return;
      if (!job.jobId) throw new Error("The server did not return a job ID. Retry the check.");
      state.jobId = job.jobId;
      await pollJob(version);
    } catch (error) {
      if (version !== state.jobVersion) return;
      state.jobBusy = false;
      message("job-error", error.message);
      $("job-status").textContent = "Could not start catalogue checks. Review the error and try again.";
      updateControls();
    }
  }

  $("refresh-status").addEventListener("click", () => {
    // Explicit refresh also retries subscription loading after a transient failure.
    state.status = null;
    void checkStatus();
  });
  $("subscription").addEventListener("change", () => { void loadLocations(); });
  $("source-path").addEventListener("input", () => {
    resetSource();
    state.sourceBusy = false;
    $("source-status").textContent = "Path changed. Inspect it to choose a template.";
    updateControls();
  });
  $("source-path").addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !$("inspect-path").disabled) $("inspect-path").click();
  });
  $("inspect-path").addEventListener("click", () => {
    const path = $("source-path").value.trim();
    if (path) void inspect(async () => ({ payload: { path } }), path);
  });
  $("upload-files").addEventListener("change", upload);
  $("upload-folder").addEventListener("change", upload);
  ["template", "parameters"].forEach((id) => $(id).addEventListener("change", () => { void loadInventory(); }));
  ["alternative-one", "alternative-two"].forEach((id) => $(id).addEventListener("change", updateControls));
  $("region").addEventListener("change", () => {
    state.regionManual = true;
    state.overrideRegion = $("region").value;
    updateControls();
  });
  $("use-configured-region").addEventListener("click", () => {
    state.regionManual = false;
    state.overrideRegion = "";
    applyConfiguredRegion();
    updateControls();
  });
  $("location-parameter").addEventListener("input", () => {
    clearInventory();
    state.regionBusy = Boolean(state.sourceId && $("template").value);
    if (state.regionBusy) $("inventory-status").textContent = "Waiting to read the updated location parameter…";
    updateControls();
    state.regionTimer = setTimeout(() => { void loadInventory(); }, 350);
  });
  $("check-regions").addEventListener("click", () => { void checkRegions(); });
  $("retry-job").addEventListener("click", () => {
    $("retry-job").hidden = true;
    message("job-error", "");
    state.jobBusy = true;
    updateControls();
    void pollJob(state.jobVersion);
  });
  window.addEventListener("pagehide", () => {
    stopJob();
    clearTimeout(state.regionTimer);
    state.regionVersion++;
    state.sourceVersion++;
    state.locationsVersion++;
    state.subscriptionsVersion++;
    state.authVersion++;
  });
  void checkStatus();
})();
