# ProofStack

**Employer-Defined Proof Standards for Hiring**

ProofStack replaces the resume with verified proof. Employers define exactly what evidence they'll accept for a role. Candidates submit real work artifacts. AI evaluates the match and produces a ProofCard — a pass/fail verdict anchored to actual evidence.

---

## Project Structure

```
proofstack/
├── .env                    # API keys & config (you edit this)
├── requirements.txt        # Python dependencies
├── app.py                  # Flask backend server
├── templates/
│   └── index.html          # Main HTML page (all views)
└── static/
    ├── css/
    │   └── style.css       # All styles
    └── js/
        ├── icons.js        # SVG icon definitions
        └── app.js          # Frontend application logic
```

---

## Setup (5 minutes)

### 1. Prerequisites

- **Python 3.9+** — check with `python3 --version`
- **pip** — comes with Python
- **An Anthropic API key** (see step 3)

### 2. Install dependencies

```bash
cd proofstack
pip install -r requirements.txt
```

### 3. Get your Anthropic API key

1. Go to **https://console.anthropic.com**
2. Sign up or log in
3. Navigate to **Settings → API Keys**
4. Click **"Create Key"**
5. Copy the key — it starts with `sk-ant-api03-...`

### 4. Configure your `.env` file

Open `.env` and replace the placeholder:

```env
ANTHROPIC_API_KEY=sk-ant-api03-YOUR-ACTUAL-KEY-HERE
```

The other settings have sensible defaults:

| Variable | Default | Description |
|---|---|---|
| `ANTHROPIC_API_KEY` | (required) | Your Anthropic API key |
| `ANTHROPIC_MODEL` | `claude-sonnet-4-20250514` | Claude model for evaluation |
| `FLASK_HOST` | `0.0.0.0` | Server bind address |
| `FLASK_PORT` | `5000` | Server port |
| `FLASK_DEBUG` | `true` | Auto-reload on code changes |
| `MAX_ARTIFACT_LENGTH` | `5000` | Max chars sent to Claude per artifact |

**Model options:**
- `claude-sonnet-4-20250514` — Best quality evaluation (recommended)
- `claude-haiku-4-5-20251001` — Faster & cheaper, good for testing

---

## Running

```bash
cd proofstack
python app.py
```

You should see:

```
  ProofStack running at http://localhost:5000
  Model: claude-sonnet-4-20250514
  API Key: ✓ configured
```

Open **http://localhost:5000** in your browser.

---

## How to Test

### Quick smoke test (no API key needed)

1. Run `python app.py`
2. Open http://localhost:5000
3. Click **"Create a Proof Brief"**
4. Click **"Load example"** — fills in the APM role
5. Verify all fields populate and the **"Publish"** button enables
6. Click **"Publish Proof Brief"** — should transition to candidate view
7. Verify the brief card shows "Associate Product Manager / Acme Corp"

### Full end-to-end test (requires API key)

1. Make sure `.env` has a valid `ANTHROPIC_API_KEY`
2. Run `python app.py`
3. Open http://localhost:5000
4. Click **"Create a Proof Brief"** → **"Load example"** → **"Publish Proof Brief"**
5. In the candidate view, paste this sample artifact into **Criterion 1** (Product decision-making):

```
PRD: Notification System Redesign

Context: Our mobile app had 3 notification channels — push, in-app, and email.
User complaints about notification fatigue were increasing 15% month-over-month.

Decision: We evaluated three approaches:
1. Unified notification preferences panel (est. 3 weeks)
2. ML-based notification throttling (est. 8 weeks)
3. Simple frequency cap per channel (est. 1 week)

We chose option 1 (unified preferences) because:
- Option 3 was too blunt — users wanted granular control, not blanket limits
- Option 2 had uncertain ROI and required ML infrastructure we hadn't built
- Option 1 gave users direct control with moderate engineering investment

Outcome: Notification opt-out rate dropped from 34% to 12% within 6 weeks.
Support tickets related to notifications decreased by 62%.
```

6. Paste similar artifacts for criteria 2 and 3 (or just paste 30+ chars of any text)
7. Click **"Submit for Evaluation"**
8. Watch the evaluation progress screen
9. View the **ProofCard** — criterion 1 should pass, others depend on your artifacts

### API health check

```bash
curl http://localhost:5000/api/health
```

Returns:
```json
{
  "status": "ok",
  "model": "claude-sonnet-4-20250514",
  "api_configured": true
}
```

### Test the evaluation API directly

```bash
curl -X POST http://localhost:5000/api/evaluate \
  -H "Content-Type: application/json" \
  -d '{
    "skill": "Product decision-making",
    "evidence_type": "A written PRD",
    "rubric": "Must show tradeoff reasoning and a measurable outcome",
    "artifact": "We evaluated three options for the notification system. Option A cost $50k but had 2x engagement lift. Option B cost $10k with minimal impact. We chose Option A. Result: 40% increase in DAU."
  }'
```

Returns:
```json
{
  "pass": true,
  "evidence": "We evaluated three options... We chose Option A. Result: 40% increase in DAU.",
  "gap": null
}
```

---

## Troubleshooting

| Problem | Fix |
|---|---|
| `API Key: ✗ NOT configured` | Add your key to `.env` — make sure no quotes around it |
| `ModuleNotFoundError: No module named 'flask'` | Run `pip install -r requirements.txt` |
| `Connection refused` on port 5000 | Check if another app is using port 5000, or change `FLASK_PORT` in `.env` |
| Evaluation returns error 500 | Check your API key is valid and has credits at console.anthropic.com |
| `Address already in use` | Kill the old process: `lsof -ti:5000 | xargs kill` then restart |

---

## Architecture

```
Browser (HTML/CSS/JS)
  │
  ├── Landing page → choose Employer or Candidate
  ├── Employer view → create Proof Brief (3 criteria)
  ├── Candidate view → upload/paste artifacts
  │       │
  │       ▼
  │   POST /api/evaluate  (one call per criterion)
  │       │
  │       ▼
  │   Flask (app.py) → Anthropic API (Claude)
  │       │
  │       ▼
  │   JSON { pass, evidence, gap }
  │       │
  │       ▼
  └── ProofCard view → display verdicts
```

- **No database** — fully stateless, all state lives in the browser
- **No auth** — hackathon scope
- **One API call per criterion** — sequential, ~2-4 seconds each
