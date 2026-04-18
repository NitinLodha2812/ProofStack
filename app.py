"""
ProofStack — Flask Backend

Integrates the Ara SDK directly: imports agents and tools from ara_app.py
and runs them in-process. The @app.agent() and @app.tool() decorators from
ara_sdk return the original function unchanged, so they're callable as
regular Python — no cloud deployment required.

When Ara cloud endpoints are configured (ARA_ENDPOINT_URL / ARA_BRIEF_ENDPOINT_URL),
routes proxy to the deployed agents instead. This lets you develop locally and
switch to cloud by filling in the URLs after `ara deploy ara_app.py`.
"""

import json
import os
import re

import requests
from flask import Flask, render_template, request, jsonify
from anthropic import Anthropic
from dotenv import load_dotenv

load_dotenv()

# ── Import Ara SDK agents and tools directly ──
# These are decorated with @app.agent() / @app.tool() from ara_sdk but remain
# callable as regular Python functions (decorators return fn unchanged).
from ara_app import fetch_github_data, github_harvester, brief_generator

flask_app = Flask(__name__)

# ── Config ──
API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
MODEL = os.getenv("ANTHROPIC_MODEL", "claude-sonnet-4-20250514")
MAX_ARTIFACT_LENGTH = int(os.getenv("MAX_ARTIFACT_LENGTH", 5000))

# Ara cloud endpoints — when set, routes proxy to deployed Ara agents.
# When empty, the imported functions run in-process via Anthropic SDK.
ARA_ENDPOINT_URL = os.getenv("ARA_ENDPOINT_URL", "").strip()
ARA_BRIEF_ENDPOINT_URL = os.getenv("ARA_BRIEF_ENDPOINT_URL", "").strip()
ARA_APP_HEADER_KEY = os.getenv("ARA_APP_HEADER_KEY", "").strip()
ARA_HEADER_NAME = os.getenv("ARA_HEADER_NAME", "X-Ara-Endpoint-Secret").strip()
ARA_TIMEOUT = int(os.getenv("ARA_TIMEOUT", 120))

# ElevenLabs — voice I/O for the Proof Brief Generator agent
ELEVENLABS_API_KEY = os.getenv("ELEVENLABS_API_KEY", "").strip()
ELEVENLABS_VOICE_ID = os.getenv("ELEVENLABS_VOICE_ID", "21m00Tcm4TlvDq8ikWAM").strip()
ELEVENLABS_STT_MODEL = os.getenv("ELEVENLABS_STT_MODEL", "scribe_v2").strip()
ELEVENLABS_TTS_MODEL = os.getenv("ELEVENLABS_TTS_MODEL", "eleven_multilingual_v2").strip()

client = None
if API_KEY and not API_KEY.startswith("sk-ant-PASTE"):
    client = Anthropic(api_key=API_KEY)

# Derived flags
_ara_harvest_mode = "cloud" if ARA_ENDPOINT_URL else ("local" if client else "off")
_ara_brief_mode = "cloud" if ARA_BRIEF_ENDPOINT_URL else ("local" if client else "off")


# ══════════════════════════════════════════════════════════════
# Helpers
# ══════════════════════════════════════════════════════════════

def _claude_json(prompt: str, max_tokens: int = 2000) -> dict:
    """Send a prompt to Claude and parse the first JSON object from the response."""
    response = client.messages.create(
        model=MODEL,
        max_tokens=max_tokens,
        messages=[{"role": "user", "content": prompt}],
    )
    text = ""
    for block in response.content:
        if hasattr(block, "text"):
            text += block.text
    text = text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[-1]
    if text.endswith("```"):
        text = text.rsplit("```", 1)[0]
    text = text.strip()

    match = re.search(r"\{[\s\S]*\}", text)
    if not match:
        raise ValueError(f"No JSON object in response: {text[:300]}")
    return json.loads(match.group(0))


def _call_ara_endpoint(endpoint_url: str, payload_input: dict) -> tuple[dict | None, tuple | None]:
    """Call a deployed Ara fastapi_endpoint and extract the agent's JSON output."""
    headers = {"Content-Type": "application/json"}
    if ARA_APP_HEADER_KEY:
        headers[ARA_HEADER_NAME] = ARA_APP_HEADER_KEY

    try:
        resp = requests.post(
            endpoint_url,
            headers=headers,
            json={"input": payload_input},
            timeout=ARA_TIMEOUT,
        )
    except requests.RequestException as e:
        return None, ({"error": f"Could not reach Ara endpoint: {str(e)}"}, 502)

    if resp.status_code >= 400:
        return None, (
            {"error": f"Ara endpoint returned {resp.status_code}: {resp.text[:400]}"},
            502,
        )

    raw = resp.text or ""
    try:
        body = resp.json()
        text = ""
        if isinstance(body, dict):
            for key in ("output", "result", "response", "message", "text"):
                val = body.get(key)
                if isinstance(val, str) and val.strip():
                    text = val
                    break
            if not text:
                text = json.dumps(body)
        elif isinstance(body, str):
            text = body
        else:
            text = raw
    except ValueError:
        text = raw

    match = re.search(r"\{[\s\S]*\}", text)
    if not match:
        return None, (
            {"error": "Ara agent did not return parseable JSON.", "raw": text[:600]},
            502,
        )
    try:
        parsed = json.loads(match.group(0))
    except json.JSONDecodeError:
        return None, (
            {"error": "Ara agent returned malformed JSON.", "raw": text[:600]},
            502,
        )
    return parsed, None


# ══════════════════════════════════════════════════════════════
# Routes
# ══════════════════════════════════════════════════════════════

@flask_app.route("/")
def index():
    return render_template("index.html")


@flask_app.route("/api/health", methods=["GET"])
def health():
    return jsonify({
        "status": "ok",
        "model": MODEL,
        "api_configured": client is not None,
        "ara_configured": _ara_harvest_mode != "off",
        "ara_brief_configured": _ara_brief_mode != "off",
        "ara_harvest_mode": _ara_harvest_mode,
        "ara_brief_mode": _ara_brief_mode,
        "elevenlabs_configured": bool(ELEVENLABS_API_KEY),
    })


# ── Brief Chat ──

@flask_app.route("/api/brief/chat", methods=["POST"])
def brief_chat():
    """
    Conversational Proof Brief generator.
    - Ara cloud mode: proxies to deployed /brief endpoint.
    - Local mode: calls brief_generator() from ara_app.py to get the prompt,
      then sends it to Claude via Anthropic SDK.

    Body:  { message, history: [{role,content},...], draft: {role,company,criteria[3]} }
    Returns: { reply, draft, ready_to_publish }
    """
    data = request.get_json() or {}
    message = (data.get("message") or "").strip()
    if not message:
        return jsonify({"error": "message is required"}), 400

    history = data.get("history") or []
    if not isinstance(history, list):
        history = []
    draft = data.get("draft") or {}
    if not isinstance(draft, dict):
        draft = {}

    # ── Ara cloud path ──
    if ARA_BRIEF_ENDPOINT_URL:
        parsed, err = _call_ara_endpoint(
            ARA_BRIEF_ENDPOINT_URL,
            {"message": message, "history": history, "draft": draft},
        )
        if err is not None:
            return jsonify(err[0]), err[1]
    else:
        # ── Local path: call the Ara agent function directly ──
        if not client:
            return jsonify({"error": "ANTHROPIC_API_KEY not configured. Add it to your .env file."}), 500

        # brief_generator() is the @app.agent from ara_app.py — returns a prompt string
        prompt = brief_generator({"message": message, "history": history, "draft": draft})

        try:
            parsed = _claude_json(prompt)
        except Exception as e:
            return jsonify({"error": f"Brief agent failed: {str(e)}"}), 500

    reply = str(parsed.get("reply") or "").strip()
    new_draft = parsed.get("draft") or {}
    ready = bool(parsed.get("ready_to_publish"))
    if not isinstance(new_draft, dict):
        new_draft = {}

    return jsonify({
        "reply": reply or "(The agent returned no text.)",
        "draft": new_draft,
        "ready_to_publish": ready,
    })


# ── Voice I/O (ElevenLabs) ──

@flask_app.route("/api/voice/transcribe", methods=["POST"])
def voice_transcribe():
    """ElevenLabs Scribe STT. Accepts multipart/form-data with an `audio` file."""
    if not ELEVENLABS_API_KEY:
        return jsonify({"error": "ElevenLabs not configured. Set ELEVENLABS_API_KEY in .env."}), 503

    audio_file = request.files.get("audio")
    if not audio_file:
        return jsonify({"error": "audio file is required (multipart field name: 'audio')"}), 400

    try:
        resp = requests.post(
            "https://api.elevenlabs.io/v1/speech-to-text",
            headers={"xi-api-key": ELEVENLABS_API_KEY},
            data={"model_id": ELEVENLABS_STT_MODEL},
            files={"file": (audio_file.filename or "audio.webm", audio_file.stream, audio_file.mimetype or "audio/webm")},
            timeout=60,
        )
    except requests.RequestException as e:
        return jsonify({"error": f"ElevenLabs STT request failed: {str(e)}"}), 502

    if resp.status_code >= 400:
        return jsonify({"error": f"ElevenLabs STT returned {resp.status_code}: {resp.text[:400]}"}), 502

    try:
        body = resp.json()
    except ValueError:
        return jsonify({"error": "ElevenLabs STT returned non-JSON", "raw": resp.text[:400]}), 502

    text = body.get("text") or ""
    if not text and isinstance(body.get("transcripts"), list) and body["transcripts"]:
        text = body["transcripts"][0].get("text") or ""
    return jsonify({"text": text})


@flask_app.route("/api/voice/speak", methods=["POST"])
def voice_speak():
    """ElevenLabs TTS. Body: {text}. Returns audio/mpeg bytes."""
    if not ELEVENLABS_API_KEY:
        return jsonify({"error": "ElevenLabs not configured. Set ELEVENLABS_API_KEY in .env."}), 503

    data = request.get_json() or {}
    text = (data.get("text") or "").strip()
    if not text:
        return jsonify({"error": "text is required"}), 400

    try:
        resp = requests.post(
            f"https://api.elevenlabs.io/v1/text-to-speech/{ELEVENLABS_VOICE_ID}",
            headers={
                "xi-api-key": ELEVENLABS_API_KEY,
                "Content-Type": "application/json",
                "Accept": "audio/mpeg",
            },
            json={
                "text": text,
                "model_id": ELEVENLABS_TTS_MODEL,
                "voice_settings": {"stability": 0.5, "similarity_boost": 0.75},
            },
            timeout=60,
        )
    except requests.RequestException as e:
        return jsonify({"error": f"ElevenLabs TTS request failed: {str(e)}"}), 502

    if resp.status_code >= 400:
        return jsonify({"error": f"ElevenLabs TTS returned {resp.status_code}: {resp.text[:400]}"}), 502

    return (resp.content, 200, {"Content-Type": "audio/mpeg"})


# ── GitHub Harvester ──

@flask_app.route("/api/github/harvest", methods=["POST"])
def github_harvest():
    """
    Fetch GitHub evidence and map it to criteria.
    - Ara cloud mode: proxies to deployed /harvest endpoint.
    - Local mode: calls fetch_github_data() tool from ara_app.py directly,
      then calls github_harvester() agent to get the mapping prompt,
      and sends it to Claude via Anthropic SDK.

    Body: { username, repo, pat, criteria: [{skill, evidence, rubric}, ...] }
    Returns: { artifacts: ["...", "...", "..."] }
    """
    data = request.get_json() or {}
    username = (data.get("username") or "").strip()
    repo = (data.get("repo") or "").strip()
    pat = (data.get("pat") or "").strip()
    criteria = data.get("criteria") or []

    if not username or not repo or not criteria:
        return jsonify({"error": "username, repo, and criteria are required"}), 400
    if "/" not in repo:
        return jsonify({"error": "repo must be in 'owner/name' form, e.g. 'torvalds/linux'"}), 400

    # ── Ara cloud path ──
    if ARA_ENDPOINT_URL:
        parsed, err = _call_ara_endpoint(
            ARA_ENDPOINT_URL,
            {
                "pat": pat,
                "username": username,
                "repo": repo,
                "criteria": [
                    {"skill": c.get("skill", ""), "evidence": c.get("evidence", ""), "rubric": c.get("rubric", "")}
                    for c in criteria
                ],
            },
        )
        if err is not None:
            return jsonify(err[0]), err[1]

        if "error" in parsed:
            return jsonify({"error": parsed["error"]}), 400

        artifacts = parsed.get("artifacts")
        if not isinstance(artifacts, list) or len(artifacts) != len(criteria):
            return jsonify({"error": f"Expected 'artifacts' list of length {len(criteria)}."}), 502

        return jsonify({"artifacts": [str(a) for a in artifacts]})

    # ── Local path: use Ara SDK functions directly ──
    if not client:
        return jsonify({"error": "ANTHROPIC_API_KEY not configured. Add it to your .env file."}), 500

    # Step 1: Call the @app.tool() function from ara_app.py directly
    github_data = fetch_github_data(pat=pat, username=username, repo=repo)
    if "error" in github_data:
        return jsonify({"error": github_data["error"]}), 400

    # Step 2: Build the mapping prompt using GitHub data + criteria
    # (In Ara cloud mode, the github_harvester agent calls fetch_github_data
    # as a skill and gets the data via tool use. In local mode, we already
    # have the data, so we build the mapping prompt directly.)
    criteria_block = json.dumps(
        [{"skill": c.get("skill", ""), "evidence": c.get("evidence", ""), "rubric": c.get("rubric", "")} for c in criteria],
        indent=2,
    )
    github_block = json.dumps(github_data, indent=2)
    if len(github_block) > 30000:
        github_block = github_block[:30000] + "\n... (truncated)"

    prompt = f"""You are the ProofStack GitHub Harvester, powered by Ara SDK.

GITHUB DATA for user "{username}" on repo "{repo}":
{github_block}

CRITERIA (in order):
{criteria_block}

INSTRUCTIONS:
For each criterion above, select the strongest evidence from the GitHub data
(README sections, docs, commit messages with diffs, merged PR titles and
bodies, authored issues). Build a plain-text artifact of 400-2000 characters
for each criterion by quoting the raw content verbatim. Do not paraphrase or
invent. If no relevant material exists for a criterion, return the string
"NO_EVIDENCE_FOUND" for that slot.

Return ONLY this exact JSON shape, no prose, no markdown fences:
{{"artifacts": ["<artifact 0>", "<artifact 1>", ...]}}

The "artifacts" array MUST have exactly {len(criteria)} entries, matching the
order of the criteria above."""

    try:
        parsed = _claude_json(prompt, max_tokens=4000)
    except Exception as e:
        return jsonify({"error": f"Harvest mapping failed: {str(e)}"}), 500

    artifacts = parsed.get("artifacts")
    if not isinstance(artifacts, list) or len(artifacts) != len(criteria):
        return jsonify({
            "error": f"Expected 'artifacts' list of length {len(criteria)}, got {type(artifacts).__name__ if artifacts else 'null'}.",
        }), 502

    return jsonify({"artifacts": [str(a) for a in artifacts]})


# ── Single Criterion Evaluator ──

@flask_app.route("/api/evaluate", methods=["POST"])
def evaluate():
    """
    Evaluate a single criterion.
    Body: { "skill": "...", "evidence_type": "...", "rubric": "...", "artifact": "..." }
    Returns: { "pass": bool, "evidence": "...", "gap": "..." | null }
    """
    if not client:
        return jsonify({"error": "ANTHROPIC_API_KEY not configured. Add it to your .env file."}), 500

    data = request.get_json()
    if not data:
        return jsonify({"error": "Request body required"}), 400

    skill = data.get("skill", "")
    evidence_type = data.get("evidence_type", "")
    rubric = data.get("rubric", "")
    artifact = data.get("artifact", "")[:MAX_ARTIFACT_LENGTH]

    if not all([skill, rubric, artifact]):
        return jsonify({"error": "skill, rubric, and artifact are required"}), 400

    prompt = f"""You are an evaluation engine for ProofStack, a hiring proof verification system.

CRITERION:
- Skill: {skill}
- Accepted evidence: {evidence_type}
- Pass/fail rubric: {rubric}

CANDIDATE ARTIFACT:
{artifact}

INSTRUCTIONS:
Evaluate the artifact against the rubric. Be rigorous but fair.
Return ONLY valid JSON with no other text, no markdown fences:
{{
  "pass": true or false,
  "evidence": "The exact quote or section from the artifact that serves as evidence (1-2 sentences)",
  "gap": "If failed: specific, actionable gap note explaining what the rubric requires that the submission lacks. If passed: null"
}}"""

    try:
        response = client.messages.create(
            model=MODEL,
            max_tokens=1000,
            messages=[{"role": "user", "content": prompt}]
        )

        text = ""
        for block in response.content:
            if hasattr(block, "text"):
                text += block.text

        text = text.strip()
        if text.startswith("```"):
            text = text.split("\n", 1)[-1]
        if text.endswith("```"):
            text = text.rsplit("```", 1)[0]
        text = text.strip()

        result = json.loads(text)
        return jsonify({
            "pass": bool(result.get("pass", False)),
            "evidence": result.get("evidence", "Evidence was evaluated."),
            "gap": result.get("gap", None)
        })

    except json.JSONDecodeError:
        return jsonify({
            "pass": False,
            "evidence": "Evaluation could not parse the AI response.",
            "gap": "The AI returned an unparseable response. Please try again."
        })
    except Exception as e:
        return jsonify({"error": f"Evaluation failed: {str(e)}"}), 500


# ── Entry Point ──

if __name__ == "__main__":
    host = os.getenv("FLASK_HOST", "0.0.0.0")
    port = int(os.getenv("FLASK_PORT", 5000))
    debug = os.getenv("FLASK_DEBUG", "true").lower() == "true"

    print(f"\n  ProofStack running at http://localhost:{port}")
    print(f"  Model:   {MODEL}")
    print(f"  API Key: {'✓ configured' if client else '✗ NOT configured — add to .env'}")
    print(f"  Brief:   {_ara_brief_mode} mode {'(Ara cloud)' if _ara_brief_mode == 'cloud' else '(Ara SDK local)' if _ara_brief_mode == 'local' else ''}")
    print(f"  Harvest: {_ara_harvest_mode} mode {'(Ara cloud)' if _ara_harvest_mode == 'cloud' else '(Ara SDK local)' if _ara_harvest_mode == 'local' else ''}")
    print(f"  Voice:   {'✓ ElevenLabs' if ELEVENLABS_API_KEY else '✗ text-only (set ELEVENLABS_API_KEY for voice)'}\n")

    flask_app.run(host=host, port=port, debug=debug)
