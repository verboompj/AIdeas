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
- Support ARM JSON and native `.bicepparam` parameter files; derive resource-group or subscription validation scope from the template.
- Default the target region from the selected parameter file, or the template default when omitted. Allow a manual region override without modifying the source files.
- Require Azure sign-in and explicit selection of the target subscription for subscription-aware validation.
- Reuse the existing local Azure CLI sign-in (`az login`); inherit `AZURE_CONFIG_DIR` when configured. The app must not change the default subscription or sign out the shared CLI profile.
- Validate the actual supplied configuration against Azure APIs and resource-provider preflight checks, rather than relying only on a generic regional service catalogue.
- Assess the preferred region and suggest up to two alternatives, clearly identifying any required configuration changes.
- Show verified checks, blockers, warnings and unknowns separately, with evidence and timestamps. Unsupported or unresolved checks must not be reported as passed.
- Validation cannot guarantee live allocation capacity or reserve resources; make this limitation explicit.
- Project folder: [az-region-whatif](../projects/az-region-whatif/).
- Architecture, authentication and validation flow: [project README](../projects/az-region-whatif/README.md).
