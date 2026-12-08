# CAD Pipeline frontend

Preact keeps the interface small, and Vite builds static files that FastAPI can serve directly on the thin client. Hash routes support bookmarks and reloads with the existing static mount, and the browser loads Three.js only when the STL viewer opens.

## Development

From the repository root, start the configured Python environment and run:

```sh
cd app/server
python -m cadpipe
```

In another terminal:

```sh
cd app/web
npm ci
npm run dev
```

Open the URL Vite prints. It proxies both /api and /files to localhost port 8420.

## Production

In app/web run `npm ci && npm run build`. Start or restart the backend after dist/ exists, then open http://127.0.0.1:8420/. Node is only needed for development and building.
