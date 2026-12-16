# Azure Region Preflight

A local web interface for subscription-targeted Azure validation of Bicep and ARM
templates. Select a target region and up to two alternative candidates to compare.
It does not deploy resources or automatically rank all Azure regions.

## Architecture and authentication

The browser is the interface; a local Python backend reads the selected files
and invokes Azure CLI. It reuses your **existing local `az login` session**.
Authentication belongs to Azure CLI's cached profile, not to a particular
terminal window. Credentials are not sent to or stored in the web interface.

Run `az login` in your terminal if necessary, then click **Refresh connection**
in the app. Select the target subscription and, for resource-group-scoped
templates, an existing resource group.
Every subscription-scoped request specifies the selected subscription. The app
does not run `az login`, `az logout`, `az account clear` or `az account set`.
It does not create a separate sign-in profile.

If you use a custom `AZURE_CONFIG_DIR`, start the app from the terminal with that
environment variable set so it inherits the same profile. A cached account is
not proof that access tokens remain usable; Azure requests still enforce expiry,
permissions and Conditional Access. Avoid changing CLI identities while a
validation is running.

```text
Local repository/file path OR uploaded files
                    |
Select entry-point template and parameters
                    |
Compile Bicep into ARM JSON
                    |
Override the declared location parameter
                    |
Azure resource-provider validation against
the selected subscription and deployment scope
                    |
Repeat for up to two selected alternative regions
                    |
Compare verified checks, blockers and unknowns
```

"Exact validation" means validating the supplied configuration in the actual
subscription context, not merely looking up a generic list of regional services.
It does not mean every deployment-time condition can be verified. Hardcoded or
unresolved resource locations must be flagged, provider validation coverage
varies, and live allocation capacity cannot be guaranteed.

The delivery sequence is:

1. Establish trustworthy subscription-targeted validation and selected-region
   comparison.
2. Add deeper service-specific SKU and quota checks.
3. Discover and rank alternative regions automatically, respecting user
   constraints and identifying required configuration changes.

## Run

Requires Python 3.11+ and Azure CLI 2.76.0+ on `PATH`. No Python or npm packages
are required. Bicep inputs also require the Bicep compiler installed through
`az bicep install`. Install prerequisites yourself; the application does not
install dependencies or restore external Bicep modules.
If compilation reports `BCP190`, restore the template's declared modules before
retrying: `az bicep restore --file <entry-point.bicep>`. This downloads dependencies
into the compiler cache; it does not deploy resources.

```powershell
Set-Location C:\github\AIdeas\projects\az-region-whatif
python app.py
```

Open `http://127.0.0.1:8765/`. Use `python app.py --port 8766` to choose another
port. The server binds to loopback only; do not expose it through a proxy or tunnel.
Only one app instance can listen on a given port. After code changes, stop and
restart the backend; refreshing the page alone only reloads the frontend files.

1. Sign in through your terminal with `az login` if necessary, then click
   **Refresh connection**. Starting the app never launches a sign-in flow.
2. Select your subscription. Resource-group-scoped entry points also require an
   **existing resource group**; subscription-scoped entry points do not.
3. Inspect a local repository/folder/file path, or upload Bicep/ARM JSON files.
   Directory uploads preserve paths for local Bicep modules.
4. Choose the entry point, optional ARM JSON or `.bicepparam` parameter file, and the template's
   string location parameter (default: `location`).
5. The target region is filled from the selected parameter file. If that file
   omits the location parameter, the template's default is used. Change the
   dropdown for a **manual override**, or click **Use configuration region** to
   restore the detected value. Select up to two distinct comparison regions.
6. Run validation. Expand each result to see Azure errors or validation context.

The region override changes the chosen template parameter, **not** the resource
group's metadata location. Fixed-location and unresolved location expressions
are called out rather than treated as verified regional placement.

Region preview reads ARM parameter values and simple literal `.bicepparam`
assignments. For a directly bound Bicep parameter file with no location
assignment or inheritance, it can read the template default without resolving
unrelated environment inputs. Other expressions require native parameter
compilation. Unresolved regions are reported explicitly and require a manual
selection; the app never guesses a fallback region. A region preview is not a
successful deployment validation: all required inputs still have to compile.
Changing the template, parameter file or location parameter resets the region
to the new configuration. A manual selection made during an in-flight lookup
is preserved. Comparisons override only the location value, not other parameters
or the files on disk.

## What is actually checked?

The app compiles Bicep to ARM JSON, overrides the chosen location parameter for
each candidate, and calls:

```powershell
az deployment group validate --subscription <id> --resource-group <existing-group> `
  --template-file <compiled-template> --parameters @<candidate-parameters> `
  --validation-level Provider --no-prompt true
```

For a subscription-scoped template, it instead calls `az deployment sub validate`
with the explicit subscription and candidate `--location` for deployment metadata.
The compiled ARM schema determines the actual validation scope.

- `.bicepparam` files are discovered recursively, including environment folders.
  The app compiles them with `az bicep build-params --stdout --no-restore`,
  checks that the referenced template matches the selected entry point, and uses
  their compiled values before overriding the location for each candidate.
- Trusted local `.bicepparam` files may use `readEnvironmentVariable`. Start the
  app from a terminal with the required variables already set; it cannot inherit
  variables added to a different or already-running terminal later. Missing
  variables produce compiler errors, not guessed defaults.
- **Provider** requests Azure resource-provider validation and deployment write
  permission checks.
- **ProviderNoRbac** requests provider validation without checking deployment
  write permissions. A successful result does not establish that you can deploy.
- A **passed** result means Azure's provider validation passed and the inspected
  location expressions resolved to the requested region or `global`.
- **Unknown** includes unverified regional placement and checks that could not
  complete. **Blocked** means Azure returned a recognized validation rejection.
- Azure's raw successful response is not returned because it can contain template
  and parameter data; error details and non-secret validation context are shown.

**This is provider preflight, not a universal feasibility guarantee.** Provider
coverage varies. There is no independent SKU catalogue, aggregate quota analysis,
runtime check, latency/cost scoring or automatic alternative recommendation yet.
Azure validation never reserves capacity; a deployment can still fail later.
Linked templates, unsupported expressions and cross-scope module placement are
not certified. Resource-group and subscription entry points are supported;
management-group and tenant entry points are not.

## Input and local data

- Bicep and ARM `.json` templates; ARM JSON and `.bicepparam` deployment parameter files.
- Terraform inputs are not supported in this release.
- Upload limits: 500 files and a 12 MiB JSON request (including encoding overhead).
  Local directory discovery also limits candidate files to 500 and ignores Git,
  Terraform, node modules and virtual-environment directories.
- Use trusted local repositories. Bicep compilation can read referenced files.
  External Bicep modules must already be restored. Uploaded Bicep is more
  restrictive: file-loading functions, environment-variable/secret reads,
  imports/extensions, and references outside the upload are rejected. Conservative checks can also reject these
  words in comments; use a trusted local path in that case.
- Uploaded files and generated validation inputs live in a temporary directory,
  removed on normal shutdown. They can contain secrets: do not use a shared OS
  login or shared machine for sensitive templates. Abrupt termination can leave
  temporary files behind.
- Credentials remain managed by your existing Azure CLI profile and, where
  applicable, the Windows authentication broker. The app does not copy them into
  a separate profile or change the default subscription. There is deliberately
  no web sign-out button: signing out in your terminal affects the shared profile.
- Templates and parameters are sent to **Azure** for validation. No external AI
  service receives them. CLI warnings/errors can contain resource names; treat
  reports accordingly.
- API requests require an in-memory session token and same-origin/host checks.
  Tokens are not stored in browser storage. Only one validation runs at a time.

## Sign-in blocked by Conditional Access

Error `AADSTS53003` means Microsoft Entra Conditional Access blocked access.
It is not proof of an incorrect password or a subscription selection problem.
The specific policy must be identified in the tenant's failed sign-in logs.

Authenticate through your terminal using your organization's approved Azure CLI
sign-in procedure. Standard `az login` uses WAM by default on supported Windows
versions; WAM supports Conditional Access and device-aware authentication.
Device-code authentication can be restricted by organizational policies.
The app does not initiate either flow.

If standard interactive sign-in is also blocked, ask your administrator to
review the error's request ID, correlation ID and timestamp in the sign-in logs.
The app does not weaken policies, change device settings or automatically retry
alternative authentication methods.

## Tests

```powershell
python -m unittest discover -s tests -v
node --check static\app.js
```

Tests use a fake Azure CLI: they do not sign in, access a subscription or deploy
resources. A real subscription-targeted end-to-end check requires your existing
Azure CLI sign-in and chosen template.

## Background

- [Original idea](../../ideas/az%20region%20whatif.md)
- [Azure provider preflight](https://learn.microsoft.com/en-us/azure/azure-resource-manager/bicep/deploy-preflight)
- [Validation levels](https://learn.microsoft.com/en-us/azure/azure-resource-manager/bicep/deploy-what-if)
- [Azure CLI interactive sign-in and WAM](https://learn.microsoft.com/en-us/cli/azure/authenticate-azure-cli-interactively)
- [Azure Region Selection Toolkit](https://github.com/Azure/AzRegionSelection)
