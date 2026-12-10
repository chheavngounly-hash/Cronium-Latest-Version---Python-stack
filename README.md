# Cronium — Python backend

The Express/TypeScript server (`server.ts`) is replaced by a **Python (FastAPI)** backend.
The React UI is **unchanged** — you chose to keep the existing UI build so the screens and
workflows are exactly the prototype's. (Browsers only execute JavaScript, so a pixel-exact UI
cannot itself be Python.)

```
app/                 Python backend (FastAPI)
  main.py            app factory: /health, /healthz, /cronium-prototype.html, routers, static
  routes/ai.py       POST /api/ai/edit-profile | /invite-note | /create-group  (Gemini)
  routes/feedback.py POST /api/feedback  (CSV log + optional Power Automate / Apps Script relay)
  static.py          serves frontend/dist: gzip, cache headers, SPA fallback, /api 404s
  gemini.py          Gemini client + error classification
  config.py          env + port resolution
run.py               entry point:  python run.py [--port N]
frontend/            the original React/Vite/Tailwind app (source untouched)
tests/               pytest suite (51 tests)
Dockerfile           builds the UI, then runs the Python server
```

## Run it

```bash
# 1. build the UI once (needs Node 20+)
cd frontend && npm ci && npm run build && cd ..

# 2. run the backend (Python 3.10+)
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # then export GEMINI_API_KEY=... (the app reads real env vars, not .env)
python run.py               # http://localhost:3000
```

Port: `--port N` > `PORT` > `DEFAULT_APP_PORT` > 3000.

**Frontend development** (hot reload): `python run.py --port 8000` and, in `frontend/`,
`npm run dev` — Vite proxies `/api` to `127.0.0.1:8000` (override with `CRONIUM_API_PROXY`).

**Tests**: `pip install -r requirements-dev.txt && pytest`

**Deploy**: `docker build -t cronium . && docker run -p 3000:3000 -e GEMINI_API_KEY=... cronium`
(on Railway, a Dockerfile in the repo root is picked up automatically; set `GEMINI_API_KEY`
and optionally `FEEDBACK_WEBHOOK_URL`).

## Why is `cronium-prototype.html` in `frontend/`?

Tailwind v4 auto-scans every file under the Vite root for class names. In your original project
that included `cronium-prototype.html` (14 MB), which contributed ~250 extra utility rules to the
generated CSS. Keeping the file inside `frontend/` makes the production build **byte-identical**
to your original (all 297 files in `dist/` have identical SHA-256). Move it out and the CSS
shrinks slightly; the app's own source never references those classes, but you'd no longer have
a bit-exact build. The Python server still serves it at `/cronium-prototype.html`.

## Notes / known differences from the Express server

- Malformed (400) and oversized >128 KB (413) JSON bodies return a JSON `{"error": ...}` body
  instead of Express's HTML error page. Status codes are the same.
- The text after "Could not … with AI:" for malformed model output comes from Python's JSON
  parser / the Python SDK instead of Node's.
- `PORT` is always honoured (the Node server ignored it unless `NODE_ENV=production`).
- Gemini `thinkingLevel` and `responseSchema` are sent as raw REST JSON (`extra_body`) because
  google-genai 3.8.0's typed fields serialise differently from the Node SDK
  (`thinking_level`, an injected `property_ordering`). `tests/test_gemini_request.py` pins this.
- `GEMINI_MODEL` defaults to `gemini-4-hydrogen`, copied from `server.ts`. I could not verify
  that this model id exists; set `GEMINI_MODEL` if your key needs a different one.
- Firebase (profile/device sync) is still client-side code inside the UI bundle, as before.
  Firestore rules and their test live in `frontend/`.
- `bun.lock` was dropped (it listed the removed server dependencies); `package-lock.json` is the
  lockfile now. `.aistudio/` (agent screenshots/notes) was not carried over.
