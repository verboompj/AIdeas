# Idea: A preflight check for a composite architecture for a specific azure target region and suggested alternative regions

**Date:** 2026-12-16  
**Status:** draft  
**Tags:** < infra, arm, azure , region >

## Problem / Opportunity
Deployment allocation failures happen b/c of azure resouces being unavailable in a target region. 
In a composite architecture, even a subcomponent small, could cause a uncomplete or unsuccessfull deployment. The oppt is to have a pre-assessment for a target region + the oppt to suggest 2 alternative regions when a terget region cannot supply the required demand in services.  

## Rough Solution
preferebly a web interface where i can drop in my repo, bicep(s) , arm or terraform deployment files + parameters. The app should parse, ask for input ( relevant to region) and do a validation based on azure cli or other api to determine feasibility for (initial) target region and 2 alternatives.

## Notes
Is this something that already exists ? why not ? whats the best interface ? 

## Decisions (2026-12-16)

- Build a local web application: a browser-based interface backed by a local process.
- Accept a local repository/folder path or uploaded infrastructure files and parameters.
- Support ARM JSON and `.bicepparam` parameter files as non-executing sources of availability inputs; no template compilation or deployment scope is required.
- Default the target region from the selected parameter file, or the template default when omitted. Allow a manual region override without modifying the source files.
- Require Azure sign-in and explicit selection of the target subscription for subscription-aware validation.
- Reuse the existing local Azure CLI sign-in (`az login`); inherit `AZURE_CONFIG_DIR` when configured. The app must not change the default subscription or sign out the shared CLI profile.
- Focus on services, SKUs/tiers, compute sizes and locations. Do not validate template correctness, missing parameters or unrelated parameter values. Missing environment variables must not block an availability scan.
- Query Azure availability catalogues in the selected subscription: provider regional metadata, Compute sizes/restrictions and Storage SKUs initially. Unsupported SKU catalogues and unexpanded module internals remain explicitly unknown.
- Where a standalone SKU catalogue is unavailable, allow green from a live CLI service-region check plus a cited, reviewed Microsoft regional SKU rule. Label these results **CLI + Microsoft docs**, not live SKU-eligibility verification. Initially cover Azure public-cloud PerGB2018, Standard Regional Public IP and dedicated Bastion tiers; unsupported variants stay unknown.
- Do not execute environment/secret/file-loading functions or restore external modules. Templates and parameter payloads stay local; only availability identifiers are queried against Azure.
- Assess the preferred region and compare up to two manually selected alternatives. Automatic recommendations remain a future step; comparisons do not rewrite or certify relocation of the template.
- Show verified checks, blockers, warnings and unknowns separately, with evidence and timestamps. Unsupported or unresolved checks must not be reported as passed.
- Automatically query regional subscription usage/limits and show **available quota** (limit minus used), alongside used and total limit. Match VM family/regional and App Service SKU counters without per-service setup; discover other provider usage APIs. Unexposed, ambiguous or unmapped quotas remain unverified, never zero or assumed unlimited.
- Show catalogue support and quota evidence separately. Supported services with unverifiable quota are green with **Quota not verified**, without claiming quota headroom. Confirmed quota exhaustion stays red; unknown support or source inventory stays orange. Shared limits are not additive, and requested quantities are not aggregated.
- Zone-only restrictions retain green regional support, with a prominent **Zonal restriction** remark showing affected zones and Azure's reason wherever returned. Apply the same handling to Compute and other provider SKU catalogues. Region-wide restrictions remain red; requested-zone eligibility and zonal capacity are not verified.
- These checks do not validate deployment readiness, permissions or policy, and cannot guarantee live allocation capacity or reserve resources; make these limitations explicit.
- Project folder: [az-region-whatif](../projects/az-region-whatif/).
- Architecture, authentication and availability-check flow: [project README](../projects/az-region-whatif/README.md).
