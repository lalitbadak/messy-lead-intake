# Engineering decisions

## Architecture

I deployed the dashboard and FastAPI backend together on Vercel and used Neon Postgres to store leads, review edits, and processing history. The form, CSV upload, and inbound API share one intake pipeline. A free DeepSeek model via Token Harbor extracts fields, DNS and website checks add evidence, and Python rules decide the status. Reviewers can edit, approve, or reject leads while keeping the original extraction. Auto-qualified and approved leads can trigger an outbound webhook with visible delivery history and manual retry.

## Four design decisions

**1. CSV concurrency and rate limits.** The browser sends rows one at a time. I used Postgres advisory locks to cap CSV processing at two concurrent rows across requests, plus a shared limit of 50 row requests per minute. This controls bursts of model, DNS, and HTTP calls across uploads. The browser can retry a throttled row once using `Retry-After`. It shows saved rows, duplicates, and errors individually so a recoverable row error leaves the rest of the upload usable.

**2. Deduplication.** I normalize Unicode, letter case, and whitespace, then hash the full message with SHA-256. A unique constraint in Postgres prevents simultaneous submissions from creating two records. The same message submitted through the form, CSV, or API reuses the existing lead ID and skips repeat extraction and webhook delivery. This works even when the source changes.

**3. LLM reliability.** I validate the response against a strict schema and allow at most two attempts with a 10-second timeout each. Malformed JSON, missing keys, and timeouts can trigger a retry. If extraction still fails, the saved lead goes to **Needs Review**, and the attempt history shows what happened.

**4. API security and input hardening.** I keep provider keys and database credentials in server-side environment variables. I validate inbound JSON and CSV rows, including required fields and message length. Website enrichment rejects unsafe URLs and blocks private or reserved IP addresses during DNS resolution. The dashboard and ingest endpoint remain open for evaluation.

## A bug I fixed

My evidence check dropped a valid company name when the original CSV message split it across two lines. I normalized whitespace on both sides of the comparison and reran the test. The retry recovered from an invalid model response and retained the company name.

## With two more weeks

I’d add recovery for leads stuck in `PROCESSING` after an interrupted request, then load-test simultaneous CSV uploads and the per-minute limit while simulating provider failures.
