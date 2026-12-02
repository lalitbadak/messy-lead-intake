import json
from html import escape

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from dashboard import STYLES

router = APIRouter()

SAMPLE_LEADS = (
    {
        "label": "FreightPulse inquiry",
        "source": "email",
        "raw_text": (
            "fwd: hi!! got your contact from a friend. we run a 40-person logistics "
            "startup called FreightPulse (freightpulse.com) and our ops team is "
            "drowning in manual whatsapp orders. can we hop on a call this week? "
            "need to fix this before Q1. - Neha, neha@freightpulse.com"
        ),
    },
    {
        "label": "Clinic pricing inquiry",
        "source": "form",
        "raw_text": (
            "hey do u guys build custom ai agents? we might need one for our "
            "clinic soon, let me know pricing. reach me at doc.rahul99@gmail.com"
        ),
    },
    {
        "label": "Follower promotion",
        "source": "form",
        "raw_text": "BUY CHEAP FOLLOWERS NOW CLICK HERE!!!",
    },
)

FORM_STYLES = """
.lead-form-shell {
    width: min(760px, calc(100% - 32px));
    gap: 16px;
}

.lead-form-title {
    margin: 0;
    font-size: clamp(28px, 5vw, 36px);
    letter-spacing: -0.035em;
}

.lead-form-notice {
    margin: 4px 0 0;
    color: #51665e;
}

.lead-form-panel {
    padding: clamp(16px, 4vw, 28px);
    border: 1px solid var(--border);
    border-radius: 14px;
    background: var(--surface);
}

.lead-form-panel form {
    display: grid;
    gap: 20px;
}

.lead-form-panel label,
.sample-label {
    display: block;
    margin: 0 0 6px;
    font-weight: 700;
}

.lead-form-panel select,
.lead-form-panel textarea {
    width: 100%;
    padding: 10px 12px;
    border: 1px solid var(--border-strong);
    border-radius: 9px;
    background: var(--surface);
    color: var(--ink);
    font: inherit;
}

.lead-form-panel select {
    max-width: 250px;
}

.lead-form-panel textarea {
    min-height: 170px;
    resize: vertical;
}

.lead-form-panel select:focus-visible,
.lead-form-panel textarea:focus-visible {
    outline: 2px solid var(--emerald);
    outline-offset: 2px;
}

.sample-list {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
}

.lead-form-panel .btn {
    cursor: pointer;
    font-family: inherit;
}

.lead-form-panel .btn-submit {
    justify-self: start;
    background: var(--dark-1);
    color: #fff;
    border-color: var(--dark-1);
}

.lead-form-panel .btn-submit:disabled {
    opacity: 0.65;
    cursor: wait;
}

.lead-feedback {
    margin: 0;
    padding: 12px 16px;
    border: 1px solid #b8dfcc;
    border-radius: 9px;
    color: #174d39;
    background: #edf8f2;
    overflow-wrap: anywhere;
}

.lead-feedback:empty {
    display: none;
}

.lead-feedback[data-state="error"] {
    border-color: #f0c4c4;
    background: #fff2f2;
    color: #7b2229;
}

.lead-feedback[data-state="pending"] {
    border-color: var(--border);
    background: var(--bg);
    color: #3d534b;
}
"""

FORM_SCRIPT = """
const form = document.querySelector("#add-lead-form");
const sourceField = document.querySelector("#lead-source");
const messageField = document.querySelector("#lead-message");
const submitButton = document.querySelector("#submit-lead");
const feedback = document.querySelector("#lead-feedback");
const samples = JSON.parse(document.querySelector("#sample-leads").textContent);

function showFeedback(state, text) {
    feedback.dataset.state = state;
    feedback.textContent = text;
}

for (const button of document.querySelectorAll("[data-sample]")) {
    button.addEventListener("click", () => {
        const sample = samples[Number(button.dataset.sample)];
        sourceField.value = sample.source;
        messageField.value = sample.raw_text;
        showFeedback("", "");
        messageField.focus();
    });
}

form.addEventListener("submit", async (event) => {
    event.preventDefault();

    if (submitButton.disabled) {
        return;
    }

    const message = messageField.value.trim();
    if (!message) {
        showFeedback("error", "Enter a message before submitting.");
        messageField.focus();
        return;
    }

    submitButton.disabled = true;
    form.setAttribute("aria-busy", "true");
    showFeedback("pending", "Processing the lead. This can take a few seconds.");

    try {
        const response = await fetch("/api/ingest", {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
                "Accept": "application/json"
            },
            body: JSON.stringify({
                source: sourceField.value,
                raw_text: message
            })
        });

        const result = await response.json().catch(() => null);

        if (!response.ok || !result || !result.lead_id || !result.status) {
            const errorMessage = typeof result?.error === "string"
                ? result.error
                : "The app could not save the lead. Please try again.";
            showFeedback("error", errorMessage);
            return;
        }

        if (response.status === 202) {
            showFeedback(
                "pending",
                "This lead is already processing. Check the dashboard shortly."
            );
            return;
        }

        const label = result.duplicate ? "Lead already on file" : "Lead saved";
        const status = result.status.replaceAll("_", " ");
        const reason = typeof result.routing_reason === "string" && result.routing_reason
            ? " — " + result.routing_reason
            : "";

        showFeedback("success", `${label}: ${status}${reason}`);
    } catch {
        showFeedback(
            "error",
            "Could not reach the app. Check your connection and try again."
        );
    } finally {
        submitButton.disabled = false;
        form.removeAttribute("aria-busy");
    }
});
"""


@router.get("/leads/new", response_class=HTMLResponse)
def show_add_lead_form():
    sample_buttons = "".join(
        f'<button type="button" class="btn" data-sample="{index}">'
        f'{escape(sample["label"], quote=True)}</button>'
        for index, sample in enumerate(SAMPLE_LEADS)
    )
    sample_json = json.dumps(SAMPLE_LEADS).replace("<", "\\u003c")

    return HTMLResponse(
        f"""<!doctype html>
<html lang="en">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Add Lead | Lead Triage</title>
    <style>{STYLES}{FORM_STYLES}</style>
</head>
<body>
    <header class="topbar-wrap">
        <div class="shell topbar">
            <a class="brand" href="/">
                <span class="brand-mark" aria-hidden="true">
                    <svg viewBox="0 0 16 16">
                        <path d="M3.25 8.5 6.5 11.75 12.75 4.75"/>
                    </svg>
                </span>
                Lead Triage
            </a>
            <a class="btn" href="/">Back to Dashboard</a>
        </div>
    </header>

    <main class="shell lead-form-shell">
        <header>
            <h1 class="lead-form-title">Add Lead</h1>
            <p class="lead-form-notice">This is a public demo. Use sample messages only.</p>
        </header>

        <section class="lead-form-panel">
            <form id="add-lead-form">
                <div>
                    <p class="sample-label" id="sample-label">Try a sample</p>
                    <div class="sample-list" role="group" aria-labelledby="sample-label">
                        {sample_buttons}
                    </div>
                </div>

                <div>
                    <label for="lead-source">Where did the message come from?</label>
                    <select id="lead-source" name="source">
                        <option value="email">Email</option>
                        <option value="form" selected>Form</option>
                        <option value="dm">Direct message</option>
                        <option value="transcript">Transcript</option>
                    </select>
                </div>

                <div>
                    <label for="lead-message">Paste the customer message</label>
                    <textarea id="lead-message" name="raw_text" rows="8"
                        maxlength="10000" required></textarea>
                </div>

                <button id="submit-lead" class="btn btn-submit" type="submit">
                    Submit Lead
                </button>
                <p id="lead-feedback" class="lead-feedback" role="status" aria-live="polite"></p>
            </form>
        </section>
    </main>

    <script type="application/json" id="sample-leads">{sample_json}</script>
    <script>{FORM_SCRIPT}</script>
</body>
</html>""",
        headers={"Cache-Control": "no-store"},
    )