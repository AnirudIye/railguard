"""Read-only view of the model inventory for the scorer (spec 4.1). M0 serves health only."""

from fastapi import FastAPI

app = FastAPI(title="railguard-registry-api")


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok"}
