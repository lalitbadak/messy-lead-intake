import logging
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


CSV_LOCK_GROUP = 41821
MAX_CONCURRENT_CSV_ROWS = 2

logger = logging.getLogger(__name__)


def acquire_csv_processing_slot():
    connection = psycopg.connect(
        os.environ["DATABASE_URL"],
        connect_timeout=5,
    )
    acquired = False

    try:
        for slot in range(1, MAX_CONCURRENT_CSV_ROWS + 1):
            row = connection.execute(
                "SELECT pg_try_advisory_xact_lock(%s, %s)",
                (CSV_LOCK_GROUP, slot),
            ).fetchone()

            if row and row[0]:
                acquired = True
                return connection

        return None
    finally:
        if not acquired:
            connection.close()


def release_csv_processing_slot(connection):
    try:
        connection.rollback()
    finally:
        connection.close()


@router.post("/api/bulk/row")
async def submit_csv_row(request: Request):
    connection = None

    try:
        connection = await run_in_threadpool(acquire_csv_processing_slot)

        if connection is None:
            return JSONResponse(
                {"error": "CSV processing is busy. Try again in a moment."},
                status_code=429,
                headers={**NO_CACHE, "Retry-After": "5"},
            )

        slot_reserved = await run_in_threadpool(reserve_csv_row_slot)
        if not slot_reserved:
            return JSONResponse(
                {"error": "The CSV processing limit was reached. Try again in a minute."},
                status_code=429,
                headers={**NO_CACHE, "Retry-After": "60"},
            )

        return await ingest(request)

    except (KeyError, psycopg.Error):
        logger.exception("CSV row processing failed.")
        return JSONResponse(
            {"error": "CSV processing is temporarily unavailable. Try again shortly."},
            status_code=503,
            headers=NO_CACHE,
        )

    finally:
        if connection is not None:
            try:
                await run_in_threadpool(release_csv_processing_slot, connection)
            except psycopg.Error:
                logger.exception("Could not release the CSV processing slot cleanly.")