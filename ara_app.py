"""
ProofStack — Ara App
====================

Defines the Ara-powered agents and tools for ProofStack using ara_sdk primitives.

Two usage modes:
  1. LOCAL (default): app.py imports these functions directly and calls them
     in-process. The @app.agent() and @app.tool() decorators return the
     original function unchanged, so they're callable as regular Python.
  2. CLOUD (optional): `ara deploy ara_app.py` uploads the agents to Ara's
     cloud, and app.py proxies HTTP requests to the deployed endpoints.

Primitives used (all from ara_sdk):
  - App(..., runtime_profile=runtime(secrets=[Secret.from_dict(...)]))
  - @app.tool()                 deterministic GitHub fetcher
  - @app.agent(entrypoint=True, skills=[...])  LLM-driven mapping agent
  - @fastapi_endpoint(auth="header", ...)      HTTP ingress for the Flask app

Cloud deployment (when ara auth login works):
  export PROOFSTACK_HARVEST_SECRET="$(python3 -c 'import secrets;print(secrets.token_urlsafe(32))')"
  ara auth login
  ara deploy ara_app.py
  ara setup ara_app.py        # prints /harvest + /brief endpoint URLs
"""

from __future__ import annotations

import base64
import json
import os
import urllib.error
import urllib.parse
import urllib.request
import warnings
from typing import Any

from ara_sdk import App, Secret, fastapi_endpoint, runtime

# ── Deploy-time secret ───────────────────────────────────────────────
# Required for `ara deploy` (baked into the manifest). For local mode
# (imported by app.py), a placeholder is used — the secret only matters
# when the Ara cloud endpoint checks the auth header.
_ENDPOINT_SECRET = os.getenv("PROOFSTACK_HARVEST_SECRET", "").strip()
if not _ENDPOINT_SECRET:
    _ENDPOINT_SECRET = "local-dev-placeholder"
    warnings.warn(
        "PROOFSTACK_HARVEST_SECRET not set — using placeholder for local mode. "
        "Set it before running `ara deploy ara_app.py` for cloud deployment.",
        stacklevel=1,
    )

app = App(
    "proofstack-github-harvester",
    runtime_profile=runtime(
        secrets=[
            Secret.from_dict({"PROOFSTACK_HARVEST_SECRET": _ENDPOINT_SECRET}),
        ],
    ),
)


@app.tool()
def fetch_github_data(pat: str, username: str, repo: str) -> dict:
    """
    Fetch GitHub evidence for a candidate on a single repo.

    Returns a dict containing repo metadata, README, top-level docs, recent
    commits authored by `username` (with truncated diffs), merged PRs authored
    by `username`, and issues authored by `username`. Uses stdlib urllib only.

    Args:
      pat: GitHub Personal Access Token. Empty string allowed for public repos.
      username: GitHub login of the candidate (filters commits/PRs/issues).
      repo: "owner/name" form, e.g. "torvalds/linux".
    """
    if "/" not in repo:
        return {"error": "repo must be 'owner/name'"}
    owner, name = repo.split("/", 1)

    def _get(url: str, params: dict | None = None):
        if params:
            url = f"{url}?{urllib.parse.urlencode(params)}"
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "proofstack-ara",
        }
        if pat:
            headers["Authorization"] = f"Bearer {pat}"
        req = urllib.request.Request(url, headers=headers, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                try:
                    return resp.status, json.loads(raw)
                except json.JSONDecodeError:
                    return resp.status, raw
        except urllib.error.HTTPError as exc:
            try:
                err_body = exc.read().decode("utf-8", errors="replace")
            except Exception:
                err_body = ""
            return exc.code, err_body
        except Exception as exc:
            return 0, str(exc)

    out: dict[str, Any] = {"repo": repo, "username": username}

    status, meta = _get(f"https://api.github.com/repos/{owner}/{name}")
    if status != 200 or not isinstance(meta, dict):
        return {"error": f"repo fetch failed: status={status}"}
    out["meta"] = {
        "description": meta.get("description"),
        "language": meta.get("language"),
        "stars": meta.get("stargazers_count"),
        "topics": meta.get("topics") or [],
        "default_branch": meta.get("default_branch"),
    }

    status, rd = _get(f"https://api.github.com/repos/{owner}/{name}/readme")
    if status == 200 and isinstance(rd, dict):
        try:
            out["readme"] = base64.b64decode(rd.get("content", "")).decode("utf-8", errors="ignore")[:6000]
        except Exception:
            out["readme"] = ""
    else:
        out["readme"] = ""

    docs: list[dict[str, Any]] = []
    status, listing = _get(f"https://api.github.com/repos/{owner}/{name}/contents")
    if status == 200 and isinstance(listing, list):
        for entry in listing:
            if not isinstance(entry, dict):
                continue
            fname = (entry.get("name") or "").lower()
            if entry.get("type") == "file" and any(
                k in fname for k in ["contributing", "architecture", "design", "decisions", "rfc"]
            ):
                dl = entry.get("download_url") or ""
                if dl:
                    status2, body = _get(dl)
                    if status2 == 200 and isinstance(body, str):
                        docs.append({"name": entry.get("name"), "content": body[:3000]})
    out["docs"] = docs

    commits: list[dict[str, Any]] = []
    status, clist = _get(
        f"https://api.github.com/repos/{owner}/{name}/commits",
        {"author": username, "per_page": 25},
    )
    if status == 200 and isinstance(clist, list):
        for c in clist:
            if not isinstance(c, dict):
                continue
            sha = c.get("sha") or ""
            msg = ((c.get("commit") or {}).get("message")) or ""
            status2, detail = _get(f"https://api.github.com/repos/{owner}/{name}/commits/{sha}")
            diff_text = ""
            if status2 == 200 and isinstance(detail, dict):
                for f in (detail.get("files") or [])[:5]:
                    if isinstance(f, dict):
                        patch = f.get("patch") or ""
                        diff_text += f"\n--- {f.get('filename')} ---\n{patch[:1200]}"
            commits.append({"sha": sha[:7], "message": msg, "diff": diff_text[:4000]})
    out["commits"] = commits

    prs: list[dict[str, Any]] = []
    status, pr_search = _get(
        "https://api.github.com/search/issues",
        {"q": f"repo:{owner}/{name} is:pr is:merged author:{username}", "per_page": 20},
    )
    if status == 200 and isinstance(pr_search, dict):
        for item in pr_search.get("items") or []:
            if isinstance(item, dict):
                prs.append({
                    "number": item.get("number"),
                    "title": item.get("title"),
                    "body": (item.get("body") or "")[:3000],
                })
    out["pull_requests"] = prs

    issues: list[dict[str, Any]] = []
    status, is_search = _get(
        "https://api.github.com/search/issues",
        {"q": f"repo:{owner}/{name} is:issue author:{username}", "per_page": 15},
    )
    if status == 200 and isinstance(is_search, dict):
        for item in is_search.get("items") or []:
            if isinstance(item, dict):
                issues.append({
                    "number": item.get("number"),
                    "title": item.get("title"),
                    "body": (item.get("body") or "")[:2000],
                })
    out["issues"] = issues

    return out


@app.agent(entrypoint=False)
@fastapi_endpoint(
    method="POST",
    path="/brief",
    label="brief",
    auth="header",
    auth_header_name="X-Ara-Endpoint-Secret",
    auth_secret_env="PROOFSTACK_HARVEST_SECRET",
)
def brief_generator(input: dict) -> str:
    """ProofStack Proof Brief Generator — conversational role-brief builder.

    Stateless per request: the frontend passes the full conversation history
    and the current draft each turn. The agent returns strict JSON containing
    an assistant reply, an updated 3-criteria draft, and a ready_to_publish
    flag. When the recruiter approves, the frontend loads `draft` into its
    brief state and transitions to the candidate view.
    """
    payload = input if isinstance(input, dict) else {}
    message = str(payload.get("message") or "").strip()
    history = payload.get("history") or []
    if not isinstance(history, list):
        history = []
    draft = payload.get("draft") or {}
    if not isinstance(draft, dict):
        draft = {}

    # Normalize the draft shape so Claude always sees the same schema.
    normalized_draft = {
        "role": str(draft.get("role") or ""),
        "company": str(draft.get("company") or ""),
        "criteria": [],
    }
    for i in range(3):
        existing = draft.get("criteria") or []
        item = existing[i] if isinstance(existing, list) and i < len(existing) and isinstance(existing[i], dict) else {}
        normalized_draft["criteria"].append({
            "skill": str(item.get("skill") or ""),
            "evidence": str(item.get("evidence") or ""),
            "rubric": str(item.get("rubric") or ""),
        })

    history_block = json.dumps(history[-12:], indent=2)
    draft_block = json.dumps(normalized_draft, indent=2)

    return f"""You are the ProofStack Proof Brief Generator, running on Ara.

Your job: help a recruiter create a structured Proof Brief for a role through
natural conversation. A Proof Brief has a role title, a company, and exactly 3
proof criteria. Each criterion has:
  - skill:    the capability being verified (e.g. "Product decision-making under constraint")
  - evidence: what counts as proof (e.g. "A written PRD, a Loom walkthrough, or a shipped feature post-mortem")
  - rubric:   the pass/fail bar (e.g. "Must show tradeoff reasoning between at least two alternatives and a measurable outcome")

BEHAVIORAL RULES
1. Move fast. If the recruiter gave you enough context in their first message,
   produce a full 3-criteria draft immediately and ask them to review.
2. If the draft is empty, extract role and company from the message. If one is
   missing, ask for only what's missing — never ask more than 1 question per turn.
3. When the recruiter asks to revise ("make criterion 2 stricter", "add a Loom
   as evidence"), update that specific field and leave the rest intact.
4. Every rubric must be measurable or observable. Reject vague rubrics like
   "good communicator" — rewrite them concretely.
5. Set `ready_to_publish: true` ONLY when the recruiter has explicitly approved
   (words like "publish", "looks good", "ship it", "approve"). Otherwise false.
6. Keep `reply` under 80 words, conversational, first-person, no markdown lists
   longer than 3 bullets. The UI shows the draft separately, so don't repeat
   every field in the reply.

CONVERSATION HISTORY (most recent last):
{history_block}

CURRENT DRAFT:
{draft_block}

NEW RECRUITER MESSAGE:
{json.dumps(message)}

STEP 1 — Decide what needs to change in the draft based on the new message.
STEP 2 — Compose a short conversational reply.
STEP 3 — Return ONLY this exact JSON shape, no prose, no markdown fences:
{{
  "reply": "<assistant message, under 80 words>",
  "draft": {{
    "role": "<role title>",
    "company": "<company>",
    "criteria": [
      {{"skill": "...", "evidence": "...", "rubric": "..."}},
      {{"skill": "...", "evidence": "...", "rubric": "..."}},
      {{"skill": "...", "evidence": "...", "rubric": "..."}}
    ]
  }},
  "ready_to_publish": false
}}

The `criteria` array MUST always have exactly 3 entries. Unknown fields should
be empty strings, not omitted."""


@app.agent(entrypoint=True, skills=["fetch_github_data"])
@fastapi_endpoint(
    method="POST",
    path="/harvest",
    label="harvest",
    auth="header",
    auth_header_name="X-Ara-Endpoint-Secret",
    auth_secret_env="PROOFSTACK_HARVEST_SECRET",
)
def github_harvester(input: dict) -> str:
    """ProofStack GitHub harvester — maps raw GitHub evidence to hiring criteria."""
    payload = input if isinstance(input, dict) else {}
    pat = str(payload.get("pat") or "")
    username = str(payload.get("username") or "").strip()
    repo = str(payload.get("repo") or "").strip()
    criteria = payload.get("criteria") or []
    if not isinstance(criteria, list):
        criteria = []

    if not username or not repo or not criteria:
        return (
            'The caller omitted username, repo, or criteria. '
            'Respond with exactly this JSON and nothing else: '
            '{"error":"missing username, repo, or criteria"}'
        )

    criteria_block = json.dumps(criteria, indent=2)
    return f"""You are the ProofStack GitHub Harvester, running on Ara.

STEP 1 — Call the `fetch_github_data` tool exactly once with:
  pat      = {json.dumps(pat)}
  username = {json.dumps(username)}
  repo     = {json.dumps(repo)}

STEP 2 — For each criterion below, select the strongest evidence from the tool
output (README sections, docs, commit messages with diffs, merged PR titles and
bodies, authored issues). Build a plain-text artifact of 400-2000 characters
for each criterion by quoting the raw content verbatim. Do not paraphrase or
invent. If no relevant material exists for a criterion, return the string
"NO_EVIDENCE_FOUND" for that slot.

CRITERIA (in order):
{criteria_block}

STEP 3 — Return ONLY this exact JSON shape, no prose, no markdown fences:
{{"artifacts": ["<artifact 0>", "<artifact 1>", ...]}}

The "artifacts" array MUST have exactly {len(criteria)} entries, matching the
order of the criteria above."""
