# Ara Integration — Setup

ProofStack uses [Ara](https://docs.ara.so) as its agent platform. A separate
Ara app (`ara_app.py`) defines **two agents** and one tool:

| Component | Purpose |
|---|---|
| `brief_generator` agent | Conversational Proof Brief builder — recruiter chats (voice or text), agent drafts 3 criteria |
| `github_harvester` agent | Fetches a candidate's GitHub evidence and maps it to each Proof Brief criterion |
| `fetch_github_data` tool | Deterministic GitHub fetcher (README, docs, commits, PRs, issues) — used by `github_harvester` |

The Flask backend calls the deployed Ara endpoints over HTTP with header auth.

## Prerequisites

- Python 3.10+
- An [Anthropic API key](https://console.anthropic.com/settings/keys) (Ara is BYOK)
- (Optional) An [ElevenLabs API key](https://elevenlabs.io) for voice input/output

## 1. Create and activate a venv, install deps

```bash
cd /Users/nitinlodha/Desktop/proofstack
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

`ara-sdk` is included in `requirements.txt`.

## 2. Authenticate with Ara

```bash
ara auth login
```

Opens a browser for OAuth. Complete Google sign-in in the browser tab that
opens. The CLI waits up to 180 seconds — don't Ctrl+C while it's waiting.

For CI, set `ARA_API_KEY` instead.

## 3. Export your model provider key (BYOK)

Ara is bring-your-own-key. Reuse your existing Anthropic key:

```bash
export ANTHROPIC_API_KEY="sk-ant-api03-..."
```

(Same value you put in `.env` for `ANTHROPIC_API_KEY`.)

## 4. Generate a shared endpoint secret

Both the `/harvest` and `/brief` endpoints use header auth with the same
secret. Generate one strong value and export it:

```bash
export PROOFSTACK_HARVEST_SECRET="$(python3 -c 'import secrets;print(secrets.token_urlsafe(32))')"
echo "$PROOFSTACK_HARVEST_SECRET"   # copy this — you'll paste it into .env in step 7
```

> Why this name? Ara reserves all env keys starting with `ARA_` or `MODAL_`
> for its own use, so the shared secret must live under a non-reserved name.

## 5. Deploy the Ara app

```bash
ara deploy ara_app.py
```

This reads `PROOFSTACK_HARVEST_SECRET` from your shell, bakes it into the
app's secret manifest via `Secret.from_dict`, and uploads both agents + the
tool.

If you see `PROOFSTACK_HARVEST_SECRET is not set` — step 4 didn't take.
Re-run the export and try again in the same shell.

## 6. Retrieve the endpoint URLs

```bash
ara setup ara_app.py
```

In the JSON output, find **two** `fastapi_endpoints` entries:

| Label | Purpose | .env key |
|---|---|---|
| `harvest` | GitHub evidence harvester | `ARA_ENDPOINT_URL` |
| `brief` | Proof Brief conversation agent | `ARA_BRIEF_ENDPOINT_URL` |

Copy both full URLs. They look like:
```
https://<app-id>.ara.so/v1/apps/proofstack-github-harvester/endpoints/harvest
https://<app-id>.ara.so/v1/apps/proofstack-github-harvester/endpoints/brief
```

## 7. Fill in ProofStack's `.env`

Open `.env` and set these values:

```env
# Ara endpoints (from step 6)
ARA_ENDPOINT_URL=https://<app-id>.ara.so/.../endpoints/harvest
ARA_BRIEF_ENDPOINT_URL=https://<app-id>.ara.so/.../endpoints/brief
ARA_APP_HEADER_KEY=<the exact value you exported as PROOFSTACK_HARVEST_SECRET in step 4>
ARA_HEADER_NAME=X-Ara-Endpoint-Secret

# ElevenLabs (optional — enables voice I/O in the brief chat)
ELEVENLABS_API_KEY=<your ElevenLabs key>
```

`ARA_APP_HEADER_KEY` and `PROOFSTACK_HARVEST_SECRET` **must be identical** —
Flask sends it in the `X-Ara-Endpoint-Secret` header and Ara compares it
against the value baked into the app's secret manifest.

## 8. Run ProofStack

```bash
python app.py
```

Expect:
```
ProofStack running at http://localhost:5000
Model: claude-sonnet-4-20250514
API Key: ✓ configured
```

## 9. Verify everything is wired up

```bash
curl http://localhost:5000/api/health
```

Check these flags:
- `"ara_configured": true` — GitHub harvester ready
- `"ara_brief_configured": true` — Brief chat agent ready
- `"elevenlabs_configured": true` — Voice I/O ready (optional)

If any flag is `false`, check `.env` for typos and restart `python app.py`.

## 10. Test the flows

### Brief Chat (primary employer flow)
1. Open http://localhost:5000
2. Click **Create a Proof Brief** — opens the conversational agent chat
3. Say or type: "I need a backend engineer for our payments team at Acme"
4. The agent drafts 3 criteria in the right-side pane
5. Iterate: "Make criterion 2 stricter" / "Change the role to Senior"
6. Say "looks good" or "publish" — agent enables the **Approve & Publish** button
7. Click it — transitions to the candidate evidence view

### GitHub Harvester (candidate flow)
1. After a brief is published, you'll see the **Connect GitHub via Ara** panel
2. Enter a GitHub username, `owner/repo`, and optionally a fine-grained PAT
3. Click **Harvest evidence** — Ara fetches and maps evidence to each criterion
4. Review the auto-filled textareas, then **Submit for Evaluation**

### Voice (if ElevenLabs configured)
- Click the mic icon in the brief chat to speak instead of type
- Agent replies are spoken aloud via ElevenLabs TTS

## Local fallback (no Ara / no ElevenLabs)

| Missing | Behavior |
|---|---|
| `ARA_BRIEF_ENDPOINT_URL` empty | "Create a Proof Brief" button opens the manual form instead of the chat |
| `ARA_ENDPOINT_URL` empty | GitHub harvester panel hidden; manual paste/upload still works |
| `ELEVENLABS_API_KEY` empty | Mic button shows "text-only"; chat still works via keyboard |

## Troubleshooting

| Problem | Fix |
|---|---|
| `PROOFSTACK_HARVEST_SECRET is not set` during `ara deploy` | Re-run step 4 in the same shell |
| `Reserved environment key is not allowed: ARA_*` | You used a reserved name — pick something without the `ARA_`/`MODAL_` prefix |
| `ara auth login` hangs | Don't Ctrl+C — copy the URL from terminal, paste in browser, complete sign-in |
| Brief chat says "Agent: not deployed" | `ARA_BRIEF_ENDPOINT_URL` not set — complete steps 5-7 |
| GitHub panel missing from candidate view | `ARA_ENDPOINT_URL` not set in `.env` |
| `/api/health` shows flags as `false` | `.env` didn't reload — restart `python app.py` |
| 401/403 from Ara endpoint | `ARA_APP_HEADER_KEY` doesn't match `PROOFSTACK_HARVEST_SECRET` from deploy |
| Mic says "Voice not configured" | `ELEVENLABS_API_KEY` not set in `.env` |
| `github request failed: status=401` | Candidate's PAT is invalid or lacks repo read scope |
| `Ara agent did not return parseable JSON` | Check Flask logs for raw text; tune STEP 3 instructions in `ara_app.py` |
