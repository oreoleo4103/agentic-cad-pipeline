# Vision

## Purpose

Get from "I could use a part for this" to a printed part with as little friction as possible.
Agents do the grunt work (brainstorming, modeling, rendering, checking). I make the decisions
(greenlight, approve, print).

## What it is

A self-hosted web app on my home server, reachable over my tailnet from desktop and phone, that covers:

1. **Ideas**: per-project context goes in, a curated list of printable ideas (optionally with a bit of tinkering) comes out, with concept images. I greenlight what gets built.
2. **Agentic CAD**: a greenlit idea or a sketch becomes a parametric build123d model via a fixed
   loop of agents (spec → code → render/measure → review), with me approving the result.
3. **Print queue**: approved parts land as STLs in a folder structure grouped by filament and
   project. I slice and print them myself, in bulk, one filament at a time.

## Design philosophy

- **Files are the state.** Plain folders, Markdown and git. Anything the system knows, I can read
  and edit by hand. No hidden database state that matters.
- **Deterministic orchestration, LLMs inside steps.** Code decides what runs next; models only do
  the work of a single step. That's what gives me control over which model does what.
- **Separate the maker from the checker.** The model that writes the CAD never grades its own work.
- **Parametric code-CAD.** Every dimension is a named, commented variable at the top of the script.
  Small changes need no LLM.
- **Verify against the spec, not the picture.** Concept images are style references only. Dimensions,
  interfaces, orientation and load direction live in `SPEC.md`.
- **Printability is a design input.** Orientation, layer direction vs. load, and the available
  filament are decided before modeling and checked after.
- **Human gates at the expensive or irreversible points.** Greenlight, approve, print.
- **Models are swappable.** One OpenRouter key; every role's model is a setting in the UI.
- **Small surface.** No printer control, no filament tracking system, no batch planner. A Markdown
  file and folders do the job.
- **Low clutter.** The repo top level stays readable; code lives under `app/`.

## Non-goals

- Controlling or monitoring the printer.
- Automatic batch planning / plate layout.
- Filament inventory tracking beyond a Markdown list.
- Multi-user or public access.
