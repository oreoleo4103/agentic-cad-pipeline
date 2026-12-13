# Progress

## Done

- [x] Overall design agreed (`VISION.md`, `ARCHITECTURE.md`)
- [x] Decisions:
  - OpenRouter or Mistral, direct API calls per role (no OpenCode, no subscription workarounds)
  - Several API keys, each OpenRouter or Mistral; profiles = key + model per role, so a profile can mix
    providers (Settings page, `app/.state/keys.yaml`); one profile picker at the top right of every page
    applies to everything; no per-run model tweaks
  - Concept images get the project photos as reference images (OpenRouter image models with input images)
  - Print queue = STLs in an output folder outside the repo (`CADPIPE_PRINT_OUT`,
    `<filament>/<project>/`), synced one way to my devices via Nextcloud; filaments in `print/filaments.md`
  - No printer control, no batch planner, no filament tracking system
  - One responsive website, tailnet-only
  - Server: Fujitsu Futro S930
  - Git for sources only; generated files gitignored; approve commits the part
  - Part status in `part.yaml`, no database
  - Own runner (build123d + matplotlib renders) instead of agentcad
- [x] Repo skeleton (`app/`, `projects/`, `print/`, `.gitignore`)
- [x] Backend (`app/server`, package `cadpipe`):
  - [x] Filesystem layer: projects, parts, ideas, refs, history, filaments, printer data
  - [x] Runner: run `part.py` in a subprocess, export STL/STEP, measure, printability checks
        (bed contact, overhangs, build volume, Z=0, solid count, validity), 4 renders
  - [x] Parameter read/edit from `part.py` without an LLM
  - [x] OpenRouter client: chat, images, model list, key/spend info
  - [x] Mistral client: chat, concept images through Mistral's built-in image tool, model list; cost
        estimated from `app/agents/mistral_prices.yaml` (Mistral reports tokens only)
  - [x] CAD loop: Spec → (Coder → Runner → Reviewer) × max_iterations, feedback on errors and
        failed reviews, per-iteration snapshots, cost tracking
  - [x] Rebuild (parameter edit) and rollback jobs
  - [x] Ideation: brainstorm runs with different angles → filter → image brief → concept images → idea cards,
        greenlight (creates part, copies concept image into refs) / reject; own ideas noted by hand,
        with an optional single concept image
  - [x] Print queue: approve → STL into the output folder (+ git commit), unqueue, mark printed (status only)
  - [x] Project photos: upload (camera / gallery on mobile) with a description bound to a stable
        `IMG-n` label; Brainstorm and Spec get each image right after its label + description
  - [x] Single-worker job queue with persistence, progress log, cost, cancel
  - [x] Settings API: models per role, model lists per provider filtered per role, spend
  - [x] HTTP API for all of the above, file serving for renders/STL/refs/images
  - [x] Tests (fake LLM + real build123d runner), all passing
- [x] Role prompts: spec, coder, reviewer, brainstorm, idea_filter; templates for context.md and SPEC.md
- [x] Default models in `models.yaml` (starting models for the first profile)
- [x] Frontend spec: `app/web/FRONTEND.md`
- [x] Deployment files: systemd unit, env example, `app/deploy/SETUP.md`

## TODO

### Frontend
- [ ] Build the frontend from `app/web/FRONTEND.md` (output to `app/web/dist/`)

### Server
- [ ] Install the Futro (follow `app/deploy/SETUP.md`): Linux, Tailscale, uv, repo, service, `tailscale serve`,
  `/srv/print-out` as Nextcloud external storage
- [x] RAM: 4 GB is enough (renders are quick model screenshots, not realistic rendering)
- [ ] OpenRouter account, key in `app/deploy/cadpipe.env`, monthly limit

### Content
- [ ] Fill `print/filaments.md` with the real spools
- [ ] Check `print/printer.yaml` values (clearances, overhang limit) against real prints
- [ ] First project with a real `context.md`

### Pipeline improvements (after first real runs)
- [ ] Tune the role prompts on real parts
- [ ] Review default models and costs per job
- [ ] Thin-wall check in the runner
- [ ] Optional: server-sent events instead of polling for job progress
- [ ] Optional: per-project or per-part design-language overrides

### Open questions
- [ ] Futro S930 specs (RAM, CPU) and render speed in practice
- [ ] Frontend stack (decided with the frontend work)
