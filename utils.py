"""
utils.py — Shared helpers for Bright Signal OS
"""

import os
import base64
import json
from datetime import datetime, timedelta, timezone
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from dotenv import load_dotenv

import anthropic
from pyairtable import Api as AirtableApi
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

load_dotenv()


# ── Clients ──────────────────────────────────────────────────────────────────

def get_claude_client():
    return anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])


def get_airtable_client():
    api = AirtableApi(os.environ["AIRTABLE_API_KEY"])
    base_id = os.environ["AIRTABLE_BASE_ID"]
    return {
        "prospects": api.table(base_id, os.environ.get("AIRTABLE_PROSPECTS_TABLE", "Prospects")),
        "interactions": api.table(base_id, os.environ.get("AIRTABLE_INTERACTIONS_TABLE", "Interactions")),
        "tasks": api.table(base_id, os.environ.get("AIRTABLE_TASKS_TABLE", "Tasks")),
        "goals": api.table(base_id, os.environ.get("AIRTABLE_GOALS_TABLE", "WeeklyGoals")),
    }


def get_gmail_service():
    creds = Credentials(
        token=None,
        refresh_token=os.environ["GMAIL_REFRESH_TOKEN"],
        client_id=os.environ["GMAIL_CLIENT_ID"],
        client_secret=os.environ["GMAIL_CLIENT_SECRET"],
        token_uri="https://oauth2.googleapis.com/token",
        scopes=["https://www.googleapis.com/auth/gmail.modify"],
    )
    return build("gmail", "v1", credentials=creds)


# ── Airtable helpers ──────────────────────────────────────────────────────────

def get_prospects_due_today(tables):
    """Return prospects whose follow-up date is today or overdue."""
    today = datetime.now().date().isoformat()
    records = tables["prospects"].all(
        formula=f"AND({{Follow-up Date}} <= '{today}', {{Status}} != 'Closed', {{Status}} != 'Archived')",
        sort=["Follow-up Date"],
    )
    return [r["fields"] for r in records]


def get_open_tasks(tables):
    """Return incomplete tasks from Airtable."""
    records = tables["tasks"].all(
        formula="NOT({Done})",
        sort=["Due Date"],
    )
    return [r["fields"] for r in records]


def get_full_pipeline(tables):
    """Return all active prospects."""
    records = tables["prospects"].all(
        formula="NOT(OR({Status} = 'Closed', {Status} = 'Archived'))",
        sort=["-Last Modified"],
    )
    return [r["fields"] for r in records]


def get_latest_weekly_goals(tables):
    """Return the most recent weekly goals record."""
    records = tables["goals"].all(sort=["-Created"], max_records=1)
    if records:
        return records[0]["fields"].get("Goals", "")
    return ""


def store_weekly_goals(tables, goals_text):
    """Save this week's goals to Airtable so morning briefing can reference them."""
    tables["goals"].create({
        "Goals": goals_text,
        "Week": datetime.now().date().isoformat(),
    })


# ── Gmail helpers ─────────────────────────────────────────────────────────────

def get_recent_email_threads(service, days=2, max_results=20):
    """Return a list of recent email thread summaries."""
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y/%m/%d")
    query = f"after:{cutoff} -from:me -category:promotions -category:social"
    results = service.users().messages().list(
        userId="me", q=query, maxResults=max_results
    ).execute()

    threads = []
    for msg in results.get("messages", []):
        detail = service.users().messages().get(
            userId="me", id=msg["id"], format="metadata",
            metadataHeaders=["From", "Subject", "Date"]
        ).execute()
        headers = {h["name"]: h["value"] for h in detail["payload"]["headers"]}
        snippet = detail.get("snippet", "")
        threads.append({
            "from": headers.get("From", ""),
            "subject": headers.get("Subject", ""),
            "date": headers.get("Date", ""),
            "snippet": snippet,
        })
    return threads


def save_gmail_draft(service, to, subject, html_body):
    """Save a draft email in Gmail."""
    sender = os.environ["GMAIL_SENDER_ADDRESS"]
    msg = MIMEMultipart("alternative")
    msg["From"] = sender
    msg["To"] = to
    msg["Subject"] = subject
    msg.attach(MIMEText(html_body, "html"))

    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
    service.users().drafts().create(
        userId="me", body={"message": {"raw": raw}}
    ).execute()


def send_html_email(service, subject, html_body):
    """Send an HTML email to the configured recipient."""
    sender = os.environ["GMAIL_SENDER_ADDRESS"]
    recipient = os.environ["GMAIL_RECIPIENT_ADDRESS"]

    msg = MIMEMultipart("alternative")
    msg["From"] = sender
    msg["To"] = recipient
    msg["Subject"] = subject
    msg.attach(MIMEText(html_body, "html"))

    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
    service.users().messages().send(
        userId="me", body={"raw": raw}
    ).execute()
    print(f"Sent: {subject}")


# ── Granola helpers ───────────────────────────────────────────────────────────

def get_granola_meetings(days=1):
    """
    Fetch recent meetings from Granola.
    Returns a list of dicts with keys: title, date, participants, transcript.
    
    Note: Granola's API is in private beta. Replace this with the
    actual endpoint and auth pattern from their docs once you have access.
    """
    import requests

    api_key = os.environ.get("GRANOLA_API_KEY", "")
    if not api_key:
        print("Warning: GRANOLA_API_KEY not set — skipping meeting fetch")
        return []

    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()

    # Adjust URL and payload to match Granola's actual API spec
    response = requests.get(
        "https://api.granola.ai/v1/meetings",
        headers={"Authorization": f"Bearer {api_key}"},
        params={"after": cutoff},
        timeout=10,
    )

    if response.status_code != 200:
        print(f"Granola API error: {response.status_code} {response.text}")
        return []

    data = response.json()
    return data.get("meetings", [])


# ── Claude helpers ────────────────────────────────────────────────────────────

def call_claude(client, system_prompt, user_prompt, max_tokens=2000):
    """Call Claude and return the text response."""
    message = client.messages.create(
        model="claude-opus-4-5",
        max_tokens=max_tokens,
        system=system_prompt,
        messages=[{"role": "user", "content": user_prompt}],
    )
    return message.content[0].text


def call_claude_json(client, system_prompt, user_prompt, max_tokens=2000):
    """Call Claude and parse the JSON response. Prompt must instruct JSON output."""
    text = call_claude(client, system_prompt, user_prompt, max_tokens)
    # Strip markdown fences if present
    text = text.strip()
    if text.startswith("```"):
        text = "\n".join(text.split("\n")[1:])
        text = text.rsplit("```", 1)[0]
    return json.loads(text.strip())
