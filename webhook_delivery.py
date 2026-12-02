import logging
import os
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from starlette.concurrency import run_in_threadpool
from yarl import URL

from webhook_sender import WebhookResult, send_webhook
from webhook_settings import SETTING_KEY

DELIVERY_EVENTS = {
    "AUTO_QUALIFIED": "lead.auto_qualified",
    "APPROVED": "lead.approved",
}

IN_PROGRESS = "Delivery in progress."
logger = logging.getLogger(__name__)


def destination_label(destination: str | None) -> str:
    if not destination:
        return "Not configured"

    try:
        return URL(destination).raw_host or "Invalid destination"
    except ValueError:
        return "Invalid destination"


def reserve_delivery(lead_id: UUID | str, retry: bool):
    with psycopg.connect(
        os.environ["DATABASE_URL"],
        connect_timeout=5,
        row_factory=dict_row,
    ) as db:
        # Lock the lead while checking and assigning the next attempt number.
        lead = db.execute(
            """
            SELECT id, source, status, extracted_current, enrichment,
                   routing_reason, created_at
            FROM leads
            WHERE id = %s
            FOR UPDATE
            """,
            (lead_id,),
        ).fetchone()

        if lead is None or lead["status"] not in DELIVERY_EVENTS:
            return None

        event = DELIVERY_EVENTS[lead["status"]]

        previous = db.execute(
            """
            SELECT attempt, error,
                   created_at > now() - interval '30 seconds' AS recent
            FROM webhook_deliveries
            WHERE lead_id = %s AND event = %s
            ORDER BY attempt DESC
            LIMIT 1
            """,
            (lead_id, event),
        ).fetchone()

        if retry:
            if previous is None or previous["error"] is None:
                return None
            if previous["error"] == IN_PROGRESS and previous["recent"]:
                return None
        elif previous is not None:
            return None

        setting = db.execute(
            "SELECT value FROM settings WHERE key = %s",
            (SETTING_KEY,),
        ).fetchone()
        destination = setting["value"] if setting else None

        attempt_number = previous["attempt"] + 1 if previous else 1
        delivery = db.execute(
            """
            INSERT INTO webhook_deliveries
                (lead_id, event, attempt, url_masked, error)
            VALUES (%s, %s, %s, %s, %s)
            RETURNING id
            """,
            (
                lead_id,
                event,
                attempt_number,
                destination_label(destination),
                IN_PROGRESS,
            ),
        ).fetchone()

        payload = {
            "event": event,
            "lead_id": str(lead["id"]),
            "source": lead["source"],
            "status": lead["status"],
            "extracted": lead["extracted_current"],
            "enrichment": lead["enrichment"],
            "routing_reason": lead["routing_reason"],
            "created_at": lead["created_at"].isoformat(),
        }

        return delivery["id"], destination, payload


def finish_delivery(delivery_id: int, result: WebhookResult) -> None:
    with psycopg.connect(
        os.environ["DATABASE_URL"],
        connect_timeout=5,
    ) as db:
        db.execute(
            """
            UPDATE webhook_deliveries
            SET status_code = %s, error = %s, duration_ms = %s
            WHERE id = %s
            """,
            (result.status_code, result.error, result.duration_ms, delivery_id),
        )


async def deliver_lead_webhook(
    lead_id: UUID | str,
    *,
    retry: bool = False,
) -> WebhookResult | None:
    try:
        reservation = await run_in_threadpool(reserve_delivery, lead_id, retry)
        if reservation is None:
            return None

        delivery_id, destination, payload = reservation

        if destination:
            result = await send_webhook(destination, payload)
        else:
            result = WebhookResult(
                status_code=None,
                error="No webhook destination is configured.",
                duration_ms=0,
            )

        await run_in_threadpool(finish_delivery, delivery_id, result)
        return result

    except (KeyError, psycopg.Error) as error:
        logger.warning(
            "Webhook delivery storage failed for lead %s (%s).",
            lead_id,
            type(error).__name__,
        )

        if retry:
            raise

        return WebhookResult(
            status_code=None,
            error="The webhook attempt or its outcome could not be recorded.",
            duration_ms=0,
        )