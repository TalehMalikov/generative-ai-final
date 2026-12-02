# api.py
#
# The HTTPS API. For now only the health check.
##

# =============================================================================
# REFERENCES
# =============================================================================
# [0] CONTRACT.md, GET /v1/health: 200 with {"status": "ok"} once ready for phones

from fastapi import FastAPI

app = FastAPI()


@app.get("/v1/health")
async def health():
    """
    The endpoint for the health check.
    The API starts only after Postgres and the ingest port are ready, so "ok" means ready.
    """
    # [0]
    return {"status": "ok"}

### EOF
