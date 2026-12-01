import os

import psycopg
from intake import router
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse

app = FastAPI()

app.include_router(router)


@app.get("/", response_class=HTMLResponse)
def home():
    return "<h1>Messy Lead Intake &amp; Triage</h1>"


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/health/db")
def database_health():
    database_url = os.getenv("DATABASE_URL")

    if not database_url:
        raise HTTPException(
            status_code=503, detail="Database connection is not configured"
        )

    try:
        with psycopg.connect(database_url, connect_timeout=5) as connection:
            connection.execute("SELECT 1").fetchone()
    except psycopg.Error:
        raise HTTPException(
            status_code=503, detail="Database connection failed"
        ) from None

    return {"database": "ok"}