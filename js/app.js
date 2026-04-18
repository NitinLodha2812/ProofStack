/* ──────────────────────────────────────────────────────────
   ProofStack — Main Application Logic
   Vanilla JS, no frameworks. Same UX as the React version.
   ────────────────────────────────────────────────────────── */

// ── State ──
let currentView = "landing";
let brief = null;
let artifacts = [];
let evalResults = [];
let araConfigured = false;
let araBriefConfigured = false;
let elevenlabsConfigured = false;

// Brief chat state
let briefChatHistory = [];        // [{role:"user"|"assistant", content:"..."}]
let briefDraft = emptyDraft();
let briefReadyToPublish = false;
let briefChatBusy = false;
let mediaRecorder = null;
let recordedChunks = [];
let isRecording = false;

function emptyDraft() {
  return {
    role: "",
    company: "",
    criteria: [
      { skill: "", evidence: "", rubric: "" },
      { skill: "", evidence: "", rubric: "" },
      { skill: "", evidence: "", rubric: "" },
    ],
  };
}

// ── Sample Data ──
const SAMPLE_BRIEF = {
  role: "Full-Stack Developer (React + Firebase + AI)",
  company: "ProofStack",
  criteria: [
    {
      skill: "Frontend development with React and third-party API integration",
      evidence: "A deployed or deployable React application that integrates with an external API such as GitHub API, with component-based architecture",
      rubric: "Must show a working React app that calls at least one external API and renders the results in the UI"
    },
    {
      skill: "Firebase or cloud backend integration with authentication",
      evidence: "A project that uses Firebase (Auth, Firestore, or Realtime DB) or similar BaaS for user login and data storage",
      rubric: "Must include a user authentication flow (login/signup) connected to Firebase or equivalent cloud service"
    },
    {
      skill: "AI-augmented development workflow",
      evidence: "Evidence of using AI coding tools (Claude, Copilot, ChatGPT) in the development process, OR an AI-powered feature in any project",
      rubric: "Must show at least one instance of AI-assisted code generation, AI-driven feature, or documented use of AI tools in commits, PRs, or project documentation"
    }
  ]
};


// ── View Management ──

function showView(viewId) {
  document.querySelectorAll(".view").forEach(v => v.classList.remove("active"));
  const el = document.getElementById(viewId);
  if (el) {
    el.classList.add("active");
    window.scrollTo(0, 0);
  }
  currentView = viewId;
}


// ── Landing ──

function initLanding() {
  document.getElementById("btn-employer").addEventListener("click", () => {
    // Default employer entry point is the conversational agent when Ara is wired up.
    // Otherwise fall back to the manual form so the app still works without Ara.
    if (araBriefConfigured) {
      resetBriefChat();
      showView("view-brief-chat");
    } else {
      showView("view-employer");
    }
  });

  document.getElementById("btn-candidate").addEventListener("click", () => {
    brief = { ...SAMPLE_BRIEF };
    renderCandidateView();
    showView("view-candidate");
  });
}


// ── Employer View ──

function initEmployer() {
  document.getElementById("btn-load-example").addEventListener("click", loadExample);
  document.getElementById("btn-publish").addEventListener("click", publishBrief);
  document.getElementById("btn-back-employer").addEventListener("click", () => showView("view-landing"));

  // Live validation
  document.getElementById("employer-form").addEventListener("input", validateEmployerForm);
}

function loadExample() {
  document.getElementById("employer-role").value = SAMPLE_BRIEF.role;
  document.getElementById("employer-company").value = SAMPLE_BRIEF.company;

  SAMPLE_BRIEF.criteria.forEach((c, i) => {
    document.getElementById(`c${i}-skill`).value = c.skill;
    document.getElementById(`c${i}-evidence`).value = c.evidence;
    document.getElementById(`c${i}-rubric`).value = c.rubric;
  });

  validateEmployerForm();
}

function validateEmployerForm() {
  const role = document.getElementById("employer-role").value.trim();
  const company = document.getElementById("employer-company").value.trim();
  let allFilled = role && company;

  for (let i = 0; i < 3; i++) {
    const skill = document.getElementById(`c${i}-skill`).value.trim();
    const evidence = document.getElementById(`c${i}-evidence`).value.trim();
    const rubric = document.getElementById(`c${i}-rubric`).value.trim();
    if (!skill || !evidence || !rubric) allFilled = false;
  }

  document.getElementById("btn-publish").disabled = !allFilled;
}

function publishBrief() {
  brief = {
    role: document.getElementById("employer-role").value.trim(),
    company: document.getElementById("employer-company").value.trim(),
    criteria: []
  };

  for (let i = 0; i < 3; i++) {
    brief.criteria.push({
      skill: document.getElementById(`c${i}-skill`).value.trim(),
      evidence: document.getElementById(`c${i}-evidence`).value.trim(),
      rubric: document.getElementById(`c${i}-rubric`).value.trim()
    });
  }

  renderCandidateView();
  showView("view-candidate");
}


// ── Candidate View ──

function renderCandidateView() {
  // Set brief info
  document.getElementById("candidate-role").textContent = brief.role;
  document.getElementById("candidate-company").textContent = brief.company;

  // Show Ara panel if the backend reported it's configured
  const araPanel = document.getElementById("ara-panel");
  if (araPanel) araPanel.classList.toggle("hidden", !araConfigured);
  resetAraFeedback();

  // Build criteria cards
  const container = document.getElementById("candidate-criteria");
  container.innerHTML = "";
  artifacts = [];

  brief.criteria.forEach((c, i) => {
    artifacts.push({ text: "", fileName: "" });

    const card = document.createElement("div");
    card.className = "criterion-card fade-in";
    card.style.animationDelay = `${0.1 + i * 0.08}s`;

    card.innerHTML = `
      <div style="display:flex; align-items:flex-start; gap:10px; margin-bottom:16px;">
        <div class="criterion-num">${i + 1}</div>
        <div class="criterion-info">
          <div class="skill-name">${esc(c.skill)}</div>
          <div class="meta"><strong>Evidence:</strong> ${esc(c.evidence)}</div>
          <div class="meta" style="margin-top:2px"><strong>Rubric:</strong> ${esc(c.rubric)}</div>
        </div>
      </div>
      <div class="divider" style="margin:12px 0"></div>
      <div class="upload-zone" id="upload-zone-${i}" onclick="document.getElementById('file-${i}').click()">
        <input type="file" id="file-${i}" accept=".pdf,.txt,.md,.doc,.docx" />
        <div class="upload-placeholder" id="upload-placeholder-${i}">
          ${Icons.upload}
          <p>Upload artifact (PDF or text)</p>
        </div>
        <div class="upload-file-name hidden" id="upload-name-${i}">
          ${Icons.check}
          <span id="upload-name-text-${i}"></span>
        </div>
      </div>
      <div style="margin-top:12px">
        <label class="label">Or paste your evidence</label>
        <textarea class="textarea" id="artifact-text-${i}" placeholder="Paste your work artifact here — a PRD, case study, decision doc, analysis..." rows="4"></textarea>
      </div>
    `;

    container.appendChild(card);

    // File handler
    document.getElementById(`file-${i}`).addEventListener("change", async (e) => {
      const file = e.target.files?.[0];
      if (!file) return;

      const text = await file.text();
      const cleaned = text.replace(/[^\x20-\x7E\n\r\t]/g, "").trim();
      const content = cleaned.length > 50 ? cleaned.substring(0, 5000) : `[File: ${file.name}] — Please also paste the text content below for best results.`;

      artifacts[i] = { text: content, fileName: file.name };
      document.getElementById(`artifact-text-${i}`).value = content;

      // Update UI
      document.getElementById(`upload-zone-${i}`).classList.add("has-file");
      document.getElementById(`upload-placeholder-${i}`).classList.add("hidden");
      const nameEl = document.getElementById(`upload-name-${i}`);
      nameEl.classList.remove("hidden");
      document.getElementById(`upload-name-text-${i}`).textContent = file.name;

      validateCandidateForm();
    });

    // Text handler
    document.getElementById(`artifact-text-${i}`).addEventListener("input", (e) => {
      artifacts[i].text = e.target.value;
      validateCandidateForm();
    });
  });

  // Submit button
  validateCandidateForm();
}

function validateCandidateForm() {
  const allFilled = artifacts.every(a => a.text.trim().length > 20);
  document.getElementById("btn-submit-eval").disabled = !allFilled;

  const hint = document.getElementById("candidate-hint");
  if (hint) hint.style.display = allFilled ? "none" : "block";
}

function initCandidate() {
  document.getElementById("btn-submit-eval").addEventListener("click", startEvaluation);
  document.getElementById("btn-back-candidate").addEventListener("click", () => showView("view-landing"));

  const harvestBtn = document.getElementById("btn-ara-harvest");
  if (harvestBtn) harvestBtn.addEventListener("click", runAraHarvest);

  const clearBtn = document.getElementById("btn-ara-clear");
  if (clearBtn) clearBtn.addEventListener("click", () => {
    ["ara-username", "ara-repo", "ara-pat"].forEach(id => {
      const el = document.getElementById(id);
      if (el) el.value = "";
    });
    resetAraFeedback();
  });
}


// ── Brief Chat (Ara brief_generator + ElevenLabs voice) ──

function initBriefChat() {
  const back = document.getElementById("btn-back-brief-chat");
  if (back) back.addEventListener("click", () => showView("view-landing"));

  const toForm = document.getElementById("btn-brief-to-form");
  if (toForm) toForm.addEventListener("click", () => showView("view-employer"));

  const send = document.getElementById("btn-brief-send");
  if (send) send.addEventListener("click", sendBriefMessage);

  const input = document.getElementById("brief-chat-input");
  if (input) {
    input.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        sendBriefMessage();
      }
    });
    input.addEventListener("input", () => autoGrowTextarea(input));
  }

  const mic = document.getElementById("btn-brief-mic");
  if (mic) mic.addEventListener("click", toggleRecording);

  const publish = document.getElementById("btn-brief-publish");
  if (publish) publish.addEventListener("click", publishDraft);
}

function resetBriefChat() {
  briefChatHistory = [];
  briefDraft = emptyDraft();
  briefReadyToPublish = false;
  briefChatBusy = false;

  const transcript = document.getElementById("brief-chat-transcript");
  if (transcript) {
    transcript.innerHTML = `
      <div class="brief-chat-welcome">
        <p class="brief-chat-welcome-lead">Hi — I'm your ProofStack brief agent.</p>
        <p>Tell me who you're hiring for and I'll draft 3 proof criteria you can ship in minutes. Try:</p>
        <ul>
          <li>"I need a backend engineer with 2-3 years for our payments team at Acme."</li>
          <li>"Associate PM at a seed-stage AI startup — strong at tradeoff reasoning."</li>
          <li>"Make criterion 2 stricter on measurable outcomes."</li>
        </ul>
      </div>`;
  }
  const input = document.getElementById("brief-chat-input");
  if (input) { input.value = ""; autoGrowTextarea(input); }

  setBriefStatus("Ready — say or type who you're hiring for");
  renderDraftPane();
  updateBriefBadges();
}

function setBriefStatus(text) {
  const el = document.getElementById("brief-chat-status");
  if (el) el.textContent = text;
}

function updateBriefBadges() {
  const vb = document.getElementById("brief-voice-badge");
  if (vb) {
    vb.textContent = elevenlabsConfigured ? "Voice: ready" : "Voice: text-only";
    vb.className = "brief-hint-pill " + (elevenlabsConfigured ? "pill-ok" : "pill-muted");
  }
  const ab = document.getElementById("brief-agent-badge");
  if (ab) {
    ab.textContent = araBriefConfigured ? "Agent: Ara /brief" : "Agent: not deployed";
    ab.className = "brief-hint-pill " + (araBriefConfigured ? "pill-ok" : "pill-error");
  }
}

function autoGrowTextarea(el) {
  el.style.height = "auto";
  el.style.height = Math.min(el.scrollHeight, 140) + "px";
}

function appendChatBubble(role, content) {
  const transcript = document.getElementById("brief-chat-transcript");
  if (!transcript) return;
  const welcome = transcript.querySelector(".brief-chat-welcome");
  if (welcome) welcome.remove();

  const div = document.createElement("div");
  div.className = `chat-bubble chat-${role}`;
  div.innerHTML = `
    <div class="chat-bubble-role">${role === "user" ? "You" : "Agent"}</div>
    <div class="chat-bubble-text">${esc(content)}</div>
  `;
  transcript.appendChild(div);
  transcript.scrollTop = transcript.scrollHeight;
}

function appendThinking() {
  const transcript = document.getElementById("brief-chat-transcript");
  if (!transcript) return null;
  const div = document.createElement("div");
  div.className = "chat-bubble chat-assistant chat-thinking";
  div.innerHTML = `<div class="chat-bubble-role">Agent</div><div class="chat-bubble-text"><span class="dot"></span><span class="dot"></span><span class="dot"></span></div>`;
  transcript.appendChild(div);
  transcript.scrollTop = transcript.scrollHeight;
  return div;
}

async function sendBriefMessage() {
  if (briefChatBusy) return;
  const input = document.getElementById("brief-chat-input");
  const message = (input?.value || "").trim();
  if (!message) return;

  if (!araBriefConfigured) {
    appendChatBubble("assistant", "Ara /brief endpoint isn't configured. Deploy ara_app.py and set ARA_BRIEF_ENDPOINT_URL in .env, then restart the server.");
    return;
  }

  briefChatBusy = true;
  appendChatBubble("user", message);
  briefChatHistory.push({ role: "user", content: message });
  input.value = "";
  autoGrowTextarea(input);
  setBriefStatus("Agent is thinking…");
  const thinkingEl = appendThinking();

  try {
    const resp = await fetch("/api/brief/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        message,
        history: briefChatHistory.slice(0, -1), // history BEFORE this turn
        draft: briefDraft,
      }),
    });
    const data = await resp.json();
    if (thinkingEl) thinkingEl.remove();

    if (!resp.ok || data.error) {
      appendChatBubble("assistant", `(${data.error || "Request failed"})`);
      setBriefStatus("Error — try again");
      return;
    }

    const reply = data.reply || "(no reply)";
    appendChatBubble("assistant", reply);
    briefChatHistory.push({ role: "assistant", content: reply });

    if (data.draft && typeof data.draft === "object") {
      briefDraft = normalizeDraft(data.draft);
      renderDraftPane();
    }
    briefReadyToPublish = !!data.ready_to_publish;
    const publishBtn = document.getElementById("btn-brief-publish");
    if (publishBtn) publishBtn.disabled = !briefReadyToPublish;
    const hint = document.getElementById("brief-publish-hint");
    if (hint) hint.textContent = briefReadyToPublish
      ? "Looks good — approve to move to candidate view."
      : "The agent will enable this when you approve.";

    setBriefStatus(briefReadyToPublish ? "Approved — ready to publish" : "Ready");

    // Speak the reply if voice is configured
    if (elevenlabsConfigured && reply) speakText(reply);
  } catch (err) {
    if (thinkingEl) thinkingEl.remove();
    appendChatBubble("assistant", `Network error: ${err.message}`);
    setBriefStatus("Error — try again");
  } finally {
    briefChatBusy = false;
  }
}

function normalizeDraft(raw) {
  const out = emptyDraft();
  out.role = String(raw.role || "");
  out.company = String(raw.company || "");
  const crits = Array.isArray(raw.criteria) ? raw.criteria : [];
  for (let i = 0; i < 3; i++) {
    const c = crits[i] || {};
    out.criteria[i] = {
      skill: String(c.skill || ""),
      evidence: String(c.evidence || ""),
      rubric: String(c.rubric || ""),
    };
  }
  return out;
}

function renderDraftPane() {
  const roleEl = document.getElementById("draft-role");
  const companyEl = document.getElementById("draft-company");
  if (roleEl) {
    roleEl.textContent = briefDraft.role || "— role —";
    roleEl.className = briefDraft.role ? "" : "draft-empty";
  }
  if (companyEl) {
    companyEl.textContent = briefDraft.company || "— company —";
    companyEl.className = briefDraft.company ? "" : "draft-empty";
  }
  const list = document.getElementById("draft-criteria-list");
  if (!list) return;
  list.innerHTML = "";
  briefDraft.criteria.forEach((c, i) => {
    const card = document.createElement("div");
    card.className = "draft-criterion";
    const hasContent = c.skill || c.evidence || c.rubric;
    card.innerHTML = `
      <div class="draft-crit-head">
        <div class="criterion-num ${hasContent ? 'pass' : ''}">${i + 1}</div>
        <div class="draft-crit-skill ${c.skill ? '' : 'draft-empty'}">${esc(c.skill) || "— skill —"}</div>
      </div>
      <div class="draft-crit-body">
        <div class="draft-crit-field">
          <div class="section-label">Evidence</div>
          <div class="${c.evidence ? '' : 'draft-empty'}">${esc(c.evidence) || "—"}</div>
        </div>
        <div class="draft-crit-field">
          <div class="section-label">Rubric</div>
          <div class="${c.rubric ? '' : 'draft-empty'}">${esc(c.rubric) || "—"}</div>
        </div>
      </div>
    `;
    list.appendChild(card);
  });
}

function publishDraft() {
  if (!briefReadyToPublish) return;
  brief = {
    role: briefDraft.role,
    company: briefDraft.company,
    criteria: briefDraft.criteria.map(c => ({ ...c })),
  };
  renderCandidateView();
  showView("view-candidate");
}

// ── Voice I/O ──

async function toggleRecording() {
  if (!elevenlabsConfigured) {
    setBriefStatus("Voice not configured — type your message instead");
    return;
  }
  if (isRecording) {
    stopRecording();
    return;
  }
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    mediaRecorder = new MediaRecorder(stream);
    recordedChunks = [];
    mediaRecorder.ondataavailable = (e) => {
      if (e.data && e.data.size > 0) recordedChunks.push(e.data);
    };
    mediaRecorder.onstop = async () => {
      stream.getTracks().forEach(t => t.stop());
      const blob = new Blob(recordedChunks, { type: mediaRecorder.mimeType || "audio/webm" });
      await transcribeAndSend(blob);
    };
    mediaRecorder.start();
    isRecording = true;
    const mic = document.getElementById("btn-brief-mic");
    if (mic) mic.classList.add("recording");
    setBriefStatus("Listening… click the mic again to stop");
  } catch (err) {
    setBriefStatus(`Mic access denied: ${err.message}`);
  }
}

function stopRecording() {
  if (mediaRecorder && mediaRecorder.state !== "inactive") {
    mediaRecorder.stop();
  }
  isRecording = false;
  const mic = document.getElementById("btn-brief-mic");
  if (mic) mic.classList.remove("recording");
}

async function transcribeAndSend(blob) {
  setBriefStatus("Transcribing…");
  try {
    const form = new FormData();
    form.append("audio", blob, "recording.webm");
    const resp = await fetch("/api/voice/transcribe", { method: "POST", body: form });
    const data = await resp.json();
    if (!resp.ok || data.error) {
      setBriefStatus(`Transcription failed: ${data.error || resp.status}`);
      return;
    }
    const text = (data.text || "").trim();
    if (!text) {
      setBriefStatus("Didn't catch that — try again");
      return;
    }
    const input = document.getElementById("brief-chat-input");
    if (input) {
      input.value = text;
      autoGrowTextarea(input);
    }
    await sendBriefMessage();
  } catch (err) {
    setBriefStatus(`Transcription error: ${err.message}`);
  }
}

async function speakText(text) {
  try {
    const resp = await fetch("/api/voice/speak", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text }),
    });
    if (!resp.ok) return;
    const blob = await resp.blob();
    const url = URL.createObjectURL(blob);
    const audio = new Audio(url);
    audio.play().catch(() => { /* autoplay may be blocked */ });
  } catch (_) { /* non-fatal */ }
}


// ── Ara GitHub Harvester ──

function resetAraFeedback() {
  const fb = document.getElementById("ara-feedback");
  if (fb) {
    fb.classList.add("hidden");
    fb.className = "ara-feedback hidden";
    fb.textContent = "";
  }
  const pill = document.getElementById("ara-status-pill");
  if (pill) {
    pill.textContent = "Ready";
    pill.className = "ara-pill";
  }
}

function setAraFeedback(kind, message) {
  const fb = document.getElementById("ara-feedback");
  if (!fb) return;
  fb.classList.remove("hidden");
  fb.className = `ara-feedback ara-feedback-${kind}`;
  fb.textContent = message;
}

function setAraPill(kind, text) {
  const pill = document.getElementById("ara-status-pill");
  if (!pill) return;
  pill.textContent = text;
  pill.className = `ara-pill ara-pill-${kind}`;
}

async function runAraHarvest() {
  const username = document.getElementById("ara-username").value.trim();
  const repo = document.getElementById("ara-repo").value.trim();
  const pat = document.getElementById("ara-pat").value.trim();

  if (!username || !repo) {
    setAraFeedback("error", "GitHub username and repo are required.");
    return;
  }
  if (!repo.includes("/")) {
    setAraFeedback("error", "Repo must be in 'owner/name' form, e.g. 'torvalds/linux'.");
    return;
  }

  const btn = document.getElementById("btn-ara-harvest");
  const label = document.getElementById("btn-ara-harvest-label");
  btn.disabled = true;
  label.textContent = "Harvesting…";
  setAraPill("working", "Ara running");
  setAraFeedback("info", `Ara agent is fetching ${repo} — README, commits, PRs, issues…`);

  try {
    const resp = await fetch("/api/github/harvest", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        username,
        repo,
        pat,
        criteria: brief.criteria,
      }),
    });
    const data = await resp.json();

    if (!resp.ok || data.error) {
      setAraPill("error", "Failed");
      setAraFeedback("error", data.error || `Request failed (${resp.status}).`);
      return;
    }

    const received = Array.isArray(data.artifacts) ? data.artifacts : [];
    let filled = 0;
    received.forEach((artifactText, i) => {
      if (typeof artifactText !== "string") return;
      const clean = artifactText === "NO_EVIDENCE_FOUND" ? "" : artifactText;
      if (!clean) return;
      const ta = document.getElementById(`artifact-text-${i}`);
      if (ta) {
        ta.value = clean;
        artifacts[i] = { text: clean, fileName: `github:${repo}` };
        filled++;
      }
    });

    validateCandidateForm();

    if (filled === 0) {
      setAraPill("error", "Empty");
      setAraFeedback("error", "Ara returned no usable evidence for any criterion. Try a repo where this user has commits or merged PRs.");
    } else if (filled < received.length) {
      setAraPill("ok", `${filled}/${received.length} filled`);
      setAraFeedback("ok", `Filled ${filled} of ${received.length} criteria. Missing slots had no matching evidence — paste manually if needed.`);
    } else {
      setAraPill("ok", "Complete");
      setAraFeedback("ok", `Filled all ${filled} criteria from ${repo}. Review the text below, then submit for evaluation.`);
    }
  } catch (err) {
    setAraPill("error", "Failed");
    setAraFeedback("error", `Network error: ${err.message}`);
  } finally {
    btn.disabled = false;
    label.textContent = "Harvest evidence";
  }
}


// ── Evaluation ──

async function startEvaluation() {
  showView("view-evaluating");
  renderEvalProgress(-1);

  evalResults = [];

  for (let i = 0; i < brief.criteria.length; i++) {
    renderEvalProgress(i);

    const criterion = brief.criteria[i];
    const artifact = artifacts[i];

    try {
      const resp = await fetch("/api/evaluate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          skill: criterion.skill,
          evidence_type: criterion.evidence,
          rubric: criterion.rubric,
          artifact: artifact.text
        })
      });

      const data = await resp.json();

      if (data.error) {
        evalResults.push({
          pass: false,
          evidence: "Evaluation failed.",
          gap: data.error
        });
      } else {
        evalResults.push({
          pass: !!data.pass,
          evidence: data.evidence || "Evidence was evaluated.",
          gap: data.gap || null
        });
      }
    } catch (err) {
      evalResults.push({
        pass: false,
        evidence: "Network error.",
        gap: `Could not reach the server: ${err.message}`
      });
    }

    // Small delay between calls
    if (i < brief.criteria.length - 1) {
      await sleep(600);
    }
  }

  // Show all complete
  renderEvalProgress(brief.criteria.length);
  await sleep(800);

  renderProofCard();
  showView("view-proofcard");
}

function renderEvalProgress(activeIndex) {
  const container = document.getElementById("eval-criteria-list");
  const count = brief.criteria.length;

  document.getElementById("eval-count").textContent = count;

  let html = "";
  for (let i = 0; i < count; i++) {
    const done = activeIndex > i;
    const active = activeIndex === i;

    html += `
      <div class="eval-criterion fade-in" style="animation-delay:${i * 0.1}s">
        <div class="criterion-num ${done ? 'pass' : ''}" style="${done ? '' : ''}">
          ${done ? Icons.check : (i + 1)}
        </div>
        <div class="eval-criterion-info">
          <div class="name ${done ? 'done' : ''}">${esc(brief.criteria[i].skill)}</div>
          ${active ? '<div class="eval-bar"></div>' : done ? '<div class="status done">Complete</div>' : '<div class="status">Pending</div>'}
        </div>
      </div>
    `;
  }
  container.innerHTML = html;
}

function initEvaluating() {
  // No interactivity needed — driven by startEvaluation
}


// ── ProofCard ──

function renderProofCard() {
  const passCount = evalResults.filter(r => r.pass).length;
  const total = evalResults.length;
  const allPassed = passCount === total;

  document.getElementById("pc-role").textContent = brief.role;
  document.getElementById("pc-company").textContent = brief.company;

  const scoreEl = document.getElementById("pc-score");
  scoreEl.className = `proofcard-score ${allPassed ? "all-pass" : "has-fail"}`;
  scoreEl.innerHTML = `<span>${passCount}/${total} criteria passed</span>`;

  const container = document.getElementById("pc-verdicts");
  container.innerHTML = "";

  evalResults.forEach((r, i) => {
    const criterion = brief.criteria[i];
    const div = document.createElement("div");
    div.className = `verdict ${r.pass ? "verdict-pass" : "verdict-fail"} fade-in`;
    div.style.animationDelay = `${0.15 + i * 0.1}s`;

    div.innerHTML = `
      <div class="verdict-top">
        <div class="verdict-skill">
          <div class="criterion-num ${r.pass ? 'pass' : 'fail'}">${r.pass ? Icons.check : Icons.x}</div>
          <span>${esc(criterion.skill)}</span>
        </div>
        <span class="verdict-badge ${r.pass ? 'badge-pass' : 'badge-fail'}">${r.pass ? 'Pass' : 'Fail'}</span>
      </div>
      <div class="verdict-body">
        <div class="section-label" style="margin-bottom:4px">Evidence</div>
        <p class="verdict-evidence ${r.pass ? 'pass-evidence' : 'fail-evidence'}">"${esc(r.evidence)}"</p>
        ${!r.pass && r.gap ? `
          <div class="section-label" style="margin-bottom:4px">Gap</div>
          <p class="verdict-gap">${esc(r.gap)}</p>
        ` : ''}
      </div>
    `;

    container.appendChild(div);
  });
}

function initProofCard() {
  document.getElementById("btn-back-proofcard").addEventListener("click", () => showView("view-landing"));
}


// ── Helpers ──

function esc(str) {
  const div = document.createElement("div");
  div.textContent = str;
  return div.innerHTML;
}

function sleep(ms) {
  return new Promise(resolve => setTimeout(resolve, ms));
}


// ── Init ──

document.addEventListener("DOMContentLoaded", () => {
  initLanding();
  initEmployer();
  initCandidate();
  initEvaluating();
  initProofCard();
  initBriefChat();
  showView("view-landing");

  // Detect backend feature flags
  fetch("/api/health")
    .then(r => r.json())
    .then(h => {
      araConfigured = !!h.ara_configured;
      araBriefConfigured = !!h.ara_brief_configured;
      elevenlabsConfigured = !!h.elevenlabs_configured;
      const panel = document.getElementById("ara-panel");
      if (panel && currentView === "view-candidate") {
        panel.classList.toggle("hidden", !araConfigured);
      }
      updateBriefBadges();
    })
    .catch(() => {
      araConfigured = false;
      araBriefConfigured = false;
      elevenlabsConfigured = false;
      updateBriefBadges();
    });
});
