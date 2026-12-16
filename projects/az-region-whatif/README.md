# Azure Region Preflight

A local web interface for checking **services, SKUs, compute sizes and locations**
against Azure availability catalogues and **available quota** in a selected subscription. Compare a
target region with up to two manually selected alternatives.

**This is not deployment validation.** The app does not compile Bicep, restore
modules, validate parameter correctness, require unrelated parameters or call
`az deployment ... validate`. Missing tenant IDs, credentials, SSH keys and
environment variables do not prevent an availability scan.

## Architecture and authentication

The browser is the interface; a local Python backend reads the selected files
and invokes Azure CLI. It reuses your **existing local `az login` session**.
Authentication belongs to the cached CLI profile, not to a particular terminal.
Credentials never enter the web interface.

Run `az login` in your terminal if necessary, then click **Refresh connection**.
Choose the target subscription explicitly. Every subscription-scoped request
specifies that subscription; the app never runs `az login`, `az logout`,
`az account clear` or `az account set`.

If you use `AZURE_CONFIG_DIR`, start the app from a terminal with that variable
set. A cached account does not guarantee usable tokens or access: expiry,
permissions and Conditional Access still apply. Avoid changing CLI identities
while a check is running.

```text
Local repository/file path OR uploaded files
                    |
Select entrypoint and optional parameter file
                    |
Read only availability-related configuration
                    |
Show service / SKU / tier / size / configured location inventory
                    |
Infer target region; allow manual override
                    |
Automatically select checks and discover provider SKU catalogues
                    |
Query subscription-scoped support and quota APIs for each candidate region
                    |
Report individual checks, evidence, blockers and unknowns
```

## Run

Requires Python 3.11+ and Azure CLI on `PATH`. No Python/npm dependencies or Bicep
compiler are needed.

```powershell
Set-Location C:\github\AIdeas\projects\az-region-whatif
python app.py
```

Open `http://127.0.0.1:8765/`. Use `python app.py --port 8766` for another port.
The server binds only to loopback; do not expose it through a proxy or tunnel.
Only one app instance can listen on a given port. Restart the backend after
Python changes; a page refresh alone reloads only the frontend.

1. Refresh the existing Azure CLI connection and select a subscription.
2. Inspect a local repository/folder/file path, or upload files/a directory.
3. Choose an entrypoint and optional `.bicepparam` or ARM JSON parameter file.
   The inventory is available without signing in to Azure.
4. The target region comes from the parameter file, or the template default
   when omitted. Change the dropdown to override it, or use **Use configuration
   region** to restore it. An unresolved configured region requires a manual
   target, not values for unrelated parameters.
5. Optionally select two distinct alternatives, then **Check support + available quota**.
   The dashboard lists each discovered service configuration with its SKU/tier,
   size and a status for each selected region. Expand a status for its evidence.

The dashboard uses **green** for checked regional support with no confirmed quota exhaustion,
**orange** for incomplete/unknown support or source inventory, and **red** for
unavailable/restricted attributes or exhausted matched quota. Summary counts refer to the target
region only; alternative regions have separate columns. Discovery alone never
produces a green result. Changing source, parameters, subscription or regions
resets dashboard statuses until the matching selection is checked.
Expanded status cells show the Azure CLI query and catalogue evidence used.
**CLI + Microsoft docs** explicitly labels a live service-region check combined
with a reviewed Microsoft regional SKU rule, rather than a live SKU-eligibility
API response. This labels support evidence only; quota comes from a separate live
usage/limit read. Supported services can be green with **Quota not verified**; this does not prove
subscription-specific SKU eligibility, deployment permission or capacity.

Region column headings identify the **region actually checked**. The template's
original location is available under **Source location**, not presented as the
checked location. For example, a source default of `eastus2` can be compared
against `westeurope` without editing any source files.

Region inference defaults to the field name `location`, configurable in the
advanced settings. The parameter need not exist to run a manual-target check.
Comparisons query the selected candidate, even when the configured location is
fixed or unknown. They do **not** rewrite or prove the relocation of the
template. Files on disk are never changed.

## What is actually checked?

**No per-service configuration is required.** Resource discovery is not limited
to a service allowlist: each identified resource type gets a live provider/region
check. The engine selects built-in lookups where APIs differ and otherwise
automatically attempts the provider's standard subscription-level `/skus`
collection. It uses advertised API versions, preferring a stable SKU-collection
version, or the resource-type version when no SKU collection is advertised.
SKU catalogues are not always advertised in provider metadata, so the latter
is a read-only discovery probe, not proof that the endpoint exists.

There is **no universal Azure SKU, quota or live-capacity API**. Automatic
discovery does not mean every service's SKU can be verified. Missing endpoints,
unsupported response shapes and resource-specific eligibility APIs remain
explicitly unknown; they never request manual service configuration or turn
service-only evidence into SKU support.

| Attribute | Evidence | Limits |
| --- | --- | --- |
| Service region | `az provider show --namespace ... --subscription ...`, resource-type locations | Empty metadata is unknown. A globally listed service is allowed. |
| Compute size | `az vm list-skus --location ... --size ... --resource-type virtualMachines --all --subscription ...` | Exact name match; applicable location/subscription restrictions block. Zone-only restrictions retain regional support with visible zonal remarks. Also checks VM sizes declared for AKS pools; not AKS-specific eligibility. |
| Provider SKU, including Storage | Automatically discovered subscription-specific provider `/skus` REST collection | Requires exact resource type, SKU and region, plus resource kind when specified. Follows up to 20 pages within the same collection. Empty/unqualified/incomplete responses and unresolved restrictions remain unknown. |
| App Service Plan SKU | `az appservice list-locations --sku ... --subscription ...`, filtered for Linux or Windows-container workers when applicable | Worker platform is inferred from Bicep/ARM `kind`, `reserved` and `hyperV`/`isXenon`; omitted flags use the Windows default for direct resources. Unresolved platform and unsupported CLI SKU values remain unknown. Regional offering evidence, not subscription quota or allocation capacity. |
| Log Analytics `PerGB2018` | Live service-region metadata + [Microsoft's workspace creation guidance](https://learn.microsoft.com/en-us/azure/azure-monitor/logs/quick-create-workspace) | Documented default pay-as-you-go tier. Legacy/other tiers remain unknown. |
| Public IP `Standard`, Regional tier | Live service-region metadata + [Microsoft's Public IP SKU guidance](https://learn.microsoft.com/en-us/azure/virtual-network/ip-services/public-ip-addresses) | Standard regional support only, not Global-tier home regions, StandardV2 or zone placement. |
| Bastion `Basic` / `Standard` / `Premium` | Live service-region metadata + [Microsoft's regional SKU support rule](https://learn.microsoft.com/en-us/azure/bastion/bastion-sku-comparison#regional-availability) | These tiers are documented as available wherever Bastion is supported. Developer remains unknown. |
| Other service-specific SKU APIs | Extracted; automatic standard-catalogue discovery attempted | Nonstandard APIs may require further internal coverage. No usable SKU evidence means unknown, not unavailable. |

**Zonal remarks apply across services**, not just VMs. Compute and generic provider
SKU checks share restriction handling. Reported zone-only restrictions keep
regional support green and appear outside the collapsed evidence as **Zonal
restriction**, with affected zone IDs and Azure's reason code. If zone IDs were
not returned, the remark says so rather than inventing them. Restrictions for
other regions are not applied. Location-wide restrictions remain red and
unrecognized restriction types remain unknown.

This is **regional support only**: requested template zones are not checked
against the restrictions, and neither zonal eligibility nor physical capacity is
established. A green resource may therefore still be restricted in its requested
zone. Quota exhaustion or other unsupported attributes can still make it red.

## Available quota

Every region cell shows **available**, **used**, **limit** and the native quota
unit for matched counters. Available is `max(limit - used, 0)`, not the total
limit. Numeric strings from Azure CLI are accepted; missing, negative,
non-finite or ambiguous values remain unverified, never zero or assumed
unlimited. A valid zero limit or exhausted/overdrawn counter is red.

The app automatically discovers the provider's `locations/usages` API version
and queries the selected subscription/region. If that collection is not
advertised, it probes the conventional regional usage endpoint using the
resource's advertised version. Requests/failures are cached per provider/region,
and bounded continuation handling is shared with SKU catalogues. Permission
errors, unsupported APIs and unmapped counters remain explicitly **Quota not verified**;
they do not prevent green when support is established.
No provider registration, quota change or increase request is performed.

- **Compute VMs/VMSS:** regional vCPU, VM count and the exact size family's vCPU
  counters. Family is read from the live Compute SKU response, not guessed from
  the VM name. Missing family evidence keeps quota unverified even if regional
  vCPU headroom is shown.
- **AKS:** the declared pool size's Compute quota is shown, but AKS-specific quota
  is not established; show **Quota not verified** without downgrading verified support.
- **App Service Plans:** exact SKU counter, with `_AZ` only for a resolved
  zone-redundant plan. `zoneRedundant` is read from the source automatically;
  unresolved placement is unknown. These are provider-reported SKU counters,
  not OS/stamp-specific capacity or a per-app quota.
- **Other providers:** counters whose non-localized name matches the resource
  type or a resource-type-qualified SKU identifier. Unrelated or unmapped
  provider counters do not make a service green or red. Raw provider responses
  appear once per region in the expanded regional evidence.

Support status is preserved separately from quota status. An unverified quota
keeps its `unknown` status and explanation; a supported service is nevertheless
green with the visible **Quota not verified** remark. This does not turn the
quota check into a pass or imply headroom. Confirmed exhaustion is still red,
and unverified support stays orange regardless of quota. Shared regional/family/SKU quotas can repeat
across rows: **do not sum them**. This is headroom reporting, not a calculation
that the architecture's requested instance counts, pools, autoscaling or other
resource-specific constraints fit. Quota headroom still does not prove physical
capacity or guarantee deployment.

Azure locations are also fetched using an explicit-subscription ARM REST request.
Catalogue responses and failures are cached within a comparison job.
Continuation links are constrained to the discovered collection; requests stay
on the Azure cloud used by CLI even when a link contains a different host.
Documentation rules apply only when `az account show --subscription ...`
confirms Azure public cloud (`AzureCloud`) and the live service-region check
passes. They cannot turn missing metadata, denied reads or an unavailable
service green. These are bundled rules **reviewed 2026-12-16**, with clickable
citations and a review date in each result; documentation is not fetched at
runtime. Update the rules when Microsoft changes its guidance.

- **Passed:** live catalogues and, where explicitly labeled, reviewed Microsoft
  SKU rules support the checked attributes, with no confirmed quota exhaustion.
  Unverified quota is explicitly labeled, not treated as verified headroom.
- **Blocked:** a service, SKU or size is not listed, or a supported check found
  an applicable subscription/location restriction, or a matched quota is exhausted.
- **Unknown:** a relevant expression, module expansion, catalogue or permission
  needed for support could not be resolved. Quota-only failures are separately
  labeled **Quota not verified**; other checks still run and request errors are shown.

There is **no** deployment, parameter, template correctness, RBAC, policy,
runtime, cost or live-capacity validation. Catalogues do not reserve resources
or guarantee allocation. Alternatives are manual comparisons, not automatic
recommendations. This deliberately replaces the earlier provider-preflight flow.

## Input extraction and limitations

- Bicep/ARM JSON templates, `.bicepparam` and ARM JSON parameter files.
  Terraform is not supported.
- A non-executing reader follows local Bicep modules within the selected source,
  including paths such as `modules/network.bicep` without a `./` prefix.
  It resolves simple literals, parameter/variable references, object properties
  and simple pool loops. Unknown expressions remain unknown.
- Resource kind and App Service worker-platform hints are extracted automatically
  because they affect which SKU offering is being checked. No platform form or
  per-service configuration is needed.
- A bounded set of AVM resource-module references is recognized from their
  declared inputs. No external module is fetched, restored or executed.
  Unexpanded internals/defaults are explicitly unknown.
- Existing-resource references and authorization/resource-group bookkeeping
  are not treated as new regional service requirements.
- Conditions are not evaluated; declared conditional resources can appear in
  the inventory. This is not a full Bicep/ARM language interpreter.
  Linked ARM templates are not fetched. Unsupported/missing module expansion
  is reported; a partial inventory is not a complete architecture certification.
- Environment-variable, secret and file-loading functions are never executed.
  If such an expression determines a SKU or size, only that availability field
  remains unknown. Unrelated missing/incorrect parameter values are ignored.
- ARM inputs must be readable JSON. Unreadable files are reported as source
  errors, not deployment-parameter errors.

## Local data and safety

Templates and parameter files **stay local**. Only service, SKU/size, region and
subscription identifiers are sent to Azure catalogue APIs; no template or
parameter payload is submitted.

Uploads are copied into an app-owned temporary directory, removed on normal
shutdown. Abrupt termination may leave temporary files. Sources can still
contain secrets: avoid sensitive uploads on shared machines or OS accounts.
Limits are 500 matching files and a 12 MiB JSON request including encoding
overhead. Local discovery also limits candidates to 500 and ignores Git,
Terraform, node modules and virtual-environment directories.

Credentials remain managed by the existing Azure CLI profile and Windows broker
where applicable. There is deliberately no web sign-out button because it would
affect the shared profile. The app does not change the default subscription.

API calls require an in-memory session token and same-origin/host checks.
Tokens are not stored in browser storage. Only one availability job runs at a
time. Results and CLI errors can contain identifiers; treat them accordingly.

## Sign-in blocked by Conditional Access

`AADSTS53003` means Microsoft Entra Conditional Access blocked access, not
necessarily that the password or subscription is wrong. Sign in through your
terminal using your organization's approved Azure CLI procedure. The app never
initiates device-code or interactive login.

If sign-in remains blocked, ask your administrator to review the request ID,
correlation ID and timestamp in the failed sign-in logs. The app does not
weaken policies or automatically try alternative authentication methods.

## Tests

```powershell
python -m unittest discover -s tests -v
node --check static\app.js
```

Tests use a fake CLI and reject unexpected commands, including compilation and
deployment validation. They do not authenticate, access Azure or deploy.

Original concept and decisions: [idea](../../ideas/az%20region%20whatif.md).
