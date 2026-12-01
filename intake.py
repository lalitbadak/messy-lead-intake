import hashlib
import json
import os
import unicodedata
from uuid import uuid4

import psycopg
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from psycopg.types.json import Jsonb
from starlette.concurrency import run_in_threadpool

router = APIRouter()

MAX_BODY_BYTES = 100 * 1024
MAX_TEXT_LENGTH = 10_000
SOURCES = {"email", "form", "dm", "transcript"}
EXTRACTION_FIELDS = (
    "contact_name", "email", "company_name", "company_domain", "budget"
)


def save_lead(source, raw_text, external_id):
    normalized = unicodedata.normalize("NFKC", raw_text).lower()
    normalized = " ".join(normalized.split())
    content_hash = hashlib.sha256(normalized.encode("utf-8")).hexdigest()

    lead_id = str(uuid4())
    extracted = dict.fromkeys(EXTRACTION_FIELDS)
    extracted.update(
        intent="UNKNOWN",
        urgency="LOW",
        summary="Pending automatic extraction",
        confidence_score=0.0,
        missing_fields=list(EXTRACTION_FIELDS),
    )
    enrichment = {
        "domain_valid": False,
        "is_free_email": False,
        "website_live": False,
        "website_status_code": None,
        "website_title": None,
        "enrichment_errors": ["Enrichment pending"],
    }
    reason = "Saved for review. Automatic extraction and enrichment are pending."
    result = {
        "lead_id": lead_id,
        "status": "NEEDS_REVIEW",
        "extracted": extracted,
        "enrichment": enrichment,
        "routing_reason": reason,
    }

    with psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=5) as db:
        inserted = db.execute(
            """
            INSERT INTO leads (
                id, source, raw_text, external_id, content_hash, status,
                extracted_original, extracted_current, enrichment,
                routing_reason, ingest_response
            )
            VALUES (%s, %s, %s, %s, %s, 'NEEDS_REVIEW', %s, %s, %s, %s, %s)
            ON CONFLICT (content_hash) DO NOTHING
            RETURNING id
            """,
            (
                lead_id, source, raw_text, external_id, content_hash,
                Jsonb(extracted), Jsonb(extracted), Jsonb(enrichment),
                reason, Jsonb(result),
            ),
        ).fetchone()

        if inserted is None:
            existing = db.execute(
                "SELECT id::text, ingest_response FROM leads WHERE content_hash = %s",
                (content_hash,),
            ).fetchone()
            if existing is None:
                return 503, {"error": "Please try again", "code": "not_available"}
            existing_id, original_response = existing
            if original_response is None:
                return 202, {
                    "lead_id": existing_id,
                    "status": "PROCESSING",
                    "duplicate": True,
                }
            return 200, {**original_response, "duplicate": True}

        db.execute(
            """
            INSERT INTO lead_events (lead_id, step, level, detail)
            VALUES (%s, 'ingest.saved', 'ok', %s)
            """,
            (lead_id, Jsonb({"source": source, "status": result["status"]})),
        )
        return 201, result


@router.post("/api/ingest")
async def ingest(request: Request):
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_BODY_BYTES:
            return JSONResponse(
                {"error": "Request exceeds 100 KB", "code": "body_too_large"},
                status_code=413,
            )
        body.extend(chunk)

    try:
        data = json.loads(body)
    except ValueError:
        return JSONResponse(
            {"error": "Send valid JSON", "code": "invalid_json"},
            status_code=400,
        )

    raw_text = data.get("raw_text") if isinstance(data, dict) else None
    if isinstance(raw_text, str):
        raw_text = "".join(
            char for char in raw_text
            if char in "\n\t" or unicodedata.category(char) not in {"Cc", "Cs"}
        ).strip()

    if not raw_text or not isinstance(raw_text, str):
        return JSONResponse(
            {"error": "raw_text must be a non-empty string", "code": "invalid_raw_text"},
            status_code=400,
        )
    if len(raw_text) > MAX_TEXT_LENGTH:
        return JSONResponse(
            {"error": "raw_text exceeds 10,000 characters", "code": "text_too_long"},
            status_code=413,
        )

    source = data.get("source")
    if not isinstance(source, str) or source not in SOURCES:
        source = "other"

    external_id = data.get("external_id")
    if external_id is not None and (
        not isinstance(external_id, str)
        or len(external_id) > 200
        or any(unicodedata.category(char) in {"Cc", "Cs"} for char in external_id)
    ):
        return JSONResponse(
            {"error": "external_id must be text up to 200 characters",
             "code": "invalid_external_id"},
            status_code=400,
        )

    try:
        status, result = await run_in_threadpool(
            save_lead, source, raw_text, external_id
        )
    except (KeyError, psycopg.Error):
        return JSONResponse(
            {"error": "Could not save the lead", "code": "database_unavailable"},
            status_code=503,
        )

    return JSONResponse(result, status_code=status)