"""
meeting_processor.py — Bright Signal OS
Runs every hour via cron.
Polls Granola for new meeting notes, extracts insights with Claude,
updates the prospect record and creates an interaction log in Airtable.
A call ends — Airtable updates automatically.

Cron: 0 * * * * /usr/bin/python3 /path/to/meeting_processor.py
"""

import json
from datetime import datetime, timedelta, timezone
from utils import (
    get_claude_client, get_airtable_client, get_granola_meetings,
    get_full_pipeline, call_claude_json
)

SYSTEM_PROMPT = """
You are processing meeting notes for a fractional consultant's CRM.
Given a meeting transcript or notes and a list of CRM prospects, extract a structured update.

Return ONLY valid JSON:
{
  "company": "Company name from CRM, or null if no match",
  "call_type": "Pipeline development|Networking|Partnership development|Advisory|Internal",
  "summary": "2-3 sentence summary of what happened and what was decided.",
  "signals": ["signal1", "signal2"],
  "next_step": "Specific next action, or null",
  "follow_up_date": "YYYY-MM-DD, or null",
  "stage_update": "New pipeline stage, or null if unchanged",
  "flags": ["any concerns or red flags, or empty list"]
}

Signal options: budget_confirmed, decision_maker_present, proposal_requested, 
follow_up_scheduled, disqualifier_triggered, warm_interest, 
relationship_advanced, referral_mentioned
"""


def run():
    print(f"[{datetime.now().isoformat()}] Running meeting processor...")

    claude = get_claude_client()
    tables = get_airtable_client()
    pipeline = get_full_pipeline(tables)

    # Only fetch meetings from the last hour
    meetings = get_granola_meetings(days=0.1)  # ~2.5 hours

    if not meetings:
        print("No new meetings. Done.")
        return

    prospect_names = "\n".join(
        f"- {p.get('Company', '')} | {p.get('Contact Name', '')} | Stage: {p.get('Stage', '')}"
        for p in pipeline
    )

    for meeting in meetings:
        title = meeting.get("title", "Untitled")
        participants = ", ".join(meeting.get("participants", []))
        transcript = meeting.get("transcript", meeting.get("notes", ""))

        if not transcript:
            print(f"No transcript for: {title} — skipping")
            continue

        user_prompt = f"""
ACTIVE CRM PROSPECTS:
{prospect_names}

MEETING: {title}
Participants: {participants}
Date: {meeting.get('date', '')}

TRANSCRIPT/NOTES:
{transcript[:3000]}

Extract a structured CRM update. Return valid JSON only.
"""

        data = call_claude_json(claude, SYSTEM_PROMPT, user_prompt, max_tokens=1000)

        company = data.get("company")
        if not company:
            print(f"No CRM match for: {title}")
            # Still log it as an unmatched interaction for review
            tables["interactions"].create({
                "Type": "Meeting (unmatched)",
                "Summary": data.get("summary", ""),
                "Call Type": data.get("call_type", ""),
                "Date": datetime.now().date().isoformat(),
                "Raw Title": title,
            })
            continue

        # Find the Airtable record
        records = tables["prospects"].all(formula=f"{{Company}} = '{company}'")
        if not records:
            print(f"No CRM record found for: {company}")
            continue

        record = records[0]
        record_id = record["id"]

        # Log interaction
        tables["interactions"].create({
            "Prospect": [record_id],
            "Type": "Meeting",
            "Call Type": data.get("call_type", ""),
            "Summary": data.get("summary", ""),
            "Signals": ", ".join(data.get("signals", [])),
            "Flags": ", ".join(data.get("flags", [])),
            "Date": datetime.now().date().isoformat(),
        })

        # Update prospect record
        updates = {}
        if data.get("next_step"):
            updates["Next Step"] = data["next_step"]
        if data.get("follow_up_date"):
            updates["Follow-up Date"] = data["follow_up_date"]
        if data.get("stage_update"):
            updates["Stage"] = data["stage_update"]
        updates["Last Call Date"] = datetime.now().date().isoformat()

        tables["prospects"].update(record_id, updates)

        print(f"Updated: {company} — {data.get('call_type')} — {data.get('summary', '')[:80]}")

    print("Done.")


if __name__ == "__main__":
    run()
