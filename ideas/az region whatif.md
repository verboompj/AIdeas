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
