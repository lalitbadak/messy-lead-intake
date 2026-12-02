# Messy Lead Intake & Triage

Customer inquiries often arrive as long emails, short messages, or notes copied from a call. This app turns those messages into leads a team can review and act on. It extracts the useful details, checks what it can verify, and shows why each lead was qualified, sent for review, or rejected.

**[Open the live dashboard](https://messy-lead-intake-suic.vercel.app/)**

The dashboard and intake API are public. Please use sample data in the demo.

## Try the app

| What you want to do | Where to go |
| --- | --- |
| Submit one lead | Click **Add Lead**, choose Email, Form, Direct message, or Transcript, then paste a message or select one of the three examples. |
| Upload a batch | On **Add Lead**, use **Upload CSV**. Include `source` and `raw_text` in the header. `external_id` is optional. A file can contain up to 50 lead rows. |
| Understand a decision | Click **View Lead** to see the original message, extracted details, verification results, and processing history. |
| Review a lead | Select **Needs Review**, open a lead, and edit its details or add a note before approving or rejecting it. |
| Download leads | Apply a status filter or search and click **Export CSV**. The file contains all matching rows across pages. |
| Receive qualified leads elsewhere | Open **Webhook Settings** and enter a destination URL. A receiver such as Webhook.site lets you inspect sample requests. |

## How a message becomes a lead

```mermaid
flowchart TD
    A["Submit a lead by form, CSV, or API"] --> B{"Already on file?"}
    B -->|Yes| C["Return the existing lead"]
    B -->|No| D["Save the lead in Neon"]
    D --> E["Extract and validate lead details"]
    E --> F["Check email domain and website"]
    F --> G{"Apply the routing rules"}
    G --> H["Auto-Qualified"]
    G --> I["Needs Review"]
    G --> J["Rejected"]
    I --> K{"Reviewer decision"}
    K -->|Approve| L["Approved"]
    K -->|Reject| J
    H --> M["Send JSON to the configured webhook"]
    L --> M
    M --> N{"Record delivery result"}
    N -->|Failed| O["Offer Retry Webhook"]
```

1. **Accept and save the message.** The form, CSV uploader, and public API use the same intake pipeline. The app normalizes the message's case and spacing for deduplication. Submitting the same message again returns its existing lead ID. CSV headers are checked first, and each row gets its own result. The backend allows two CSV rows to process at once and up to 50 CSV row requests per minute.

2. **Extract the details.** DeepSeek V4.1 Flash pulls out the contact, company, intent, urgency, budget, and a short summary. The backend validates the model response and checks that key details are supported by the message. Missing values appear as `null` and are listed in `missing_fields`. If extraction still fails after the available retries, the lead goes to review.

3. **Verify and route.** The app looks up email domain records, flags free email providers, and checks a company website with a timeout. It records the website's HTTP status and title when available. A Sales or Partnership lead can be **Auto-Qualified** when its extraction confidence is at least `0.75`, it has a contact email, and either its business email domain or company website is verified. Spam, unreadable messages, and clear messages with no actionable request are **Rejected**. Unclear inquiries, support requests, and leads with insufficient evidence go to **Needs Review**.

4. **Let a person review uncertain cases.** A reviewer can compare the original message with the extracted fields, correct the current details, and approve or reject the lead. The original extraction remains available. The timeline records each step and the final review decision.

5. **Deliver and track the handoff.** A lead that becomes **Auto-Qualified** or **Approved** is sent as JSON to the configured destination. Lead Detail shows the delivery attempt, HTTP status, and any error. **Retry Webhook** attempts delivery again for the same lead. The dashboard reads its records from Neon, so you can return later to inspect or export them.

For example, a clinic asking for appointment software through a personal email can go to **Needs Review** when the app can't verify its business domain or website. The reviewer can inspect the inquiry and approve it, which triggers the webhook.

## Try the live API

Run this in Bash, macOS Terminal, or Git Bash on Windows:

```bash
curl -i 'https://messy-lead-intake-suic.vercel.app/api/ingest' \
  -H 'Content-Type: application/json' \
  --data-raw '{"source":"form","raw_text":"Hi, I am Sam from Lantern Workshop. We need a tool to track equipment loans and send return reminders. Could you share pricing for a pilot? Reply to sam@lanternworkshop.example. Reference: README-DEMO-01."}'
```

A new lead returns **HTTP 201** with its ID, status, extracted fields, enrichment results, and routing reason. The sample is intended for **Needs Review** because its demo domain cannot be verified. Resubmitting a finished lead returns **HTTP 200** with the same ID and `duplicate: true`. A missing, blank, or non-text `raw_text` returns **HTTP 400** with a JSON error.

## What we tested

- A live 50-record CSV upload saved 18 distinct leads, recognized 24 duplicates, and reported 8 intentional errors. Processing continued after a row with damaged quoting.
- Three simultaneous CSV row requests demonstrated the concurrency limit. Two returned `201` and one returned `429` with a five-second retry interval.
- Both automatic qualification and manual approval delivered webhooks. A simulated receiver failure returned `503`, and a manual retry returned `200`. Both attempts appeared in the lead's history.
- A filtered CSV export matched the dashboard's status filter and search.

One known CSV limitation is an unclosed quote. Because messages can span multiple lines, an unclosed quote can make later lines part of the same broken record.

## Stack

Python and FastAPI on Vercel, Neon PostgreSQL for leads and audit history, and DeepSeek V4.1 Flash via Token Harbor for extraction.
