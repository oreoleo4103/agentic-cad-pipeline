# Frontend spec

The backend is done; this file describes what the frontend must do. Stack is open.

## Ground rules

- **One responsive site.** Same app on desktop and phone; the layout adapts. Mobile-first for the
  flows marked 📱 below.
- **Served by the backend.** Build output goes to `app/web/dist/` (gitignored); the backend serves it at `/`
  when that folder exists. API at `/api/...`, files (renders, STL, refs, concept images) at `/files/...`.
- **Dev:** run the backend (`python -m cadpipe`, port 8420) and proxy `/api` and `/files` to it from the
  dev server. No CORS setup needed then.
- **No auth.** Access is tailnet-only.
- **Jobs are async.** Anything that calls a model or the runner returns a job (`id`, `status`, `step`, `log`,
  `cost_usd`). Poll `GET /api/jobs/{id}` every 2 s while `queued`/`running`, then reload the affected data.
  Only one job runs at a time on the server; others wait as `queued`. Starting a second job on the same
  part returns 409.
- **Errors:** API errors come back as `{"detail": "..."}` with 400/404/409/502. Show the text.
- **Costs** are USD; show them with 2–3 decimals. Show running cost live on job progress.

## Navigation

Top-level: **Projects** · **Queue** · **Settings**. A small global indicator for the running job
(step text + cost) that links to its part/project. Badge with the number of queued parts per filament on Queue.

**Profile** picker at the top right (all pages, always shown). It sets the server's default profile
(`POST /api/settings/profiles/{id}/default`), so every device shows the same one, and every job started anywhere
uses it: the server pins the default when a job is submitted. No other page has a profile or model picker.
Refetched when the tab comes back into view.

---

## 1. Projects (home) 📱

**Purpose:** overview and entry point.

Shows:
- list of projects (`GET /api/projects`): name, number of parts, counts per status, number of new ideas
- "new project" (name = lowercase, digits, dashes) → `POST /api/projects {name}`; the context file is
  created from a template

## 2. Project page

**Purpose:** project context, its parts, and its ideas. Data: `GET /api/projects/{p}`
(returns `context`, `photos[]`, `parts[]`, `ideas[]`).

Sections:
- **Context** (collapsed panel, `TextDoc`) → `PUT /api/projects/{p}/context {text}`. This file drives idea
  generation and specs.
- **Text documents (`TextDoc`, Context and Spec):** shown formatted with an **Edit** button; no markdown is
  shown while editing. Edit turns the document into plain fields: the `# ` line is a Title field, each `## `
  section is a labelled field that grows as you type, with the template's `<!-- hint -->` as help text (hints
  stay in the file). A section that is only a table is edited as a grid (＋ Row, ✕ per row). **Whole text**
  switches to one field with the full file for structural edits. Save / Cancel (asks before dropping changes),
  Ctrl+Enter saves, Esc cancels.
- **Photos** 📱 (`src/photos.jsx`): pictures of the real setup (desk, shelf, cable mess) that become part of
  the context. Each photo gets a stable label `IMG-n` and an optional description, uploaded **together**, so
  the agents know which description belongs to which photo and I can write "the shelf in IMG-3" in the
  context or an instruction.
  - On touch devices: **Take photo** and **Choose from gallery**; on desktop one **Upload image** button.
    On desktop an image can also be pasted from the clipboard (Ctrl+V anywhere on the page).
  - Take photo opens an **in-page camera** (`getUserMedia`, rear camera, shutter / flip / cancel). Not the
    system camera app via `<input capture>`: that sends the browser to the background and Android often
    kills the tab ("not enough memory to complete the previous operation"). If the camera can't be opened
    (permission denied, no HTTPS) it shows why and offers the camera app as a fallback.
  - The picked photo is shrunk right away (decoded straight to ~1600 px, EXIF orientation applied,
    metadata dropped), so the preview and upload never hold a full-size 50 MP image in memory.
  - Then: preview + "What's in this photo? (optional)" textarea + Add photo / Cancel. The description is
    read from the field on submit (Android keyboards may not have committed the last word yet).
  - `POST /api/projects/{p}/photos` (multipart: `file`, `caption`) → `{id, file, caption, url, ...}`
  - list newest first as cards: image (tap = full size), `IMG-n` chip, description, Edit
    (`PATCH .../photos/{id} {text}`) and Delete (`DELETE .../photos/{id}`, confirm; labels are not reused).
- **Parts** list: title, status chip, filament, iterations, cost, thumbnail
  (`/files/projects/{p}/parts/{part}/out/render_iso.png`, may not exist yet). Click → Part page.
  Filter by status.
- **New part** (manual, e.g. from a sketch): name, title, filament (dropdown from `GET /api/filaments`),
  copies → `POST /api/projects/{p}/parts`. Then go to the Part page to upload a sketch and run.
- **Ideas** → see Ideas view (can be a tab on this page).

## 3. Ideas view 📱

**Purpose:** generate, browse and greenlight ideas for one project.

- **Generate** button with an optional text field ("extra direction") → `POST /api/projects/{p}/ideas/generate
  {prompt}` → job.
- **Idea cards** (`GET /api/projects/{p}/ideas`: my own ideas first, newest first, then generated ones by
  score): concept image if any
  (`/files/projects/{p}/ideas/{image}`), title, summary, score + reason, printed parts, extra parts, filament,
  orientation, structure notes, effort; a collapsed **Image brief** (the prompt the image model got, written
  by the Image brief stage): editable on `new` cards → `PATCH .../ideas/{id} {image_brief}` (empty = write a
  new one before the next image).
- Filter: new / greenlit / rejected.
- Card actions, in one row on desktop (wraps on phones): part name field + **✓ Greenlight** (green check),
  **✕ Reject** (red cross), **Generate / Regenerate image** (image icon), **Edit**:
  - **Greenlight** (optional part name) → `POST .../ideas/{id}/greenlight {part_name}` → returns the new
    part; offer "open part" / "start CAD now".
  - **Reject** → `POST .../ideas/{id}/reject`
  - **Generate image** (for cards without one) → `POST .../ideas/{id}/image` → job
  - **Regenerate image** (`new` cards with an image) → same call; replaces the image and reuses the stored
    brief. Editing an idea clears the brief, so the new image follows the edited title/notes. Image URLs carry
    `?v={image_rev}` so the browser shows the new file.
  - **New brief + image** (`new` cards with a brief) → `POST .../ideas/{id}/image {rebrief: true}`: writes a
    fresh brief, then the image.
  - **Edit** (any idea while `new`, generated or my own) → `PATCH .../ideas/{id} {title, summary}`. Other
    fields stay; the stored image brief is dropped so a regenerated image follows the edited text.
- **Note an idea** 📱: write down an idea of my own, e.g. one a generated idea sparked. Dialog: title,
  notes (optional, the image brief is written from them), "Generate a concept image" checkbox →
  `POST /api/projects/{p}/ideas {title, summary, generate_image}` → `{idea, job}` (track the job if any).
  Stored as an idea card (`source: manual`, chip "Your idea"), **not** in the project context; it
  greenlights / rejects like any other idea.

## 4. Part page (the main working screen)

Data: `GET /api/projects/{p}/parts/{part}` returns
`meta`, `spec`, `params[]`, `params_error?`, `history[]`, `report`, `refs[]`, `has_script`, `active_job`, `files_base`.

### Header 📱
- title, project, **status** (`idea → greenlit → spec → modeling → review → ready → queued → printed`)
- filament (dropdown, from filaments.md), copies, orientation → `PATCH .../parts/{part} {filament, copies, orientation, title}`
- total cost (`meta.cost_usd`), iteration count
- active job progress (step, log, cost, cancel → `POST /api/jobs/{id}/cancel`)

### Renders 📱
- four renders from the latest run: `{files_base}/out/render_{iso,front,top,right}.png`
  (add a cache-buster, files are overwritten each run)
- size line from `report.bbox.size` (X × Y × Z mm)
- during a CAD run the part is refetched at every job step, so each attempt's renders (the runner overwrites
  `out/`) show as soon as they exist. A dashed amber frame and a label say what is shown: "Previous version ·
  new run in progress" before the first attempt has built, "Attempt i/max · being reviewed, not final" while the
  reviewer checks it, "Attempt i/max · run still going, not final" while the next attempt is being written.
- **3D viewer** (desktop): load `{files_base}/out/part.stl`, orbit/zoom, ideally a measure tool.
  Z is up and is the print direction; show the bed plane at Z=0.

### Review 📱
- latest history entry: verdict (`pass` / `fail` / `error` / `manual`), summary, `checks[]` table
  (check, expected, measured, ok), `issues[]`
- printability from `report.printability`: `flags[]` (show prominently), bed contact area, overhang area
- runner error + traceback if `report.ok == false`

### Chat / run 📱
- text box "change request" → `POST .../run {instruction}`
- option "rewrite spec" (`regenerate_spec: true`)
- the first run on a new part has no instruction needed: the Spec agent writes SPEC.md if it's still the template
- show the job's step/log live

### Spec (desktop-first)
- SPEC.md as a `TextDoc` (see the project page) → `PUT .../spec {text}`
- **References:** list `refs[]` as thumbnails/links (`{files_base}/refs/{name}`), upload
  (`POST .../refs`, multipart field `file`; png/jpg/webp/step/stl/pdf/md/txt). On desktop, Ctrl+V with an image on the
  clipboard puts it into the file field as `pasted-<date>-<time>.png` (with a preview); Upload sends it. Uploading a sketch photo
  then running is the main manual entry path. 📱 upload from phone camera is useful.

### Parameters (desktop)
- table from `params[]`: name, value (editable; int/float/bool/str), comment
- **Rebuild** → `POST .../params {changes: {name: value}}` → job (no LLM, just runner; takes seconds to
  tens of seconds on the server)
- show `params_error` if the script doesn't parse

### Iterations (desktop)
- timeline from `history[]`: iteration, time, models used, verdict, summary, cost, note
- thumbnail per iteration: `{files_base}/out/iter-{NNN}/render_iso.png` (NNN = zero-padded 3 digits)
- **compare** two iterations side by side (renders + `out/iter-NNN/report.json` + script diff from
  `out/iter-NNN/part.py`)
- **roll back** → `POST .../rollback/{iteration}` → job (restores that script and rebuilds)

### Actions 📱
- **Approve** → `POST .../approve` → writes the STL to the print output folder (`CADPIPE_PRINT_OUT`,
  `<filament>/<project>/<part>[__xN].stl`) and commits the part's sources to git. Needs a filament set; show
  the returned path (relative to the output folder). Disabled while a job runs.
- **Unqueue** (when queued) → `POST .../unqueue` → deletes the file if it is still there, status back to `review`
- **Mark printed** (when queued) → `POST .../printed` → `{"ok": true}`. Status only; the file stays in the
  output folder until I delete it there.
- downloads: `{files_base}/out/part.stl`, `part.step`
- script view (read-only, desktop) → `GET .../script`

On mobile, the order is: header, renders, review, chat, approve. Spec, parameters, iterations,
3D viewer and diffs can be hidden behind "more" or left to desktop.

## 5. Queue 📱

**Purpose:** see what to print, grouped the way I'll print it.

The queue is whatever STLs are currently in the print output folder. That folder is synced to my devices
through Nextcloud (one way); I delete files there after printing and they drop out of this list. There is
no "printed" state on this page.

- `GET /api/queue?group_by=filament|project`
- toggle grouping by **filament** (default) or **project**
- per group: items with part, project, filament, copies, file path (relative to the output folder); link to
  Part page
- per item: **mark printed** (`POST /api/projects/{p}/parts/{part}/printed`, sets the part status only; say
  that the file stays until deleted), download STL (`/print-out/{path}`)
- show the filament list (`filaments` in the response) so I can see what's loaded vs. what's queued

## 6. Settings

**Purpose:** manage profiles (API key + model and settings per role) and API keys (OpenRouter or Mistral); see spend.

- **Profiles:** `GET /api/settings/profiles` → `default` (profile id), `profiles[]` (`id`, `name`, `default`,
  `keys` = names of the keys it uses, `roles` = per role `key`, `key_name`, `provider`, `model`, settings), `definitions` (label, required input/output, default
  settings per role), `setting_choices` (allowed values for `reasoning_effort`, `quality`).
  - **Add profile** → `POST /api/settings/profiles {name, key}`; starts with the default profile's models (or the
    provider's defaults from `models.yaml` when the key is of another provider). Changing a profile's key to
    another provider resets the models that belong to the old one.
  - per profile: **Rename or change key** →
    `PATCH .../profiles/{id} {name, key?}` (`key` puts one key on every stage); **Remove** → `DELETE .../profiles/{id}`.
- **API keys:** `GET /api/settings/keys` → `[{id, name, provider, provider_label, masked (last 4 characters),
  used_by[]}]`. The secret is never sent to the browser. **Add key** → `POST /api/settings/keys {name, key,
  provider?}` (provider `openrouter` | `mistral`, detected from the key if empty; the first key also creates the
  profile "Default"); **Rename or replace** → `PATCH /api/settings/keys/{id} {name, key?, provider?}`; **Remove** →
  `DELETE` (refused while a profile uses it).
- per role: a **key dropdown** and next to it (stacked on phones) a **model dropdown** from
  `GET /api/settings/available-models/{role}?provider=` (the provider of the key picked for that role; switching
  the key reloads the list; for image models it says how many reference photos the model takes; already filtered to models
  that can do that role, e.g. vision for spec/reviewer, image output for concept_image), showing name,
  price in/out per 1M tokens, context length; searchable. "Refresh list" → `?refresh=true`.
- per role: the extra settings from `definitions[role].settings` (temperature, runs, ideas_per_run, keep,
  quality, top_n, reasoning_effort, max_iterations) as appropriate inputs
- **Save models** (per profile) → `PATCH /api/settings/profiles/{id} {roles: {role: {key, model, ...}}}`.
- **Spend:** `GET /api/spend` → `local` (this month: total, calls, by profile, by role, by model, by key) and `keys[]`
  (`name`, `provider`, `openrouter`: `usage_monthly`, `limit`, `limit_remaining`, `limit_reset`, or `error`; a
  Mistral key has a `note` instead: Mistral has no usage endpoint, so its spend is the local estimate)
- server health: `GET /api/health` (`api_keys`, `profiles` = counts)

## Other endpoints

- `GET /api/meta`: statuses, role definitions, filaments, printer data (useful at startup)
- `GET /api/jobs?project=&part=&limit=`: job history (a small "activity" view is nice to have)
