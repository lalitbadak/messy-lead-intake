import os

import psycopg
from fastapi import FastAPI, HTTPException

from csv_upload import router as csv_upload_router
from dashboard import router as dashboard_router
from intake import router as intake_router
from lead_detail import router as lead_detail_router
from lead_form import router as lead_form_router
from webhook_settings import router as webhook_settings_router

app = FastAPI(title="Messy Lead Intake & Triage")

app.include_router(dashboard_router)
app.include_router(intake_router)
app.include_router(lead_form_router)
app.include_router(csv_upload_router)
app.include_router(lead_detail_router)
app.include_router(webhook_settings_router)


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/health/db")
def database_health():
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        raise HTTPException(
            status_code=503,
            detail="Database connection is not configured",
        )

    try:
        with psycopg.connect(database_url, connect_timeout=5) as connection:
            connection.execute("SELECT 1").fetchone()
    except psycopg.Error:
        raise HTTPException(
            status_code=503,
            detail="Database connection failed",
        ) from None

    return {"database": "ok"}