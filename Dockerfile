# Build the bgutil PO-token provider server (YouTube requires a proof-of-origin
# token for downloads from datacenter IPs; without it yt-dlp gets 403/bot walls)
FROM node:22-slim AS potbuild
RUN apt-get update \
    && apt-get install -y --no-install-recommends git ca-certificates python3 make g++ pkg-config \
        libpixman-1-dev libcairo2-dev libpango1.0-dev libjpeg-dev libgif-dev librsvg2-dev \
    && rm -rf /var/lib/apt/lists/*
RUN git clone --single-branch --branch 2.0.2 --depth 1 \
        https://github.com/Brainicism/bgutil-ytdlp-pot-provider.git /pot \
    && cd /pot/server \
    && npm ci \
    && npx tsc

FROM python:3.12-slim

# ffmpeg for cutting/rendering, fonts for burned-in captions,
# runtime libraries for the PO-token provider's canvas dependency
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg fonts-dejavu-core \
        libcairo2 libpango-1.0-0 libpangocairo-1.0-0 libjpeg62-turbo libgif7 librsvg2-2 libpixman-1-0 \
    && rm -rf /var/lib/apt/lists/*

# Node runtime + built PO-token provider server (listens on 127.0.0.1:4416)
COPY --from=potbuild /usr/local/bin/node /usr/local/bin/node
COPY --from=potbuild /pot/server /app/pot-server

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY backend ./backend

# Pre-download the tiny whisper model at build time so the first job does
# not spend its (short) free-tier life downloading it. ~75 MB.
ENV WHISPER_CACHE=/app/.whisper-cache
RUN python -c "from faster_whisper import WhisperModel; WhisperModel('tiny', device='cpu', compute_type='int8', download_root='/app/.whisper-cache')"

ENV DATA_DIR=/app/data \
    CORS_ORIGINS=https://awaisyou20-coder.github.io \
    WHISPER_THREADS=1 \
    PYTHONUNBUFFERED=1
RUN mkdir -p /app/data

# Start the PO-token provider alongside the API. Hosts inject $PORT.
CMD ["sh", "-c", "node /app/pot-server/build/main.js --port 4416 & uvicorn backend.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1"]
