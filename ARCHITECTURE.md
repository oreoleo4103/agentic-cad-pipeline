# Architecture

## Overview

```
          Browser (desktop + mobile, responsive) ── tailnet (tailscale serve)
                               │
                     ┌─────────┴─────────┐
                     │   app/server      │  API + job runner (one job at a time)
                     └─┬───────┬───────┬─┘
                       │       │       │
             Ideation  │  CAD loop     │  Print queue
                       │       │       │
          OpenRouter ◄─┘  build123d    └─► $CADPIPE_PRINT_OUT/<filament>/<project>/ ──► Nextcloud
          (all models,    runner
          incl. images)   (local, no LLM)
                       │
         projects/ (Markdown, scripts, refs) + git
```

Runs on the home server (Fujitsu Futro S930, Linux). Clients only use the website.

## Repo layout

```
agentic-cad-pipeline/
  app/              # all code
    server/         # Python backend (package `cadpipe`): API, jobs, CAD loop, runner, ideation
    web/            # frontend (FRONTEND.md = spec; build output in dist/, gitignored)
    agents/         # models.yaml, prompts/<role>.md, templates/ (context.md, SPEC.md)
    deploy/         # systemd unit, env example, SETUP.md
    .state/         # runtime: keys.yaml (keys + profiles, secret), models_cache*.json, jobs.json, spend.jsonl, model list cache (gitignored)
  projects/         # my stuff
    <project>/
      context.md
      photos/       # photos.yaml (IMG-n label + description per photo) + img-NNN.jpg
      ideas/        # <id>.yaml + concept image per idea
      parts/
        <part>/
          part.yaml       # status, filament, copies, orientation, cost, iteration count
          SPEC.md
          part.py         # build123d script
          history.jsonl   # one line per iteration: models, verdict, checks, issues, cost
          refs/           # sketches, photos, concept image, mating STEP files
          out/            # renders, STL, STEP, report.json, iter-NNN/ snapshots (gitignored)
  print/
    filaments.md
    printer.yaml    # build volume, overhang limit, clearances (used by runner + agents)
    out/            # default print output folder if CADPIPE_PRINT_OUT is unset (gitignored)
  VISION.md
  ARCHITECTURE.md
  PROGRESS.md
  README.md
```

**Git:** sources only (code, scripts, specs, refs, Markdown). Generated output (`out/`, `print/out/`) is
gitignored; the real print output folder lives outside the repo. Each approved CAD iteration is a commit, so any version can be restored.

## Part lifecycle

`idea → greenlit → spec → modeling → review / ready → queued → printed`

- `ready`: the reviewer passed the last iteration; waiting for my approval.
- `review`: the loop ended without a pass (or after a manual rebuild); needs my look.

State lives in `part.yaml` in the part folder. There is no database; the API scans the folders.

## Model access

- **OpenRouter or Mistral.** Each API key belongs to one provider. OpenRouter: OpenAI-compatible API, every
  model selectable per role. Mistral: its own API (`api.mistral.ai`), same chat format; concept images go
  through Mistral's built-in image tool (a conversation with the `image_generation` tool returns a file that is
  downloaded), so the "image model" of a Mistral profile is the chat model that calls the tool.
- **No agent harness.** Each role is a direct chat-completions call (`/api/v1/chat/completions`);
  concept images use `/api/v1/images`. The Coder returns the complete `part.py`; the loop runs it and feeds
  errors and review issues back. No OpenCode needed, so fewer moving parts.
- **Cost** comes from `usage.cost` in every response and is logged per call (`app/.state/spend.jsonl`),
  per iteration (`history.jsonl`) and per part (`part.yaml`). Account totals from `/api/v1/key`. Mistral only
  reports tokens, so its cost is estimated from `app/agents/mistral_prices.yaml` (no account totals).
- **API keys and profiles:** several API keys (name + provider + secret). A **profile** is a name and, per
  role, a key + model + settings, so one profile can mix providers (e.g. Mistral for text, OpenRouter for
  concept images). Several profiles can share a key. Both are managed on the Settings
  page and stored in `app/.state/keys.yaml` (gitignored, mode 600; the browser only sees the last 4
  characters of a key). One profile is the current one, picked at the top right of every page (stored server-wide, so
  all devices agree). Every job stores the current profile when it is submitted, and every call in that run uses
  that profile's key and model for its role. No per-run model tweaks or pickers on other pages.
- **Starting models:** `app/agents/models.yaml` (versioned) gives the starting models per provider; a new
  profile copies the default profile's model for each role on the same provider. A role switched to a key of
  another provider gets that provider's default model.
- **Reference photos for concept images:** the image call gets the same project photos as the Image brief
  (named IMG-n, else the newest 4) as `input_references`, so the part is drawn into the real room. That needs
  an OpenRouter key and an image model that takes input images (`supported_parameters.input_references` in
  `/api/v1/images/models`); otherwise the image job fails with an error saying so. Mistral's image tool takes
  text only. On first start an `OPENROUTER_API_KEY` from the environment is imported as the key
  "main" with a profile "Default".

### Roles

| Role | Job | Settings |
|---|---|---|
| Brainstorm | Generate ideas from project context | model, temperature, number of ideas |
| Idea filter | Remove ideas that break printer / filament / parts-on-hand constraints | model |
| Image brief | Turn one idea + its filament + the photos it names into a precise image prompt (needs vision) | model |
| Concept image | Image for top ideas (style reference only) | image model, quality |
| Spec | Turn sketch / concept / context into `SPEC.md` | model, reasoning effort |
| Coder | Write and edit `part.py` (build123d) | model, reasoning effort, max iterations |
| Reviewer | Check renders + measurements + printability against `SPEC.md` (needs vision) | model, reasoning effort |

Reviewer and Coder should be different models.

## CAD loop

1. **Spec** writes `SPEC.md`: purpose, hard dimensions, interfaces, material/filament, print
   orientation, load direction, cosmetic face.
2. **Coder** writes `part.py`. All dimensions as named, commented variables at the top.
3. **Runner** (no LLM, own code, subprocess with timeout): run `part.py`, export STL/STEP, measure
   (bbox, volume, validity, solid count), printability checks from the mesh (bed contact area, overhangs
   steeper than the printer limit, build volume, Z=0), render iso/front/top/right with matplotlib
   (headless, no GPU). Thin-wall detection is not implemented yet.
   Script contract: modelled in print orientation (Z up, bed at Z=0), parameters as literal top-level
   variables, final solid in `part`.
4. **Reviewer** compares against `SPEC.md` → pass, or a list of fixes back to the Coder.
5. Repeat until pass or the iteration cap. Then **I** approve, edit parameters, or send notes.
6. **Approve** → commit + write STL to `$CADPIPE_PRINT_OUT/<filament>/<project>/`.

Parameter edits from the UI re-run step 3 only (no LLM). Every iteration is snapshotted to
`out/iter-NNN/` (script + renders + report) for the timeline, diffs and rollback; approve commits the
part's sources to git.

## Project photos

Photos of the real setup are part of the project context. Each upload is one image plus an optional
description, stored together under a stable label (`IMG-1`, `IMG-2`, …; never reused after a delete), so
"IMG-3" in `context.md`, a caption or an instruction always means the same photo. Uploads are
EXIF-rotated, stripped of metadata and downscaled to 1600 px (server side; the browser already shrinks them).

Agents get a text list of all photos (`IMG-n: description`) in the context, and image-capable roles
(Brainstorm, Spec) also get up to 8 photos as content, each image directly after its own
`IMG-n: description` line. Photos named as IMG-n (in the context, the idea, the instruction or the spec)
always go in first; the rest of the 8 are the newest. The text-only Idea filter sees the descriptions only.

In the CAD loop the spec is the hand-over: the Spec writer names the photos that matter ("clamps onto the
pole in IMG-1"). The Coder (text-only) then gets the descriptions of the photos the spec names, and the
Reviewer gets those photos (max 4) to judge fit and look, never to measure.

## Ideation

1. Several independent Brainstorm runs per project, each with a different constraint
   (printed only / printed + one bought part / fix an annoyance).
2. Idea filter against: P1S bed, single filament per part (multi-color = multi-part), `filaments.md`,
   parts listed in `context.md`.
3. Concept images for the top few only. Before each image, the **Image brief** stage writes a short,
   dimensional brief in fixed lines (Part, Placement, Size in mm, Shape, Features, Colour, Scale check against
   two visible objects; Setting only when no photo shows the spot). It looks at the photos the idea or the
   context names as IMG-n, or the project's newest 4. Estimated sizes are marked "(est.)" so LK can correct
   them. The image prompt is the brief, then the note on the reference photos, then the Size and Scale check
   lines repeated as a hard rule, so the size wins. The brief is stored on the idea (`image_brief`), shown and
   editable on the card, and reused when the image is regenerated ("New brief + image" writes a fresh one;
   editing the idea text clears it). If the brief call fails, the image is drawn from the idea text.
4. Curated cards in the UI. Greenlight → creates a part with a draft spec, concept image and
   proposed orientation.
5. My own ideas: I can note an idea by hand (e.g. one a generated card sparked). It is an idea card like
   the others (optional single concept image, greenlight/reject), not part of the context; Brainstorm only
   sees its title in the "don't repeat" list.

## Print queue

- Approve writes the STL to an output folder outside the repo, set with `CADPIPE_PRINT_OUT`
  (default `<repo>/print/out`; on the server `/srv/print-out`). Layout:
  `<filament>/<project>/<part>[__xN].stl`. Filament folder names must match entries in
  `print/filaments.md`; the pipeline only exports to filaments listed there.
- Count goes in the filename (`__x4`).
- The output folder is synced to my devices through Nextcloud (mounted as Local external storage). Sync is
  one way: nothing comes back into the pipeline. I open files from there in Bambu Studio and delete them
  after printing.
- The queue page lists whatever STLs are currently in the output folder, so deleted files drop out.
- "Mark printed" only sets the part status to `printed`; it never moves or deletes files. There is no
  `done/` folder. "Unqueue" deletes the file if it is still there and sets the status back to `review`.
- No printer control, no plate planning: I slice in Bambu Studio.

## Jobs

Everything that calls a model or the runner is a job (`cad`, `rebuild`, `ideas`, `idea_image`).
One worker thread, one job at a time; jobs are persisted in `app/.state/jobs.json`. The UI polls
`/api/jobs/{id}` for step, log and running cost. Jobs can be cancelled between steps.

## Web UI

One responsive site (not separate mobile/desktop sites). Detailed per-page spec and API mapping:
`app/web/FRONTEND.md`.

**Pages:** Projects, Ideas (cards), Part, Print queue (by filament / by project), Settings.

**Part page:**
- Header: name, project, status, filament, orientation, copies
- 3D viewer, render gallery, concept image + refs
- `SPEC.md` (editable) and parameter table (editable, "rebuild" without LLM)
- Iteration timeline: version, model, thumbnail, reviewer verdict, cost; diff and rollback
- Review: reviewer notes, measurements vs. spec, printability flags
- Chat box for changes (the current profile's keys and models are used)
- Actions: approve → queue, mark printed, download STL/STEP/3MF, cost so far

Mobile shows header, renders, verdict, chat and approve. 3D viewer, parameter editing and diffs
are desktop-only.

**Settings page:** profiles (add, rename, pick key, default, remove; per profile a model dropdown + extra
settings per role) and API keys (add, rename/replace, remove). Model lists come from OpenRouter
(`/api/v1/models`, `/api/v1/images/models`) or Mistral (`/v1/models`), refreshed daily, with prices, filtered by what the role
needs (e.g. vision for Reviewer). Shows monthly spend vs. the OpenRouter limit.

## Deployment

- Server: Fujitsu Futro S930, Linux (Debian/Ubuntu Server), SSD.
- App as a systemd service or Docker container.
- `tailscale serve` for tailnet-only HTTPS. No public exposure.
- One CAD job at a time (renders are CPU-bound on this machine).
- API keys in `app/.state/keys.yaml`, not in git (the first one may come from the env file).
  Monthly spend limit set on OpenRouter per key, or in the Mistral console.
