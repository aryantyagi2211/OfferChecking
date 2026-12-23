const offerText = document.getElementById("offerText");
const homeView = document.getElementById("homeView");
const reportView = document.getElementById("reportView");
const profileView = document.getElementById("profileView");
const historyView = document.getElementById("historyView");
const savedView = document.getElementById("savedView");
const investigatingView = document.getElementById("investigatingView");
const resultView = document.getElementById("resultView");
const homeTab = document.getElementById("homeTab");
const reportTab = document.getElementById("reportTab");
const profileTab = document.getElementById("profileTab");
const historyTab = document.getElementById("historyTab");
const savedTab = document.getElementById("savedTab");
const modalBackdrop = document.getElementById("modalBackdrop");
const howModalBackdrop = document.getElementById("howModalBackdrop");
const saveLoginBackdrop = document.getElementById("saveLoginBackdrop");
const howButton = document.getElementById("howButton");
const sourcesDrawer = document.getElementById("sourcesDrawer");
const overlay = document.getElementById("overlay");
let selectedLanguage = "simple_english";
let currentReport = null;
let currentReportId = null;
let currentProfile = null;
let activeDemoPreset = "fee";
let attachedFile = null;
let attachmentPreviewUrl = null;
let analysisRunning = false;
let reportAvailable = false;
let gmailReturnMessage = "";
let currentGmailMessageId = null;
let currentAuthUser = null;
let googleLoginConfigured = false;
let authStateReady = false;
let authReturnMessage = "";
let savePromptReturnFocus = null;
const PROFILE_STORAGE_KEY = "offercheck-profile-v1";
const REPORTS_STORAGE_KEY = "offercheck-reports-v1";
const EXTENSION_PENDING_REPORT_KEY = "offercheck-extension-pending-report-v1";
const OFFER_CHECK_EXTENSION_ID = "mkpacickekcohnkpkjhdihneeaccifpj";
const EXTENSION_IMPORT_HASH = "#offercheck-import";
const PROFILE_ENTRY_CONFIG = {
  education: {
    containerId: "profileEducationEntries",
    fields: [
      { key: "degree", label: "Degree / course", maxLength: 120, placeholder: "e.g. BSc Computer Science" },
      { key: "institution", label: "Institution", maxLength: 160, placeholder: "College or university" },
      { key: "field", label: "Field of study", maxLength: 120, placeholder: "e.g. Software Engineering" },
      { key: "graduation_year", label: "Graduation year", maxLength: 20, placeholder: "e.g. 2027" }
    ]
  },
  experience: {
    containerId: "profileExperienceEntries",
    fields: [
      { key: "title", label: "Role", maxLength: 120, placeholder: "e.g. Data Analyst Intern" },
      { key: "company", label: "Company", maxLength: 160, placeholder: "Company name" },
      { key: "duration", label: "Duration", maxLength: 80, placeholder: "e.g. Jun-Aug 2025" },
      { key: "description", label: "What you did", maxLength: 1000, multiline: true, placeholder: "A few relevant responsibilities or outcomes" }
    ]
  },
  projects: {
    containerId: "profileProjectEntries",
    fields: [
      { key: "name", label: "Project name", maxLength: 120, placeholder: "Project title" },
      { key: "description", label: "What you built", maxLength: 1000, multiline: true, placeholder: "A short project description" },
      { key: "url", label: "Project link", maxLength: 500, placeholder: "https://..." }
    ]
  }
};
const PROFILE_SECTION_CONFIG = {
  identity: {
    displayId: "profileIdentityDisplay",
    editorId: "profileIdentityEditor",
    cardId: "profileIdentityCard",
    statusId: "profileIdentityStatus",
    saveButtonId: "saveProfileIdentityButton"
  },
  details: {
    displayId: "profileDetailsDisplay",
    editorId: "profileDetailsEditor",
    cardId: "profileDetailsCard",
    statusId: "profileDetailsStatus",
    saveButtonId: "saveProfileDetailsButton"
  }
};
let profileSaving = false;

const gmailErrorMessages = {
  not_configured: "Gmail isn't configured yet. Add GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET to your local .env.",
  session_secret_missing: "Session signing is not configured. Restart OfferCheck to generate SESSION_SECRET.",
  state_invalid: "Google sign-in expired or could not be verified. Please try connecting again.",
  cancelled: "Google sign-in was cancelled.",
  authorization_failed: "Google did not return an authorization code. Please try again.",
  token_exchange_failed: "Could not finish Google sign-in. Check the OAuth client and redirect URI settings.",
  userinfo_failed: "Google could not verify this account. Please try again.",
  account_mismatch: "Connect Gmail with the same Google account that is signed in to OfferCheck.",
};
const gmailErrorCode = new URLSearchParams(window.location.search).get("gmail_error");
if (gmailErrorCode) {
  gmailReturnMessage = gmailErrorMessages[gmailErrorCode] || "Gmail could not connect. Please try again.";
  authReturnMessage = gmailReturnMessage;
  window.history.replaceState({}, "", window.location.pathname);
}

function localStorageKey(key) {
  return currentAuthUser ? `${key}:${encodeURIComponent(currentAuthUser.id)}` : key;
}

function sendOfferCheckExtensionMessage(message) {
  return new Promise((resolve, reject) => {
    const runtime = window.chrome && window.chrome.runtime;
    if (!runtime || typeof runtime.sendMessage !== "function") {
      reject(new Error("OfferCheck extension messaging is unavailable."));
      return;
    }

    runtime.sendMessage(OFFER_CHECK_EXTENSION_ID, message, response => {
      const error = runtime.lastError;
      if (error) {
        reject(new Error(error.message));
      } else if (response && response.error) {
        reject(new Error(response.error));
      } else {
        resolve(response || {});
      }
    });
  });
}

async function importExtensionReportHandoff() {
  if (window.location.hash !== EXTENSION_IMPORT_HASH) return false;
  window.history.replaceState(
    {},
    "",
    `${window.location.pathname}${window.location.search}`
  );

  try {
    const response = await sendOfferCheckExtensionMessage({
      type: "offercheck.getPendingReport"
    });
    const pending = response.pendingReport;
    if (
      !pending
      || typeof pending.id !== "string"
      || !pending.id
      || !pending.report
      || typeof pending.report !== "object"
      || !pending.report.verdict_level
    ) {
      throw new Error("The extension did not provide a complete report.");
    }

    const createdAt = pending.created_at || pending.report.created_at || new Date().toISOString();
    const report = {
      ...pending.report,
      report_id: pending.id,
      created_at: createdAt
    };
    localStorage.setItem(EXTENSION_PENDING_REPORT_KEY, JSON.stringify({
      id: pending.id,
      report,
      saved: true,
      created_at: createdAt,
      timestamp: pending.timestamp || new Date().toISOString()
    }));
    authReturnMessage = "Extension report received. Sign in to save it to History and Saved.";
    return true;
  } catch (error) {
    authReturnMessage = "Could not import the extension report. Keep the extension installed and retry Save.";
    console.warn("Could not import the pending extension report.", error);
    return false;
  }
}

function readPendingExtensionReport() {
  try {
    const pending = JSON.parse(localStorage.getItem(EXTENSION_PENDING_REPORT_KEY) || "null");
    return pending && typeof pending.id === "string" && pending.report
      ? pending
      : null;
  } catch (error) {
    console.warn("Could not read the pending extension report.", error);
    return null;
  }
}

async function savePendingExtensionReportIfAuthenticated() {
  const pending = readPendingExtensionReport();
  if (!pending) return;

  if (!currentAuthUser) {
    document.getElementById("authStatus").textContent =
      "Sign in to save the extension report to History and Saved.";
    document.getElementById("authStatus").classList.remove("hidden");
    openSaveLoginPrompt();
    return;
  }

  const authStatus = document.getElementById("authStatus");
  authStatus.textContent = "Adding the extension report to your account…";
  authStatus.classList.remove("hidden");
  try {
    const response = await fetch(`/api/reports/${encodeURIComponent(pending.id)}/save`, {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        saved: true,
        report: pending.report,
        created_at: pending.created_at
      })
    });
    if (!response.ok) {
      throw new Error(`Saving the imported report returned HTTP ${response.status}.`);
    }
    const result = await response.json();
    if (result.saved !== true || result.stored !== true) {
      throw new Error("Account report storage is unavailable.");
    }

    const record = {
      id: pending.id,
      report: pending.report,
      saved: true,
      created_at: pending.created_at
    };
    writeLocalReports([
      record,
      ...readLocalReports().filter(item => item.id !== pending.id)
    ]);
    localStorage.removeItem(EXTENSION_PENDING_REPORT_KEY);
    try {
      await sendOfferCheckExtensionMessage({
        type: "offercheck.clearPendingReport",
        reportId: pending.id
      });
    } catch (error) {
      console.warn("The report was saved, but extension handoff cleanup failed.", error);
    }
    await Promise.all([loadReportLists(false), loadReportLists(true)]);
    authStatus.textContent = "Saved to OfferCheck. You can find the report in History and Saved.";
    authStatus.classList.remove("hidden");
  } catch (error) {
    authStatus.textContent = "Could not save the extension report. Check account storage and try again.";
    authStatus.classList.remove("hidden");
    console.warn("Could not save the imported extension report.", error);
  }
}

function updateAuthUi(data = {}) {
  authStateReady = true;
  currentAuthUser = data.authenticated && data.user && typeof data.user.id === "string"
    ? data.user
    : null;
  googleLoginConfigured = data.configured === true;
  const loginButton = document.getElementById("googleLoginButton");
  const userBadge = document.getElementById("authUserBadge");
  const avatar = document.getElementById("authUserAvatar");
  const picture = document.getElementById("authUserPicture");
  const initials = document.getElementById("authUserInitials");
  const authStatus = document.getElementById("authStatus");
  loginButton.classList.toggle("hidden", Boolean(currentAuthUser));
  loginButton.disabled = !googleLoginConfigured;
  loginButton.title = googleLoginConfigured
    ? ""
    : "Google sign-in is unavailable until OAuth is configured.";
  document.querySelectorAll(".google-prompt-button").forEach(button => {
    button.disabled = !googleLoginConfigured;
  });
  const saveLoginButton = document.getElementById("confirmSaveLoginPrompt");
  const saveLoginUnavailable = document.getElementById("saveLoginUnavailable");
  saveLoginButton.disabled = !googleLoginConfigured;
  saveLoginUnavailable.classList.toggle("hidden", googleLoginConfigured);
  userBadge.classList.toggle("hidden", !currentAuthUser);
  if (currentAuthUser) {
    const accountLabel = currentAuthUser.name || currentAuthUser.email || "Signed in";
    initials.textContent = accountLabel.trim().charAt(0).toUpperCase();
    avatar.setAttribute("aria-label", accountLabel);
    try {
      const pictureUrl = new URL(currentAuthUser.picture || "");
      if (pictureUrl.protocol === "https:") {
        picture.src = pictureUrl.href;
        initials.classList.add("hidden");
        picture.classList.remove("hidden");
      } else {
        picture.removeAttribute("src");
        picture.classList.add("hidden");
        initials.classList.remove("hidden");
      }
    } catch {
      picture.removeAttribute("src");
      picture.classList.add("hidden");
      initials.classList.remove("hidden");
    }
  }
  const profileGooglePrompt = document.getElementById("profileGooglePrompt");
  if (profileGooglePrompt) {
    profileGooglePrompt.classList.toggle("hidden", Boolean(currentAuthUser));
  }
  document.getElementById("savedGooglePrompt").classList.toggle("hidden", Boolean(currentAuthUser));
  authStatus.textContent = authReturnMessage;
  authStatus.classList.toggle("hidden", !authReturnMessage);
  authReturnMessage = "";
}

async function refreshAuthState() {
  try {
    const response = await fetch("/api/auth/me");
    if (!response.ok) throw new Error(`Sign-in status returned HTTP ${response.status}`);
    updateAuthUi(await response.json());
  } catch (error) {
    updateAuthUi();
    const authStatus = document.getElementById("authStatus");
    authStatus.textContent = "Could not check Google sign-in status. Refresh the page to retry.";
    authStatus.classList.remove("hidden");
    console.warn("Could not check Google sign-in status.", error);
  }
}

function loginWithGoogle() {
  window.location.assign("/auth/google/start?mode=login");
}

function openSaveLoginPrompt() {
  savePromptReturnFocus = document.activeElement;
  saveLoginBackdrop.classList.remove("hidden");
  document.getElementById("confirmSaveLoginPrompt").focus();
}

function closeSaveLoginPrompt() {
  if (saveLoginBackdrop.classList.contains("hidden")) return;
  saveLoginBackdrop.classList.add("hidden");
  if (savePromptReturnFocus instanceof HTMLElement && savePromptReturnFocus.isConnected) {
    savePromptReturnFocus.focus();
  }
}

async function signOutGoogle() {
  const button = document.getElementById("signOutButton");
  const authStatus = document.getElementById("authStatus");
  button.disabled = true;
  try {
    const response = await fetch("/api/auth/logout", { method: "POST" });
    if (!response.ok) throw new Error(`Sign out returned HTTP ${response.status}`);
    authReturnMessage = "";
    await refreshAuthState();
    await loadProfile();
    await loadReportLists(savedTab.classList.contains("active"));
    await refreshGmailButtonLabel();
    if (!modalBackdrop.classList.contains("hidden")) await refreshGmailStatus();
  } catch (error) {
    authStatus.textContent = error.message || "Could not sign out. Please try again.";
    authStatus.classList.remove("hidden");
    console.warn("Could not sign out from Google.", error);
  } finally {
    button.disabled = false;
  }
}

const presets = {
  fee: {
    text: offerText.value,
    company: "Infosys",
    recruiter: "Rohit",
    role: "Remote AI Internship",
    url: "https://www.infosys.com",
    domain: "infosys.com"
  },
  whatsapp: {
    text: "A recruiter on WhatsApp says Infosys is hiring for Data Entry. Pay Rs 2,499 registration fee by UPI today to start. No interview. Contact HR on Telegram.",
    company: "Infosys",
    recruiter: "",
    role: "Data Entry",
    url: "https://www.infosys.com",
    domain: "infosys.com"
  },
  no_fee: {
    text: "Infosys invited me to interview for the Product Analyst role listed on its careers page. No fee is required.",
    company: "Infosys",
    recruiter: "",
    role: "Product Analyst",
    url: "https://www.infosys.com",
    domain: "infosys.com"
  }
};

function setActiveView(view) {
  const validViews = ["home", "report", "profile", "history", "saved"];
  const activeView = validViews.includes(view) && (view !== "report" || reportAvailable)
    ? view
    : "home";
  for (const [name, element] of Object.entries({
    home: homeView,
    report: reportView,
    profile: profileView,
    history: historyView,
    saved: savedView
  })) {
    element.classList.toggle("hidden", activeView !== name);
  }
  document.querySelectorAll(".page-tab[data-view]").forEach(tab => {
    const active = tab.dataset.view === activeView;
    tab.classList.toggle("active", active);
    tab.setAttribute("aria-current", active ? "page" : "false");
  });
  reportTab.disabled = !reportAvailable;
}

function escapeHtml(value) {
  const element = document.createElement("span");
  element.textContent = value;
  return element.innerHTML;
}

function sourceLabel(source) {
  const type = sourceTypeName(source.source_type);
  return `${source.domain || "Source"} · ${type}`;
}

function sourceTypeName(sourceType) {
  return ({
    official: "Official domain",
    job_board: "Job board",
    news: "External news",
    forum: "External forum",
    unknown: "Other"
  })[sourceType] || "Other";
}

function highlightOffer(text, claims) {
  let html = escapeHtml(text);
  [...(Array.isArray(claims) ? claims : [])]
    .filter(claim => claim.highlight)
    .sort((a, b) => b.highlight.length - a.highlight.length)
    .forEach(claim => {
      const escaped = claim.highlight.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
      const state = claim.basis === "offer_text" ? "offer-signal" : claim.status.toLowerCase();
      html = html.replace(new RegExp(`(${escaped})`, "i"), `<mark class="highlight ${state}">$1</mark>`);
    });
  return html;
}

function normalizeVerdictLevel(level) {
  const normalized = String(level || "")
    .trim()
    .toUpperCase()
    .replace(/[^A-Z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "");
  if (normalized === "HIGH_RISK") return "HIGH_RISK";
  if ([
    "NO_RED_FLAGS_FOUND",
    "EVIDENCE_FOUND",
    "EVIDENCE_FOUND_NOT_A_GUARANTEE",
    "NO_RED_FLAGS_FOUND_NOT_A_GUARANTEE",
    "VERIFIED"
  ].includes(normalized)) {
    return "NO_RED_FLAGS_FOUND";
  }
  return "UNVERIFIED";
}

function verdictPresentation(level) {
  const normalized = normalizeVerdictLevel(level);
  if (normalized === "HIGH_RISK") {
    return { level: normalized, label: "High Risk", className: "high-risk" };
  }
  if (normalized === "NO_RED_FLAGS_FOUND") {
    return { level: normalized, label: "Verified", className: "no-red-flags" };
  }
  return { level: normalized, label: "Ask to Confirm", className: "unverified" };
}

function verdictName(level) {
  return verdictPresentation(level).label;
}

function renderVerdict(report) {
  const card = document.getElementById("verdictCard");
  const sourceCount = Array.isArray(report.sources) ? report.sources.length : 0;
  const verdict = verdictPresentation(report.verdict_level);
  const stateClass = verdict.className;
  const redFlags = Array.isArray(report.red_flags) ? report.red_flags : [];
  card.className = `verdict-card lg:col-span-8 ${stateClass}`;
  card.innerHTML = `
    <div>
      <div class="verdict-meta">
        <span class="badge ${stateClass}">${verdict.label}</span>
        <span class="source-count">${sourceCount} source${sourceCount === 1 ? "" : "s"}</span>
      </div>
      <h2>${escapeHtml(report.headline)}</h2>
      <p>${escapeHtml(report.summary)}</p>
      ${redFlags.length ? `
        <div class="red-flag-summary">
          <strong>Signals found</strong>
          <ul>${redFlags.map(flag => `<li>${escapeHtml(flag)}</li>`).join("")}</ul>
        </div>
      ` : ""}
      ${verdict.level === "NO_RED_FLAGS_FOUND"
        ? '<span class="not-guarantee">Verified is not a guarantee; confirm the recruiter.</span>'
        : ""}
    </div>
    <div class="verdict-actions">
      <button class="primary-button" id="doNowButton">Do this now</button>
      <button class="secondary-button" id="shareButton">Share result</button>
    </div>
  `;
  document.getElementById("doNowButton").addEventListener("click", () => {
    document.querySelector(".action-grid").scrollIntoView({ behavior: "smooth" });
  });
  document.getElementById("shareButton").addEventListener("click", shareResult);
}

function renderRelevance(report) {
  const card = document.getElementById("relevanceCard");
  const hasScore = Number.isInteger(report.relevance_score);
  const numericScore = hasScore ? Math.max(0, Math.min(100, report.relevance_score)) : 0;
  const score = hasScore ? `${report.relevance_score} / 100` : "Not scored";
  const barColor = numericScore >= 70 ? "bg-verified" : numericScore >= 40 ? "bg-confirm" : "bg-risk";
  const verdict = report.relevance_verdict === "PROFILE_NOT_SET"
    ? "Profile needed"
    : report.relevance_verdict === "STRONG_MATCH"
      ? "Strong match"
      : report.relevance_verdict === "POTENTIAL_MATCH"
        ? "Potential match"
        : "Low match";
  const legacyMatches = [
    ...(report.matched_roles || []),
    ...(report.skill_matches || []).map(skill => `Skill: ${skill}`)
  ];
  const matches = Array.isArray(report.match_bullets)
    ? report.match_bullets
    : legacyMatches;
  const mismatches = Array.isArray(report.mismatch_bullets)
    ? report.mismatch_bullets
    : (report.gaps_or_flags || []);
  const contextOverlap = Number.isInteger(report.profile_context_match)
    ? `<div class="profile-context-match"><span>Background overlap</span><strong>${report.profile_context_match}%</strong></div>`
    : "";
  card.innerHTML = `
    <div class="relevance-heading">
      <div class="flex items-center justify-between gap-2">
        <span class="eyebrow">PROFILE FIT</span>
        <span class="relevance-verdict">${escapeHtml(verdict)}</span>
      </div>
      <span class="relevance-score">${escapeHtml(score)}</span>
      <div class="relevance-bar" role="progressbar" aria-valuenow="${numericScore}" aria-valuemin="0" aria-valuemax="100" aria-label="Profile fit score ${escapeHtml(score)}">
        <div class="relevance-bar-fill ${barColor}" style="width: ${hasScore ? Math.max(numericScore, 2) : 0}%"></div>
      </div>
    </div>
    <p>${escapeHtml(report.relevance_summary || "Set up your profile to assess this offer.")}</p>
    ${contextOverlap}
    ${matches.length || mismatches.length ? `
      <div class="relevance-chips">
        ${matches.slice(0, 3).map(item => `<span class="relevance-chip-match">${escapeHtml(item)}</span>`).join("")}
        ${mismatches.slice(0, 3).map(item => `<span class="relevance-chip-gap">${escapeHtml(item)}</span>`).join("")}
      </div>
    ` : ""}
  `;
}

function renderClaims(report) {
  const ledger = document.getElementById("claimLedger");
  ledger.innerHTML = (Array.isArray(report.claims) ? report.claims : []).map(claim => {
    const statusClass = claim.status.toLowerCase();
    const displayClass = claim.basis === "offer_text" ? "offer-text" : statusClass;
    const label = claim.basis === "offer_text" && claim.status === "SUPPORTED" ? "From offer text"
      : claim.status === "SUPPORTED" ? "Confirmed"
      : claim.status === "CONTRADICTED" ? "Contradicted"
        : "Could not confirm";
    const sourceIds = [...new Set(Array.isArray(claim.evidence_ids) ? claim.evidence_ids : [])];
    const sources = sourceIds
      .map(id => report.sources.find(source => source.id === id))
      .filter(Boolean);
    const sourceMarkup = sources.length
      ? sources.map(source => `<a class="source-chip" href="${escapeHtml(source.url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(sourceLabel(source))}</a>`).join(" ")
      : claim.basis === "offer_text"
        ? '<span class="offer-text-basis">Based on offer text</span>'
        : '<span class="no-source">No matching source returned</span>';
    return `
      <div class="claim-row">
        <div class="claim-row-head">
          <strong>${escapeHtml(claim.text)}</strong>
          <span class="claim-label ${displayClass}">${label}</span>
        </div>
        <p>${escapeHtml(claim.reason)}</p>
        <div class="claim-sources">${sourceMarkup}</div>
      </div>
    `;
  }).join("");

}

function renderActions(report) {
  document.getElementById("doNowList").innerHTML = (report.do_this || [])
    .map(step => `<li>${escapeHtml(step)}</li>`).join("");
  document.getElementById("cantVerifyList").innerHTML = report.cant_verify
    .map(item => `<li>${escapeHtml(item)}</li>`).join("");
  document.getElementById("askList").innerHTML = report.ask_them
    .map(question => `
      <div class="ask-item">
        <span>${escapeHtml(question)}</span>
        <button class="copy-button" data-copy="${escapeHtml(question)}">Copy</button>
      </div>
    `).join("");
  document.querySelectorAll("[data-copy]").forEach(button => {
    button.addEventListener("click", async () => {
      await navigator.clipboard.writeText(button.dataset.copy);
      button.textContent = "Copied";
    });
  });
}

async function showReport(file = attachedFile) {
  if (analysisRunning) return;
  const errorNote = document.getElementById("errorNote");
  errorNote.classList.add("hidden");
  document.getElementById("captureStatus").classList.add("hidden");
  currentReport = null;
  reportAvailable = true;
  resultView.classList.add("hidden");
  document.getElementById("notOfferView").classList.add("hidden");
  document.getElementById("reportHeading").textContent = "Your report";
  document.getElementById("toggleSaveCurrentReport").classList.add("hidden");
  setActiveView("report");
  setAnalysisRunning(true);
  try {
    const text = offerText.value.trim();
    if (file) showFileAttachment(file, "extracting");
    investigatingView.classList.remove("hidden");
    document.getElementById("investigationOffer").textContent =
      text || (file ? "Text will be extracted from the attachment." : "");
    renderProgress();
    const body = new FormData();
    body.append("text", text);
    body.append("language", selectedLanguage);
    body.append("profile_json", JSON.stringify(currentProfile || {}));
    if (currentGmailMessageId) body.append("gmail_message_id", currentGmailMessageId);
    for (const [field, id] of Object.entries({
      company: "companyInput",
      recruiter: "recruiterInput",
      role: "roleInput",
      url: "urlInput",
      domain: "domainInput"
    })) {
      const value = document.getElementById(id).value.trim();
      if (value) body.append(field, value);
    }
    if (file) body.append("file", file);
    const response = await fetch("/analyze", { method: "POST", body });
    if (!response.ok) throw new Error("Could not start analysis");
    const job = await response.json();
    connectLiveSteps(job.job_id);
  } catch (error) {
    errorNote.textContent = "We could not load the report. Check the connection and try again.";
    errorNote.classList.remove("hidden");
    setAnalysisRunning(false);
    if (file) updateFileAttachmentStatus("Upload failed · try again");
    investigatingView.classList.add("hidden");
    reportAvailable = false;
    setActiveView("home");
  }
}

function setAnalysisRunning(running) {
  analysisRunning = running;
  document.getElementById("checkButton").disabled = running;
  document.getElementById("checkButton").textContent = running ? "Checking..." : "Check offer";
  document.getElementById("removeAttachment").disabled = running;
}

function showCaptureStatus(message, kind = "info") {
  const status = document.getElementById("captureStatus");
  status.textContent = message;
  status.className = `capture-status ${kind}`;
}

function stopCaptureTracks(stream) {
  if (stream) stream.getTracks().forEach(track => track.stop());
}

async function captureDisplayFrame(stream) {
  const video = document.createElement("video");
  video.muted = true;
  video.playsInline = true;
  video.autoplay = true;
  const videoTrack = stream.getVideoTracks()[0];
  if (!videoTrack) throw new Error("The selected share has no video track.");

  try {
    await new Promise((resolve, reject) => {
      let timeoutId;
      const cleanup = () => {
        clearTimeout(timeoutId);
        video.removeEventListener("loadeddata", onLoaded);
        video.removeEventListener("error", onError);
        videoTrack.removeEventListener("ended", onEnded);
      };
      const onLoaded = () => {
        cleanup();
        resolve();
      };
      const onError = () => {
        cleanup();
        reject(new Error("The selected screen could not be read."));
      };
      const onEnded = () => {
        cleanup();
        reject(new DOMException("Screen sharing ended before a frame was captured.", "AbortError"));
      };

      video.addEventListener("loadeddata", onLoaded);
      video.addEventListener("error", onError);
      videoTrack.addEventListener("ended", onEnded);
      timeoutId = setTimeout(() => {
        cleanup();
        reject(new Error("Timed out waiting for a screen frame."));
      }, 10000);
      video.srcObject = stream;
    });
    await video.play();
    await new Promise(resolve => requestAnimationFrame(resolve));
    const width = video.videoWidth;
    const height = video.videoHeight;
    if (!width || !height) throw new Error("The selected share did not provide a video frame.");

    const scale = Math.min(1, 1280 / Math.max(width, height));
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(width * scale);
    canvas.height = Math.round(height * scale);
    const context = canvas.getContext("2d");
    if (!context) throw new Error("Could not prepare the screenshot.");
    context.drawImage(video, 0, 0, canvas.width, canvas.height);
    stopCaptureTracks(stream);
    window.focus();

    const blob = await new Promise((resolve, reject) => {
      canvas.toBlob(
        image => image ? resolve(image) : reject(new Error("Could not encode the screenshot.")),
        "image/jpeg",
        0.8
      );
    });
    return new File([blob], "shared-tab.jpg", { type: "image/jpeg" });
  } finally {
    video.pause();
    video.srcObject = null;
  }
}

async function captureScreen() {
  const mediaDevices = navigator.mediaDevices;
  if (!mediaDevices || typeof mediaDevices.getDisplayMedia !== "function") {
    showCaptureStatus("Screen capture is unavailable here. Paste or upload a screenshot instead.", "error");
    return;
  }

  let stream = null;
  try {
    showCaptureStatus("Choose a tab, window, or screen to capture…");
    stream = await mediaDevices.getDisplayMedia({
      video: { displaySurface: "monitor" },
      surfaceSwitching: "exclude",
    });
    const file = await captureDisplayFrame(stream);
    if (file.size > 10 * 1024 * 1024) {
      showCaptureStatus("Captured screenshot exceeds the 10 MB limit. Nothing was uploaded.", "error");
      return;
    }
    processFile(file);
    if (attachedFile === file) {
      showCaptureStatus(
        "Screenshot captured — if your browser switched tabs, return to OfferCheck to review.",
        "success"
      );
    }
  } catch (error) {
    stopCaptureTracks(stream);
    if (error.name === "NotSupportedError") {
      showCaptureStatus("Screen capture is unavailable here. Paste or upload a screenshot instead.", "error");
      return;
    }
    if (["NotAllowedError", "AbortError", "NotFoundError", "SecurityError"].includes(error.name)) {
      showCaptureStatus("Screen capture was canceled or blocked. Nothing was uploaded.");
      return;
    }
    console.error("Screen capture failed", error);
    showCaptureStatus("Could not capture the screen. Paste or upload a screenshot instead.", "error");
  }
}

function showFileAttachment(file, statusText) {
  const sameFile = attachedFile === file;
  if (!sameFile) {
    clearFileAttachment();
    attachedFile = file;
  }

  const attachment = document.getElementById("fileAttachment");
  const icon = document.getElementById("fileAttachmentIcon");
  const image = document.getElementById("fileAttachmentImage");
  document.getElementById("fileAttachmentName").textContent = file.name || "Attached file";
  document.getElementById("fileAttachmentDetails").textContent = formatFileSize(file.size);
  updateFileAttachmentStatus(statusText);

  if (file.type.startsWith("image/")) {
    if (!sameFile) {
      attachmentPreviewUrl = URL.createObjectURL(file);
      image.src = attachmentPreviewUrl;
    }
    icon.classList.add("hidden");
    image.classList.remove("hidden");
  } else {
    if (attachmentPreviewUrl) URL.revokeObjectURL(attachmentPreviewUrl);
    attachmentPreviewUrl = null;
    image.removeAttribute("src");
    image.classList.add("hidden");
    icon.classList.remove("hidden");
  }
  attachment.classList.remove("hidden");
}

function updateFileAttachmentStatus(statusText) {
  const attachment = document.getElementById("fileAttachment");
  const status = document.getElementById("fileAttachmentStatus");
  const skeleton = document.getElementById("fileAttachmentSkeleton");
  const isExtracting = statusText === "extracting";

  status.textContent = isExtracting ? "" : statusText;
  status.className = "file-attachment-status";
  if (/^Text extracted/i.test(statusText)) status.classList.add("success");
  if (/^(No offer|Could not finish|Upload failed)/i.test(statusText)) status.classList.add("error");
  skeleton.classList.toggle("hidden", !isExtracting);
  attachment.setAttribute("aria-label", isExtracting ? "Reading attached file" : statusText);
}

function formatFileSize(size) {
  return size < 1024 * 1024
    ? `${Math.max(1, Math.round(size / 1024))} KB`
    : `${(size / (1024 * 1024)).toFixed(1)} MB`;
}

function clearFileAttachment() {
  attachedFile = null;
  if (attachmentPreviewUrl) URL.revokeObjectURL(attachmentPreviewUrl);
  attachmentPreviewUrl = null;
  const attachment = document.getElementById("fileAttachment");
  const icon = document.getElementById("fileAttachmentIcon");
  const image = document.getElementById("fileAttachmentImage");
  image.removeAttribute("src");
  image.classList.add("hidden");
  icon.classList.remove("hidden");
  attachment.classList.add("hidden");
  document.getElementById("fileAttachmentName").textContent = "";
  document.getElementById("fileAttachmentDetails").textContent = "";
  updateFileAttachmentStatus("");
}

function renderProgress() {
  const steps = [
    ["reading", "Reading the offer", "Waiting", "running"],
    ["offer_filter", "Checking whether this is a job or work offer", "Waiting", "waiting"],
    ["writing", "Writing your result", "Waiting", "waiting"]
  ];
  document.getElementById("progressSteps").innerHTML = steps.map(([id, label, detail, status]) => `
    <div class="progress-step" data-step="${id}" data-status="${status}">
      <span class="step-icon ${status}">${status === "done" ? "✓" : ""}</span>
      <div><strong>${label}</strong><small class="step-detail">${detail}</small></div>
    </div>
  `).join("");
  document.getElementById("progressFill").style.width = "5%";
}

function connectLiveSteps(jobId) {
  if (!jobId || !window.EventSource) {
    setAnalysisRunning(false);
    document.getElementById("errorNote").textContent = "Live updates are not available in this browser.";
    document.getElementById("errorNote").classList.remove("hidden");
    investigatingView.classList.add("hidden");
    reportAvailable = Boolean(currentReport);
    setActiveView("home");
    return;
  }
  const stream = new EventSource(`/stream/${encodeURIComponent(jobId)}`);
  let reconnectTimer = null;
  let finished = false;
  const clearReconnectTimer = () => {
    if (reconnectTimer) clearTimeout(reconnectTimer);
    reconnectTimer = null;
  };
  const failStream = message => {
    if (finished) return;
    finished = true;
    clearReconnectTimer();
    stream.close();
    setAnalysisRunning(false);
    if (showCachedDemoFallback(message)) return;
    if (attachedFile) {
      updateFileAttachmentStatus(message.includes("No job, internship, or freelance offer")
        ? "No offer detected"
        : "Could not finish · try again");
    }
    const errorNote = document.getElementById("errorNote");
    errorNote.textContent = message;
    errorNote.classList.remove("hidden");
    investigatingView.classList.add("hidden");
    reportAvailable = Boolean(currentReport);
    setActiveView("home");
  };
  const malformedMessage = () => failStream(
    "The live analysis response was incomplete. Your offer is still here—please try again."
  );
  stream.addEventListener("open", clearReconnectTimer);
  stream.addEventListener("message", event => {
    clearReconnectTimer();
    let message;
    try {
      message = JSON.parse(event.data);
      if (!message || typeof message !== "object" || Array.isArray(message)) {
        return malformedMessage();
      }
      if (message.type === "error") {
        if (typeof message.message !== "string" || !message.message) {
          return malformedMessage();
        }
        return failStream(message.message);
      }
      if (!["step", "report", "not_offer"].includes(message.type)) return malformedMessage();
      if (message.type === "not_offer" && (
        message.title !== "Not an offer letter"
        || typeof message.message !== "string"
        || !message.message.trim()
      )) {
        return malformedMessage();
      }
      if (message.type === "step" && (
        typeof message.id !== "string"
        || !/^[a-z][a-z0-9_]{0,40}$/.test(message.id)
        || typeof message.label !== "string"
        || !["waiting", "running", "done", "error"].includes(message.status)
        || (message.query !== undefined && typeof message.query !== "string")
      )) {
        return malformedMessage();
      }
      if (message.type === "report" && (
        typeof message.headline !== "string"
        || typeof message.summary !== "string"
        || !["HIGH_RISK", "UNVERIFIED", "NO_RED_FLAGS_FOUND"].includes(message.verdict_level)
        || !Array.isArray(message.claims)
        || !Array.isArray(message.sources)
        || !Array.isArray(message.cant_verify)
        || !Array.isArray(message.do_this)
        || !Array.isArray(message.ask_them)
      )) {
        return malformedMessage();
      }
    } catch (error) {
      if (error instanceof SyntaxError) return malformedMessage();
      return failStream("The analysis could not be displayed. Please try again.");
    }
    if (message.type === "step") {
      if (message.id === "reading" && attachedFile) {
        updateFileAttachmentStatus(message.status === "done"
          ? "Text extracted · analysis continuing"
          : "extracting");
      }
      let existing = document.querySelector(`[data-step="${message.id}"]`);
      if (!existing && (message.id.startsWith("search_") || message.id === "offer_filter")) {
        existing = document.createElement("div");
        existing.className = "progress-step";
        existing.dataset.step = message.id;
        existing.innerHTML = '<span class="step-icon"></span><div><strong></strong><small class="step-detail"></small></div>';
        document.getElementById("progressSteps").appendChild(existing);
      }
      if (existing) {
        existing.dataset.status = message.status;
        existing.querySelector("strong").textContent = message.label;
        const icon = existing.querySelector(".step-icon");
        icon.className = `step-icon ${message.status}`;
        icon.textContent = message.status === "done" ? "✓" : message.status === "error" ? "!" : "";
        existing.querySelector(".step-detail").textContent =
          message.status !== "error" && message.query
            ? `Searched: "${message.query}"`
            : message.label;
      }
      const completed = document.querySelectorAll(".progress-step[data-status='done']").length;
      const total = document.querySelectorAll(".progress-step").length;
      document.getElementById("progressFill").style.width =
        `${Math.max(5, Math.round((completed / Math.max(total, 1)) * 100))}%`;
    }
    if (message.type === "report") {
      finished = true;
      clearReconnectTimer();
      stream.close();
      try {
        renderLiveReport(message);
      } catch (error) {
        console.error("Could not render the analysis report.", error);
        finished = false;
        failStream("The report could not be displayed. Your offer is still here—please try again.");
      }
    }
    if (message.type === "not_offer") {
      finished = true;
      clearReconnectTimer();
      stream.close();
      try {
        renderNotOfferResult(message.title, message.message);
      } catch (error) {
        console.error("Could not render the input check result.", error);
        finished = false;
        failStream("The input check could not be displayed. Your offer is still here—please try again.");
      }
    }
  });
  stream.addEventListener("error", () => {
    if (finished) return;
    if (stream.readyState === EventSource.CLOSED) {
      failStream("The analysis connection closed unexpectedly. Your offer is still here—please try again.");
      return;
    }
    if (!reconnectTimer) {
      reconnectTimer = setTimeout(() => {
        failStream("The analysis connection was lost. Your offer is still here—please try again.");
      }, 15000);
    }
  });
}

function renderNotOfferResult(title, message) {
  currentReport = null;
  currentReportId = "";
  reportAvailable = true;
  setAnalysisRunning(false);
  investigatingView.classList.add("hidden");
  resultView.classList.add("hidden");
  document.getElementById("toggleSaveCurrentReport").classList.add("hidden");
  document.getElementById("captureStatus").classList.add("hidden");
  document.getElementById("reportHeading").textContent = title;
  document.getElementById("notOfferTitle").textContent = title;
  document.getElementById("notOfferMessage").textContent = message;
  document.getElementById("notOfferView").classList.remove("hidden");
  if (attachedFile) updateFileAttachmentStatus("Not an offer");
  setActiveView("report");
}

function renderLiveReport(report, shouldPersist = true) {
  report.report_id = report.report_id || createReportId();
  report.created_at = report.created_at || new Date().toISOString();
  currentReport = report;
  currentReportId = report.report_id;
  reportAvailable = true;
  setActiveView("report");
  setAnalysisRunning(false);
  document.getElementById("notOfferView").classList.add("hidden");
  document.getElementById("reportHeading").textContent = "Your report";
  clearFileAttachment();
  document.getElementById("captureStatus").classList.add("hidden");
  const fallbackNote = document.getElementById("demoFallbackNote");
  const sources = Array.isArray(report.sources) ? report.sources : [];
  const sourceCount = sources.length;
  const modeText = report.cached_fallback
    ? "Cached report · citations are from the earlier live check"
    : `${report.evidence_mode === "live" ? "Live You.com search" : "Search mode unknown"} · ${sourceCount} source${sourceCount === 1 ? "" : "s"}`;
  const fallbackDetails = [];
  if (report.demo_fallback) fallbackDetails.push("cached preset extraction");
  if (report.used_rule_based_report) fallbackDetails.push("rule-based wording");
  fallbackNote.textContent = fallbackDetails.length
    ? `${modeText} · Gemini fallback: ${fallbackDetails.join(" + ")}`
    : modeText;
  fallbackNote.className = `result-source-status ${report.cached_fallback || fallbackDetails.length ? "fallback" : "live"}`;
  if (!report.cached_fallback && activeDemoPreset) saveDemoReport(report);
  const emailMetadata = report.email_metadata || {};
  const metadataNote = document.getElementById("emailMetadataNote");
  const metadataParts = [
    emailMetadata.subject ? `Subject: ${emailMetadata.subject}` : "",
    emailMetadata.sender ? `From: ${emailMetadata.sender}` : "",
    emailMetadata.date || ""
  ].filter(Boolean);
  metadataNote.textContent = metadataParts.join(" · ");
  metadataNote.classList.toggle("hidden", metadataParts.length === 0);
  investigatingView.classList.add("hidden");
  resultView.classList.remove("hidden");
  document.getElementById("highlightedOffer").innerHTML =
    highlightOffer(report.offer_text || offerText.value.trim(), report.claims);
  renderVerdict(report);
  renderRelevance(report);
  renderClaims(report);
  renderActions(report);
  const saveButton = document.getElementById("toggleSaveCurrentReport");
  saveButton.classList.remove("hidden");
  saveButton.textContent =
    isReportSaved(currentReportId) ? "Unsave report" : "Save report";
  if (shouldPersist && !report.cached_fallback) persistReport(report);
}

function splitList(value, separator = ",") {
  return value.split(separator).map(item => item.trim()).filter(Boolean);
}

function parseLocalProfile() {
  try {
    const profile = JSON.parse(localStorage.getItem(localStorageKey(PROFILE_STORAGE_KEY)) || "null");
    return profile && typeof profile === "object" ? profile : null;
  } catch (error) {
    console.warn("Could not read the local profile", error);
    return null;
  }
}

function fillProfileForm(profile) {
  const value = profile || {};
  fillIdentityEditor(value);
  fillDetailsEditor(value);
  renderProfileAvatar();
  renderProfileDisplay(value);
  setProfileEditMode("identity", false);
  setProfileEditMode("details", false);
  document.getElementById("profileIdentityStatus").textContent = "";
  document.getElementById("profileDetailsStatus").textContent = "";
}

function fillIdentityEditor(profile) {
  const value = profile || {};
  document.getElementById("profileName").value = value.name || "";
  document.getElementById("profileHeadline").value = value.headline || "";
  document.getElementById("profileBio").value = value.bio || value.notes || "";
}

function fillDetailsEditor(profile) {
  const value = profile || {};
  renderProfileTags("roles", Array.isArray(value.target_roles) ? value.target_roles : []);
  renderProfileTags("skills", Array.isArray(value.key_skills) ? value.key_skills : []);
  document.getElementById("profileLocations").value =
    (Array.isArray(value.preferred_locations) ? value.preferred_locations : []).join(", ");
  document.getElementById("profileWorkMode").value = value.work_mode || "";
  renderProfileEntries("education", value.education || []);
  renderProfileEntries("experience", value.experience || []);
  renderProfileEntries("projects", value.projects || []);
}

function setProfileDisplayValue(elementId, value, fallback) {
  const element = document.getElementById(elementId);
  const hasValue = typeof value === "string" && value.trim();
  element.textContent = hasValue ? value.trim() : fallback;
  element.classList.toggle("is-empty", !hasValue);
}

function renderProfileDisplayTags(containerId, values) {
  const container = document.getElementById(containerId);
  container.replaceChildren();
  if (!Array.isArray(values) || !values.length) {
    const empty = document.createElement("span");
    empty.className = "profile-display-empty";
    empty.textContent = "Not added yet";
    container.append(empty);
    return;
  }
  for (const value of values) {
    const tag = document.createElement("span");
    tag.className = "profile-display-tag";
    tag.textContent = value;
    container.append(tag);
  }
}

function renderProfileDisplayRecords(kind, entries) {
  const settings = {
    education: {
      containerId: "profileDisplayEducation",
      titleKey: "degree",
      fields: [
        { key: "institution", label: "Institution" },
        { key: "field", label: "Field of study" },
        { key: "graduation_year", label: "Graduation year" }
      ]
    },
    experience: {
      containerId: "profileDisplayExperience",
      titleKey: "title",
      fields: [
        { key: "company", label: "Company" },
        { key: "duration", label: "Duration" },
        { key: "description", label: "Details" }
      ]
    },
    projects: {
      containerId: "profileDisplayProjects",
      titleKey: "name",
      fields: [
        { key: "description", label: "Details" },
        { key: "url", label: "Link", link: true }
      ]
    }
  }[kind];
  const container = document.getElementById(settings.containerId);
  const values = Array.isArray(entries)
    ? entries.filter(entry => entry && typeof entry === "object")
    : [];
  container.replaceChildren();
  if (!values.length) {
    const empty = document.createElement("span");
    empty.className = "profile-display-empty";
    empty.textContent = "Not added yet";
    container.append(empty);
    return;
  }

  for (const entry of values) {
    const card = document.createElement("article");
    card.className = "profile-record-card";
    const heading = document.createElement("strong");
    heading.textContent = entry[settings.titleKey] || "Details not added";
    card.append(heading);
    for (const field of settings.fields) {
      const value = typeof entry[field.key] === "string" ? entry[field.key].trim() : "";
      if (!value) continue;
      const detail = document.createElement("p");
      if (field.link) {
        try {
          const url = new URL(value);
          if (url.protocol === "https:" || url.protocol === "http:") {
            const link = document.createElement("a");
            link.href = url.href;
            link.target = "_blank";
            link.rel = "noopener noreferrer";
            link.textContent = value;
            detail.append(link);
          } else {
            detail.textContent = value;
          }
        } catch {
          detail.textContent = value;
        }
      } else {
        detail.textContent = field.label ? `${field.label}: ${value}` : value;
      }
      card.append(detail);
    }
    container.append(card);
  }
}

function renderProfileDisplay(profile) {
  const value = profile || {};
  setProfileDisplayValue("profileDisplayName", value.name, "Your name");
  setProfileDisplayValue("profileDisplayHeadline", value.headline, "Add a headline");
  setProfileDisplayValue("profileDisplayBio", value.bio || value.notes, "Add a short bio");
  setProfileDisplayValue(
    "profileDisplayLocations",
    Array.isArray(value.preferred_locations) ? value.preferred_locations.join(", ") : "",
    "No preference"
  );
  setProfileDisplayValue("profileDisplayWorkMode", value.work_mode, "No preference");
  renderProfileDisplayTags("profileDisplayRoles", value.target_roles);
  renderProfileDisplayTags("profileDisplaySkills", value.key_skills);
  renderProfileDisplayRecords("education", value.education);
  renderProfileDisplayRecords("experience", value.experience);
  renderProfileDisplayRecords("projects", value.projects);
}

function setProfileEditMode(section, editing) {
  const config = PROFILE_SECTION_CONFIG[section];
  if (!config) return;
  const display = document.getElementById(config.displayId);
  const editor = document.getElementById(config.editorId);
  const card = document.getElementById(config.cardId);
  const editButton = document.querySelector(`[data-profile-edit="${section}"]`);
  if (section === "identity") fillIdentityEditor(currentProfile);
  else fillDetailsEditor(currentProfile);
  display.classList.toggle("hidden", editing);
  editor.classList.toggle("hidden", !editing);
  editButton.classList.toggle("hidden", editing);
  card.classList.toggle("is-editing", editing);
  if (editing) {
    const firstField = editor.querySelector("input, textarea, select");
    if (firstField) firstField.focus();
  } else {
    renderProfileAvatar();
  }
}

function initialsForName(name) {
  return name.trim().split(/\s+/).filter(Boolean).slice(0, 2)
    .map(part => part.charAt(0).toUpperCase()).join("") || "?";
}

function renderProfileAvatar() {
  const container = document.getElementById("profileAvatar");
  const name = document.getElementById("profileName").value.trim()
    || (currentProfile && currentProfile.name) || "";
  const picture = currentAuthUser && currentAuthUser.picture;
  container.replaceChildren();
  container.setAttribute("aria-label", name ? `${name}'s profile` : "Profile photo or initials");
  if (picture) {
    try {
      const pictureUrl = new URL(picture);
      if (pictureUrl.protocol === "https:") {
        const image = document.createElement("img");
        image.src = pictureUrl.href;
        image.alt = "";
        image.addEventListener("error", () => {
          container.textContent = initialsForName(name || currentAuthUser.name || "");
        }, { once: true });
        container.append(image);
        return;
      }
    } catch (error) {
      console.warn("Could not display the Google profile photo.", error);
    }
  }
  container.textContent = initialsForName(name || (currentAuthUser && currentAuthUser.name) || "");
}

function readProfileEntries(kind) {
  const config = PROFILE_ENTRY_CONFIG[kind];
  return [...document.querySelectorAll(`#${config.containerId} .profile-entry-card`)]
    .map(card => Object.fromEntries(config.fields.map(field => [
      field.key,
      card.querySelector(`[data-profile-entry-field="${field.key}"]`).value.trim()
    ])))
    .filter(entry => Object.values(entry).some(Boolean));
}

function renderProfileEntries(kind, entries) {
  const config = PROFILE_ENTRY_CONFIG[kind];
  const container = document.getElementById(config.containerId);
  const values = Array.isArray(entries)
    ? entries.filter(entry => entry && typeof entry === "object").slice(0, 8)
    : [];
  container.replaceChildren();
  if (!values.length) {
    const empty = document.createElement("p");
    empty.className = "profile-entry-empty";
    empty.textContent = `Add ${kind === "education" ? "your education" : kind === "experience" ? "your experience" : "a project"} to your profile.`;
    container.append(empty);
  }

  values.forEach((entry, index) => {
    const card = document.createElement("div");
    card.className = "profile-entry-card";
    const heading = document.createElement("div");
    heading.className = "profile-entry-card-heading";
    const title = document.createElement("strong");
    title.textContent = `${kind === "education" ? "Education" : kind === "experience" ? "Experience" : "Project"} ${index + 1}`;
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "profile-remove-button";
    remove.textContent = "Remove";
    remove.addEventListener("click", () => {
      renderProfileEntries(kind, readProfileEntries(kind).filter((_, itemIndex) => itemIndex !== index));
    });
    heading.append(title, remove);

    const fields = document.createElement("div");
    fields.className = "profile-entry-fields";
    for (const field of config.fields) {
      const label = document.createElement("label");
      label.className = "profile-field";
      if (field.multiline) label.classList.add("profile-field-wide");
      const caption = document.createElement("span");
      caption.textContent = field.label;
      const control = document.createElement(field.multiline ? "textarea" : "input");
      control.className = "profile-control";
      control.maxLength = field.maxLength;
      control.placeholder = field.placeholder;
      control.dataset.profileEntryField = field.key;
      control.value = entry[field.key] || "";
      if (field.multiline) control.rows = 3;
      label.append(caption, control);
      fields.append(label);
    }
    card.append(heading, fields);
    container.append(card);
  });
  const addButton = document.querySelector(`[data-add-profile-entry="${kind}"]`);
  addButton.disabled = values.length >= 8;
}

function profileTags(kind) {
  const container = document.getElementById(kind === "roles" ? "profileRolesTags" : "profileSkillsTags");
  return [...container.querySelectorAll(".profile-tag > span")].map(tag => tag.textContent);
}

function renderProfileTags(kind, values) {
  const container = document.getElementById(kind === "roles" ? "profileRolesTags" : "profileSkillsTags");
  const wrapper = container.closest("[data-tag-input]");
  container.replaceChildren();
  for (const value of values) {
    const tag = document.createElement("span");
    tag.className = "profile-tag";
    const label = document.createElement("span");
    label.textContent = value;
    const remove = document.createElement("button");
    remove.type = "button";
    remove.textContent = "×";
    remove.setAttribute("aria-label", `Remove ${value}`);
    remove.addEventListener("click", () => {
      renderProfileTags(kind, profileTags(kind).filter(item => item !== value));
    });
    tag.append(label, remove);
    container.append(tag);
  }
  wrapper.classList.toggle("has-tags", values.length > 0);
}

function addProfileTag(kind, rawValue) {
  const value = rawValue.trim();
  if (!value) return false;
  const values = profileTags(kind);
  if (values.some(item => item.toLocaleLowerCase() === value.toLocaleLowerCase())) return false;
  renderProfileTags(kind, [...values, value]);
  return true;
}

function setupProfileTagInput(kind, inputId) {
  const input = document.getElementById(inputId);
  input.addEventListener("keydown", event => {
    if (event.key === "Enter") {
      event.preventDefault();
      addProfileTag(kind, input.value);
      input.value = "";
    } else if (event.key === "Backspace" && !input.value && profileTags(kind).length) {
      const tags = profileTags(kind);
      renderProfileTags(kind, tags.slice(0, -1));
    }
  });
}

async function loadProfile() {
  const localProfile = parseLocalProfile();
  try {
    const response = await fetch("/api/profile");
    if (!response.ok) throw new Error(`Profile request returned HTTP ${response.status}`);
    const data = await response.json();
    const serverProfileIsPersistent = data.stored || data.storage_mode === "local_json";
    currentProfile = serverProfileIsPersistent && data.profile
      ? data.profile
      : localProfile || data.profile || {};
  } catch (error) {
    currentProfile = localProfile || {};
    console.warn("Using the profile saved in this browser.", error);
  }
  fillProfileForm(currentProfile);
}

async function saveProfileSection(section) {
  if (profileSaving) return;
  const config = PROFILE_SECTION_CONFIG[section];
  const button = document.getElementById(config.saveButtonId);
  const status = document.getElementById(config.statusId);
  const changes = section === "identity"
    ? {
      name: document.getElementById("profileName").value.trim(),
      headline: document.getElementById("profileHeadline").value.trim(),
      bio: document.getElementById("profileBio").value.trim()
    }
    : {
      target_roles: profileTags("roles"),
      key_skills: profileTags("skills"),
      preferred_locations: splitList(document.getElementById("profileLocations").value),
      work_mode: document.getElementById("profileWorkMode").value,
      education: readProfileEntries("education"),
      experience: readProfileEntries("experience"),
      projects: readProfileEntries("projects")
    };
  const updatedProfile = { ...(currentProfile || {}), ...changes };
  profileSaving = true;
  button.disabled = true;
  status.textContent = "Saving changes...";
  document.querySelectorAll(".profile-edit-button, .profile-editor-actions button").forEach(
    control => { control.disabled = true; }
  );

  let localProfileSaved = true;
  try {
    localStorage.setItem(localStorageKey(PROFILE_STORAGE_KEY), JSON.stringify(updatedProfile));
  } catch (error) {
    localProfileSaved = false;
    console.warn("Could not store the profile in this browser", error);
  }

  try {
    const response = await fetch("/api/profile", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(updatedProfile)
    });
    if (!response.ok) throw new Error(`Profile storage returned HTTP ${response.status}`);
    const result = await response.json();
    currentProfile = result.profile || updatedProfile;
    status.textContent = "";
    renderProfileDisplay(currentProfile);
    renderProfileAvatar();
    setProfileEditMode(section, false);
  } catch (error) {
    if (localProfileSaved) {
      currentProfile = updatedProfile;
      renderProfileDisplay(currentProfile);
      renderProfileAvatar();
      status.textContent = "Profile saved in this browser; server-side sync is unavailable.";
      setProfileEditMode(section, false);
    } else {
      status.textContent = "Profile could not be saved. Check browser storage and server configuration.";
    }
    console.warn("Could not sync the profile to the server.", error);
  } finally {
    profileSaving = false;
    button.disabled = false;
    document.querySelectorAll(".profile-edit-button, .profile-editor-actions button").forEach(
      control => { control.disabled = false; }
    );
  }
}

function isJobPostReport(record) {
  const report = record && record.report && typeof record.report === "object"
    ? record.report
    : {};
  const markers = [
    record && record.kind,
    record && record.mode,
    record && record.type,
    record && record.report_type,
    report.kind,
    report.mode,
    report.type,
    report.report_type
  ];
  if (markers.some(value => (
    typeof value === "string"
    && /^job(?:[\s_-]*post)?(?:[\s_-]*report)?$/i.test(value.trim())
  ))) {
    return true;
  }

  const summaries = [record && record.relevance_summary, report.relevance_summary];
  if (summaries.some(value => (
    typeof value === "string" && /^\s*job post(?:\s|\[|:|$)/i.test(value)
  ))) {
    return true;
  }

  return ["fit_score", "verdict_label", "signals", "matched_skills", "missing_skills"]
    .some(field => Object.prototype.hasOwnProperty.call(report, field));
}

async function loadReportLists(savedOnly = false) {
  const container = document.getElementById(savedOnly ? "savedList" : "historyList");
  container.replaceChildren();
  let remoteRecords = null;
  let remoteIsAuthoritative = false;
  try {
    const response = await fetch("/api/reports");
    if (!response.ok) throw new Error(`Report history returned HTTP ${response.status}`);
    const data = await response.json();
    remoteRecords = Array.isArray(data.reports) ? data.reports : [];
    remoteIsAuthoritative = data.stored === true;
    if (remoteIsAuthoritative) writeLocalReports(remoteRecords);
  } catch (error) {
    console.warn("Could not load reports from server storage.", error);
  }
  const localRecords = readLocalReports();
  const records = remoteIsAuthoritative
    ? new Map(remoteRecords.map(item => [item.id, item]))
    : new Map((remoteRecords || []).map(item => [item.id, item]));
  if (!remoteIsAuthoritative) {
    for (const record of localRecords) records.set(record.id, record);
  }
  const sorted = [...records.values()]
    .filter(record => !isJobPostReport(record) && (!savedOnly || record.saved))
    .sort((a, b) =>
    String(b.created_at || "").localeCompare(String(a.created_at || ""))
  );
  if (!sorted.length) {
    const empty = document.createElement("p");
    empty.className = "empty-report-list";
    empty.textContent = savedOnly ? "No saved offer reports yet." : "Your checked offers will appear here.";
    container.append(empty);
    return;
  }
  for (const record of sorted) {
    const report = record.report || {};
    const card = document.createElement("article");
    card.className = "report-history-card";
    const heading = document.createElement("h2");
    heading.textContent = report.headline || "Offer check";
    const meta = document.createElement("div");
    meta.className = "report-history-meta";
    const verdict = verdictPresentation(report.verdict_level || "UNVERIFIED");
    const verdictBadge = document.createElement("span");
    verdictBadge.className = `badge ${verdict.className}`;
    verdictBadge.textContent = verdict.label;
    const date = document.createElement("span");
    date.className = "report-history-date";
    const score = Number.isInteger(report.relevance_score)
      ? `FIT: ${report.relevance_score} / 100 • `
      : "";
    date.textContent = `${score}${formatReportDate(record.created_at)}`;
    meta.append(verdictBadge, date);
    const summary = document.createElement("p");
    summary.className = "report-history-summary";
    summary.textContent = report.summary || report.relevance_summary || "";
    const actions = document.createElement("div");
    actions.className = "history-actions";
    const remove = document.createElement("button");
    remove.className = "history-delete-btn btn-tactile";
    remove.type = "button";
    remove.textContent = "Delete";
    remove.addEventListener("click", () => deleteReport(record.id));
    const save = document.createElement("button");
    save.className = "history-save-btn btn-tactile";
    save.type = "button";
    save.dataset.saved = record.saved ? "true" : "false";
    save.textContent = record.saved ? "Unsave" : "Save";
    save.addEventListener("click", () => toggleReportSaved(record, save));
    const open = document.createElement("button");
    open.className = "history-open-btn btn-tactile";
    open.type = "button";
    open.textContent = "Open report";
    open.addEventListener("click", () => loadHistoricalReport(record.id));
    actions.append(remove, save, open);
    card.append(heading, meta, summary, actions);
    container.append(card);
  }
}

function formatReportDate(value) {
  const date = new Date(value || "");
  return Number.isNaN(date.getTime()) ? "Date unavailable" : date.toLocaleString();
}

async function loadHistoricalReport(reportId) {
  let record = readLocalReports().find(item => item.id === reportId);
  if (!record || !record.report || !Array.isArray(record.report.sources)) {
    try {
      const response = await fetch(`/api/reports/${encodeURIComponent(reportId)}`);
      if (!response.ok) throw new Error(`Could not load report (HTTP ${response.status})`);
      record = await response.json();
    } catch (error) {
      window.alert("Could not load this report. It may only be available in another browser.");
      console.warn(error);
      return;
    }
  }
  const report = record.report;
  report.report_id = record.id;
  report.created_at = record.created_at;
  renderLiveReport(report, false);
  setActiveView("report");
}

async function toggleReportSaved(record, button = null) {
  if (!authStateReady) await refreshAuthState();
  if (!currentAuthUser) {
    openSaveLoginPrompt();
    return;
  }

  const reports = readLocalReports();
  const local = reports.find(item => item.id === record.id);
  const previousSaved = Boolean(local ? local.saved : record.saved);
  const saved = !previousSaved;
  if (local) local.saved = saved;
  else reports.unshift({ ...record, saved });
  writeLocalReports(reports);
  const currentButton = currentReportId === record.id
    ? document.getElementById("toggleSaveCurrentReport")
    : null;
  const savedViewActive = savedTab.classList.contains("active");
  const savedCard = button ? button.closest(".report-history-card") : null;
  const updateButton = (target, value) => {
    if (target) target.textContent = value ? "Unsave report" : "Save report";
  };
  if (button) button.textContent = saved ? "Unsave" : "Save";
  updateButton(currentButton, saved);
  if (savedViewActive && previousSaved && !saved && savedCard) {
    savedCard.remove();
    const savedList = document.getElementById("savedList");
    if (!savedList.querySelector(".report-history-card")) {
      const empty = document.createElement("p");
      empty.className = "empty-report-list";
      empty.textContent = "No saved offer reports yet.";
      savedList.append(empty);
    }
  }

  const status = document.getElementById("reportStorageStatus");
  status.textContent = "";
  let loginRequired = false;
  try {
    const response = await fetch(`/api/reports/${encodeURIComponent(record.id)}/save`, {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        saved,
        report: saved && (local || record).report && (local || record).report.sources
          ? (local || record).report
          : null,
        created_at: record.created_at
      })
    });
    if (response.status === 401) {
      loginRequired = true;
      await refreshAuthState();
      openSaveLoginPrompt();
      throw new Error("Sign-in is required to save reports.");
    }
    if (!response.ok) {
      throw new Error(`Could not update saved report (HTTP ${response.status})`);
    }
    const result = await response.json();
    if (!result.stored) {
      throw new Error("Account report storage is unavailable.");
    }
  } catch (error) {
    if (local) local.saved = previousSaved;
    else reports.shift();
    writeLocalReports(reports);
    if (button) button.textContent = previousSaved ? "Unsave" : "Save";
    updateButton(currentButton, previousSaved);
    if (!loginRequired) {
      const message = error.message === "Account report storage is unavailable."
        ? "Account storage is unavailable. Please try again later."
        : "Could not update saved status. Please try again.";
      status.textContent = message;
      const authStatus = document.getElementById("authStatus");
      authStatus.textContent = message;
      authStatus.classList.remove("hidden");
    }
    console.warn("Could not update saved report.", error);
    void loadReportLists(savedViewActive);
    return;
  }
  if (!savedViewActive) void loadReportLists(false);
}

async function saveCurrentReport() {
  if (!currentReport || !currentReportId) return;
  await toggleReportSaved({
    id: currentReportId,
    saved: isReportSaved(currentReportId),
    created_at: currentReport.created_at,
    report: currentReport
  }, document.getElementById("toggleSaveCurrentReport"));
}

async function deleteReport(reportId) {
  writeLocalReports(readLocalReports().filter(item => item.id !== reportId));
  try {
    const response = await fetch(`/api/reports/${encodeURIComponent(reportId)}`, { method: "DELETE" });
    if (!response.ok && response.status !== 404) {
      throw new Error(`Could not delete report (HTTP ${response.status})`);
    }
  } catch (error) {
    console.warn("Report deleted from this browser; remote delete is unavailable.", error);
  }
  await loadReportLists(savedTab.classList.contains("active"));
}

async function clearReportHistory() {
  if (!window.confirm("Delete all report history, including saved reports, from this browser?")) return;
  writeLocalReports([]);
  try {
    const response = await fetch("/api/reports", { method: "DELETE" });
    if (!response.ok) throw new Error(`Could not clear server report history (HTTP ${response.status})`);
  } catch (error) {
    console.warn("Local report history cleared; remote storage may still contain reports.", error);
  }
  await loadReportLists(false);
}

function createReportId() {
  return window.crypto && typeof window.crypto.randomUUID === "function"
    ? window.crypto.randomUUID()
    : `report-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

function readLocalReports() {
  try {
    const reports = JSON.parse(localStorage.getItem(localStorageKey(REPORTS_STORAGE_KEY)) || "[]");
    return Array.isArray(reports) ? reports : [];
  } catch (error) {
    console.warn("Could not read local report history", error);
    return [];
  }
}

function writeLocalReports(reports) {
  try {
    localStorage.setItem(localStorageKey(REPORTS_STORAGE_KEY), JSON.stringify(reports.slice(0, 60)));
    return true;
  } catch (error) {
    console.warn("Could not save report history in this browser", error);
    return false;
  }
}

function isReportSaved(reportId) {
  return readLocalReports().some(item => item.id === reportId && item.saved);
}

async function persistReport(report) {
  const status = document.getElementById("reportStorageStatus");
  const record = {
    id: report.report_id,
    saved: isReportSaved(report.report_id),
    created_at: report.created_at,
    report
  };
  const reports = readLocalReports().filter(item => item.id !== record.id);
  const localSaved = writeLocalReports([record, ...reports]);
  status.textContent = "";
  try {
    const response = await fetch(`/api/reports/${encodeURIComponent(record.id)}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(record)
    });
    if (!response.ok) throw new Error(`Report storage returned HTTP ${response.status}`);
    const result = await response.json();
    if (result.stored || result.storage_mode === "local_json") {
      status.textContent = "";
    } else if (localSaved) {
      status.textContent = "Saved in this browser only; server sync is unavailable.";
    } else if (!localSaved) {
      status.textContent = "Report could not be saved. Check browser storage and server configuration.";
    }
  } catch (error) {
    status.textContent = localSaved
      ? "Report saved in this browser; server-side sync is unavailable."
      : "Report could not be saved. Check browser storage and server configuration.";
    console.warn("Report persistence failed.", error);
  }
}

function demoCacheKey() {
  if (!activeDemoPreset) return null;
  const profileKey = JSON.stringify(currentProfile || {});
  let hash = 2166136261;
  for (let index = 0; index < profileKey.length; index += 1) {
    hash ^= profileKey.charCodeAt(index);
    hash = Math.imul(hash, 16777619);
  }
  const account = currentAuthUser ? encodeURIComponent(currentAuthUser.id) : "guest";
  return `offercheck-demo-report:${account}:${activeDemoPreset}:${selectedLanguage}:${(hash >>> 0).toString(16)}`;
}

function saveDemoReport(report) {
  const key = demoCacheKey();
  if (!key) return;
  try {
    localStorage.setItem(key, JSON.stringify({
      offerText: offerText.value.trim(),
      report
    }));
  } catch (error) {
    console.warn("Could not cache the demo report", error);
  }
}

function showCachedDemoFallback(message) {
  if (!activeDemoPreset || !(/\b(?:429|5\d{2})\b|timeout|timed out|could not be reached/i.test(message))) {
    return false;
  }
  const key = demoCacheKey();
  if (!key) return false;
  try {
    const cached = JSON.parse(localStorage.getItem(key) || "null");
    if (!cached || cached.offerText !== offerText.value.trim()) return false;
    renderLiveReport({ ...cached.report, cached_fallback: true }, false);
    return true;
  } catch (error) {
    console.warn("Could not load the cached demo report", error);
    return false;
  }
}

function openSources() {
  const report = currentReport;
  if (!report) return;
  document.getElementById("sourceList").innerHTML = report.sources.map(source => `
    <article class="source-card">
      <span class="source-tag">${escapeHtml(sourceTypeName(source.source_type))}</span>
      <h3>${escapeHtml(source.title)}</h3>
      <p>${escapeHtml(source.domain)}</p>
      <p>${escapeHtml(source.snippet)}</p>
      <a href="${escapeHtml(source.url)}" target="_blank" rel="noopener noreferrer">Open source</a>
    </article>
  `).join("");
  sourcesDrawer.classList.remove("hidden");
  overlay.classList.remove("hidden");
}

function closeSources() {
  sourcesDrawer.classList.add("hidden");
  overlay.classList.add("hidden");
}

async function shareResult() {
  const report = currentReport;
  if (!report) return;
  const text = `${verdictName(report.verdict_level)}\n${report.headline}\n${report.summary}`;
  await navigator.clipboard.writeText(text);
  document.getElementById("shareButton").textContent = "Copied";
}

async function copyReportShareLink() {
  if (!currentReport) return;
  const button = document.getElementById("copyShareLinkButton");
  const status = document.getElementById("reportShareStatus");
  button.disabled = true;
  button.textContent = "Creating link…";
  status.textContent = "Preparing a public report snapshot…";
  try {
    const response = await fetch("/api/reports/share", {
      method: "POST",
      credentials: "include",
      headers: { Accept: "application/json", "Content-Type": "application/json" },
      body: JSON.stringify({ kind: "offer", report: currentReport })
    });
    if (!response.ok) {
      let detail = `Share service returned HTTP ${response.status}.`;
      try {
        const body = await response.json();
        if (typeof body.detail === "string") detail = body.detail;
      } catch {}
      throw new Error(detail);
    }
    const result = await response.json();
    const shareUrl = new URL(result.share_url);
    if (!/^https?:$/.test(shareUrl.protocol) || !/^\/share\/[A-Za-z0-9_-]+\/?$/.test(shareUrl.pathname)) {
      throw new Error("Share service returned an invalid link.");
    }
    await navigator.clipboard.writeText(shareUrl.href);
    button.textContent = "Copied ✓";
    status.textContent = "Public report link copied.";
    window.setTimeout(() => {
      button.textContent = "Copy share link";
      status.textContent = "";
    }, 2000);
  } catch (error) {
    status.textContent = error instanceof Error ? error.message : "Could not create or copy the share link.";
    console.warn("Could not copy the report share link.", error);
    button.textContent = "Copy share link";
  } finally {
    button.disabled = false;
  }
}

function printReport() {
  document.body.classList.add("printing-report");
  window.print();
  window.setTimeout(() => document.body.classList.remove("printing-report"), 1000);
}

document.getElementById("checkButton").addEventListener("click", () => {
  if (!offerText.value.trim() && !attachedFile) {
    document.getElementById("errorNote").textContent = "Paste an offer or add a file first.";
    document.getElementById("errorNote").classList.remove("hidden");
    offerText.focus();
    return;
  }
  showReport(attachedFile);
});
document.getElementById("notOfferBackButton").addEventListener("click", () => {
  setActiveView("home");
});

document.querySelectorAll("[data-preset]").forEach(button => {
  button.addEventListener("click", () => {
    if (analysisRunning) return;
    clearFileAttachment();
    currentGmailMessageId = null;
    activeDemoPreset = button.dataset.preset;
    const preset = presets[activeDemoPreset];
    offerText.value = preset.text;
    for (const [field, value] of Object.entries({
      companyInput: preset.company,
      recruiterInput: preset.recruiter,
      roleInput: preset.role,
      urlInput: preset.url,
      domainInput: preset.domain
    })) {
      document.getElementById(field).value = value;
    }
  });
});
offerText.addEventListener("input", () => {
  activeDemoPreset = null;
  currentGmailMessageId = null;
});
document.querySelectorAll(".optional-fields input").forEach(input => {
  input.addEventListener("input", () => { activeDemoPreset = null; });
});

document.getElementById("brandButton").addEventListener("click", () => {
  setActiveView("home");
});
homeTab.addEventListener("click", () => setActiveView("home"));
reportTab.addEventListener("click", () => setActiveView("report"));
profileTab.addEventListener("click", () => {
  setActiveView("profile");
  loadProfile();
});
historyTab.addEventListener("click", () => {
  setActiveView("history");
  loadReportLists(false);
});
savedTab.addEventListener("click", () => {
  setActiveView("saved");
  loadReportLists(true);
});
document.querySelectorAll("[data-profile-edit]").forEach(button => {
  button.addEventListener("click", () => {
    if (!profileSaving) setProfileEditMode(button.dataset.profileEdit, true);
  });
});
document.querySelectorAll("[data-profile-cancel]").forEach(button => {
  button.addEventListener("click", () => {
    if (!profileSaving) setProfileEditMode(button.dataset.profileCancel, false);
  });
});
document.getElementById("saveProfileIdentityButton").addEventListener(
  "click",
  () => saveProfileSection("identity")
);
document.getElementById("saveProfileDetailsButton").addEventListener(
  "click",
  () => saveProfileSection("details")
);
document.getElementById("toggleSaveCurrentReport").addEventListener("click", saveCurrentReport);
document.getElementById("downloadReportButton").addEventListener("click", printReport);
document.getElementById("copyShareLinkButton").addEventListener("click", () => {
  void copyReportShareLink();
});
document.getElementById("clearHistoryButton").addEventListener("click", clearReportHistory);
document.getElementById("googleLoginButton").addEventListener("click", loginWithGoogle);
document.getElementById("signOutButton").addEventListener("click", signOutGoogle);
setupProfileTagInput("roles", "profileRolesInput");
setupProfileTagInput("skills", "profileSkillsInput");
document.getElementById("profileName").addEventListener("input", renderProfileAvatar);
document.querySelectorAll("[data-add-profile-entry]").forEach(button => {
  button.addEventListener("click", () => {
    const kind = button.dataset.addProfileEntry;
    const config = PROFILE_ENTRY_CONFIG[kind];
    if (!config) return;
    const emptyEntry = Object.fromEntries(config.fields.map(field => [field.key, ""]));
    renderProfileEntries(kind, [...readProfileEntries(kind), emptyEntry]);
    const firstField = document.querySelector(
      `#${config.containerId} .profile-entry-card:last-child input, #${config.containerId} .profile-entry-card:last-child textarea`
    );
    if (firstField) firstField.focus();
  });
});
document.querySelectorAll(".google-prompt-button").forEach(button => {
  button.addEventListener("click", loginWithGoogle);
});
async function initializeWorkspace() {
  await importExtensionReportHandoff();
  await refreshAuthState();
  await loadProfile();
  await loadReportLists(false);
  await savePendingExtensionReportIfAuthenticated();
}
initializeWorkspace();

function openModal(tab = "upload") {
  modalBackdrop.classList.remove("hidden");
  selectTab(tab);
  if (tab === "gmail") refreshGmailStatus();
}
function closeModal() { modalBackdrop.classList.add("hidden"); }

function openHowModal() {
  howModalBackdrop.classList.remove("hidden");
  howButton.setAttribute("aria-expanded", "true");
  document.getElementById("closeHowModal").focus();
}

function closeHowModal() {
  if (howModalBackdrop.classList.contains("hidden")) return;
  howModalBackdrop.classList.add("hidden");
  howButton.setAttribute("aria-expanded", "false");
  howButton.focus();
}

function selectTab(tabName) {
  document.querySelectorAll(".tab").forEach(tab => tab.classList.toggle("active", tab.dataset.tab === tabName));
  document.getElementById("uploadTab").classList.toggle("hidden", tabName !== "upload");
  document.getElementById("gmailTab").classList.toggle("hidden", tabName !== "gmail");
}

document.getElementById("uploadButton").addEventListener("click", () => openModal("upload"));
document.getElementById("gmailButton").addEventListener("click", () => openModal("gmail"));
document.getElementById("closeModal").addEventListener("click", closeModal);
document.getElementById("gmailConnectAction").addEventListener("click", () => {
  window.location.assign("/auth/google/start");
});
document.getElementById("gmailRefreshAction").addEventListener("click", loadGmailMessages);
document.getElementById("gmailDisconnectAction").addEventListener("click", disconnectGmail);
modalBackdrop.addEventListener("click", event => {
  if (event.target === modalBackdrop) closeModal();
});
howButton.addEventListener("click", openHowModal);
document.getElementById("closeHowModal").addEventListener("click", closeHowModal);
howModalBackdrop.addEventListener("click", event => {
  if (event.target === howModalBackdrop) closeHowModal();
});
document.getElementById("closeSaveLoginPrompt").addEventListener("click", closeSaveLoginPrompt);
document.getElementById("cancelSaveLoginPrompt").addEventListener("click", closeSaveLoginPrompt);
document.getElementById("confirmSaveLoginPrompt").addEventListener("click", loginWithGoogle);
saveLoginBackdrop.addEventListener("click", event => {
  if (event.target === saveLoginBackdrop) closeSaveLoginPrompt();
});
document.addEventListener("keydown", event => {
  if (event.key === "Escape") {
    closeModal();
    closeHowModal();
    closeSaveLoginPrompt();
  }
});
document.querySelectorAll(".tab").forEach(tab => tab.addEventListener("click", () => selectTab(tab.dataset.tab)));

function setGmailStatus(message, kind = "info") {
  const status = document.getElementById("gmailStatus");
  status.textContent = message;
  status.className = `gmail-status ${kind}`;
}

function setGmailButtonLabel(connected) {
  document.getElementById("gmailButtonLabel").textContent = connected ? "Gmail" : "Connect Gmail";
}

async function responseError(response) {
  try {
    const body = await response.json();
    return typeof body.detail === "string" ? body.detail : "Gmail could not complete that request.";
  } catch {
    return "Gmail could not complete that request.";
  }
}

async function refreshGmailButtonLabel() {
  try {
    const response = await fetch("/api/gmail/status");
    if (!response.ok) throw new Error(await responseError(response));
    const status = await response.json();
    setGmailButtonLabel(status.connected === true);
  } catch (error) {
    setGmailButtonLabel(false);
    console.warn(error.message || "Could not check the Gmail connection.");
  }
}

async function refreshGmailStatus() {
  const connectButton = document.getElementById("gmailConnectAction");
  const refreshButton = document.getElementById("gmailRefreshAction");
  const disconnectButton = document.getElementById("gmailDisconnectAction");
  const messageList = document.getElementById("gmailMessageList");
  messageList.replaceChildren();
  setGmailStatus("Checking Gmail connection...");
  try {
    const response = await fetch("/api/gmail/status");
    if (!response.ok) throw new Error(await responseError(response));
    const status = await response.json();
    setGmailButtonLabel(status.connected === true);
    connectButton.classList.toggle("hidden", status.connected);
    connectButton.disabled = !status.configured;
    refreshButton.classList.toggle("hidden", !status.connected);
    disconnectButton.classList.toggle("hidden", !status.connected);
    if (!status.configured) {
      setGmailStatus(
        gmailReturnMessage || "Gmail is not configured. Add Google OAuth credentials to the local .env.",
        "error"
      );
      return;
    }
    if (!status.connected) {
      setGmailStatus(gmailReturnMessage || "Connect your account to choose a recent job-related email.", gmailReturnMessage ? "error" : "info");
      return;
    }
    if (gmailReturnMessage) {
      setGmailStatus(gmailReturnMessage, "error");
      gmailReturnMessage = "";
    } else {
      setGmailStatus("Gmail connected. Loading recent job-related emails...");
    }
    await loadGmailMessages();
  } catch (error) {
    setGmailButtonLabel(false);
    connectButton.classList.remove("hidden");
    connectButton.disabled = false;
    refreshButton.classList.add("hidden");
    disconnectButton.classList.add("hidden");
    setGmailStatus(error.message || "Could not check the Gmail connection.", "error");
  }
}

refreshGmailButtonLabel();

function renderGmailMessages(messages) {
  const messageList = document.getElementById("gmailMessageList");
  messageList.replaceChildren();
  for (const message of messages) {
    const card = document.createElement("article");
    card.className = "email-card";
    const body = document.createElement("div");
    body.className = "email-card-body";
    const badge = document.createElement("span");
    badge.className = `gmail-classification-badge ${
      message.classification === "RECRUITER_OUTREACH" ? "recruiter" : "direct"
    }`;
    badge.textContent = message.filter_badge || (
      message.classification === "RECRUITER_OUTREACH" ? "Recruiter Thread" : "Direct Offer"
    );
    badge.title = message.filter_reason || "";
    const heading = document.createElement("strong");
    heading.textContent = message.subject || "(no subject)";
    const details = document.createElement("div");
    details.className = "email-meta";
    details.textContent = [message.sender, message.date].filter(Boolean).join(" · ");
    const snippet = document.createElement("p");
    snippet.textContent = message.snippet || message.body || "";
    body.append(badge, heading, details, snippet);
    const useButton = document.createElement("button");
    useButton.className = "secondary-button";
    useButton.type = "button";
    useButton.textContent = "Use this email";
    useButton.addEventListener("click", () => importGmailMessage(message));
    card.append(body, useButton);
    messageList.append(card);
  }
}

async function loadGmailMessages() {
  const refreshButton = document.getElementById("gmailRefreshAction");
  const filterNote = document.getElementById("gmailFilterNote");
  refreshButton.disabled = true;
  filterNote.classList.add("hidden");
  setGmailStatus("Loading recent job-related emails...");
  try {
    const response = await fetch("/api/gmail/messages");
    if (response.status === 401) {
      const disconnected = await fetch("/api/gmail/disconnect", { method: "POST" });
      if (!disconnected.ok) throw new Error("Gmail authorization expired. Disconnect and reconnect Gmail.");
      gmailReturnMessage = "Your Gmail session expired. Connect again to continue.";
      await refreshGmailStatus();
      return;
    }
    if (!response.ok) throw new Error(await responseError(response));
    const data = await response.json();
    const messages = Array.isArray(data.messages) ? data.messages : [];
    renderGmailMessages(messages);
    const filteredCount = Number.isInteger(data.filtered_count) ? data.filtered_count : 0;
    if (filteredCount > 0) {
      filterNote.textContent =
        `${filteredCount} digest, promotional, or unrelated email${filteredCount === 1 ? "" : "s"} filtered out automatically.`;
      filterNote.classList.remove("hidden");
    }
    setGmailStatus(
      messages.length
        ? `Gmail connected · ${messages.length} offer email${messages.length === 1 ? "" : "s"}`
        : "Gmail connected · no recent offer emails",
      "success"
    );
  } catch (error) {
    filterNote.classList.add("hidden");
    setGmailStatus(error.message || "Could not load Gmail messages. Please try again.", "error");
  } finally {
    refreshButton.disabled = false;
  }
}

async function disconnectGmail() {
  const button = document.getElementById("gmailDisconnectAction");
  button.disabled = true;
  try {
    const response = await fetch("/api/gmail/disconnect", { method: "POST" });
    if (!response.ok) throw new Error(await responseError(response));
    gmailReturnMessage = "";
    await refreshGmailStatus();
  } catch (error) {
    setGmailStatus(error.message || "Could not disconnect Gmail.", "error");
  } finally {
    button.disabled = false;
  }
}

function importGmailMessage(message) {
  const formattedHeaders = [
    message.subject ? `Subject: ${message.subject}` : "",
    message.sender ? `From: ${message.sender}` : "",
  ].filter(Boolean);
  const body = message.body || message.snippet || "";
  offerText.value = (
    message.offer_text
    || `${formattedHeaders.join("\n")}${formattedHeaders.length && body ? "\n\n" : ""}${body}`
  ).trim();
  currentGmailMessageId = message.id;
  activeDemoPreset = null;
  clearFileAttachment();
  for (const id of ["companyInput", "recruiterInput", "roleInput", "urlInput", "domainInput"]) {
    document.getElementById(id).value = "";
  }
  document.getElementById("errorNote").classList.add("hidden");
  closeModal();
  setActiveView("home");
  offerText.focus();
}

document.getElementById("dropZone").addEventListener("click", () => document.getElementById("fileInput").click());
document.getElementById("pasteScreenshot").addEventListener("click", captureScreen);
document.getElementById("closeSources").addEventListener("click", closeSources);
document.getElementById("viewSourcesButton").addEventListener("click", openSources);
overlay.addEventListener("click", closeSources);
function processFile(file) {
  if (!file) return;
  if (analysisRunning) {
    showCaptureStatus("An analysis is already running. This file was not attached.");
    return;
  }
  currentGmailMessageId = null;
  if (activeDemoPreset) {
    offerText.value = "";
    for (const id of ["companyInput", "recruiterInput", "roleInput", "urlInput", "domainInput"]) {
      document.getElementById(id).value = "";
    }
  }
  activeDemoPreset = null;
  if (file.size > 10 * 1024 * 1024) {
    document.getElementById("errorNote").textContent = "File exceeds 10 MB.";
    document.getElementById("errorNote").classList.remove("hidden");
    return;
  }
  const allowed = ["image/png", "image/jpeg", "image/webp"].includes(file.type)
    || file.type === "application/pdf"
    || file.type === "message/rfc822"
    || file.name.toLowerCase().endsWith(".eml");
  if (!allowed) {
    document.getElementById("errorNote").textContent = "Choose a screenshot, PDF or .eml file.";
    document.getElementById("errorNote").classList.remove("hidden");
    return;
  }
  closeModal();
  showFileAttachment(file, "Ready to analyze");
  showReport(file);
}

document.getElementById("removeAttachment").addEventListener("click", clearFileAttachment);
document.getElementById("fileInput").addEventListener("change", event => {
  processFile(event.target.files[0]);
});

const dropZone = document.getElementById("dropZone");
dropZone.addEventListener("dragover", event => {
  event.preventDefault();
});
dropZone.addEventListener("drop", event => {
  event.preventDefault();
  processFile(event.dataTransfer.files[0]);
});

document.addEventListener("paste", event => {
  const image = [...event.clipboardData.items].find(item => item.type.startsWith("image/"));
  if (!image) return;
  event.preventDefault();
  processFile(image.getAsFile());
});
