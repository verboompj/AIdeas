(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const token = document.querySelector('meta[name="session-token"]').content;
  const state = {
    status: null, authBusy: false, authVersion: 0,
    subscriptionsLoading: false, scopeLoading: false, scopeVersion: 0,
    sourceId: null, sourceBusy: false, sourceVersion: 0, templateScopes: {},
    regionVersion: 0, regionTimer: null, regionBusy: false, configuredRegion: null,
    configuredSource: "", regionError: "", regionManual: false, overrideRegion: "",
    jobId: null, jobBusy: false, jobVersion: 0, jobTimer: null, run: null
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

  function templateScope() {
    return state.templateScopes[$("template").value] || "resourceGroup";
  }

  function applyConfiguredRegion() {
    const desired = state.regionManual ? state.overrideRegion : state.configuredRegion;
    const offered = Array.from($("region").options).some((option) => option.value === desired);
    $("region").value = desired && offered ? desired : "";
  }

  function regionHint() {
    $("use-configured-region").disabled = state.regionBusy || !state.configuredRegion;
    if (state.regionManual) {
      return `Manual override: ${state.overrideRegion || "choose a region"}.${state.configuredRegion ? ` Configuration: ${state.configuredRegion}.` : ""}${state.regionError ? ` Configuration lookup failed: ${state.regionError}` : ""}`;
    }
    if (state.regionBusy) return "Reading the configured region… You can still choose a manual override.";
    if (state.regionError) return `Could not read the configured region: ${state.regionError} Choose a manual override.`;
    if (!state.configuredRegion) return "Choose a template and parameter file to read the configured region, or select a manual override.";
    const source = state.configuredSource === "parameterFile" ? "parameter file" : "template default (parameter omitted)";
    const unavailable = $("region").options.length > 1 && !$("region").value
      ? " This region is not offered in the selected subscription; choose an override." : "";
    return `From ${source}: ${state.configuredRegion}.${unavailable}`;
  }

  async function detectConfiguredRegion() {
    clearTimeout(state.regionTimer);
    const version = ++state.regionVersion;
    state.configuredRegion = null;
    state.configuredSource = "";
    state.regionError = "";
    state.regionManual = false;
    state.overrideRegion = "";
    $("region").value = "";
    if (!state.sourceId || !$("template").value || !$("location-parameter").value.trim()) {
      state.regionBusy = false;
      updateControls();
      return;
    }
    state.regionBusy = true;
    updateControls();
    try {
      const result = await api("/api/configuration-region", {
        sourceId: state.sourceId, template: $("template").value,
        parametersFile: $("parameters").value || null,
        locationParameter: $("location-parameter").value.trim()
      });
      if (version !== state.regionVersion) return;
      state.configuredRegion = result.region;
      state.configuredSource = result.source;
      applyConfiguredRegion();
    } catch (error) {
      if (version !== state.regionVersion) return;
      state.regionError = error.message;
    } finally {
      if (version === state.regionVersion) {
        state.regionBusy = false;
        updateControls();
      }
    }
  }

  function validationIssue() {
    if (!state.status?.signedIn) return "Run az login in a terminal on this machine, then refresh the connection.";
    if (state.authBusy) return "Wait for the connection check to finish.";
    if (!state.sourceId || !$("template").value) return "Inspect a source and choose a template entrypoint.";
    if (state.sourceBusy) return "Wait for source inspection to finish.";
    if (state.subscriptionsLoading || state.scopeLoading) return "Wait for the Azure scope to load.";
    if (state.regionBusy && !state.regionManual) return "Reading the configured region, or choose a manual override.";
    if (!$("subscription").value) return "Choose a target subscription.";
    if (!["resourceGroup", "subscription"].includes(templateScope())) return "This template's deployment scope is not supported.";
    if (templateScope() === "resourceGroup" && !$("resource-group").value) return "Choose an existing resource group.";
    if (!$("region").value) return "Choose a target region.";
    const regions = regionIds.map((id) => $(id).value).filter(Boolean);
    if (new Set(regions).size !== regions.length) return "Choose distinct target and alternative regions.";
    if (!$("location-parameter").value.trim()) return "Enter the template's location parameter name.";
    if (state.jobBusy) return "Preflight is running. Results update automatically.";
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
    const scopeLocked = !status?.signedIn || authLocked || state.scopeLoading || !$("subscription").value;
    $("resource-group").disabled = scopeLocked || templateScope() !== "resourceGroup" || $("resource-group").options.length < 2;
    $("template-scope").textContent = templateScope() === "subscription"
      ? "Subscription-scoped template: no existing resource group is required. Validation uses az deployment sub validate."
      : "Resource-group-scoped templates require an existing resource group.";
    $("region-origin").textContent = regionHint();
    regionIds.forEach((id) => { $(id).disabled = scopeLocked || $(id).options.length < 2; });
    const issue = validationIssue();
    $("validation-hint").textContent = issue || "Ready. Azure will receive your supplied template and parameters.";
    $("validate").disabled = Boolean(issue);
    $("validate").textContent = state.jobBusy ? "Checking regions…" : "Run region preflight →";
    $("results-panel").setAttribute("aria-busy", String(state.jobBusy));
  }

  function clearScope() {
    state.scopeVersion++;
    state.scopeLoading = false;
    options("resource-group", "Choose a subscription first", []);
    options("region", "Choose a subscription first", []);
    options("alternative-one", "None", []);
    options("alternative-two", "None", []);
    message("scope-error", "");
  }

  function stopJob() {
    clearTimeout(state.jobTimer);
    state.jobVersion++;
    state.jobId = null;
    state.jobBusy = false;
    $("retry-job").hidden = true;
  }

  async function loadSubscriptions() {
    const version = ++state.scopeVersion;
    state.subscriptionsLoading = true;
    options("subscription", "Loading subscriptions…", []);
    message("subscription-error", "");
    updateControls();
    try {
      const data = await api("/api/subscriptions");
      if (version !== state.scopeVersion) return;
      const subscriptions = data.subscriptions || [];
      options("subscription", subscriptions.length ? "Choose a subscription" : "No subscriptions available", subscriptions.map((sub) => [
        sub.id, `${sub.name} · ${sub.id}${sub.state && sub.state !== "Enabled" ? ` (${sub.state})` : ""}`
      ]));
      if (!subscriptions.length) message("subscription-error", "No subscriptions were returned. Confirm this account has Azure access, then refresh the connection.");
    } catch (error) {
      if (version !== state.scopeVersion) return;
      options("subscription", "Could not load subscriptions", []);
      message("subscription-error", error.message);
    } finally {
      if (version === state.scopeVersion) {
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
      clearScope();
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

  async function loadScope() {
    clearScope();
    const subscription = $("subscription").value;
    if (!subscription) { updateControls(); return; }
    const version = state.scopeVersion;
    state.scopeLoading = true;
    options("resource-group", "Loading resource groups…", []);
    options("region", "Loading regions…", []);
    updateControls();
    const query = `?subscription=${encodeURIComponent(subscription)}`;
    const [groups, locations] = await Promise.allSettled([
      api(`/api/resource-groups${query}`), api(`/api/locations${query}`)
    ]);
    if (version !== state.scopeVersion) return;
    const errors = [];
    if (groups.status === "fulfilled") {
      const list = groups.value.resourceGroups || [];
      options("resource-group", list.length ? "Choose an existing resource group" : "No resource groups available", list.map((group) => [group.name, `${group.name} · ${group.location}`]));
      if (!list.length) errors.push("This subscription has no existing resource groups. These are required only for resource-group-scoped templates.");
    } else {
      options("resource-group", "Could not load resource groups", []);
      errors.push(groups.reason.message);
    }
    if (locations.status === "fulfilled") {
      const list = (locations.value.locations || []).map((location) => [location.name, `${location.displayName} (${location.name})`]);
      options("region", list.length ? "Choose a target region" : "No regions available", list);
      options("alternative-one", "None", list);
      options("alternative-two", "None", list);
      applyConfiguredRegion();
      if (!list.length) errors.push("No regions were returned for this subscription.");
    } else {
      options("region", "Could not load regions", []);
      errors.push(locations.reason.message);
    }
    message("scope-error", errors.length ? `${errors.join("\n")} Select the subscription again or refresh the connection to retry.` : "");
    state.scopeLoading = false;
    updateControls();
  }

  function resetSource() {
    state.sourceVersion++;
    state.sourceId = null;
    state.templateScopes = {};
    clearTimeout(state.regionTimer);
    state.regionVersion++;
    state.regionBusy = false;
    state.configuredRegion = null;
    state.configuredSource = "";
    state.regionError = "";
    state.regionManual = false;
    state.overrideRegion = "";
    $("region").value = "";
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
      state.templateScopes = data.templateScopes || {};
      options("template", "Choose a template entrypoint", templates.map((path) => [path, path]));
      if (templates.length === 1) $("template").value = templates[0];
      else if (templates.includes("main.bicep")) $("template").value = "main.bicep";
      options("parameters", "No parameter file", (data.parameterFiles || []).map((path) => [path, path]));
      $("source-status").textContent = `${templates.length} template${templates.length === 1 ? "" : "s"} found in ${label}.`;
      void detectConfiguredRegion();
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

  function renderResults(results) {
    $("results").replaceChildren();
    $("results-empty").hidden = results.length > 0;
    for (const result of results) {
      const kind = ["passed", "blocked"].includes(result.status) ? result.status : "unknown";
      const card = node("article", `region-card ${kind}`);
      const heading = node("div", "card-heading");
      const title = node("div");
      title.append(node("span", "region-role", result.region === state.run?.region ? "Target region" : "Chosen alternative"), node("h3", "", result.region));
      heading.append(title, node("span", `result-badge ${kind}`, kind === "passed" ? "PASS" : kind === "blocked" ? "BLOCKED" : "UNKNOWN"));
      card.append(heading, node("p", "region-summary", result.summary || "No summary was returned."));
      if (kind === "passed") card.append(node("p", "result-disclaimer", "Provider checks passed. Deployment success and live allocation are not guaranteed."));
      const coverage = node("dl", "coverage");
      for (const [label, value] of [
        ["Provider checks", result.coverage?.providerValidation || "Not reported"],
        ["Live capacity", result.coverage?.liveCapacity || "Not guaranteed"]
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
        details.append(node("summary", "", "View validation details"), pre);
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
      message("job-error", job.status === "failed" ? job.error || "Validation failed. Review the inputs and try again." : "");
      $("retry-job").hidden = true;
      if (job.status === "running") {
        $("job-status").textContent = `Checking ${state.run.regions.length} region(s). You can leave this page open for updates.`;
        state.jobTimer = setTimeout(() => { void pollJob(version); }, 1800);
      } else {
        state.jobBusy = false;
        $("job-status").textContent = job.status === "completed" ? "Preflight complete. Results apply to the scope below, not any subsequent input changes." : "Preflight failed.";
        if (job.status !== "completed" && job.status !== "failed") message("job-error", "The server returned an unrecognized job status. Run a new preflight.");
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

  async function validate() {
    if (validationIssue()) return;
    stopJob();
    const version = state.jobVersion;
    state.jobBusy = true;
    const payload = {
      sourceId: state.sourceId, template: $("template").value,
      parametersFile: $("parameters").value || null,
      subscription: $("subscription").value,
      resourceGroup: templateScope() === "resourceGroup" ? $("resource-group").value : null,
      region: $("region").value,
      alternatives: [$("alternative-one").value, $("alternative-two").value].filter(Boolean),
      locationParameter: $("location-parameter").value.trim(),
      validationLevel: $("validation-level").value
    };
    state.run = { ...payload, regions: [payload.region, ...payload.alternatives] };
    $("results").replaceChildren();
    $("results-empty").hidden = true;
    const scope = node("p", "hint", `Scope: ${payload.subscription}${payload.resourceGroup ? ` / ${payload.resourceGroup}` : " (subscription)"} · ${payload.template} · parameters: ${payload.parametersFile || "none"} · location parameter: ${payload.locationParameter} · ${payload.validationLevel} · regions: ${state.run.regions.join(", ")}`);
    scope.id = "run-scope";
    $("run-scope")?.remove();
    $("results").before(scope);
    message("job-error", "");
    $("job-status").textContent = "Starting provider validation…";
    updateControls();
    try {
      const job = await api("/api/validate", payload);
      if (version !== state.jobVersion) return;
      if (!job.jobId) throw new Error("The server did not return a job ID. Retry the preflight.");
      state.jobId = job.jobId;
      await pollJob(version);
    } catch (error) {
      if (version !== state.jobVersion) return;
      state.jobBusy = false;
      message("job-error", error.message);
      $("job-status").textContent = "Could not start preflight. Review the error and try again.";
      updateControls();
    }
  }

  $("refresh-status").addEventListener("click", () => {
    // Explicit refresh also retries subscription loading after a transient failure.
    state.status = null;
    void checkStatus();
  });
  $("subscription").addEventListener("change", () => { void loadScope(); });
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
  ["template", "parameters"].forEach((id) => $(id).addEventListener("change", () => { void detectConfiguredRegion(); }));
  ["resource-group", "alternative-one", "alternative-two", "validation-level"].forEach((id) => $(id).addEventListener("change", updateControls));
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
    clearTimeout(state.regionTimer);
    state.regionVersion++;
    state.regionBusy = true;
    updateControls();
    state.regionTimer = setTimeout(() => { void detectConfiguredRegion(); }, 350);
  });
  $("validate").addEventListener("click", () => { void validate(); });
  $("retry-job").addEventListener("click", () => {
    $("retry-job").hidden = true;
    message("job-error", "");
    state.jobBusy = true;
    updateControls();
    void pollJob(state.jobVersion);
  });
  window.addEventListener("pagehide", () => {
    clearTimeout(state.jobTimer);
    clearTimeout(state.regionTimer);
  });
  void checkStatus();
})();
