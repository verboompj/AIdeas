# Idea: [30 seconds]

**Date:** 2026-03-18
**Status:** draft 
**Tags:** <!-- e.g. automation, infra, ML, tooling -->

## Problem / Opportunity
<!-- What's the pain point or opportunity? -->
automated 30 seconds questionson a SWA

want to use this for other games too - for now 30 seconds

website called "30 seconds more" clear that its an extension of , not a replacement of the original


## Rough Solution
<!-- How might this be solved? Keep it brief. -->

Static WebApp 

Needs to show 6 random words out of the stored words.

Topics like Disney, Movies, Top 2000, Games, Kpop, Netflix, Youtube (dutch), Dutch celebreties, years 2000 - now

lets structure these topics in a json somewhere , and use internet searches to lookup words and place in a form of storage , a table or json per topic 

There needs to be a timer counting down to 30 secionds 
We should add a pause button 

also button randomizer for new words
words should not be used twice per session 

and a next turn button that effectively runs over in new words for a new player



Words stored as static JSON files per topic in the project:
`projects/30-seconds-more/data/` — see [project folder](../projects/30-seconds-more/)

```
projects/30-seconds-more/
├── index.html
├── css/style.css
├── js/app.js
└── data/
    ├── topics.json
    ├── disney.json
    ├── movies.json
    ├── top-2000.json
    ├── games.json
    ├── kpop.json
    ├── netflix.json
    ├── youtube-nl.json
    ├── dutch-celebrities.json
    └── years-2000-now.json
```

Each file has 30 starter words. Can always migrate to Azure Table/Blob later if needed.

dns name registered: 
30secondsmore.com 


## Notes
<!-- Links, references, open questions -->
