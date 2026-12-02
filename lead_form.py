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

.lead-feedback[data-state="partial"] {
    border-color: #f0cf86;
    background: #fff7e3;
    color: #754f0b;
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
            let errorMessage = "The app could not save the lead. Please try again.";

            if (typeof result?.error === "string") {
                errorMessage = result.error;
            } else if (typeof result?.detail === "string") {
                errorMessage = result.detail;
            } else if (Array.isArray(result?.detail)) {
                const messages = result.detail
                    .map(issue => issue?.msg)
                    .filter(message => typeof message === "string" && message.trim());

                if (messages.length > 0) {
                    errorMessage = messages.join(" ");
                }
            }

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
            {CSV_UPLOAD_SECTION}
    </main>

    <script type="application/json" id="sample-leads">{sample_json}</script>
    <script>{FORM_SCRIPT}</script>
</body>
</html>""",
        headers={"Cache-Control": "no-store"},
    )
    
CSV_UPLOAD_SECTION = """
<section class="lead-form-panel" aria-labelledby="csv-heading">
    <h2 id="csv-heading">Upload CSV</h2>
    <p>
        Upload up to 50 leads. Your CSV needs <code>source</code> and
        <code>raw_text</code> columns. <code>external_id</code> is optional.
    </p>

    <form id="csv-upload-form">
        <div>
            <label for="csv-file">Choose a CSV file</label>
            <input id="csv-file" type="file" accept=".csv,text/csv" required>
        </div>
        <button class="btn btn-submit" id="csv-submit" type="submit">
            Upload CSV
        </button>
    </form>

    <p id="csv-progress" class="lead-feedback" role="status"></p>
    <ul id="csv-results" aria-label="CSV row results"></ul>
</section>

<script>
(() => {
    const form = document.querySelector("#csv-upload-form");
    const fileInput = document.querySelector("#csv-file");
    const submitButton = document.querySelector("#csv-submit");
    const progress = document.querySelector("#csv-progress");
    const results = document.querySelector("#csv-results");

    function showProgress(state, message) {
        progress.dataset.state = state;
        progress.textContent = message;
    }

    function getError(body, fallback) {
        return typeof body?.error === "string" ? body.error : fallback;
    }

    async function submitRow(row, item) {
        const sendRow = () => fetch("/api/bulk/row", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                source: row.source,
                raw_text: row.raw_text,
                external_id: row.external_id
            })
        });

        let response = await sendRow();

        if (response.status === 429) {
            const seconds = Number(response.headers.get("Retry-After")) || 60;
            const wait = Math.min(60, Math.max(1, seconds));
            item.textContent = `Row ${row.row}: Waiting ${wait} seconds to retry.`;
            await new Promise(resolve => setTimeout(resolve, wait * 1000));
            response = await sendRow();
        }

        const lead = await response.json().catch(() => null);
        if (!response.ok || !lead?.lead_id || !lead?.status) {
            throw new Error(getError(lead, "Could not process this lead."));
        }

        if (response.status === 202) {
            return { kind: "pending", label: "Already processing" };
        }

        const status = lead.status.replaceAll("_", " ");
        if (lead.duplicate) {
            return { kind: "duplicate", label: `Already on file (${status})` };
        }

        return { kind: "saved", label: `Saved (${status})` };
    }

    form.addEventListener("submit", async (event) => {
        event.preventDefault();

        const file = fileInput.files[0];
        if (!file || submitButton.disabled) {
            return;
        }

        submitButton.disabled = true;
        fileInput.disabled = true;
        form.setAttribute("aria-busy", "true");
        results.replaceChildren();
        showProgress("pending", "Checking the CSV file…");

        try {
            const response = await fetch("/api/bulk/parse", {
                method: "POST",
                headers: { "Content-Type": "text/csv" },
                body: file
            });

            const batch = await response.json().catch(() => null);
            if (!response.ok || !Array.isArray(batch?.rows)) {
                throw new Error(getError(batch, "Could not read the CSV file."));
            }

            const counts = { saved: 0, duplicate: 0, pending: 0, failed: 0 };

            for (const [index, row] of batch.rows.entries()) {
                showProgress("pending", `Checking row ${index + 1} of ${batch.rows.length}…`);

                const item = document.createElement("li");
                results.append(item);

                if (row.error) {
                    item.textContent = `Row ${row.row}: ${row.error}`;
                    counts.failed += 1;
                    continue;
                }

                item.textContent = `Row ${row.row}: Processing…`;
                try {
                    const result = await submitRow(row, item);
                    item.textContent = `Row ${row.row}: ${result.label}`;
                    counts[result.kind] += 1;
                } catch (error) {
                    item.textContent = `Row ${row.row}: ${error.message}`;
                    counts.failed += 1;
                }
            }

                        const completed = counts.saved + counts.duplicate;
            let summaryState = counts.pending > 0 ? "pending" : "success";

            if (counts.failed > 0) {
                summaryState = completed > 0 || counts.pending > 0
                    ? "partial"
                    : "error";
            }

            showProgress(
                summaryState,
                `${counts.saved} saved, ${counts.duplicate} already on file, ` +
                `${counts.pending} still processing, ${counts.failed} failed.`
            );
        } catch (error) {
            showProgress("error", error.message);
        } finally {
            submitButton.disabled = false;
            fileInput.disabled = false;
            form.removeAttribute("aria-busy");
        }
    });
})();
</script>
"""