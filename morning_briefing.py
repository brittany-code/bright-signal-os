"""
morning_briefing.py — Bright Signal OS
Runs weekdays at 8am via cron.
Produces a goal-anchored plan for the day with draft emails saved in Gmail.

Cron: 0 8 * * 1-5 /usr/bin/python3 /path/to/morning_briefing.py
"""

from datetime import datetime
from utils import (
    get_claude_client, get_airtable_client, get_gmail_service,
    get_prospects_due_today, get_open_tasks, get_recent_email_threads,
    get_granola_meetings, get_latest_weekly_goals,
    save_gmail_draft, send_html_email, call_claude_json
)

SYSTEM_PROMPT = """
You are a morning briefing system for a fractional product consultant.
Your job is to produce a goal-anchored daily plan — not a list of what's overdue.

Each item must be tied to a specific weekly goal. On quiet CRM days (nothing technically due),
still produce proactive actions: cold outreach to send, a deliverable to prep, a conversation to schedule.

For any action that requires sending an email, include a draft in email_drafts.

Return ONLY valid JSON:
{
  "date": "Day, Month DD",
  "groups": [
    {
      "label": "Revenue-critical",
      "title": "Group title",
      "items": [
        {
          "text": "Action item",
          "urgency": "today|overdue|null",
          "note": "Optional sub-note"
        }
      ]
    }
  ],
  "email_drafts": [
    {
      "to": "email@example.com",
      "to_name": "First Last",
      "company": "Company Name",
      "subject": "Email subject line",
      "body_html": "<p>Email body in HTML</p>"
    }
  ]
}

Label options: Revenue-critical, New momentum, Prepare today, Admin
"""


def format_followups_for_prompt(prospects):
    if not prospects:
        return "No follow-ups due today."
    lines = []
    for p in prospects:
        name = p.get("Contact Name", "")
        company = p.get("Company", "")
        status = p.get("Status", "")
        next_step = p.get("Next Step", "")
        email = p.get("Email", "")
        lines.append(f"- {name} ({company}) | {status} | Next: {next_step} | Email: {email}")
    return "\n".join(lines)


def format_tasks_for_prompt(tasks):
    if not tasks:
        return "No open tasks."
    return "\n".join(f"- {t.get('Task', '')} | Due: {t.get('Due Date', 'no date')}" for t in tasks[:10])


def format_emails_for_prompt(threads):
    if not threads:
        return "No recent email threads."
    return "\n".join(
        f"- From: {t['from']} | {t['subject']} | {t['snippet'][:100]}"
        for t in threads[:12]
    )


def format_meetings_for_prompt(meetings):
    if not meetings:
        return "No recent meetings."
    return "\n".join(
        f"- {m.get('date','')} | {m.get('title','')} | {', '.join(m.get('participants',[]))}"
        for m in meetings[:8]
    )


def build_email_html(data):
    label_styles = {
        "Revenue-critical": ("🟡", "#FAEEDA", "#854F0B"),
        "New momentum":     ("🟢", "#E1F5EE", "#0F6E56"),
        "Prepare today":    ("🔵", "#E6F1FB", "#185FA5"),
        "Admin":            ("🔷", "#E6F1FB", "#185FA5"),
    }

    urgency_styles = {
        "today":   ("#FCEBEB", "#A32D2D", "today"),
        "overdue": ("#FAEEDA", "#854F0B", "overdue"),
    }

    groups = data.get("groups", [])
    drafts = data.get("email_drafts", [])
    total_items = sum(len(g.get("items", [])) for g in groups)

    group_html = ""
    for g in groups:
        label = g.get("label", "")
        emoji, bg, color = label_styles.get(label, ("", "#F1EFE8", "#5F5E5A"))
        rows = ""
        for item in g.get("items", []):
            urgency = item.get("urgency")
            badge = ""
            if urgency and urgency in urgency_styles:
                bg_u, col_u, text_u = urgency_styles[urgency]
                badge = f'<span style="font-size:10px;font-weight:600;background:{bg_u};color:{col_u};padding:1px 6px;border-radius:10px;margin-left:6px">{text_u}</span>'
            note = f'<div style="font-size:11px;color:#888780;margin-top:3px">{item["note"]}</div>' if item.get("note") else ""
            rows += f"""<tr>
              <td style="padding:10px 0;border-bottom:1px solid #f0ede8;vertical-align:top;width:18px">
                <div style="width:15px;height:15px;border:1.5px solid #d3d1c7;border-radius:4px;margin-top:2px"></div>
              </td>
              <td style="padding:10px 0 10px 10px;border-bottom:1px solid #f0ede8">
                <div style="font-size:13px;color:#2c2c2a;line-height:1.5">{item['text']}{badge}</div>{note}
              </td>
            </tr>"""

        group_html += f"""
        <div style="margin-bottom:16px;border:1px solid #e8e5e0;border-radius:12px;overflow:hidden">
          <div style="display:flex;align-items:center;gap:10px;padding:12px 16px;border-bottom:1px solid #e8e5e0;background:#fafaf8">
            <span style="font-size:11px;font-weight:500;padding:2px 8px;border-radius:20px;background:{bg};color:{color}">{emoji} {label}</span>
            <span style="font-size:14px;font-weight:500;color:#2c2c2a">{g['title']}</span>
          </div>
          <div style="padding:0 16px"><table style="width:100%;border-collapse:collapse">{rows}</table></div>
        </div>"""

    drafts_html = ""
    if drafts:
        draft_rows = "".join(f"""
            <tr>
              <td style="padding:8px 0;border-bottom:1px solid #f0ede8;font-size:13px;color:#2c2c2a;width:40%">
                {d['to_name']}<br><span style="font-size:11px;color:#888780">{d['company']}</span>
              </td>
              <td style="padding:8px 0 8px 12px;border-bottom:1px solid #f0ede8;font-size:13px;color:#2c2c2a">{d['subject']}</td>
            </tr>""" for d in drafts)

        drafts_html = f"""
        <div style="margin-bottom:16px;border:1px solid #e8e5e0;border-radius:12px;overflow:hidden">
          <div style="padding:10px 16px;background:#E6F1FB;border-bottom:1px solid #e8e5e0;font-size:12px;font-weight:500;color:#185FA5">
            ✉ {len(drafts)} email draft{"s" if len(drafts) > 1 else ""} saved to Gmail — review and send
          </div>
          <div style="padding:0 16px"><table style="width:100%;border-collapse:collapse">{draft_rows}</table></div>
        </div>"""

    date_str = data.get("date", datetime.now().strftime("%A, %B %d"))
    return f"""<!DOCTYPE html><html><body style="margin:0;padding:0;background:#f5f3ef;font-family:-apple-system,BlinkMacSystemFont,sans-serif">
<div style="max-width:620px;margin:32px auto;background:#fff;border-radius:16px;overflow:hidden;border:1px solid #e8e5e0">
  <div style="padding:28px 32px 20px;border-bottom:1px solid #e8e5e0">
    <div style="font-size:11px;font-weight:500;letter-spacing:.08em;text-transform:uppercase;color:#888780;margin-bottom:6px">Bright Signal Morning</div>
    <div style="font-size:22px;font-weight:500;color:#2c2c2a">Morning Briefing — {date_str}</div>
    <div style="font-size:13px;color:#888780;margin-top:4px">{len(groups)} groups · {total_items} items</div>
  </div>
  <div style="padding:24px 32px">{group_html}{drafts_html}</div>
  <div style="padding:16px 32px;border-top:1px solid #e8e5e0;background:#fafaf8">
    <div style="font-size:11px;color:#b4b2a9">Generated {datetime.now().strftime("%Y-%m-%d %H:%M")} · Bright Signal Coach · Airtable</div>
  </div>
</div></body></html>"""


def run():
    print(f"[{datetime.now().isoformat()}] Running morning briefing...")

    claude = get_claude_client()
    tables = get_airtable_client()
    gmail = get_gmail_service()

    followups = get_prospects_due_today(tables)
    tasks = get_open_tasks(tables)
    emails = get_recent_email_threads(gmail, days=2)
    meetings = get_granola_meetings(days=2)
    weekly_goals = get_latest_weekly_goals(tables)

    user_prompt = f"""
Today is {datetime.now().strftime("%A, %B %d, %Y")}.

THIS WEEK'S GOALS:
{weekly_goals or "No weekly goals set yet — infer priorities from the pipeline."}

FOLLOW-UPS DUE TODAY:
{format_followups_for_prompt(followups)}

OPEN TASKS:
{format_tasks_for_prompt(tasks)}

RECENT EMAIL THREADS (last 48h):
{format_emails_for_prompt(emails)}

RECENT MEETINGS (last 2 days):
{format_meetings_for_prompt(meetings)}

Produce a goal-anchored daily plan. For any follow-up that requires an email, include a draft.
Return valid JSON only.
"""

    data = call_claude_json(claude, SYSTEM_PROMPT, user_prompt, max_tokens=3000)

    # Save email drafts to Gmail
    for draft in data.get("email_drafts", []):
        save_gmail_draft(gmail, draft["to"], draft["subject"], draft.get("body_html", ""))

    html = build_email_html(data)
    send_html_email(gmail, f"Morning Briefing — {datetime.now().strftime('%A, %B %d')}", html)
    print("Done.")


if __name__ == "__main__":
    run()
