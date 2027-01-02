# Notes OS backend: the CLI and the capture server (`notesos serve`) in one image.
# The Chrome extension is not part of the image; it runs in your browser and talks to this server.

# Stay on 3.12, the version CI tests: onnxruntime (used by faster-whisper) has no build for 3.15 yet.
FROM python:3.15-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_DEFAULT_TIMEOUT=120

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg tesseract-ocr \
    && rm -rf /var/lib/apt/lists/*

RUN useradd --create-home --uid 1000 notesos

WORKDIR /app
# Dependencies first, in their own layer, so code changes don't download them again.
COPY pyproject.toml README.md LICENSE ./
COPY notesos/__init__.py ./notesos/__init__.py
RUN pip install --retries 10 .
COPY notesos ./notesos
RUN pip install --no-deps .

USER notesos
# The token lives in ~/.notesos, the Whisper model in ~/.cache; both are volumes in docker-compose.yml.
RUN mkdir -p /home/notesos/.notesos /home/notesos/.cache

# config.yaml, jobs/ and notes/ are read and written in here (a project folder, see notesos/config.py).
ENV NOTESOS_DIR=/data
WORKDIR /data

EXPOSE 8765

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request as u; u.urlopen(u.Request('http://127.0.0.1:8765/health', headers={'Host': '127.0.0.1:8765'}), timeout=3)"

ENTRYPOINT ["notesos"]
CMD ["serve", "--host", "0.0.0.0"]
