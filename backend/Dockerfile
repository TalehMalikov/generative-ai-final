# Same pinned base image the challenge's transcriber uses, so it is downloaded only once.
FROM python:3.12.7-slim-bookworm@sha256:60d9996b6a8a3689d36db740b49f4327be3be09a21122bd02fb8895abb38b50d

# Print log lines immediately instead of buffering them.
ENV PYTHONUNBUFFERED=1
WORKDIR /srv

# Dependencies first, so code changes do not reinstall them.
# The AI image (compose.yaml, indexer) installs requirements-ai.txt instead.
ARG REQUIREMENTS=requirements.txt
COPY requirements*.txt .
RUN pip install --no-cache-dir -r ${REQUIREMENTS}

# The AI image also downloads its embedding model now, so it starts without the internet.
ARG EMBEDDING_MODEL=""
RUN if [ -n "$EMBEDDING_MODEL" ]; then python -c "import sys; from fastembed import TextEmbedding; \
    TextEmbedding(sys.argv[1], cache_dir='/srv/models')" "$EMBEDDING_MODEL"; fi
COPY app ./app

# Run as an ordinary user, not root.
RUN useradd --system --uid 10001 app && mkdir -p /srv/models && chown -R app /srv/models
USER app

# Which service runs is the argument, e.g. processor (compose.yaml sets it).
ENTRYPOINT ["python", "-m", "app"]
