import os

import psycopg
from fastapi import APIRouter, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, Field
from yarl import URL

from dashboard import STYLES
from website_check import validate_public_url

router = APIRouter()

SETTING_KEY = "outbound_webhook_url"
NO_CACHE = {"Cache-Control": "no-store"}


class WebhookSetting(BaseModel):
    url: str | None = Field(..., max_length=2048)


@router.get("/api/settings/webhook")
def show_webhook_setting():
    try:
        with psycopg.connect(
            os.environ["DATABASE_URL"], connect_timeout=5
        ) as db:
            setting = db.execute(
                "SELECT value FROM settings WHERE key = %s",
                (SETTING_KEY,),
            ).fetchone()
    except (KeyError, psycopg.Error):
        raise HTTPException(
            status_code=503,
            detail="Webhook settings are temporarily unavailable.",
            headers=NO_CACHE,
        ) from None

    return JSONResponse(
        {"configured": bool(setting and setting[0])},
        headers=NO_CACHE,
    )


@router.put("/api/settings/webhook")
def save_webhook_setting(setting: WebhookSetting):
    destination = (setting.url or "").strip(" ")

    if destination:
        try:
            if "\\" in destination or any(
                ord(char) <= 32 or ord(char) == 127 for char in destination
            ):
                raise ValueError("Invalid URL characters")

            destination = str(validate_public_url(URL(destination)))
        except ValueError:
            raise HTTPException(
                status_code=400,
                detail="Enter a valid public HTTP or HTTPS webhook URL.",
                headers=NO_CACHE,
            ) from None

    try:
        with psycopg.connect(
            os.environ["DATABASE_URL"], connect_timeout=5
        ) as db:
            if destination:
                db.execute(
                    """
                    INSERT INTO settings (key, value, updated_at)
                    VALUES (%s, %s, now())
                    ON CONFLICT (key) DO UPDATE
                    SET value = EXCLUDED.value, updated_at = now()
                    """,
                    (SETTING_KEY, destination),
                )
            else:
                db.execute(
                    "DELETE FROM settings WHERE key = %s",
                    (SETTING_KEY,),
                )
    except (KeyError, psycopg.Error):
        raise HTTPException(
            status_code=503,
            detail="The webhook setting could not be saved. Please try again.",
            headers=NO_CACHE,
        ) from None

    return JSONResponse(
        {"configured": bool(destination)},
        headers=NO_CACHE,
    )


WEBHOOK_SETTINGS_PAGE = """
<!doctype html>
<html lang="en">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Webhook Settings | Lead Triage</title>
    <style>
        __DASHBOARD_STYLES__

        .webhook-settings {
            max-width: 680px;
        }

        .settings-panel {
            padding: 24px;
        }

        .settings-panel label {
            display: block;
            margin-bottom: 6px;
            font-weight: 600;
        }

        .settings-panel input {
            width: 100%;
            padding: 10px 12px;
            border: 1px solid var(--border-strong);
            border-radius: 9px;
            font: inherit;
        }

        .settings-panel .actions {
            margin-top: 16px;
            flex-wrap: wrap;
        }

        .settings-panel .btn {
            cursor: pointer;
        }

        .settings-panel .btn:disabled {
            cursor: wait;
            opacity: 0.65;
        }

        .settings-panel .save-button {
            background: var(--dark-1);
            border-color: var(--dark-1);
            color: white;
        }
    </style>
</head>
<body>
    <header class="topbar-wrap">
        <div class="shell topbar">
            <a class="brand" href="/">Lead Triage</a>
            <a class="btn" href="/">Back to Dashboard</a>
        </div>
    </header>

    <main class="shell webhook-settings">
        <h1>Webhook Settings</h1>

        <section class="panel settings-panel">
            <p>Set the destination for auto-qualified and approved leads.</p>
            <p id="destination-status" role="status">Checking destination…</p>

            <form id="webhook-settings-form" method="post">
                <label for="webhook-url">Destination URL</label>
                <input id="webhook-url" type="password"
                       placeholder="https://…" maxlength="2048"
                       autocomplete="off" required>

                <div class="actions">
                    <button class="btn save-button" type="submit">Save URL</button>
                    <button class="btn" id="clear-url" type="button">Clear URL</button>
                </div>
            </form>

            <p id="settings-feedback" role="status"></p>
        </section>
    </main>

    <script>
    (() => {
        const endpoint = "/api/settings/webhook";
        const form = document.querySelector("#webhook-settings-form");
        const urlField = document.querySelector("#webhook-url");
        const clearButton = document.querySelector("#clear-url");
        const status = document.querySelector("#destination-status");
        const feedback = document.querySelector("#settings-feedback");
        const buttons = form.querySelectorAll("button");

        function setButtonsDisabled(disabled) {
            for (const button of buttons) {
                button.disabled = disabled;
            }
        }

        function showStatus(configured) {
            status.textContent = configured
                ? "A webhook destination is configured."
                : "No webhook destination is configured.";
        }

        async function saveDestination(url) {
            setButtonsDisabled(true);
            feedback.textContent = "Saving…";

            try {
                const response = await fetch(endpoint, {
                    method: "PUT",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ url })
                });
                const result = await response.json().catch(() => null);

                if (!response.ok || typeof result?.configured !== "boolean") {
                    throw new Error(typeof result?.detail === "string"
                        ? result.detail
                        : "The webhook setting could not be saved.");
                }

                urlField.value = "";
                showStatus(result.configured);
                feedback.textContent = result.configured ? "URL saved." : "URL cleared.";
            } catch (error) {
                feedback.textContent = error.message;
            } finally {
                setButtonsDisabled(false);
            }
        }

        form.addEventListener("submit", event => {
            event.preventDefault();

            if (!urlField.value.trim()) {
                feedback.textContent = "Enter a destination URL before saving.";
                return;
            }

            saveDestination(urlField.value);
        });

        clearButton.addEventListener("click", () => saveDestination(null));

        async function loadSettings() {
            setButtonsDisabled(true);

            try {
                const response = await fetch(endpoint, { cache: "no-store" });
                const result = await response.json();

                if (!response.ok || typeof result?.configured !== "boolean") {
                    throw new Error("Could not load the webhook setting.");
                }

                showStatus(result.configured);
            } catch {
                status.textContent = "Could not load the webhook setting.";
            } finally {
                setButtonsDisabled(false);
            }
        }

        loadSettings();
    })();
    </script>
</body>
</html>
"""


@router.get("/settings/webhook", response_class=HTMLResponse)
def webhook_settings_page():
    return HTMLResponse(
        WEBHOOK_SETTINGS_PAGE.replace("__DASHBOARD_STYLES__", STYLES, 1),
        headers=NO_CACHE,
    )