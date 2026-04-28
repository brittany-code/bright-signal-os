# Bright Signal OS

An AI layer connecting your CRM, inbox, and meeting notes — producing three scheduled outputs that run automatically every day.

Built by [Brittany Sigler](https://brittanysigler.com) · [Bright Signal Consulting](https://brittanysigler.com)

---

## What This Is

| Script | When | What it does |
|--------|------|--------------|
| `weekly_goals.py` | Sunday 5pm | Synthesizes 5–7 prioritized goals for the week |
| `morning_briefing.py` | Weekdays 8am | Goal-anchored daily plan + draft emails saved in Gmail |
| `eod_coach.py` | Weekdays 6pm | Coaching feedback on every call, grounded in your own criteria |
| `email_processor.py` | Every 2 hours | Reads Gmail, matches threads to CRM, writes updates to Airtable |
| `meeting_processor.py` | Every hour | Polls Granola, extracts insights, updates Airtable automatically |

---

## What You Need

- Python 3.10+
- An Airtable base structured as a real CRM (see below)
- An Anthropic API key ([console.anthropic.com](https://console.anthropic.com))
- A Gmail account with OAuth2 configured
- Granola (or another meeting tool that exports notes — see adaptation notes)

---

## Setup

### 1. Clone and install

```bash
git clone https://github.com/your-username/bright-signal-os.git
cd bright-signal-os
pip install -r requirements.txt
```

### 2. Configure environment variables

```bash
cp .env.example .env
# Fill in your values — never commit .env
```

### 3. Set up Gmail OAuth2

Gmail requires OAuth2, not just an API key. Here's the short version:

1. Go to [Google Cloud Console](https://console.cloud.google.com)
2. Create a project and enable the Gmail API
3. Create OAuth2 credentials (Desktop app type)
4. Download the credentials JSON
5. Run this once to get your refresh token:

```python
from google_auth_oauthlib.flow import InstalledAppFlow
flow = InstalledAppFlow.from_client_secrets_file(
    'credentials.json',
    scopes=['https://www.googleapis.com/auth/gmail.modify']
)
creds = flow.run_local_server(port=0)
print("Refresh token:", creds.refresh_token)
```

Add the refresh token to your `.env`.

### 4. Structure your Airtable base

You need at minimum three tables:

**Prospects**
- Company (text)
- Contact Name (text)
- Email (email)
- Status (single select: Active, Proposal Sent, Closed, Archived)
- Stage (single select: Awareness, Discovery, Proposal, Negotiation, Closed)
- Next Step (text)
- Follow-up Date (date)
- Last Call Date (date)

**Interactions**
- Prospect (link to Prospects)
- Type (single select: Meeting, Email, Note)
- Call Type (text)
- Summary (long text)
- Signals (text)
- Flags (text)
- Date (date)

**Tasks**
- Task (text)
- Due Date (date)
- Done (checkbox)
- Prospect (link to Prospects, optional)

**WeeklyGoals** (optional, but recommended)
- Goals (long text)
- Week (date)
- Created (created time)

---

## The Most Important Step: Write Your Qualification Criteria

The EOD Coach is only as good as the standards you give it. Before the script can coach you, you have to write down how you actually evaluate a call.

Open `eod_coach.py` and edit the `QUALIFICATION_CRITERIA` section:

```python
QUALIFICATION_CRITERIA = """
STRONG FIT signals:
- [What a good client looks like for you]
- [What budget signals you're looking for]
- [What problem profile fits your work]

FAST DISQUALIFIERS:
- [What immediately tells you this is wrong]
- [What scope or relationship signals kill the deal]

WHAT A GOOD CLOSE LOOKS LIKE:
- [What you need confirmed before proposing]
- [What a good next step sounds like]
"""
```

This exercise is valuable on its own, separate from the automation. The script just makes those standards reviewable after every single call.

---

## Schedule with Cron (Mac/Linux)

```bash
crontab -e
```

Add these lines (adjust paths):

```
# Weekly Goals — Sunday 5pm
0 17 * * 0 /usr/bin/python3 /path/to/bright-signal-os/weekly_goals.py >> /path/to/logs/weekly.log 2>&1

# Morning Briefing — Weekdays 8am
0 8 * * 1-5 /usr/bin/python3 /path/to/bright-signal-os/morning_briefing.py >> /path/to/logs/morning.log 2>&1

# EOD Coach — Weekdays 6pm
0 18 * * 1-5 /usr/bin/python3 /path/to/bright-signal-os/eod_coach.py >> /path/to/logs/eod.log 2>&1

# Email Processor — Every 2 hours
0 */2 * * * /usr/bin/python3 /path/to/bright-signal-os/email_processor.py >> /path/to/logs/email.log 2>&1

# Meeting Processor — Every hour
0 * * * * /usr/bin/python3 /path/to/bright-signal-os/meeting_processor.py >> /path/to/logs/meeting.log 2>&1
```

On Mac, use `launchd` for reliable background scheduling (cron can sleep with the lid closed).

---

## What to Build First

1. **`weekly_goals.py`** — highest value, doesn't require the auto-update pipeline to be useful
2. **`morning_briefing.py`** — build off the same Airtable data
3. **`email_processor.py` + `meeting_processor.py`** — this is what makes everything self-maintaining
4. **`eod_coach.py`** — needs Granola + your qualification framework written down

---

## Adapting to Other Tools

**HubSpot / Salesforce instead of Airtable**: Swap in their APIs. The pattern is identical — you're calling different endpoints to pull structured data.

**Fireflies or Otter instead of Granola**: Update `get_granola_meetings()` in `utils.py` to call their API. The function signature stays the same — return a list of dicts with `title`, `date`, `participants`, `transcript`.

**No meeting tool**: Skip the EOD coach and meeting processor for now. Start with the morning briefing and weekly goals off Airtable + Gmail alone.

---

## Cost

Anthropic API usage for all five scripts running daily: roughly **$5–15/month** depending on data volume. Everything else uses free tiers or APIs you already pay for.

---

## The Biggest Failure Mode

Garbage in, garbage out. If your CRM data is stale or your meeting notes are sparse, Claude works with what it has — which isn't much. The system raises the value of having clean data.

---

## Questions

Built something with this? Adapted it for a different use case? Connect:

**Brittany Sigler** · brittany@brittanysigler.com · [linkedin.com/in/brittsigler](https://linkedin.com/in/brittsigler)
