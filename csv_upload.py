import os

import psycopg
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from bulk_csv import read_lead_csv
from intake import ingest

router = APIRouter()

MAX_CSV_BYTES = 3 * 1024 * 1024
CSV_ROWS_PER_MINUTE = 50
NO_CACHE = {"Cache-Control": "no-store"}


def reserve_csv_row_slot() -> bool:
    with psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=5) as db:
        slot = db.execute(
            """
            INSERT INTO rate_limits (ip, window_start, count)
            VALUES ('bulk_csv', date_trunc('minute', now()), 1)
            ON CONFLICT (ip, window_start)
            DO UPDATE SET count = rate_limits.count + 1
            WHERE rate_limits.count < %s
            RETURNING count
            """,
            (CSV_ROWS_PER_MINUTE,),
        ).fetchone()

    return slot is not None


@router.post("/api/bulk/parse")
async def parse_csv_upload(request: Request):
    content_type = request.headers.get("content-type", "").lower()
    if "multipart/form-data" in content_type:
        return JSONResponse(
            {"error": "Send the raw CSV file in the request body instead of multipart form data."},
            status_code=415,
            headers=NO_CACHE,
        )

    file_contents = bytearray()

    async for chunk in request.stream():
        if len(file_contents) + len(chunk) > MAX_CSV_BYTES:
            return JSONResponse(
                {"error": "The CSV exceeds 3 MB. Split it into smaller files."},
                status_code=413,
                headers=NO_CACHE,
            )
        file_contents.extend(chunk)

    try:
        rows = await run_in_threadpool(read_lead_csv, bytes(file_contents))
    except ValueError as error:
        return JSONResponse(
            {"error": str(error)},
            status_code=400,
            headers=NO_CACHE,
        )

    return JSONResponse({"rows": rows}, headers=NO_CACHE)


@router.post("/api/bulk/row")
async def submit_csv_row(request: Request):
    try:
        slot_reserved = await run_in_threadpool(reserve_csv_row_slot)
    except (KeyError, psycopg.Error):
        return JSONResponse(
            {"error": "CSV processing is temporarily unavailable. Try again shortly."},
            status_code=503,
            headers=NO_CACHE,
        )

    if not slot_reserved:
        return JSONResponse(
            {"error": "The CSV processing limit was reached. Try again in a minute."},
            status_code=429,
            headers={**NO_CACHE, "Retry-After": "60"},
        )

    return await ingest(request)