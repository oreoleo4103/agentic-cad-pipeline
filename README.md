# agentic-cad-pipeline

Self-hosted pipeline from idea to printed part: LLM idea generation → agentic parametric CAD
(build123d) → print queue folders. Runs on the home server, used through a website on the tailnet.

- `VISION.md`: why and how
- `ARCHITECTURE.md`: how it fits together
- `PROGRESS.md`: done / TODO

## Layout

```
app/        code (server, web, agents, deploy)
projects/   one folder per project: context, ideas, parts
print/      filaments.md, printer.yaml (STLs go to $CADPIPE_PRINT_OUT, default print/out/)
```

## Run locally

```bash
cd app/server
uv venv --python 3.12 && uv pip install -e ".[dev]"
uv run pytest                                   # no API key needed
OPENROUTER_API_KEY=sk-or-... uv run python -m cadpipe   # http://127.0.0.1:8420/api/health
```

Server install: `app/deploy/SETUP.md`. Frontend spec: `app/web/FRONTEND.md`.
