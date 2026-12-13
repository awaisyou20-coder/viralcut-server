# viralcut-ai slim server

Slim FastAPI backend for the viralcut-ai frontend hosted on GitHub Pages
(https://awaisyou20-coder.github.io/viralcut-ai/). GitHub Pages only serves
the static UI; this server provides the `/api/...`, `/media/clips/...` and
`/ws` endpoints the UI calls. Without it the UI shows
`Unexpected token '<' ... is not valid JSON` because `/api` returns the
GitHub Pages HTML 404 page.

## What was slimmed vs the original

- Transcription: `faster-whisper` tiny/base int8, 1 CPU thread, greedy
  decoding, 5-minute audio chunking. No torch / openai-whisper.
  Model sizes above `base` are clamped to `base`; default is `tiny`.
- Reframing: static centre crop. No OpenCV face tracking, so wide
  two-shots crop between speakers.
- Audio dynamics: stdlib only (no numpy in our code).
- Rendering: 720x1280 (was 1080x1920), libx264 ultrafast, 1 thread,
  no NVENC attempt. Captions still burned in with libass (DejaVu Sans).
- Dropped: comtypes (Windows-only), scipy, opencv, tiktoken, aiofiles.
- `av>=12,<14` is pinned: faster-whisper 1.2.x `decode_audio` passes
  `metadata_errors=` which newer PyAV removed.
- CORS allows only `https://awaisyou20-coder.github.io` by default
  (override with `CORS_ORIGINS`, comma-separated).
- `open-folder` returns a message instead of opening Explorer (no desktop
  on a server). Everything else matches the original API shapes.

Endpoints: `GET /`, `GET /api/system/status`, `GET /api/jobs`,
`GET /api/jobs/{id}`, `POST /api/jobs/upload`, `POST /api/jobs/youtube`,
`POST /api/jobs/{id}/cancel`, `POST /api/jobs/{id}/open-folder`,
`GET /api/jobs/{id}/download-all`, `GET /api/clips/{id}`,
`GET /api/clips/{id}/download`, `GET /media/clips/{file}`, `WS /ws`.

## Local test (verified 2026-12-13)

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
DATA_DIR=/tmp/vc-data WHISPER_THREADS=1 \
  .venv/bin/uvicorn backend.main:app --host 127.0.0.1 --port 18000
curl http://127.0.0.1:18000/api/system/status
# upload a 75 s 854x480 sample, target 15 s, max 3 clips, captions on
```

Result on this VM (4 vCPU, but whisper/ffmpeg pinned to 1 thread):
job completed in **24-27 s**, produced **3 captioned 720x1280 clips**
(15.9 s / 24.5 s / 26.1 s), all downloadable; download-all zip,
`/media/clips/...`, cancel, open-folder, invalid-YouTube rejection and
the `/ws` websocket were also checked. Peak process-tree RSS during the
job was **354-402 MB**; idle RSS with the tiny model loaded ~234 MB.
First-ever run also downloads the tiny model (~75 MB, took ~42 s here);
the Dockerfile pre-downloads it at build time instead.

## Is free hosting (512 MB / ~0.1 vCPU) realistic?

Borderline yes for short videos, no for long podcasts:

- RAM: peak ~0.35-0.40 GB fits in 512 MB with ~110 MB headroom.
  Chunked transcription keeps long-audio memory bounded, but a second
  simultaneous job would OOM — the engine already runs 1 job at a time.
- CPU: the 75 s test used roughly 20 CPU-seconds. At 0.1 vCPU that is
  ~3-8 minutes wall time for a 75 s source / 3 clips. A 10-minute source
  is plausibly 10-25 minutes (transcription + rendering); a 54-minute
  podcast is not realistic on free tier (likely 1+ hour, plus a ~116 MB
  upload). Keep sources under ~10 minutes, prefer `tiny`, max 3 clips.
- Render free specifics: service spins down after ~15 min idle
  (first request then takes ~1 min to wake), 750 instance-hours/month,
  ephemeral disk — **clips and job history disappear on restart/redeploy,
  so download clips promptly**. Polling from the open UI keeps it awake
  during a job.
- YouTube downloads (yt-dlp) from datacenter IPs are often bot-blocked by
  YouTube; that path is implemented but was **not** live-tested. Uploads
  are the reliable path.
- This API has **no login**. Anyone who learns the backend URL can upload
  videos and burn the free quota. CORS only stops other websites, not
  direct calls. Do not share the backend URL publicly; add a token check
  before wider use.

## Deploy on Render free tier

Prerequisite: this folder in a GitHub repo (e.g. a `server/` folder or its
own repo) and a free Render account (sign up at render.com with GitHub;
no card needed for the free web service).

1. Render dashboard → **New → Web Service** → connect the GitHub repo.
2. Runtime: **Docker**. If this folder is a subfolder, set
   **Root Directory** to it. Instance type: **Free**.
3. Environment variables: `CORS_ORIGINS=https://awaisyou20-coder.github.io`
   (already the Dockerfile default), `WHISPER_THREADS=1`.
   Do not set `PORT` — Render injects it; the Dockerfile binds `0.0.0.0:$PORT`.
4. Create the service and wait for the build (pip install + tiny model
   download happen at build time). Note the URL, e.g.
   `https://viralcut-ai-server.onrender.com`.
5. Verify: open `https://<your-service>.onrender.com/api/system/status`
   — it must return JSON with `"status":"ready"`.

(Or use the included `render.yaml`: New → Blueprint → pick the repo.)

## Point the GitHub Pages frontend at this backend

The current Pages build calls relative `/api/...`, `/media/...` and
`wss://<pages-host>/ws`, which can never reach this server. The frontend
must be rebuilt with the backend origin, e.g. add
`const API = import.meta.env.VITE_API_BASE ?? ''` and prefix every
`fetch('/api...')`, the clip `videoUrl`/`downloadUrl`, the download-all
`href`, and build the websocket URL from `API` (`https`→`wss`). Then
`VITE_API_BASE=https://<your-service>.onrender.com npm run build` and
publish the new `dist` to the `gh-pages` branch. Until that rebuild is
published, the Pages site will keep showing the JSON error even with the
backend deployed.
