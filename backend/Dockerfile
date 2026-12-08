# Same pinned base image the challenge's transcriber uses, so it is downloaded only once.
FROM python:3.12.7-slim-bookworm@sha256:60d9996b6a8a3689d36db740b49f4327be3be09a21122bd02fb8895abb38b50d

# Print log lines immediately instead of buffering them.
ENV PYTHONUNBUFFERED=1
WORKDIR /srv

# Dependencies first, so code changes do not reinstall them.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app

# Run as an ordinary user, not root.
RUN useradd --system --uid 10001 app
USER app

# Which service runs is the argument, e.g. processor (compose.yaml sets it).
ENTRYPOINT ["python", "-m", "app"]
