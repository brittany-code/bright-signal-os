"""
email_processor.py — Bright Signal OS
Runs every 2 hours via cron.
Reads Gmail, matches threads to CRM records, writes summaries back to Airtable.
When someone replies to a proposal, Airtable knows about it automatically.

Cron: 0 */2 * * * /usr/bin/python3 /path/to/email_processor.py
"""

import json
from datetime import datetime
from utils import (
    get_claude_client, get_airtable_client, get_gmail_service,
    get_recent_email_threads, get_full_pipeline, call_claude_json
)

SYSTEM_PROMPT = """
You are processing email threads for a fractional consultant's CRM.
Given a list of email threads and a list of CRM prospects, determine:
1. Which threads are relevant to an existing prospect (match by company name, contact name, or email domain)
2. What the thread signals (reply to proposal, scheduling request, warm interest, cold/no signal, referral/intro)
3. What CRM update is needed

Return ONLY valid JSON:
{
  "matches": [
    {
      "company": "Company name from CRM",
      "signal": "reply_to_proposal|scheduling_request|warm_interest|referral_intro|cold_no_action",
      "summary": "One sentence: what happened in this thread.",
      "suggested_next_step": "What to do next (or null if no action needed)",
      "suggested_follow_up_date": "YYYY-MM-DD or null"
    }
  ]
}

Only include threads that match an existing CRM prospect. Ignore promotional, social, and irrelevant threads.
"""


def run():
    print(f"[{datetime.now().isoformat()}] Running email processor...")

    claude = get_claude_client()
    tables = get_airtable_client()
    gmail = get_gmail_service()

    threads = get_recent_email_threads(gmail, days=1, max_results=30)
    pipeline = get_full_pipeline(tables)

    if not threads:
        print("No recent threads. Done.")
        return

    prospect_names = "\n".join(
        f"- {p.get('Company', '')} | {p.get('Contact Name', '')} | {p.get('Email', '')}"
        for p in pipeline
    )

    threads_text = "\n".join(
        f"- From: {t['from']} | Subject: {t['subject']} | {t['snippet'][:150]}"
        for t in threads
    )

    user_prompt = f"""
ACTIVE CRM PROSPECTS:
{prospect_names}

RECENT EMAIL THREADS:
{threads_text}

Match threads to CRM prospects and return updates. Return valid JSON only.
"""

    data = call_claude_json(claude, SYSTEM_PROMPT, user_prompt, max_tokens=2000)
    matches = data.get("matches", [])

    if not matches:
        print("No CRM-relevant threads found.")
        return

    # Write updates back to Airtable
    prospects_table = tables["prospects"]
    interactions_table = tables["interactions"]

    for match in matches:
        company = match.get("company", "")
        if not company:
            continue

        # Find the Airtable record
        records = prospects_table.all(formula=f"{{Company}} = '{company}'")
        if not records:
            print(f"No CRM record found for: {company}")
            continue

        record = records[0]
        record_id = record["id"]

        # Log an interaction
        interactions_table.create({
            "Prospect": [record_id],
            "Type": "Email",
            "Summary": match.get("summary", ""),
            "Signal": match.get("signal", ""),
            "Date": datetime.now().date().isoformat(),
        })

        # Update next step and follow-up date if suggested
        updates = {}
        if match.get("suggested_next_step"):
            updates["Next Step"] = match["suggested_next_step"]
        if match.get("suggested_follow_up_date"):
            updates["Follow-up Date"] = match["suggested_follow_up_date"]

        if updates:
            prospects_table.update(record_id, updates)

        print(f"Updated: {company} — {match.get('signal')} — {match.get('summary')}")

    print(f"Done. Processed {len(matches)} CRM updates.")


if __name__ == "__main__":
    run()
