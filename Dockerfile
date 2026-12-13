FROM python:3.12-slim

# ffmpeg for cutting/rendering, fonts for burned-in captions
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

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

# Render (and most hosts) inject $PORT; default for local runs.
CMD ["sh", "-c", "uvicorn backend.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1"]
