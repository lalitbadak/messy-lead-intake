# Messy Lead Intake & Triage

**[Open the live app](https://messy-lead-intake-suic.vercel.app/)** · **[GitHub repository](https://github.com/lalitbadak/messy-lead-intake)**

I built this app to help a team handle customer inquiries that arrive as unstructured emails, form submissions, direct messages, or call notes. A clear sales inquiry should reach the team quickly. A support request or an unclear message should reach someone who can review it. The dashboard lets the team see what the app decided and why.

The live demo opens without a login. Please use sample messages when trying it.

## Try it in the browser

1. Open the dashboard and click **Add Lead**. Pick one of the three samples or paste a message. Choose **Email**, **Form**, **Direct message**, or **Transcript**, then click **Submit Lead**.
2. Go back to the dashboard and click **View Lead**. You can see the original message, extracted details, verification results, routing reason, and processing history.
3. Select **Needs Review** to try the review workflow. Open a demo lead, edit a field or add a note, then click **Approve** or **Reject**.
4. Use **Upload CSV** on the Add Lead page to process several leads. Use **Export CSV** on the dashboard to download all leads that match the current status filter and search.

## How the workflow works

```mermaid
flowchart TD
    A["Submit by form, CSV, or API"] --> B["Validate input and check for duplicates"]
    B -->|Already on file| C["Return the existing lead ID"]
    B -->|New lead| D["Save the original message in Neon"]
    D --> E["DeepSeek extracts details and the backend validates them"]
    E --> F["Check the email domain and company website"]
    F --> G{"Apply the routing rules"}
    G --> H["Auto-Qualified"]
    G --> I["Needs Review"]
    G --> J["Rejected"]
    I --> K{"Reviewer can edit fields and decide"}
    K -->|Approve| L["Approved"]
    K -->|Reject| J
    H --> M["Send lead JSON to the configured webhook"]
    L --> M
    M --> N["Record the HTTP status or error"]
    N -->|Failed| O["Reviewer can click Retry Webhook"]
    O --> M
```

### 1. Accept the message and check for duplicates

The form, bulk uploader, and public `POST /api/ingest` endpoint use the same intake pipeline. The backend checks the input, normalizes case and spacing, then hashes the message text. If the same message comes in again through another channel, the app returns the existing lead ID. For a new message, it saves the original input in Neon before starting extraction.

The CSV uploader checks the headers first. I capped each file at **50 lead rows**. For the free-tier setup, the backend allows **two rows to process at once** and **50 row requests per minute**. Each row gets its own result, so an invalid source or an empty message can be reported while other rows continue.

### 2. Extract details and check the evidence

DeepSeek V4.1 Flash, accessed through Token Harbor, extracts the contact, company, intent, urgency, budget, confidence score, and a short summary. The backend validates the JSON with Pydantic and checks that key details appear in the original message. Missing values are returned as `null` and listed in `missing_fields`.

The pipeline also distinguishes a message that clearly has **no actionable request** from one whose request is **unclear**. If extraction fails after the available retries, the original message is still available for human review.

### 3. Verify the lead and apply the routing rules

The app checks the email domain’s DNS records, flags free email providers, and makes a time-limited request to the company website when it has a suitable domain. When available, it records the website’s HTTP status and page title. Failures appear in the lead’s enrichment results.

| Status | What puts a lead there |
| --- | --- |
| **Auto-Qualified** | A Sales or Partnership request with confidence of at least `0.75`, a contact email, and either a verified non-free business email domain or a reachable company website. |
| **Needs Review** | A support request, an unclear or low-confidence inquiry, missing contact information, failed extraction, or insufficient verification. |
| **Rejected** | Spam, unreadable input, or a message that clearly contains no actionable request. |

### 4. Review, deliver, and see what happened

For a **Needs Review** lead, the reviewer can compare the original message with the extracted details, edit the current fields, and choose **Approve** or **Reject**. The app stores the original extraction and the edited version, along with the review decision and any note.

When a lead becomes **Auto-Qualified** or manually **Approved**, the app posts its structured JSON to the URL saved in **Webhook Settings**. If the receiver fails, Lead Detail shows the attempt and error. **Retry Webhook** sends the same lead again and keeps both attempts in the history.

For example, a clinic asks for pricing on appointment reminders and leaves a personal email. The app identifies a Sales inquiry. If neither its business email domain nor its website can be verified, it goes to **Needs Review**. A reviewer can inspect the message and approve it. The app then sends the lead to the configured receiver and records the result.

## Try the live API with curl

Run this in Bash, macOS Terminal, or Git Bash on Windows:

```bash
curl -i 'https://messy-lead-intake-suic.vercel.app/api/ingest' \
  -H 'Content-Type: application/json' \
  --data-raw '{"source":"form","raw_text":"Hi, I am Sam from Lantern Workshop. We need a tool to track equipment loans and send return reminders. Could you share pricing for a pilot? Reply to sam@lanternworkshop.example. Reference: README-DEMO-01."}'
```

| Result | What it means |
| --- | --- |
| **201 Created** | A new lead was saved. The JSON includes its ID, status, extracted fields, enrichment results, and routing reason. The sample is intended to go to **Needs Review** because its example domain cannot be verified. |
| **200 OK** with `duplicate: true` | The response is for a lead that was already processed. It returns the existing ID. |
| **202 Accepted** | A copy of the lead is already being processed. |
| **400 Bad Request** | The request has invalid JSON or `raw_text` is missing, blank, or a different type. The response explains the error. |

## Sample CSV

```csv
source,raw_text,external_id
form,"Could you send pricing for a tool to track equipment loans? Reply to priya@fernworkshop.example.",sample-001
dm,"Our renewal invoice lists the same charge twice. Could someone check it?",sample-002
```

The `source` and `raw_text` columns are required. The `external_id` column is optional.

## What I tested

- **Bulk upload.** A live 50-record test saved **18** leads, recognized **24** duplicates, and reported **8** intentional row errors. Processing continued after a malformed row.
- **Concurrency.** With three overlapping CSV row requests, two saved and one received **429** with a five-second retry interval.
- **Review and persistence.** I confirmed that field edits, reviewer notes, approval, and rejection are recorded. The original extraction can still be viewed after an edit.
- **Outbound delivery.** I verified both automatic qualification and manual approval. After a simulated **503** failure, **Retry Webhook** returned **200** and both attempts appeared in the history. Resubmitting a qualified lead reused its ID without sending a second webhook.
- **Filtered export.** I checked that the downloaded CSV matched both the active status filter and the search text.

**Known CSV limitation.** An unclosed quote can cause later lines to be read as part of the same broken record. This is possible because the uploader also supports properly quoted multiline messages.

## Stack

I used **Python and FastAPI** on **Vercel**, **Neon PostgreSQL** for leads and audit history, and **DeepSeek V4.1 Flash** (`deepseek-v4.1-flash:free`) through **Token Harbor** for extraction.
