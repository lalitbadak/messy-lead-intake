import asyncio
import hashlib
import json
import os
import re
import unicodedata
from time import monotonic
from uuid import uuid4

import psycopg
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from psycopg.types.json import Jsonb
from starlette.concurrency import run_in_threadpool
from yarl import URL

from email_check import (
    DISPOSABLE_EMAIL_DOMAINS,
    FREE_EMAIL_DOMAINS,
    check_email_domain,
)
from extraction import OPTIONAL_FIELDS, extract_lead, fallback
from routing import route_lead
from webhook_delivery import deliver_lead_webhook
from website_check import (
    UnsafeWebsiteTarget,
    check_website,
    normalize_company_domain,
)

router = APIRouter()

MAX_BODY_BYTES = 100 * 1024
MAX_TEXT_LENGTH = 10_000
SOURCES = {"email", "form", "dm", "transcript"}

EXCLUDED_COMPANY_DOMAINS = FREE_EMAIL_DOMAINS | DISPOSABLE_EMAIL_DOMAINS | {
    "linkedin.com", "facebook.com", "instagram.com",
    "whatsapp.com", "wa.me", "bit.ly",
}


def is_excluded_company_domain(host):
    return any(
        host == excluded or host.endswith("." + excluded)
        for excluded in EXCLUDED_COMPANY_DOMAINS
    )


def message_mentions_hostname(raw_text, host):
    display_host = URL.build(scheme="https", host=host).host or host
    candidates = {host, display_host, f"www.{host}", f"www.{display_host}"}
    return any(
        re.search(
            rf"(?<![\w.-]){re.escape(candidate)}(?![\w-]|\.[\w-])",
            raw_text,
            flags=re.IGNORECASE,
        )
        for candidate in candidates
    )


def choose_company_domain(extracted, raw_text, email_check):
    if email_check.domain and email_check.domain_valid and not email_check.is_free_email:
        host = email_check.domain.removeprefix("www.")
        if not is_excluded_company_domain(host):
            return host, None

    candidate = extracted["company_domain"]
    if not candidate or not candidate.strip():
        return None, None

    try:
        host = normalize_company_domain(candidate).removeprefix("www.")
    except UnsafeWebsiteTarget as error:
        return None, str(error)
    except ValueError:
        return None, "Company domain is invalid"

    if is_excluded_company_domain(host):
        return None, "Company domain is a free email provider or shared platform"

    if not message_mentions_hostname(raw_text, host):
        return None, "Company domain does not appear in the original message"

    return host, None


async def enrich_lead(extracted, raw_text):
    started = monotonic()
    email = await check_email_domain(extracted["email"])
    email_duration_ms = round((monotonic() - started) * 1000)

    started = monotonic()
    company_domain, domain_error = choose_company_domain(extracted, raw_text, email)
    extracted["company_domain"] = company_domain
    extracted["missing_fields"] = [
        field for field in OPTIONAL_FIELDS if extracted[field] is None
    ]

    website = await check_website(company_domain)
    website_duration_ms = round((monotonic() - started) * 1000)

    errors = [
        message
        for message in (email.error, domain_error, website.error, website.note)
        if message
    ]
    enrichment = {
        "domain_valid": email.domain_valid,
        "is_free_email": email.is_free_email,
        "website_live": website.website_live,
        "website_status_code": website.status_code,
        "website_title": website.title,
        "enrichment_errors": errors,
    }

    events = [
        (
            "enrichment.email",
            "warn" if email.error else "ok",
            {
                "domain": email.domain,
                "domain_valid": email.domain_valid,
                "is_free_email": email.is_free_email,
                "error": email.error,
            },
            email_duration_ms,
        ),
        (
            "enrichment.website",
            "warn" if domain_error or website.error or website.note else "ok",
            {
                "company_domain": company_domain,
                "website_live": website.website_live,
                "status_code": website.status_code,
                "title": website.title,
                "domain_error": domain_error,
                "error": website.error,
                "note": website.note,
            },
            website_duration_ms,
        ),
    ]

    return enrichment, events


async def analyze_lead(raw_text):
    try:
        extraction = await extract_lead(raw_text)
    except Exception:
        extraction = fallback([
            {"model": os.getenv("LLM_MODEL"), "outcome": "internal_error"}
        ])

    try:
        enrichment, events = await enrich_lead(extraction.fields, raw_text)
    except Exception:
        extraction.fields["company_domain"] = None
        extraction.fields["missing_fields"] = [
            field for field in OPTIONAL_FIELDS if extraction.fields[field] is None
        ]
        enrichment = {
            "domain_valid": False,
            "is_free_email": False,
            "website_live": False,
            "website_status_code": None,
            "website_title": None,
            "enrichment_errors": ["Enrichment could not be completed"],
        }
        events = [
            ("enrichment.failed", "error", {"reason": "Unexpected enrichment error"}, None)
        ]

    return extraction, enrichment, events


def save_lead(source, raw_text, external_id):
    normalized = unicodedata.normalize("NFKC", raw_text).lower()
    normalized = " ".join(normalized.split())
    content_hash = hashlib.sha256(normalized.encode("utf-8")).hexdigest()

    database_url = os.environ["DATABASE_URL"]
    lead_id = str(uuid4())

    with psycopg.connect(database_url, connect_timeout=5) as db:
        inserted = db.execute(
            """
            INSERT INTO leads (id, source, raw_text, external_id, content_hash, status)
            VALUES (%s, %s, %s, %s, %s, 'PROCESSING')
            ON CONFLICT (content_hash) DO NOTHING
            RETURNING id
            """,
            (lead_id, source, raw_text, external_id, content_hash),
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
            (lead_id, Jsonb({"source": source})),
        )

    extraction, enrichment, processing_events = asyncio.run(analyze_lead(raw_text))
    extracted = extraction.fields

    status, reason = route_lead(
        raw_text,
        extracted,
        enrichment,
        extraction_failed=extraction.failed,
        has_actionable_request=extraction.has_actionable_request,
    )

    

    result = {
        "lead_id": lead_id,
        "status": status,
        "extracted": extracted,
        "enrichment": enrichment,
        "routing_reason": reason,
    }

    processing_events.append((
        "routing.decision",
        "ok",
        {
            "status": status,
            "reason": reason,
            "intent": extracted["intent"],
            "confidence_score": extracted["confidence_score"],
        },
        None,
    ))

    with psycopg.connect(database_url, connect_timeout=5) as db:
        finalized = db.execute(
            """
            UPDATE leads
            SET status = %s,
                extracted_original = %s,
                extracted_current = %s,
                extraction_meta = %s,
                enrichment = %s,
                routing_reason = %s,
                ingest_response = %s,
                updated_at = now()
            WHERE id = %s AND status = 'PROCESSING'
            RETURNING id
            """,
            (
                status,
                Jsonb(extracted),
                Jsonb(extracted),
                Jsonb({"extraction_failed": extraction.failed}),
                Jsonb(enrichment),
                reason,
                Jsonb(result),
                lead_id,
            ),
        ).fetchone()

        if finalized is None:
            return 503, {"error": "Please try again", "code": "not_available"}

        for attempt in extraction.attempts:
            level = "ok" if attempt["outcome"] == "validated" else "warn"
            db.execute(
                """
                INSERT INTO lead_events (lead_id, step, level, detail, duration_ms)
                VALUES (%s, 'extraction.attempt', %s, %s, %s)
                """,
                (lead_id, level, Jsonb(attempt), attempt.get("duration_ms")),
            )

        for step, level, detail, duration_ms in processing_events:
            db.execute(
                """
                INSERT INTO lead_events (lead_id, step, level, detail, duration_ms)
                VALUES (%s, %s, %s, %s, %s)
                """,
                (lead_id, step, level, Jsonb(detail), duration_ms),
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

    return await process_lead_data(data)


async def process_lead_data(data):
    raw_text = data.get("raw_text") if isinstance(data, dict) else None
    if isinstance(raw_text, str):
        raw_text = "".join(
            char for char in raw_text
            if char in "\n\t" or unicodedata.category(char) not in {"Cc", "Cs"}
        ).strip()

    if not isinstance(raw_text, str) or not raw_text:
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
            {
                "error": "external_id must be text up to 200 characters",
                "code": "invalid_external_id",
            },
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

    if status == 201 and result.get("status") == "AUTO_QUALIFIED":
        await deliver_lead_webhook(result["lead_id"])

    return JSONResponse(result, status_code=status)