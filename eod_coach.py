"""
eod_coach.py — Bright Signal OS
Runs weekdays at 6pm via cron.
Reviews today's calls and gives direct coaching feedback grounded in your own standards.

The coaching quality is entirely determined by the QUALIFICATION_CRITERIA below.
Write it to match your actual standards — what a strong fit looks like, what
fast-disqualifies, what a good close sounds like. Be specific and honest.

Cron: 0 18 * * 1-5 /usr/bin/python3 /path/to/eod_coach.py
"""

from datetime import datetime
from utils import (
    get_claude_client, get_airtable_client, get_gmail_service,
    get_granola_meetings, get_full_pipeline,
    send_html_email, call_claude_json
)

# ── YOUR QUALIFICATION CRITERIA ───────────────────────────────────────────────
# This document IS the system prompt. The more specific you are, the more
# useful the coaching becomes. Rewrite this to reflect your actual standards.
# See README.md for guidance on how to structure this.

QUALIFICATION_CRITERIA = """
You are reviewing sales and business development calls for a fractional product consultant
who works with Seed–Series B digital health companies.

STRONG FIT signals:
- Company is building a consumer-grade product with clinical credibility requirements
- Clear budget authority in the room (decision-maker present or explicitly named)
- Budget range confirmed ($8k+ for sprint, $10k+/mo for embedded)
- Defined problem with urgency — something is at risk if it stays unsolved
- CEO or CPO-level sponsor, not just a VP of Product execution hire

FAST DISQUALIFIERS:
- Sprint execution requests (Jira PM, backlog grooming, weekly standups) — this is not the work
- No decision-maker involved — proxy conversations that require another approval layer
- No budget clarity after being asked directly
- "We'll figure out scope together" with no anchor — scope-setting for free
- Pure B2B SaaS with no behavior change or clinical layer

WHAT A GOOD CLOSE LOOKS LIKE:
- A specific next step with a date, not "let me send something"
- Budget confirmed, even roughly, before proposing scope
- Prospect volunteered what's at risk if problem stays unsolved (the leverage question)
- Clear decision timeline established

CALL TYPES:
- Pipeline development (discovery, proposal, closing)
- Networking (relationship-building, no immediate opportunity)
- Partnership development (potential collaboration, referral, co-venture)
- Advisory (someone seeking guidance, not a client relationship)

Score each call 0–16 based on:
- Decision-maker present (0-4)
- Budget confirmed (0-4)
- Problem urgency established (0-4)
- Clean next step with date (0-4)
"""

SYSTEM_PROMPT = f"""
{QUALIFICATION_CRITERIA}

Review each meeting provided. For each one, give direct coaching feedback.
Do not soften it. If something was missed, say so clearly.

Return ONLY valid JSON:
{{
  "date": "Day, Month DD",
  "calls": [
    {{
      "company": "Company name",
      "contact": "Contact name and title",
      "call_type": "Pipeline development|Networking|Partnership development|Advisory",
      "score": 11,
      "score_max": 16,
      "verdict": "YES — Propose engagement|MAYBE → Propose Paid Phase 0|NO — Fast disqualifier triggered. Exit cleanly.|GOOD — Relationship advanced",
      "verdict_style": "green|yellow|red|blue",
      "what_landed": "2-3 sentences on what worked.",
      "what_was_missing": "2-3 sentences on what was missed or weak.",
      "next_move": "Specific, concrete next action with timing."
    }}
  ]
}}

Note: score and next_move should be calibrated to call_type.
Pipeline calls use the full 0-16 scoring rubric.
Networking/Advisory/Partnership calls should be scored on: 
  clarity of purpose (0-4), relationship advanced (0-4), concrete follow-up defined (0-4), mutual value established (0-4).
"""


def match_meeting_to_prospect(meeting, pipeline):
    """Try to match a meeting title/participants to a CRM record."""
    title = meeting.get("title", "").lower()
    participants = [p.lower() for p in meeting.get("participants", [])]

    for prospect in pipeline:
        company = prospect.get("Company", "").lower()
        contact = prospect.get("Contact Name", "").lower()
        if company and (company in title or any(company in p for p in participants)):
            return prospect
        if contact and any(contact in p for p in participants):
            return prospect
    return None


def format_meeting_for_prompt(meeting, matched_prospect):
    title = meeting.get("title", "Untitled")
    date = meeting.get("date", "")
    participants = ", ".join(meeting.get("participants", []))
    transcript = meeting.get("transcript", meeting.get("notes", "No transcript available."))

    crm_context = ""
    if matched_prospect:
        crm_context = f"""
CRM record: {matched_prospect.get("Company")} | Status: {matched_prospect.get("Status")} | 
Next Step: {matched_prospect.get("Next Step")} | Stage: {matched_prospect.get("Stage", "")}"""

    return f"""
MEETING: {title}
Date: {date}
Participants: {participants}{crm_context}

TRANSCRIPT/NOTES:
{transcript[:3000]}
"""


def build_email_html(data):
    calls = data.get("calls", [])
    pipeline_calls = [c for c in calls if c.get("call_type") == "Pipeline development"]
    other_calls = [c for c in calls if c.get("call_type") != "Pipeline development"]

    proposal_count = sum(1 for c in calls if "YES" in c.get("verdict", "") or "MAYBE" in c.get("verdict", ""))
    disqualified_count = sum(1 for c in calls if "NO" in c.get("verdict", ""))

    verdict_styles = {
        "green":  ("#E1F5EE", "#0F6E56"),
        "yellow": ("#FAEEDA", "#854F0B"),
        "red":    ("#FCEBEB", "#A32D2D"),
        "blue":   ("#E6F1FB", "#185FA5"),
    }

    call_type_badges = {
        "Pipeline development": ("#FAEEDA", "#854F0B"),
        "Networking": ("#E6F1FB", "#185FA5"),
        "Partnership development": ("#E1F5EE", "#0F6E56"),
        "Advisory": ("#EEEDFE", "#3C3489"),
    }

    call_blocks = ""
    for call in calls:
        style = call.get("verdict_style", "yellow")
        v_bg, v_color = verdict_styles.get(style, ("#FAEEDA", "#854F0B"))
        score = call.get("score", 0)
        score_max = call.get("score_max", 16)
        call_type = call.get("call_type", "Pipeline development")
        ct_bg, ct_color = call_type_badges.get(call_type, ("#F1EFE8", "#5F5E5A"))

        call_blocks += f"""
        <div style="margin-bottom:24px;border:1px solid #e8e5e0;border-radius:12px;overflow:hidden">
          <div style="padding:14px 20px;border-bottom:1px solid #e8e5e0;background:#fafaf8;display:flex;justify-content:space-between;align-items:center">
            <div>
              <div style="font-size:15px;font-weight:600;color:#2c2c2a">{call['company']}</div>
              <div style="font-size:12px;color:#888780;margin-top:2px">{call['contact']}</div>
              <div style="margin-top:6px">
                <span style="font-size:10px;font-weight:600;padding:2px 8px;border-radius:10px;background:{ct_bg};color:{ct_color}">{call_type}</span>
              </div>
            </div>
            <span style="font-size:12px;font-weight:600;padding:3px 10px;border-radius:20px;background:#FAEEDA;color:#854F0B">{score}/{score_max}</span>
          </div>
          <div style="padding:16px 20px;font-size:13px;color:#2c2c2a;line-height:1.7">
            <div style="margin-bottom:12px;padding:10px 14px;border-radius:8px;background:{v_bg};font-size:12px;font-weight:600;color:{v_color}">VERDICT: {call['verdict']}</div>
            <div style="margin-bottom:10px"><strong>What landed well</strong><br>{call['what_landed']}</div>
            <div style="margin-bottom:10px"><strong>What was missing</strong><br>{call['what_was_missing']}</div>
            <div style="padding:10px 14px;border-radius:8px;background:#f5f3ef;font-size:12px;color:#5F5E5A"><strong>Next move:</strong> {call['next_move']}</div>
          </div>
        </div>"""

    date_str = data.get("date", datetime.now().strftime("%A, %B %d"))
    summary = f"{len(calls)} call{'s' if len(calls) != 1 else ''} reviewed"
    if proposal_count:
        summary += f" · {proposal_count} proposal opportunit{'ies' if proposal_count > 1 else 'y'}"
    if disqualified_count:
        summary += f" · {disqualified_count} disqualified"

    return f"""<!DOCTYPE html><html><body style="margin:0;padding:0;background:#f5f3ef;font-family:-apple-system,BlinkMacSystemFont,sans-serif">
<div style="max-width:620px;margin:32px auto;background:#fff;border-radius:16px;overflow:hidden;border:1px solid #e8e5e0">
  <div style="padding:28px 32px 20px;border-bottom:1px solid #e8e5e0">
    <div style="font-size:11px;font-weight:500;letter-spacing:.08em;text-transform:uppercase;color:#888780;margin-bottom:6px">Bright Signal EOD</div>
    <div style="font-size:22px;font-weight:500;color:#2c2c2a">EOD Coach — {date_str}</div>
    <div style="font-size:13px;color:#888780;margin-top:4px">{summary}</div>
  </div>
  <div style="padding:24px 32px">{call_blocks}</div>
  <div style="padding:16px 32px;border-top:1px solid #e8e5e0;background:#fafaf8">
    <div style="font-size:11px;color:#b4b2a9">Generated {datetime.now().strftime("%Y-%m-%d %H:%M")} · Bright Signal Coach · Granola · Airtable</div>
  </div>
</div></body></html>"""


def run():
    print(f"[{datetime.now().isoformat()}] Running EOD coach...")

    claude = get_claude_client()
    tables = get_airtable_client()
    gmail = get_gmail_service()
    pipeline = get_full_pipeline(tables)

    meetings = get_granola_meetings(days=1)

    if not meetings:
        print("No meetings today. Skipping.")
        return

    meetings_text = "\n\n---\n\n".join(
        format_meeting_for_prompt(m, match_meeting_to_prospect(m, pipeline))
        for m in meetings
    )

    user_prompt = f"""
Today is {datetime.now().strftime("%A, %B %d, %Y")}.

Review these {len(meetings)} meeting(s) and provide coaching for each.

{meetings_text}

Return valid JSON only.
"""

    data = call_claude_json(claude, SYSTEM_PROMPT, user_prompt, max_tokens=3000)

    html = build_email_html(data)
    send_html_email(gmail, f"EOD Coach — {datetime.now().strftime('%A, %B %d')}", html)
    print("Done.")


if __name__ == "__main__":
    run()
