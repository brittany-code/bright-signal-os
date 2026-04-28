"""
weekly_goals.py — Bright Signal OS
Runs every Sunday at 5pm via cron.
Synthesizes 5-8 prioritized goals for the week ahead, with OS metrics header.
These goals feed the Morning Briefing, so each day's plan stays anchored to the week.

Cron: 0 17 * * 0 /usr/bin/python3 /path/to/weekly_goals.py
"""

from datetime import datetime, timedelta
from utils import (
    get_claude_client, get_airtable_client, get_gmail_service,
    get_full_pipeline, get_recent_email_threads, get_granola_meetings,
    store_weekly_goals, send_html_email, call_claude_json
)

SYSTEM_PROMPT = """
You are a strategic advisor to a fractional product leader and consultant.
Your job is to synthesize the week ahead into 5-8 clear, prioritized goals.

Goals must be:
- Outcome-oriented, not task-lists
- Grounded in the actual pipeline and context provided
- Ordered by urgency and impact
- Honest about what's stalled, what's waiting on others, and what needs a decision

Use these labels (ordered by priority):
- "Decide now"          — time-sensitive decisions: calendar invites, offers, invitations needing a response this week
- "Revenue-critical"    — active proposals, closing, follow-ups that directly move money
- "New momentum"        — warm leads, overdue follow-ups with signal, intros to action
- "Client deliverables" — active client work and advisory commitments
- "Process upgrade"     — partnerships, events, community, operational improvements
- "Blockers"            — things waiting on external responses (catalog them, don't chase yet)
- "Admin"               — meeting prep, logistics, CRM hygiene

Each goal should have:
- label (from the list above)
- title (4-8 word group title, specific and descriptive)
- tasks: list of 2-5 specific actions with real names and companies where known
- Each task: "text" (the action), optional "urgency" ("urgent"|"overdue"|null), optional "note" (brief context)

Return ONLY valid JSON:
{
  "week_of": "Month DD, YYYY",
  "goals": [
    {
      "label": "Revenue-critical",
      "title": "Active proposal follow-ups",
      "tasks": [
        {
          "text": "Send revised proposal to Alexandre (Norbert Health) before Thursday meeting",
          "urgency": "urgent",
          "note": "Meeting scheduled for May 1st"
        }
      ]
    }
  ]
}
"""


def get_os_metrics(tables):
    """
    Pull OS metrics from Airtable for the header block.
    Targets: 2-3 discovery calls/week, 2-3 proposals active, 10+ interactions/week.
    """
    week_start = (datetime.now() - timedelta(days=7)).date().isoformat()

    try:
        proposals = tables["prospects"].all(
            formula="OR({Status} = 'Proposal Sent', {Status} = 'Proposal')"
        )
        proposals_count = len(proposals)
    except Exception:
        proposals_count = 0

    try:
        interactions = tables["interactions"].all(
            formula=f"{{Date}} >= '{week_start}'"
        )
        interactions_count = len(interactions)
    except Exception:
        interactions_count = 0

    try:
        discovery = tables["interactions"].all(
            formula=f"AND({{Date}} >= '{week_start}', OR({{Type}} = 'Meeting', {{Call Type}} = 'Pipeline development'))"
        )
        discovery_count = len(discovery)
    except Exception:
        discovery_count = 0

    return {
        "discovery_calls": discovery_count,
        "discovery_target": "2-3/week",
        "discovery_met": discovery_count >= 2,
        "proposals_in_flight": proposals_count,
        "proposals_target": "2-3 active",
        "proposals_met": proposals_count >= 2,
        "interactions_logged": interactions_count,
        "interactions_target": "10/week",
        "interactions_met": interactions_count >= 10,
    }


def format_pipeline_for_prompt(prospects):
    lines = []
    for p in prospects:
        name = p.get("Company", "Unknown")
        contact = p.get("Contact Name", "")
        status = p.get("Status", {})
        if isinstance(status, dict):
            status = status.get("name", "")
        next_step = p.get("Next Step", "")
        follow_up = p.get("Follow-up Date", "")
        lines.append(f"- {contact} ({name}) | {status} | Next: {next_step} | Follow-up: {follow_up}")
    return "\n".join(lines) if lines else "No active prospects."


def format_emails_for_prompt(threads):
    return "\n".join(
        f"- From: {t['from']} | {t['subject']} | {t['snippet'][:120]}"
        for t in threads[:15]
    ) if threads else "No recent email threads."


def format_meetings_for_prompt(meetings):
    return "\n".join(
        f"- {m.get('date','')} | {m.get('title','')} | {', '.join(m.get('participants',[]))}"
        for m in meetings[:10]
    ) if meetings else "No recent meetings."


def build_metrics_block(metrics):
    def badge(met, target):
        if met:
            return f'<span style="font-size:10px;font-weight:600;padding:1px 6px;border-radius:10px;background:#E1F5EE;color:#0F6E56">&#10003; target {target}</span>'
        return f'<span style="font-size:10px;font-weight:600;padding:1px 6px;border-radius:10px;background:#FCEBEB;color:#A32D2D">&#8595; target {target}</span>'

    all_met = metrics["discovery_met"] and metrics["proposals_met"] and metrics["interactions_met"]
    if all_met:
        commentary = f"Strong pipeline momentum — all metrics ahead of target. Focus shifts to converting {metrics['proposals_in_flight']} active proposals and managing meeting volume."
    elif metrics["proposals_met"] and not metrics["discovery_met"]:
        commentary = f"{metrics['proposals_in_flight']} proposals in flight but discovery call volume is low. Prioritise top-of-funnel outreach this week."
    elif not metrics["proposals_met"]:
        commentary = f"Pipeline is thin — only {metrics['proposals_in_flight']} active proposals. Convert warm leads this week."
    else:
        commentary = "Some metrics below target. Review and prioritise accordingly."

    return f"""
    <div style="margin-bottom:20px;border:1px solid #e8e5e0;border-radius:12px;overflow:hidden">
      <div style="padding:8px 16px;background:#F1EFE8;border-bottom:1px solid #e8e5e0;font-size:11px;font-weight:600;text-transform:uppercase;letter-spacing:.08em;color:#5F5E5A">&#128202; OS Metrics &#8212; This Week</div>
      <table style="width:100%;border-collapse:collapse">
        <tr>
          <td style="padding:10px 12px;text-align:center;border-right:1px solid #e8e5e0">
            <div style="font-size:20px;font-weight:600;color:#2c2c2a">{metrics['discovery_calls']}</div>
            <div style="font-size:11px;color:#888780;margin-top:1px">Discovery calls</div>
            <div style="margin-top:4px">{badge(metrics['discovery_met'], metrics['discovery_target'])}</div>
          </td>
          <td style="padding:10px 12px;text-align:center;border-right:1px solid #e8e5e0">
            <div style="font-size:20px;font-weight:600;color:#2c2c2a">{metrics['proposals_in_flight']}</div>
            <div style="font-size:11px;color:#888780;margin-top:1px">Proposals in flight</div>
            <div style="margin-top:4px">{badge(metrics['proposals_met'], metrics['proposals_target'])}</div>
          </td>
          <td style="padding:10px 12px;text-align:center">
            <div style="font-size:20px;font-weight:600;color:#2c2c2a">{metrics['interactions_logged']}</div>
            <div style="font-size:11px;color:#888780;margin-top:1px">Interactions logged</div>
            <div style="margin-top:4px">{badge(metrics['interactions_met'], metrics['interactions_target'])}</div>
          </td>
        </tr>
      </table>
      <div style="padding:10px 16px;font-size:12px;color:#5F5E5A;font-style:italic;border-top:1px solid #e8e5e0">{commentary}</div>
    </div>"""


def build_email_html(goals_data, metrics):
    week_of = goals_data.get("week_of", datetime.now().strftime("%B %-d, %Y"))
    goals = goals_data.get("goals", [])

    label_styles = {
        "Decide now":           ("&#128308;", "#FCEBEB", "#A32D2D"),
        "Revenue-critical":     ("&#128993;", "#FAEEDA", "#854F0B"),
        "New momentum":         ("&#128994;", "#E1F5EE", "#0F6E56"),
        "Client deliverables":  ("&#128309;", "#E6F1FB", "#185FA5"),
        "Client deliverable":   ("&#128309;", "#E6F1FB", "#185FA5"),
        "Process upgrade":      ("&#128995;", "#EEEDFE", "#3C3489"),
        "Blockers":             ("&#129001;", "#FEF3E8", "#8A4A0A"),
        "Admin":                ("&#9898;",   "#F1EFE8", "#5F5E5A"),
        "Watching":             ("&#9898;",   "#F1EFE8", "#5F5E5A"),
    }

    urgency_styles = {
        "urgent":  ("#FCEBEB", "#A32D2D", "urgent"),
        "overdue": ("#FAEEDA", "#854F0B", "overdue"),
    }

    total_tasks = sum(len(g.get("tasks", [])) for g in goals)
    goal_blocks = ""

    for g in goals:
        label = g.get("label", "")
        emoji, bg, color = label_styles.get(label, ("", "#F1EFE8", "#5F5E5A"))

        task_rows = ""
        for task in g.get("tasks", []):
            text = task.get("text", task) if isinstance(task, dict) else task
            urgency = task.get("urgency") if isinstance(task, dict) else None
            note = task.get("note") if isinstance(task, dict) else None

            badge_html = ""
            if urgency and urgency in urgency_styles:
                bg_u, col_u, text_u = urgency_styles[urgency]
                badge_html = f'<span style="font-size:10px;font-weight:600;background:{bg_u};color:{col_u};padding:1px 6px;border-radius:10px;margin-left:6px">{text_u}</span>'
            elif label == "Blockers":
                badge_html = f'<span style="font-size:10px;font-weight:600;background:#FEF3E8;color:#8A4A0A;padding:1px 6px;border-radius:10px;margin-left:6px">waiting</span>'

            note_html = f'<div style="font-size:11px;color:#888780;margin-top:3px">{note}</div>' if note else ""

            task_rows += f"""<tr>
              <td style="padding:10px 0;border-bottom:1px solid #f0ede8;vertical-align:top;width:18px">
                <div style="width:15px;height:15px;border:1.5px solid #d3d1c7;border-radius:4px;margin-top:2px"></div>
              </td>
              <td style="padding:10px 0 10px 10px;border-bottom:1px solid #f0ede8">
                <div style="font-size:13px;color:#2c2c2a;line-height:1.5">{text}{badge_html}</div>
                {note_html}
              </td>
            </tr>"""

        goal_blocks += f"""
        <div style="margin-bottom:16px;border:1px solid #e8e5e0;border-radius:12px;overflow:hidden">
          <div style="display:flex;align-items:center;gap:10px;padding:12px 16px;border-bottom:1px solid #e8e5e0;background:#fafaf8">
            <span style="font-size:11px;font-weight:500;padding:2px 8px;border-radius:20px;background:{bg};color:{color}">{emoji} {label}</span>
            <span style="font-size:14px;font-weight:500;color:#2c2c2a">{g.get('title', '')}</span>
          </div>
          <div style="padding:0 16px">
            <table style="width:100%;border-collapse:collapse">{task_rows}</table>
          </div>
        </div>"""

    return f"""<!DOCTYPE html><html><body style="margin:0;padding:0;background:#f5f3ef;font-family:-apple-system,BlinkMacSystemFont,sans-serif">
<div style="max-width:620px;margin:32px auto;background:#fff;border-radius:16px;overflow:hidden;border:1px solid #e8e5e0">
  <div style="padding:28px 32px 20px;border-bottom:1px solid #e8e5e0">
    <div style="font-size:11px;font-weight:500;letter-spacing:.08em;text-transform:uppercase;color:#888780;margin-bottom:6px">Bright Signal Weekly</div>
    <div style="font-size:22px;font-weight:500;color:#2c2c2a">Week of {week_of}</div>
    <div style="font-size:13px;color:#888780;margin-top:4px">{len(goals)} goals &middot; {total_tasks} tasks</div>
  </div>
  <div style="padding:24px 32px">
    {build_metrics_block(metrics)}
    {goal_blocks}
  </div>
  <div style="padding:16px 32px;border-top:1px solid #e8e5e0;background:#fafaf8">
    <div style="font-size:11px;color:#b4b2a9">Generated Sunday 5:00 PM &middot; Bright Signal Coach &middot; Airtable &middot; Gmail &middot; Granola</div>
  </div>
</div></body></html>"""


def run():
    print(f"[{datetime.now().isoformat()}] Running weekly goals...")

    claude = get_claude_client()
    tables = get_airtable_client()
    gmail = get_gmail_service()

    pipeline = get_full_pipeline(tables)
    emails = get_recent_email_threads(gmail, days=7)
    meetings = get_granola_meetings(days=7)
    metrics = get_os_metrics(tables)

    user_prompt = f"""
Today is {datetime.now().strftime("%A, %B %d, %Y")}.

ACTIVE PIPELINE (use real contact names and companies in task descriptions):
{format_pipeline_for_prompt(pipeline)}

RECENT EMAIL THREADS (last 7 days):
{format_emails_for_prompt(emails)}

RECENT MEETINGS (last 7 days):
{format_meetings_for_prompt(meetings)}

OS METRICS THIS WEEK:
- Discovery calls: {metrics['discovery_calls']} (target: {metrics['discovery_target']})
- Proposals in flight: {metrics['proposals_in_flight']} (target: {metrics['proposals_target']})
- Interactions logged: {metrics['interactions_logged']} (target: {metrics['interactions_target']})

Synthesize 5-8 prioritized goals for the week.
Use specific names from the pipeline wherever possible — "Follow up with Jane at Acme" not "follow up on prospect".
Include "Decide now" if there are any calendar invites, pending offers, or time-sensitive responses needed.
Include "Blockers" for anything waiting on an external response.
Return valid JSON only.
"""

    goals_data = call_claude_json(claude, SYSTEM_PROMPT, user_prompt, max_tokens=3000)

    goals_text = "\n".join(
        f"[{g['label']}] {g['title']}: " +
        ", ".join(t["text"] if isinstance(t, dict) else t for t in g.get("tasks", []))
        for g in goals_data.get("goals", [])
    )
    store_weekly_goals(tables, goals_text)

    html = build_email_html(goals_data, metrics)
    send_html_email(gmail, f"Weekly Goals \u00b7 {datetime.now().strftime('%B %-d, %Y')}", html)
    print("Done.")


if __name__ == "__main__":
    run()
