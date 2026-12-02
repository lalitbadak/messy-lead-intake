import asyncio
import json
import os
from datetime import timezone
from html import escape
from time import time
from uuid import UUID

import psycopg
from fastapi import APIRouter, HTTPException
from fastapi.responses import HTMLResponse
from psycopg.rows import dict_row

from dashboard import FILTERS, NO_CACHE, STYLES, status_class

from typing import Literal

from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from extraction import OPTIONAL_FIELDS
from webhook_delivery import IN_PROGRESS, deliver_lead_webhook

router = APIRouter()

DETAIL_STYLES = """
.detail-shell {
    width: min(960px, calc(100% - 32px));
}

.detail-panel {
    padding: 18px 22px;
}

.detail-panel h2 {
    margin: 0 0 12px;
    font-size: 18px;
}

.detail-panel pre {
    margin: 0;
    padding: 12px;
    border-radius: 8px;
    background: var(--bg);
    white-space: pre-wrap;
    overflow-wrap: anywhere;
}

.detail-panel summary {
    margin-top: 12px;
    cursor: pointer;
}

.audit-event {
    padding: 12px 0;
    border-top: 1px solid var(--border);
}

.audit-event p {
    margin: 4px 0 8px;
}
"""


def safe_text(value):
    text = str(value).strip() if value is not None else ""
    return escape(text, quote=True) if text else "—"


def format_timestamp(timestamp):
    if timestamp is None:
        return "—"

    if timestamp.utcoffset() is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)

    return timestamp.astimezone(timezone.utc).strftime("%d %b %Y, %H:%M:%S UTC")


def pretty_json(value):
    if value is None:
        return "—"

    return escape(
        json.dumps(value, indent=2, ensure_ascii=False, default=str),
        quote=True,
    )


def render_event(event):
    duration = event["duration_ms"]
    duration_text = f"{duration} ms" if duration is not None else "—"

    return f"""
        <article class="audit-event">
            <strong>{safe_text(event["step"])}</strong>
            <p>
                {format_timestamp(event["ts"])} · {safe_text(event["level"])}
                · Duration: {safe_text(duration_text)}
            </p>
            <pre>{pretty_json(event["detail"])}</pre>
        </article>
    """


def render_page(title, content, status_code=200):
    return HTMLResponse(
        f"""<!doctype html>
<html lang="en">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>{safe_text(title)} | Lead Triage</title>
    <style>{STYLES}{DETAIL_STYLES}</style>
</head>
<body>
    <main class="shell detail-shell">
        <header>
            <a href="/" class="btn">Back to Dashboard</a>
            <h1>{safe_text(title)}</h1>
        </header>
        {content}
    </main>
</body>
</html>""",
        status_code=status_code,
        headers=NO_CACHE,
    )


def render_error(title, message, status_code):
    content = f"""
        <section class="panel detail-panel">
            <p>{safe_text(message)}</p>
        </section>
    """
    return render_page(title, content, status_code)


@router.get("/leads/{lead_id}", response_class=HTMLResponse)
def show_lead_detail(lead_id: UUID):
    try:
        with psycopg.connect(
            os.environ["DATABASE_URL"],
            connect_timeout=5,
            row_factory=dict_row,
        ) as db:
            lead = db.execute(
                """
                SELECT id, source, raw_text, status, created_at,
                       extracted_original, extracted_current, enrichment,
                       routing_reason
                FROM leads
                WHERE id = %s
                """,
                (lead_id,),
            ).fetchone()

            if lead is None:
                return render_error(
                    "Lead not found",
                    "This lead is no longer available.",
                    404,
                )

            events = db.execute(
                """
                SELECT ts, step, level, detail, duration_ms
                FROM lead_events
                WHERE lead_id = %s
                ORDER BY ts, id
                """,
                (lead_id,),
            ).fetchall()
            deliveries = db.execute(
                """
                SELECT event, attempt, url_masked, status_code, error,
                       duration_ms, created_at
                FROM webhook_deliveries
                WHERE lead_id = %s
                ORDER BY created_at DESC, id DESC
                """,
                (lead_id,),
            ).fetchall()
    except (KeyError, psycopg.Error):
        return render_error(
            "Lead details unavailable",
            "Please try again in a moment.",
            503,
        )

    audit_html = "".join(render_event(event) for event in events)
    if not audit_html:
        audit_html = "<p>No processing events were recorded for this lead.</p>"

    status = lead["status"]
    status_label = FILTERS.get(status, status.replace("_", " ").title())

    content = f"""
        <section class="panel detail-panel">
            <h2>Status</h2>
            <span class="badge {safe_text(status_class(status))}">
                {safe_text(status_label)}
            </span>
            <p>{safe_text(lead["routing_reason"])}</p>
            <p>Received: {format_timestamp(lead["created_at"])}</p>
            <p>Source: {safe_text(lead["source"])}</p>
            <p>Lead ID: {safe_text(lead["id"])}</p>
        </section>

        <section class="panel detail-panel">
            <h2>Original message</h2>
            <pre>{safe_text(lead["raw_text"])}</pre>
        </section>

        <section class="panel detail-panel">
            <h2>Current lead details</h2>
            <pre>{pretty_json(lead["extracted_current"])}</pre>
            <details>
                <summary>Original extraction</summary>
                <pre>{pretty_json(lead["extracted_original"])}</pre>
            </details>
        </section>

        <section class="panel detail-panel">
            <h2>Enrichment checks</h2>
            <pre>{pretty_json(lead["enrichment"])}</pre>
        </section>
       
        {render_review_form(lead)}
        {render_webhook_deliveries(deliveries)}
        {render_webhook_retry(lead["id"], deliveries)}
        <section class="panel detail-panel">
            <h2>Processing history</h2>
            {audit_html}
        </section>
    """
    return render_page("Lead Detail", content)


EDITABLE_FIELDS = {
    "contact_name",
    "email",
    "company_name",
    "company_domain",
    "intent",
}

LEAD_INTENTS = ("SALES", "PARTNERSHIP", "SUPPORT", "SPAM", "UNKNOWN")


class LeadReview(BaseModel):
    decision: Literal["APPROVED", "REJECTED"]
    edits: dict[str, str | None] = Field(default_factory=dict)
    note: str | None = Field(default=None, max_length=1000)


@router.post("/api/leads/{lead_id}/review")
def review_lead(lead_id: UUID, review: LeadReview):
    edits = {}
    for field, value in review.edits.items():
        if field not in EDITABLE_FIELDS:
            raise HTTPException(status_code=400, detail="That field cannot be edited.")

        cleaned_value = value.strip() if value is not None else ""
        if len(cleaned_value) > 2000:
            raise HTTPException(
                status_code=400,
                detail="Each edited field must be at most 2,000 characters.",
            )
        

        if field == "intent" and cleaned_value not in LEAD_INTENTS:
            raise HTTPException(status_code=400, detail="Choose a valid intent.")

        edits[field] = cleaned_value or None

    note = (review.note or "").strip() or None

    try:
        with psycopg.connect(
            os.environ["DATABASE_URL"],
            connect_timeout=5,
            row_factory=dict_row,
        ) as db:
            lead = db.execute(
                """
                SELECT status, extracted_original, extracted_current
                FROM leads
                WHERE id = %s
                FOR UPDATE
                """,
                (lead_id,),
            ).fetchone()

            if lead is None:
                raise HTTPException(status_code=404, detail="Lead not found.")

            if lead["status"] != "NEEDS_REVIEW":
                raise HTTPException(
                    status_code=409,
                    detail="This lead is no longer waiting for review. Refresh the page.",
                )

            current = lead["extracted_current"]
            changed_fields = []
            if edits:
                current = dict(current or lead["extracted_original"] or {})
                changed_fields = sorted(
                    field for field, value in edits.items()
                    if current.get(field) != value
                )
                current.update(edits)
                current["missing_fields"] = [
                    field for field in OPTIONAL_FIELDS if not current.get(field)
                ]

            updated = db.execute(
                """
                UPDATE leads
                SET status = %s,
                    extracted_current = %s,
                    reviewer_note = %s,
                    reviewed_at = now(),
                    updated_at = now()
                WHERE id = %s AND status = 'NEEDS_REVIEW'
                RETURNING id
                """,
                (
                    review.decision,
                    Jsonb(current) if current is not None else None,
                    note,
                    lead_id,
                ),
            ).fetchone()

            if updated is None:
                raise HTTPException(
                    status_code=409,
                    detail="This lead was already reviewed. Refresh the page.",
                )

            db.execute(
                """
                INSERT INTO lead_events (lead_id, step, level, detail)
                VALUES (%s, 'review.decision', 'ok', %s)
                """,
                (
                    lead_id,
                    Jsonb({
                        "previous_status": "NEEDS_REVIEW",
                        "decision": review.decision,
                        "edited_fields": changed_fields,
                        "note": note,
                    }),
                ),
            )
    except (KeyError, psycopg.Error):
        raise HTTPException(
            status_code=503,
            detail="The review could not be saved. Please try again.",
        ) from None

    if review.decision == "APPROVED":
        asyncio.run(deliver_lead_webhook(lead_id))

    return {"lead_id": str(lead_id), "status": review.decision}


REVIEW_SCRIPT = """
<script>
(() => {
    const form = document.querySelector("#lead-review-form");
    const feedback = document.querySelector("#review-feedback");
    const fields = [...form.querySelectorAll("[data-edit-field]")];
    const buttons = [...form.querySelectorAll("[data-decision]")];
    const originalValues = new Map(
        fields.map(field => [field.name, field.value.trim()])
    );

    form.addEventListener("submit", event => event.preventDefault());

    for (const button of buttons) {
        button.addEventListener("click", async () => {
            if (button.disabled || !form.reportValidity()) {
                return;
            }

            for (const action of buttons) {
                action.disabled = true;
            }

            feedback.textContent = "Saving your decision…";
            let refreshing = false;

            try {
                const edits = {};
                for (const field of fields) {
                    const value = field.value.trim();
                    if (value !== originalValues.get(field.name)) {
                        edits[field.name] = value || null;
                    }
                }

                const leadId = encodeURIComponent(form.dataset.leadId);
                const response = await fetch(`/api/leads/${leadId}/review`, {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({
                        decision: button.dataset.decision,
                        edits,
                        note: form.elements.note.value.trim() || null
                    })
                });

                if (response.status === 409) {
                    refreshing = true;
                    feedback.textContent = "This lead was already reviewed. Refreshing…";
                    window.setTimeout(() => window.location.reload(), 1500);
                    return;
                }

                if (!response.ok) {
                    const result = await response.json().catch(() => null);
                    feedback.textContent = typeof result?.detail === "string"
                        ? result.detail
                        : "The decision could not be saved. Please try again.";
                    return;
                }

                refreshing = true;
                window.location.reload();
            } catch {
                feedback.textContent = "Could not reach the app. Please try again.";
            } finally {
                if (!refreshing) {
                    for (const action of buttons) {
                        action.disabled = false;
                    }
                }
            }
        });
    }
})();
</script>
"""


def render_review_form(lead):
    if lead["status"] != "NEEDS_REVIEW":
        return ""

    current = lead["extracted_current"] or lead["extracted_original"] or {}
    contact_fields = (
        ("contact_name", "Contact name"),
        ("email", "Email"),
        ("company_name", "Company name"),
        ("company_domain", "Company domain"),
    )

    inputs = []
    for field, label in contact_fields:
        value = escape(str(current.get(field) or ""), quote=True)
        inputs.append(f"""
            <label for="review-{field}">{label}</label>
            <input id="review-{field}" name="{field}" type="text"
                   value="{value}" maxlength="2000" data-edit-field>
        """)

    current_intent = current.get("intent")
    if current_intent not in LEAD_INTENTS:
        current_intent = "UNKNOWN"

    options = []
    for intent in LEAD_INTENTS:
        selected = " selected" if intent == current_intent else ""
        options.append(
            f'<option value="{intent}"{selected}>{intent.title()}</option>'
        )

    return f"""
        <section class="panel detail-panel" aria-labelledby="review-heading">
            <h2 id="review-heading">Review this lead</h2>
            <form id="lead-review-form" data-lead-id="{safe_text(lead["id"])}"
                  style="display: grid; gap: 8px;">
                {"".join(inputs)}

                <label for="review-intent">Intent</label>
                <select id="review-intent" name="intent" data-edit-field>
                    {"".join(options)}
                </select>

                <label for="review-note">Reviewer note (optional)</label>
                <textarea id="review-note" name="note" rows="3"
                          maxlength="1000"></textarea>

                <div class="actions">
                    <button class="btn" type="button" data-decision="APPROVED">
                        Approve
                    </button>
                    <button class="btn" type="button" data-decision="REJECTED">
                        Reject
                    </button>
                </div>

                <p id="review-feedback" role="status"></p>
            </form>
        </section>
        {REVIEW_SCRIPT}
    """
def render_webhook_deliveries(deliveries):
    if not deliveries:
        return """
        <section class="panel detail-panel">
            <h2>Webhook deliveries</h2>
            <p>No webhook delivery attempts have been recorded for this lead.</p>
        </section>
        """

    attempts = []
    for delivery in deliveries:
        status_code = delivery["status_code"]
        http_status = f"HTTP {status_code}" if status_code is not None else "No HTTP response"

        duration_ms = delivery["duration_ms"]
        duration = f"{duration_ms} ms" if duration_ms is not None else "—"

        error_html = (
            f'<p>{safe_text(delivery["error"])}</p>'
            if delivery["error"]
            else ""
        )

        attempts.append(f"""
            <article class="audit-event">
                <strong>Attempt {safe_text(delivery["attempt"])} · {safe_text(http_status)}</strong>
                <p>{safe_text(delivery["event"])} · {safe_text(delivery["url_masked"])}</p>
                <p>{format_timestamp(delivery["created_at"])} · Duration: {safe_text(duration)}</p>
                {error_html}
            </article>
        """)

    return f"""
        <section class="panel detail-panel">
            <h2>Webhook deliveries</h2>
            {"".join(attempts)}
        </section>
    """
@router.post("/api/leads/{lead_id}/webhook/retry")
async def retry_lead_webhook(lead_id: UUID):
    try:
        result = await deliver_lead_webhook(lead_id, retry=True)
    except (KeyError, psycopg.Error):
        raise HTTPException(
            status_code=503,
            detail="The retry could not be recorded. Refresh the lead before trying again.",
            headers=NO_CACHE,
        ) from None

    if result is None:
        raise HTTPException(
            status_code=409,
            detail="There is no failed webhook attempt available to retry.",
            headers=NO_CACHE,
        )

    return {
        "delivered": result.error is None,
        "status_code": result.status_code,
        "error": result.error,
        "duration_ms": result.duration_ms,
    }
def render_webhook_retry(lead_id, deliveries):
    if not deliveries:
        return ""

    latest = max(deliveries, key=lambda delivery: delivery["attempt"])
    if not latest["error"]:
        return ""

    if (
        latest["error"] == IN_PROGRESS
        and time() - latest["created_at"].timestamp() < 30
    ):
        return ""

    button_html = f"""
        <section class="panel detail-panel">
            <h2>Retry delivery</h2>
            <button class="btn" id="retry-webhook" type="button"
                    data-url="/api/leads/{safe_text(lead_id)}/webhook/retry">
                Retry Webhook
            </button>
            <p id="retry-feedback" role="status"></p>
        </section>
    """

    return button_html + """
        <script>
        (() => {
            const button = document.querySelector("#retry-webhook");
            const feedback = document.querySelector("#retry-feedback");

            button.addEventListener("click", async () => {
                button.disabled = true;
                feedback.textContent = "Retrying webhook…";

                try {
                    const response = await fetch(button.dataset.url, {
                        method: "POST"
                    });

                    if (response.ok) {
                        window.location.reload();
                        return;
                    }

                    const result = await response.json().catch(() => null);
                    feedback.textContent = typeof result?.detail === "string"
                        ? result.detail
                        : "The retry could not be completed.";
                } catch {
                    feedback.textContent = "Could not reach the app. Please try again.";
                }

                button.disabled = false;
            });
        })();
        </script>
    """