# The website (app.py and views/), on the same pinned base image as the backend.
# Built from the repository root so it can show the docs; Dockerfile.dockerignore lets in only
# the files listed there, so .env and the data never reach the image.
FROM python:3.12.7-slim-bookworm@sha256:60d9996b6a8a3689d36db740b49f4327be3be09a21122bd02fb8895abb38b50d

# Print log lines immediately instead of buffering them.
ENV PYTHONUNBUFFERED=1
WORKDIR /srv

# Dependencies first, so code changes do not reinstall them.
COPY frontend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# The documents the site shows, under content/ with the same paths as in the repository.
COPY *.md architecture.png content/
COPY docs/diagrams content/docs/diagrams
COPY eval content/eval
COPY backend/app/rules/prompts.py content/

# The site itself.
COPY frontend/app.py frontend/simulation.html frontend/replay.json ./
COPY frontend/views views
COPY frontend/.streamlit .streamlit

# Run as an ordinary user, not root.
RUN useradd --system --uid 10001 app
USER app

# No usage statistics sent to Streamlit; listen on every interface inside Docker.
ENTRYPOINT ["streamlit", "run", "app.py", "--server.port=8501", "--server.address=0.0.0.0", \
            "--browser.gatherUsageStats=false", "--client.toolbarMode=minimal"]
