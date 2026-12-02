import csv
import io
import math
import os
from datetime import timedelta, timezone
from html import escape
from urllib.parse import urlencode

import psycopg
from fastapi import APIRouter
from fastapi.responses import HTMLResponse, Response
from psycopg.rows import dict_row

router = APIRouter()
PAGE_SIZE = 25
NO_CACHE = {"Cache-Control": "no-store"}

FILTERS = {
    "ALL": "All Leads",
    "AUTO_QUALIFIED": "Auto-Qualified",
    "NEEDS_REVIEW": "Needs Review",
    "APPROVED": "Approved",
    "REJECTED": "Rejected",
}

BREAKDOWN_ITEMS = (
    ("AUTO_QUALIFIED", "Auto-Qualified", "#12C98B", 56),
    ("NEEDS_REVIEW", "Needs Review", "#F4B84F", 44),
    ("APPROVED", "Approved", "#6E9FE0", 32),
    ("REJECTED", "Rejected", "#F07883", 20),
)

SOURCE_ICONS = {
    "email": (
        '<svg viewBox="0 0 16 16" aria-hidden="true">'
        '<rect x="1.75" y="3.25" width="12.5" height="9.5" rx="1.75"/>'
        '<path d="M2.25 4.5 8 8.75 13.75 4.5"/>'
        "</svg>"
    ),
    "form": (
        '<svg viewBox="0 0 16 16" class="src-form" aria-hidden="true">'
        '<path d="M9.2 1.75 3.75 8.75h4.1L6.8 14.25l5.45-7h-4.1z"/>'
        "</svg>"
    ),
    "dm": (
        '<svg viewBox="0 0 16 16" aria-hidden="true">'
        '<path d="M2.5 3.5h11a1 1 0 0 1 1 1v6.25a1 1 0 0 1-1 1H6.5L3.25 14v-2.25H2.5a1 1 0 0 1-1-1V4.5a1 1 0 0 1 1-1z"/>'
        '<path d="M5 7h6M5 9.25h4"/>'
        "</svg>"
    ),
    "transcript": (
        '<svg viewBox="0 0 16 16" aria-hidden="true">'
        '<rect x="5.75" y="1.75" width="4.5" height="7.5" rx="2.25"/>'
        '<path d="M3.5 7.75a4.5 4.5 0 0 0 9 0M8 12.25v2.25M5.75 14.5h4.5"/>'
        "</svg>"
    ),
}

CHECK_ICON = (
    '<svg viewBox="0 0 14 14" aria-hidden="true">'
    '<path d="M2.75 7.25 5.6 10.1 11.25 4.1"/>'
    "</svg>"
)

STATUS_ICONS = {
    "AUTO_QUALIFIED": CHECK_ICON,
    "APPROVED": CHECK_ICON,
    "NEEDS_REVIEW": (
        '<svg viewBox="0 0 14 14" aria-hidden="true">'
        '<path d="M5.1 5.15a1.95 1.95 0 1 1 2.9 1.7c-.65.38-1 .82-1 1.55v.35"/>'
        '<circle cx="7" cy="11.1" r=".75" fill="currentColor" stroke="none"/>'
        "</svg>"
    ),
    "REJECTED": (
        '<svg viewBox="0 0 14 14" aria-hidden="true">'
        '<path d="M3.75 3.75 10.25 10.25M10.25 3.75 3.75 10.25"/>'
        "</svg>"
    ),
}

STYLES = """
* { box-sizing: border-box; }

:root {
    color-scheme: light;
    --bg: #F4F7F6;
    --surface: #FFFFFF;
    --dark-1: #082D25;
    --dark-2: #102A25;
    --emerald: #12C98B;
    --mint: #72F5C2;
    --cyan: #52C7E8;
    --amber: #F4B84F;
    --blue: #6E9FE0;
    --coral: #F07883;
    --ink: #101A18;
    --muted: #77847F;
    --border: #E1E9E6;
    --border-strong: #CDD9D4;
}

body {
    margin: 0;
    background: var(--bg);
    color: var(--ink);
    font: 14px/1.5 "Inter", "Geist", system-ui, -apple-system, "Segoe UI", sans-serif;
    -webkit-font-smoothing: antialiased;
}

a { color: inherit; }

a:focus-visible,
button:focus-visible,
input:focus-visible,
.table-scroll:focus-visible {
    outline: 2px solid var(--emerald);
    outline-offset: 2px;
}

.shell {
    width: min(1380px, 100% - 48px);
    margin: 0 auto;
}

.topbar-wrap {
    background: rgba(255, 255, 255, 0.85);
    backdrop-filter: blur(8px);
    border-bottom: 1px solid var(--border);
    position: sticky;
    top: 0;
    z-index: 20;
}

.topbar {
    min-height: 64px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 16px;
}

.topbar-left {
    display: flex;
    align-items: center;
    gap: 16px;
    flex: 1 1 auto;
    min-width: 0;
}

.brand {
    display: inline-flex;
    align-items: center;
    gap: 10px;
    font-size: 15px;
    font-weight: 700;
    letter-spacing: -0.02em;
    text-decoration: none;
    white-space: nowrap;
}

.brand-mark {
    display: grid;
    place-items: center;
    width: 30px;
    height: 30px;
    border-radius: 9px;
    background: var(--dark-1);
    box-shadow: inset 0 1px 0 rgba(114, 245, 194, 0.25);
}

.brand-mark svg {
    width: 15px;
    height: 15px;
    stroke: var(--mint);
    stroke-width: 2.5;
    fill: none;
    stroke-linecap: round;
    stroke-linejoin: round;
}

.divider {
    width: 1px;
    height: 22px;
    background: var(--border);
    flex: 0 0 1px;
}

.search-form {
    display: flex;
    align-items: center;
    gap: 8px;
    flex: 1 1 280px;
    max-width: 420px;
    height: 36px;
    padding: 0 12px;
    border-radius: 10px;
    background: var(--bg);
    border: 1px solid transparent;
    transition: border-color 0.15s ease, background 0.15s ease;
}

.search-form:focus-within {
    background: var(--surface);
    border-color: var(--emerald);
    box-shadow: 0 0 0 3px rgba(18, 201, 139, 0.12);
}

.search-form svg {
    width: 15px;
    height: 15px;
    stroke: var(--muted);
    stroke-width: 2;
    fill: none;
    flex: 0 0 15px;
}

.search-form input {
    border: 0;
    background: transparent;
    width: 100%;
    font: inherit;
    color: var(--ink);
    outline: none;
}

.search-form input::placeholder {
    color: var(--muted);
}

.actions {
    display: flex;
    align-items: center;
    gap: 10px;
    flex-shrink: 0;
}

.btn {
    display: inline-flex;
    align-items: center;
    gap: 7px;
    height: 36px;
    padding: 0 14px;
    border-radius: 10px;
    border: 1px solid var(--border-strong);
    background: var(--surface);
    color: var(--ink);
    text-decoration: none;
    font-size: 13px;
    font-weight: 600;
    white-space: nowrap;
    transition: border-color 0.15s ease, box-shadow 0.15s ease, transform 0.15s ease;
}

.btn svg {
    width: 14px;
    height: 14px;
    stroke: currentColor;
    stroke-width: 2;
    fill: none;
    stroke-linecap: round;
    stroke-linejoin: round;
}

.btn:hover {
    border-color: var(--dark-2);
    background: #FAFDFC;
}

main {
    padding: 24px 0 48px;
    display: flex;
    flex-direction: column;
    gap: 20px;
}

.hero {
    position: relative;
    overflow: hidden;
    display: grid;
    grid-template-columns: minmax(0, 1fr) minmax(360px, 470px);
    align-items: center;
    gap: 32px;
    padding: 32px 36px;
    border-radius: 14px;
    background:
        radial-gradient(circle at 74% 50%, rgba(18, 201, 139, 0.22) 0%, rgba(18, 201, 139, 0) 48%),
        linear-gradient(125deg, var(--dark-1) 0%, var(--dark-2) 60%, #09352B 100%);
    border: 1px solid rgba(114, 245, 194, 0.14);
    box-shadow: 0 12px 30px -14px rgba(8, 45, 37, 0.5);
    color: #FFFFFF;
}

.hero::before {
    content: "";
    position: absolute;
    inset: 0;
    background-image:
        linear-gradient(rgba(114, 245, 194, 0.045) 1px, transparent 1px),
        linear-gradient(90deg, rgba(114, 245, 194, 0.045) 1px, transparent 1px);
    background-size: 28px 28px;
    mask-image: linear-gradient(90deg, transparent 20%, rgba(0, 0, 0, 0.75) 55%, transparent 92%);
    pointer-events: none;
}

.hero-copy {
    position: relative;
    z-index: 1;
}

.hero h1 {
    margin: 0 0 10px;
    font-size: clamp(28px, 3.6vw, 44px);
    font-weight: 700;
    line-height: 1.08;
    letter-spacing: -0.035em;
}

.hero p {
    margin: 0;
    color: #A9C2BA;
    font-size: 14px;
}

.breakdown {
    position: relative;
    z-index: 1;
    display: grid;
    grid-template-columns: 126px minmax(0, 1fr);
    align-items: center;
    gap: 22px;
    padding: 18px 22px;
    border-radius: 12px;
    background: rgba(16, 42, 37, 0.72);
    border: 1px solid rgba(114, 245, 194, 0.16);
    box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.05);
}

.rings {
    width: 126px;
    height: 126px;
    display: block;
    filter: drop-shadow(0 0 10px rgba(18, 201, 139, 0.22));
}

.breakdown-head {
    margin: 0 0 12px;
    font-size: 14px;
    font-weight: 650;
    letter-spacing: -0.01em;
    color: #FFFFFF;
}

.breakdown-rows {
    display: flex;
    flex-direction: column;
    gap: 9px;
}

.b-row {
    display: grid;
    grid-template-columns: minmax(112px, auto) minmax(72px, 1fr) 36px;
    align-items: center;
    gap: 10px;
    font-size: 12px;
    font-variant-numeric: tabular-nums;
}

.b-label {
    color: #CFE0DA;
    white-space: nowrap;
}

.b-track {
    height: 6px;
    border-radius: 999px;
    background: rgba(255, 255, 255, 0.1);
    overflow: hidden;
}

.b-fill {
    display: block;
    height: 100%;
    border-radius: 999px;
    background: var(--accent);
    box-shadow: 0 0 8px var(--accent);
}

.b-pct {
    text-align: right;
    color: #A9C2BA;
    font-weight: 500;
}

.all { --accent: #101A18; }
.auto-qualified { --accent: var(--emerald); }
.needs-review { --accent: var(--amber); }
.approved { --accent: var(--blue); }
.rejected { --accent: var(--coral); }

.filter-caption {
    margin: 14px 0 0;
    color: var(--muted);
    font-size: 13px;
}

.kpi-grid {
    display: grid;
    grid-template-columns: repeat(5, minmax(0, 1fr));
    gap: 14px;
}

.kpi-card {
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    gap: 8px;
    min-height: 98px;
    padding: 14px 16px;
    border-radius: 12px;
    background: var(--surface);
    border: 1px solid var(--border);
    box-shadow: 0 1px 2px rgba(16, 26, 24, 0.04);
    text-decoration: none;
    transition: border-color 0.15s ease, box-shadow 0.15s ease, transform 0.15s ease;
}

.kpi-card:hover {
    border-color: var(--border-strong);
    box-shadow: 0 6px 16px -8px rgba(16, 26, 24, 0.14);
}

.kpi-card[aria-current="page"] {
    background: #EFFBF6;
    border-color: var(--emerald);
    box-shadow:
        0 0 0 1px rgba(18, 201, 139, 0.28),
        0 8px 22px -6px rgba(18, 201, 139, 0.34);
}

.kpi-top {
    display: flex;
    align-items: center;
    gap: 7px;
    font-size: 13px;
    font-weight: 600;
    color: var(--ink);
}

.kpi-dot {
    width: 8px;
    height: 8px;
    border-radius: 50%;
    background: var(--accent);
    flex: 0 0 8px;
}

.kpi-card[aria-current="page"].all .kpi-dot {
    background: var(--dark-1);
    box-shadow: 0 0 0 3px rgba(18, 201, 139, 0.25);
}

.kpi-bottom {
    display: flex;
    align-items: flex-end;
    justify-content: space-between;
    gap: 12px;
}

.kpi-value {
    font-size: 28px;
    font-weight: 700;
    line-height: 1;
    letter-spacing: -0.03em;
    font-variant-numeric: tabular-nums;
    color: var(--ink);
}

.panel {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 14px;
    box-shadow: 0 2px 10px -4px rgba(16, 26, 24, 0.06);
    overflow: hidden;
}

.panel-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    flex-wrap: wrap;
    gap: 10px;
    padding: 16px 20px;
}

.panel-head h2 {
    margin: 0;
    font-size: 16px;
    font-weight: 700;
    letter-spacing: -0.015em;
}

.panel-meta {
    display: flex;
    align-items: center;
    gap: 12px;
    color: var(--muted);
    font-size: 13px;
    font-variant-numeric: tabular-nums;
}

.clear-search {
    color: var(--dark-1);
    font-weight: 600;
    text-decoration: none;
    padding: 2px 8px;
    border-radius: 6px;
    background: var(--bg);
    border: 1px solid var(--border);
}

.clear-search:hover {
    border-color: var(--emerald);
}

.table-scroll {
    overflow-x: auto;
}

table {
    width: 100%;
    min-width: 920px;
    border-collapse: collapse;
}

th, td {
    padding: 13px 20px;
    text-align: left;
    vertical-align: middle;
}

thead th {
    background: #F1F6F4;
    border-top: 1px solid var(--border);
    border-bottom: 1px solid var(--border);
    color: #536660;
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.05em;
    text-transform: uppercase;
}

tbody td {
    border-bottom: 1px solid #EEF3F1;
    overflow-wrap: anywhere;
}

tbody tr:last-child td {
    border-bottom: 0;
}

tbody tr:hover {
    background: #F8FBFA;
}

.col-time {
    width: 168px;
    color: #4D5E58;
    font-size: 13px;
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
}

.source-cell {
    display: inline-flex;
    align-items: center;
    gap: 7px;
    color: var(--ink);
    font-size: 13px;
    font-weight: 500;
    white-space: nowrap;
}

.source-cell svg {
    width: 15px;
    height: 15px;
    stroke: #566862;
    stroke-width: 1.75;
    fill: none;
    stroke-linecap: round;
    stroke-linejoin: round;
    flex-shrink: 0;
}

.source-cell svg.src-form {
    stroke: #D99B26;
    fill: rgba(244, 184, 79, 0.2);
}

.contact-cell {
    display: inline-flex;
    align-items: center;
    gap: 9px;
    font-weight: 600;
    color: var(--ink);
}

.avatar {
    display: inline-grid;
    place-items: center;
    width: 26px;
    height: 26px;
    border-radius: 50%;
    background: #6D7A75;
    color: #FFFFFF;
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 0.03em;
    flex: 0 0 26px;
}

.company-cell {
    color: #2A3834;
}

.intent-cell {
    font-size: 12px;
    font-weight: 650;
    letter-spacing: 0.03em;
    color: #263531;
    white-space: nowrap;
}

.badge {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    padding: 4px 10px;
    border-radius: 8px;
    font-size: 12px;
    font-weight: 650;
    white-space: nowrap;
    background: #EEF2F0;
    color: #3D4E48;
}

.badge svg {
    width: 12px;
    height: 12px;
    stroke: currentColor;
    stroke-width: 2.3;
    fill: none;
    stroke-linecap: round;
    stroke-linejoin: round;
    flex-shrink: 0;
}

.badge.auto-qualified {
    background: #12C98B;
    color: #082D25;
}

.badge.needs-review {
    background: #FDF1D6;
    color: #7D5309;
    border: 1px solid rgba(244, 184, 79, 0.45);
}

.badge.approved {
    background: #E6F0FC;
    color: #214B83;
    border: 1px solid rgba(110, 159, 224, 0.45);
}

.badge.rejected {
    background: #FDE9EC;
    color: #932732;
    border: 1px solid rgba(240, 120, 131, 0.45);
}

.col-reason {
    min-width: 240px;
    max-width: 380px;
    color: #3C4C47;
    font-size: 13px;
    line-height: 1.45;
}

.muted-dash {
    color: var(--muted);
}

.empty {
    padding: 36px 20px;
    text-align: center;
    color: var(--muted);
}

.panel-foot {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 12px 20px;
    border-top: 1px solid var(--border);
    color: var(--muted);
    font-size: 13px;
}

.pager {
    display: flex;
    align-items: center;
    gap: 6px;
}

.pager-btn {
    display: inline-grid;
    place-items: center;
    width: 30px;
    height: 30px;
    border-radius: 8px;
    border: 1px solid var(--border);
    background: var(--surface);
    color: var(--ink);
    text-decoration: none;
}

.pager-btn:hover {
    border-color: var(--emerald);
    color: var(--dark-1);
}

.pager-btn.disabled {
    opacity: 0.35;
    pointer-events: none;
}

.pager-btn svg {
    width: 14px;
    height: 14px;
    stroke: currentColor;
    stroke-width: 2;
    fill: none;
    stroke-linecap: round;
    stroke-linejoin: round;
}

@media (max-width: 1080px) {
    .hero {
        grid-template-columns: 1fr;
        gap: 20px;
        padding: 24px;
    }

    .kpi-grid {
        grid-template-columns: repeat(3, minmax(0, 1fr));
    }
}

@media (max-width: 720px) {
    .shell {
        width: calc(100% - 24px);
    }

    .topbar {
        flex-wrap: wrap;
        padding: 10px 0;
    }

    .divider {
        display: none;
    }

    .kpi-grid {
        grid-template-columns: repeat(2, minmax(0, 1fr));
    }

    .breakdown {
        grid-template-columns: 1fr;
        justify-items: start;
    }
}
"""


def display(value):
    text = str(value).strip() if value is not None else ""
    return escape(text, quote=True) if text else '<span class="muted-dash">—</span>'


def status_class(value):
    return value.lower().replace("_", "-")


def build_url(status, page, query=""):
    params = {"status": status, "page": page}
    if query:
        params["q"] = query
    return escape("/?" + urlencode(params), quote=True)


def contact_initials(name):
    parts = name.split()
    if not parts:
        return ""
    if len(parts) == 1:
        return parts[0][:2].upper()
    return (parts[0][0] + parts[-1][0]).upper()


def render_breakdown(counts):
    total = counts.get("ALL", 0)
    rings = []
    rows = []

    for key, label, color, radius in BREAKDOWN_ITEMS:
        count = counts.get(key, 0)
        ratio = count / total if total else 0.0
        percentage = round(ratio * 100)
        circumference = 2 * math.pi * radius
        filled_length = circumference * ratio

        rings.append(
            f'<circle cx="70" cy="70" r="{radius}" fill="none" '
            'stroke="rgba(255,255,255,0.1)" stroke-width="6.5"/>'
        )
        if count > 0:
            rings.append(
                f'<circle cx="70" cy="70" r="{radius}" fill="none" stroke="{color}" '
                f'stroke-width="6.5" stroke-linecap="round" '
                f'stroke-dasharray="{filled_length:.2f} {circumference:.2f}" '
                'transform="rotate(-90 70 70)"/>'
            )

        rows.append(
            f'<div class="b-row {status_class(key)}">'
            f'<span class="b-label">{label} ({count})</span>'
            f'<span class="b-track"><span class="b-fill" style="width: {percentage}%"></span></span>'
            f'<span class="b-pct">{percentage}%</span>'
            "</div>"
        )

    lead_word = "Lead" if total == 1 else "Leads"
    chart_description = escape(
        ", ".join(f"{label}: {counts.get(key, 0)}" for key, label, _, _ in BREAKDOWN_ITEMS),
        quote=True,
    )

    return (
        '<section class="breakdown" aria-label="Routing breakdown">'
        f'<svg class="rings" viewBox="0 0 140 140" role="img" aria-label="{chart_description}">'
        f'{"".join(rings)}'
        "</svg>"
        "<div>"
        f'<h2 class="breakdown-head">{total} {lead_word} Received</h2>'
        f'<div class="breakdown-rows">{"".join(rows)}</div>'
        "</div>"
        "</section>"
    )


def render_row(row):
    created_at = row["created_at"]
    date_text = None
    if created_at is not None:
        if created_at.utcoffset() is None:
            created_at = created_at.replace(tzinfo=timezone.utc)
            india_time = timezone(timedelta(hours=5, minutes=30), name="IST")
            date_text = created_at.astimezone(india_time).strftime("%d %b %Y, %H:%M %Z")

    source = (row["source"] or "").strip()
    source_icon = SOURCE_ICONS.get(source.lower(), SOURCE_ICONS["dm"])
    source_html = (
        f'<span class="source-cell">{source_icon}{escape(source, quote=True)}</span>'
        if source
        else '<span class="muted-dash">—</span>'
    )

    contact_name = (row["contact_name"] or "").strip()
    email = (row["email"] or "").strip()
    if contact_name:
        initials = escape(contact_initials(contact_name), quote=True)
        contact_html = (
            '<span class="contact-cell">'
            f'<span class="avatar" aria-hidden="true">{initials}</span>'
            f"{escape(contact_name, quote=True)}</span>"
        )
    elif email:
        contact_html = f'<span class="contact-cell">{escape(email, quote=True)}</span>'
    else:
        contact_html = '<span class="muted-dash">—</span>'

    status = row["status"]
    badge_class = escape(status_class(status), quote=True)
    status_label = escape(
        FILTERS.get(status, status.replace("_", " ").title()),
        quote=True,
    )
    status_icon = STATUS_ICONS.get(status, "")

    return (
        f'<tr><td class="col-time">{display(date_text)}</td>'
        f"<td>{source_html}</td>"
        f"<td>{contact_html}</td>"
        f'<td class="company-cell">{display(row["company_name"])}</td>'
        f'<td class="intent-cell">{display(row["intent"])}</td>'
        f'<td><span class="badge {badge_class}">{status_icon}{status_label}</span></td>'
        f'<td class="col-reason">{display(row["routing_reason"])}</td>'
        f'<td><a href="/leads/{escape(str(row["id"]), quote=True)}">View Lead</a></td>'
        "</tr>"
    )


@router.get("/", response_class=HTMLResponse)
def show_dashboard(status: str = "ALL", page: int = 1, q: str = ""):
    status = status.strip().upper()
    if status not in FILTERS:
        status = "ALL"

    query = q.strip()[:120]
    where_sql, where_params = build_lead_filter(status, query)

    try:
        with psycopg.connect(
            os.environ["DATABASE_URL"], connect_timeout=5, row_factory=dict_row
        ) as db:
            counts = {
                row["status"]: row["total"]
                for row in db.execute(
                    "SELECT status, count(*) AS total FROM leads GROUP BY status"
                ).fetchall()
            }
            counts["ALL"] = sum(counts.values())

            if query:
                total = db.execute(
                    f"SELECT count(*) AS total FROM leads {where_sql}",
                    where_params,
                ).fetchone()["total"]
            else:
                total = counts.get(status, 0)

            last_page = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
            page = min(max(page, 1), last_page)

            rows = db.execute(
                f"""
                SELECT
                    id,
                    created_at,
                    source,
                    status,
                    routing_reason,
                    extracted_current->>'contact_name' AS contact_name,
                    extracted_current->>'email' AS email,
                    extracted_current->>'company_name' AS company_name,
                    extracted_current->>'intent' AS intent
                FROM leads
                {where_sql}
                ORDER BY created_at DESC, id DESC
                LIMIT %s OFFSET %s
                """,
                (*where_params, PAGE_SIZE, (page - 1) * PAGE_SIZE),
            ).fetchall()
    except (KeyError, psycopg.Error):
        return HTMLResponse(
            "<h1>Leads are temporarily unavailable</h1><p>Please refresh and try again.</p>",
            status_code=503,
            headers=NO_CACHE,
        )

    status_cards = []
    for key, label in FILTERS.items():
        current = ' aria-current="page"' if key == status else ""
        count = counts.get(key, 0)
        status_cards.append(
            f'<a class="kpi-card {status_class(key)}" href="{build_url(key, 1, query)}"{current}>'
            f'<span class="kpi-top"><span class="kpi-dot" aria-hidden="true"></span>{label}</span>'
            '<span class="kpi-bottom">'
            f'<strong class="kpi-value">{count}</strong>'
            "</span></a>"
        )

    table_rows = "".join(render_row(row) for row in rows)
    if not table_rows:
        empty_message = (
            "No leads match your current filter and search."
            if query
            else "No leads in this view."
        )
        table_rows = f'<tr><td colspan="7" class="empty">{empty_message}</td></tr>'

    if rows:
        first_row = (page - 1) * PAGE_SIZE + 1
        last_row = first_row + len(rows) - 1
        range_text = f"Showing {first_row}–{last_row} of {total}"
    else:
        range_text = "Showing 0 leads"

    clear_link = (
        f'<a class="clear-search" href="{build_url(status, 1)}">Clear search</a>'
        if query
        else ""
    )

    prev_class = "pager-btn" if page > 1 else "pager-btn disabled"
    next_class = "pager-btn" if page < last_page else "pager-btn disabled"
    prev_href = build_url(status, max(1, page - 1), query)
    next_href = build_url(status, min(last_page, page + 1), query)
    prev_disabled = ' aria-disabled="true" tabindex="-1"' if page == 1 else ""
    next_disabled = ' aria-disabled="true" tabindex="-1"' if page == last_page else ""

    filter_caption = '<p class="filter-caption">All-time status totals</p>' if query else ""

    export_params = {"status": status}
    if query:
        export_params["q"] = query

    export_href = escape(
        "/export/leads.csv?" + urlencode(export_params),
        quote=True,
    )

    html = f"""<!doctype html>
<html lang="en">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Lead Triage — Lead Intake Dashboard</title>
    <style>{STYLES}</style>
</head>
<body>
    <div class="topbar-wrap">
        <header class="shell topbar">
            <div class="topbar-left">
                <a class="brand" href="/">
                    <span class="brand-mark" aria-hidden="true">
                        <svg viewBox="0 0 16 16"><path d="M3.25 8.5 6.5 11.75 12.75 4.75"/></svg>
                    </span>
                    Lead Triage
                </a>
                <span class="divider" aria-hidden="true"></span>
                <form class="search-form" method="get" action="/" role="search">
                    <svg viewBox="0 0 16 16" aria-hidden="true">
                        <circle cx="7" cy="7" r="4.75"/>
                        <path d="m10.5 10.5 3.25 3.25"/>
                    </svg>
                    <input type="hidden" name="status" value="{escape(status, quote=True)}">
                    <input
                        type="search"
                        name="q"
                        value="{escape(query, quote=True)}"
                        placeholder="Search leads, domains, or sources..."
                        aria-label="Search leads"
                    >
                </form>
            </div>
            <div class="actions">
                <a class="btn" href="/leads/new">Add Lead</a>
                <a class="btn" href="/settings/webhook">Webhook Settings</a>
                <a class="btn" href="{build_url(status, page, query)}">
                    <svg viewBox="0 0 16 16" aria-hidden="true">
                        <path d="M13 8a5 5 0 1 1-1.25-3.3M13 2.75v2.75h-2.75"/>
                    </svg>
                    Refresh
                </a>
            </div>
        </header>
    </div>

    <main class="shell">
        <section class="hero">
            <div class="hero-copy">
                <h1>Lead Intake Dashboard</h1>
                <p>Demo environment. Please use sample leads only.</p>
            </div>
            {render_breakdown(counts)}
        </section>

        {filter_caption}
        <nav class="kpi-grid" aria-label="Filter leads by status">{"".join(status_cards)}</nav>

        <section class="panel" aria-labelledby="table-heading">
            <div class="panel-head">
                <h2 id="table-heading">{FILTERS[status]}</h2>
                <div class="panel-meta">
                    {clear_link}
                    <a class="btn" href="{export_href}">Export CSV</a>
                    <span>{range_text}</span>
                </div>
            </div>

            <div class="table-scroll" tabindex="0" role="region" aria-label="Saved leads table">
                <table>
                    <thead>
                        <tr>
                            <th scope="col">Received</th>
                            <th scope="col">Source</th>
                            <th scope="col">Contact</th>
                            <th scope="col">Company</th>
                            <th scope="col">Intent</th>
                            <th scope="col">Status</th>
                            <th scope="col">Routing Reason</th>
                            <th scope="col">Details</th>
                        </tr>
                    </thead>
                    <tbody>{table_rows}</tbody>
                </table>
            </div>

            <div class="panel-foot">
                <span>Page {page} of {last_page}</span>
                <div class="pager">
                    <a class="{prev_class}" href="{prev_href}"{prev_disabled} aria-label="Previous page">
                        <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M10 3.5 5.5 8 10 12.5"/></svg>
                    </a>
                    <a class="{next_class}" href="{next_href}"{next_disabled} aria-label="Next page">
                        <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M6 3.5 10.5 8 6 12.5"/></svg>
                    </a>
                </div>
            </div>
        </section>
    </main>
</body>
</html>"""

    return HTMLResponse(html, headers=NO_CACHE)

def build_lead_filter(status, query):
    selected_status = (status or "ALL").strip().upper()
    cleaned_query = (query or "").strip()[:120]

    clauses = []
    params = []

    if selected_status in FILTERS and selected_status != "ALL":
        clauses.append("status = %s")
        params.append(selected_status)

    if cleaned_query:
        search_text = (
            cleaned_query.replace("\\", "\\\\")
            .replace("%", "\\%")
            .replace("_", "\\_")
        )
        search_pattern = f"%{search_text}%"

        search_columns = (
            "source",
            "COALESCE(routing_reason, '')",
            "COALESCE(extracted_current->>'contact_name', '')",
            "COALESCE(extracted_current->>'email', '')",
            "COALESCE(extracted_current->>'company_name', '')",
            "COALESCE(extracted_current->>'company_domain', '')",
            "COALESCE(extracted_current->>'intent', '')",
        )

        search_clauses = []
        for column in search_columns:
            search_clauses.append(fr"{column} ILIKE %s ESCAPE E'\\'")
            params.append(search_pattern)

        clauses.append("(" + " OR ".join(search_clauses) + ")")

    where_sql = "WHERE " + " AND ".join(clauses) if clauses else ""
    return where_sql, tuple(params)

def export_csv_cell(value):
    if value is None:
        return ""

    text = str(value)
    # Prefix formula-like text so spreadsheet apps display it as text.
    if text.startswith(("\t", "\r", "\n")) or text.lstrip().startswith(
        ("=", "+", "-", "@", "＝", "＋", "－", "＠")
    ):
        return "'" + text

    return text


@router.get("/export/leads.csv")
def export_leads_csv(status: str = "ALL", q: str = ""):
    where_sql, params = build_lead_filter(status, q)

    output = io.StringIO(newline="")
    writer = csv.writer(output, quoting=csv.QUOTE_ALL)
    writer.writerow([
        "lead_id", "received_at", "source", "contact_name", "email",
        "company_name", "company_domain", "intent", "status", "routing_reason",
    ])

    try:
        with psycopg.connect(
            os.environ["DATABASE_URL"], connect_timeout=5
        ) as db:
            rows = db.execute(
                f"""
                SELECT id, created_at, source,
                       extracted_current->>'contact_name',
                       extracted_current->>'email',
                       extracted_current->>'company_name',
                       extracted_current->>'company_domain',
                       extracted_current->>'intent',
                       status, routing_reason
                FROM leads
                {where_sql}
                ORDER BY created_at DESC, id DESC
                """,
                params,
            )

            for row in rows:
                writer.writerow(export_csv_cell(value) for value in row)

    except (KeyError, psycopg.Error):
        return HTMLResponse(
            '<h1>CSV export unavailable</h1><a href="/">Back to Dashboard</a>',
            status_code=503,
            headers=NO_CACHE,
        )

    return Response(
        content=output.getvalue().encode("utf-8-sig"),
        media_type="text/csv",
        headers={
            **NO_CACHE,
            "Content-Disposition": 'attachment; filename="leads.csv"',
        },
    )