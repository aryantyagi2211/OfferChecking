const API_BASE = "https://offercheck-lfok.onrender.com";
const PENDING_TEXT_KEY = "offercheckPendingText";
const PENDING_REPORT_KEY = "offercheckPendingReport";
const SAVED_JOBS_KEY = "offercheckSavedJobs-v1";
const MAX_SAVED_JOBS = 20;
const OFFER_CHECK_EXTENSION_ID = "mkpacickekcohnkpkjhdihneeaccifpj";
const REQUEST_TIMEOUT_MS = 180000;
const MAX_FILE_BYTES = 10 * 1024 * 1024;
const MAX_PAGE_TEXT_CHARS = 20000;
const PAGE_EXTRACTION_TIMEOUT_MS = 55000;
const PAGE_EXTRACTION_ATTEMPTS = 2;
const ALLOWED_FILE_TYPES = new Set(["image/png", "image/jpeg", "image/webp"]);

const form = document.getElementById("offerForm");
const inputView = document.getElementById("inputView");
const reportView = document.getElementById("reportView");
const offerText = document.getElementById("offerText");
const offerFile = document.getElementById("offerFile");
const imagePreview = document.getElementById("imagePreview");
const imagePreviewImage = document.getElementById("imagePreviewImage");
const imagePreviewName = document.getElementById("imagePreviewName");
const checkButton = document.getElementById("checkButton");
const checkButtonLabel = checkButton.querySelector("span");
const statusMessage = document.getElementById("statusMessage");
const authStatus = document.getElementById("authStatus");
const characterCount = document.getElementById("characterCount");
const progressPanel = document.getElementById("progressPanel");
const progressList = document.getElementById("progressList");
const resultPanel = document.getElementById("resultPanel");
const errorMessage = document.getElementById("errorMessage");
const inputErrorMessage = document.getElementById("inputErrorMessage");
const notOfferPanel = document.getElementById("notOfferPanel");
const saveReportButton = document.getElementById("saveReportButton");
const saveStatus = document.getElementById("saveStatus");
const readPageButton = document.getElementById("readPageButton");
const captureScreenButton = document.getElementById("captureScreenButton");
const clearInputButton = document.getElementById("clearInputButton");
const copySummaryButton = document.getElementById("copySummaryButton");
const copyStatus = document.getElementById("copyStatus");
const shareOfferLinkButton = document.getElementById("shareOfferLinkButton");
const downloadOfferPdfButton = document.getElementById("downloadOfferPdfButton");
const offerShareStatus = document.getElementById("offerShareStatus");
const offerPdfStatus = document.getElementById("offerPdfStatus");
let selectedImage = null;
let imagePreviewUrl = null;
let currentReport = null;
let analysisController = null;
let pageExtractionController = null;
let analysisCancelled = false;
let inputActionVersion = 0;

function setStatus(message) {
  statusMessage.textContent = message;
}

function setBusy(busy) {
  checkButton.disabled = busy;
  checkButtonLabel.textContent = busy ? "Checking…" : "Check offer";
}

function setAuthStatus(className, label) {
  authStatus.className = `auth-status ${className}`;
  authStatus.textContent = label;
}

async function refreshAuthStatus() {
  setAuthStatus("is-loading", "Checking…");
  const controller = new AbortController();
  const timeoutId = window.setTimeout(() => controller.abort(), 8000);
  try {
    const response = await fetch(`${API_BASE}/api/auth/me`, {
      credentials: "include",
      headers: { Accept: "application/json" },
      signal: controller.signal
    });
    if (!response.ok) throw new Error(`Auth status returned HTTP ${response.status}.`);
    const auth = await response.json();
    setAuthStatus(auth.authenticated ? "is-signed-in" : "is-guest", auth.authenticated ? "Signed in" : "Guest");
  } catch {
    setAuthStatus("is-offline", "Unavailable");
  } finally {
    window.clearTimeout(timeoutId);
  }
}

function updateCharacterCount() {
  const count = offerText.value.length;
  characterCount.textContent = `${count.toLocaleString()} character${count === 1 ? "" : "s"}`;
}

function hideProgressPreloader() {
  progressPanel.hidden = true;
  progressPanel.classList.remove("is-complete");
  progressList.replaceChildren();
}

function clearResult() {
  currentReport = null;
  resultPanel.hidden = true;
  errorMessage.hidden = true;
  inputErrorMessage.hidden = true;
  notOfferPanel.hidden = true;
  hideProgressPreloader();
  saveReportButton.disabled = false;
  saveReportButton.textContent = "Save";
  saveStatus.textContent = "";
  saveStatus.className = "save-status";
  copySummaryButton.disabled = false;
  copySummaryButton.textContent = "Copy summary";
  copyStatus.textContent = "";
  copyStatus.className = "save-status";
  shareOfferLinkButton.disabled = false;
  shareOfferLinkButton.textContent = "Share link";
  downloadOfferPdfButton.disabled = false;
  offerShareStatus.textContent = "";
  offerShareStatus.className = "save-status";
  offerPdfStatus.textContent = "";
  offerPdfStatus.className = "save-status";
}

function showError(message) {
  hideProgressPreloader();
  errorMessage.textContent = message;
  errorMessage.hidden = false;
}

function showInputError(message) {
  inputErrorMessage.textContent = message;
  inputErrorMessage.hidden = false;
}

function showReportView() {
  inputView.hidden = true;
  reportView.hidden = false;
}

function showInputView() {
  reportView.hidden = true;
  inputView.hidden = false;
}

async function loadSelectedText() {
  try {
    const stored = await chrome.storage.session.get(PENDING_TEXT_KEY);
    const selectedText = stored[PENDING_TEXT_KEY];
    if (typeof selectedText !== "string" || !selectedText.trim()) return;

    offerText.value = selectedText;
    updateCharacterCount();
    await chrome.storage.session.remove(PENDING_TEXT_KEY);
    setStatus("Selected page text added. Review it, then check the offer.");
  } catch {
    setStatus("Paste offer text below, or select page text and use the right-click menu.");
  }
}

function extractVisiblePageText(maxChars) {
  const isVisible = (element) => {
    const style = window.getComputedStyle(element);
    return style.display !== "none"
      && style.visibility !== "hidden"
      && element.getClientRects().length > 0;
  };
  const readText = (element) => (element.innerText || element.textContent || "").trim();
  const pageResult = (pageText, source) => {
    const normalized = pageText
      .replace(/\u00a0/g, " ")
      .replace(/[ \t]+\n/g, "\n")
      .replace(/\n{3,}/g, "\n\n")
      .trim();
    return {
      text: normalized.slice(0, maxChars),
      title: document.title || "",
      url: window.location.href,
      source,
      truncated: normalized.length > maxChars
    };
  };

  if (window.location.hostname.toLowerCase() === "mail.google.com") {
    const subjects = Array.from(document.querySelectorAll("h2.hP"))
      .filter(isVisible)
      .map(readText)
      .filter(Boolean);
    let bodyElements = Array.from(document.querySelectorAll(".a3s.aiL"))
      .filter(isVisible);
    if (!bodyElements.length) {
      bodyElements = Array.from(document.querySelectorAll(".ii.gt, [data-message-body]"))
        .filter(isVisible);
    }
    if (!bodyElements.length) {
      bodyElements = Array.from(
        document.querySelectorAll('[role="listitem"][aria-expanded="true"]')
      )
        .filter(isVisible)
        .map((message) => message.querySelector(".a3s.aiL, .ii.gt, [data-message-body]"))
        .filter((element) => element && isVisible(element));
    }

    const candidates = [];
    const seenRoots = new Set();
    bodyElements.forEach((body, index) => {
      const root = body.closest(".adn, .gs, [role='listitem']") || body;
      if (seenRoots.has(root)) return;
      seenRoots.add(root);
      const bodyText = readText(body);
      if (!bodyText) return;

      const sender = Array.from(root.querySelectorAll(".gD[email]"))
        .filter(isVisible)
        .map((element) => {
          const name = readText(element);
          const address = element.getAttribute("email") || "";
          return name && name !== address ? `${name} <${address}>` : address || name;
        })
        .filter(Boolean)[0] || "";
      const attachments = Array.from(root.querySelectorAll(
        ".aQH, .aZo, .aV3, [data-tooltip*='.pdf'], [data-tooltip*='.doc']"
      ))
        .filter(isVisible)
        .map(readText)
        .filter((text) => text && /\.(?:pdf|docx?|png|jpe?g)\b/i.test(text))
        .filter((text, attachmentIndex, all) => all.indexOf(text) === attachmentIndex);
      const attachmentText = attachments.length
        ? `Attachments: ${attachments.join("; ")}`
        : "";
      const subject = subjects[subjects.length - 1] || "";
      const searchableText = `${sender}\n${bodyText}\n${attachments.join("\n")}`;
      const relevance = [
        [/\b(?:offer letter|job offer|internship offer|offer of employment|selected for|selection email)\b/i, 8],
        [/\b(?:internship|intern|job|position|role|freelance)\b/i, 4],
        [/\b(?:stipend|salary|ctc|compensation|per month|joining date|start date)\b/i, 3],
        [/\b(?:joining|onboarding|recruiter|human resources|hr|training|bond|terms)\b/i, 2],
        [/\b(?:offer|selected|selection|congratulations)\b/i, 2],
        [/\b(?:offer|internship|employment|agreement)[^\n]*\.pdf\b/i, 5]
      ].reduce((score, [pattern, weight]) => score + (pattern.test(searchableText) ? weight : 0), 0);
      candidates.push({
        index,
        relevance,
        text: [
          subject ? `Subject: ${subject}` : "",
          sender ? `From: ${sender}` : "",
          bodyText,
          attachmentText
        ].filter(Boolean).join("\n\n")
      });
    });

    if (!candidates.length) {
      return pageResult("", subjects.length ? "gmail_open_email" : "gmail_inbox");
    }

    candidates.sort((first, second) =>
      second.relevance - first.relevance || second.index - first.index
    );
    return pageResult(candidates[0].text, "gmail_open_email");
  }

  const gmailBodies = Array.from(document.querySelectorAll("div.a3s.aiL"))
    .filter(isVisible)
    .map(readText)
    .filter(Boolean);
  const gmailFallbackBodies = gmailBodies.length
    ? gmailBodies
    : Array.from(document.querySelectorAll(".ii.gt"))
      .filter(isVisible)
      .map(readText)
      .filter(Boolean);
  const contentCandidates = Array.from(document.querySelectorAll("main, article"))
    .filter(isVisible)
    .map(readText)
    .filter(Boolean)
    .sort((first, second) => second.length - first.length);
  const pageText = gmailFallbackBodies.length
    ? gmailFallbackBodies.join("\n\n")
    : contentCandidates[0] || document.body?.innerText || "";
  return pageResult(pageText, "web_page");
}

function isRestrictedPage(url) {
  return /^(chrome|edge|about|view-source|chrome-extension|devtools):/i.test(url || "");
}

async function getActiveTab() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab || typeof tab.id !== "number") {
    throw new Error("Could not find the active browser tab.");
  }
  if (isRestrictedPage(tab.url)) {
    throw new Error("Chrome blocks page capture on this restricted page. Open a regular webpage and try again.");
  }
  return tab;
}

function setSelectedImage(file) {
  selectedImage = file;
  if (imagePreviewUrl) URL.revokeObjectURL(imagePreviewUrl);
  imagePreviewUrl = null;

  if (!file) {
    imagePreview.hidden = true;
    imagePreviewImage.removeAttribute("src");
    imagePreviewName.textContent = "";
    captureScreenButton.classList.remove("is-captured");
    captureScreenButton.setAttribute("aria-pressed", "false");
    return;
  }

  imagePreviewUrl = URL.createObjectURL(file);
  imagePreviewImage.src = imagePreviewUrl;
  imagePreviewName.textContent = `${file.name} · ${(file.size / 1024 / 1024).toFixed(1)} MB`;
  imagePreview.hidden = false;
  const capturedScreen = file.name.startsWith("offercheck-screen-");
  captureScreenButton.classList.toggle("is-captured", capturedScreen);
  captureScreenButton.setAttribute("aria-pressed", String(capturedScreen));
}

function resetInput() {
  inputActionVersion += 1;
  if (pageExtractionController) pageExtractionController.abort();
  pageExtractionController = null;
  offerText.value = "";
  offerFile.value = "";
  setSelectedImage(null);
  readPageButton.classList.remove("is-captured");
  readPageButton.setAttribute("aria-pressed", "false");
  updateCharacterCount();
  clearResult();
  setStatus("Paste an offer or select text on a page, then right-click it.");
}

function extractionRetryMessage(attempt) {
  setStatus(`OfferCheck is waking up; retrying page extraction (${attempt}/${PAGE_EXTRACTION_ATTEMPTS})…`);
}

async function requestPageExtraction(payload, actionVersion) {
  let lastError = null;
  for (let attempt = 1; attempt <= PAGE_EXTRACTION_ATTEMPTS; attempt += 1) {
    if (actionVersion !== inputActionVersion) {
      const cancelled = new Error("Page extraction was cancelled.");
      cancelled.name = "AbortError";
      throw cancelled;
    }
    const controller = new AbortController();
    pageExtractionController = controller;
    let timedOut = false;
    const timeoutId = window.setTimeout(() => {
      timedOut = true;
      controller.abort();
    }, PAGE_EXTRACTION_TIMEOUT_MS);
    try {
      const response = await fetch(`${API_BASE}/api/extract-offer`, {
        method: "POST",
        credentials: "omit",
        headers: {
          Accept: "application/json",
          "Content-Type": "application/json"
        },
        body: JSON.stringify(payload),
        signal: controller.signal
      });
      if ([408, 429, 502, 503, 504].includes(response.status)) {
        lastError = new Error(`OfferCheck returned HTTP ${response.status}.`);
        if (attempt < PAGE_EXTRACTION_ATTEMPTS) {
          if (actionVersion !== inputActionVersion) return null;
          extractionRetryMessage(attempt + 1);
          await new Promise((resolve) => window.setTimeout(resolve, 1200));
          continue;
        }
        throw new Error(
          `OfferCheck is temporarily unavailable (HTTP ${response.status}). This was not classified as a non-offer; retry in a moment.`
        );
      }

      const responseText = await response.text();
      let extraction;
      try {
        extraction = JSON.parse(responseText);
      } catch {
        throw new Error(readErrorBody(responseText, response.status));
      }
      if (!response.ok) {
        throw new Error(readErrorBody(responseText, response.status));
      }
      if (
        !extraction
        || typeof extraction !== "object"
        || typeof extraction.is_offer !== "boolean"
        || typeof extraction.offer_text !== "string"
        || typeof extraction.source !== "string"
        || typeof extraction.reason !== "string"
      ) {
        throw new Error("OfferCheck returned an invalid page-extraction response.");
      }
      if (extraction.source === "extractor_unavailable") {
        lastError = new Error(extraction.reason || "The page extractor is temporarily unavailable.");
        if (attempt < PAGE_EXTRACTION_ATTEMPTS) {
          if (actionVersion !== inputActionVersion) return null;
          extractionRetryMessage(attempt + 1);
          await new Promise((resolve) => window.setTimeout(resolve, 1200));
          continue;
        }
        throw new Error(`${lastError.message} This was not classified as a non-offer; retry in a moment.`);
      }
      return extraction;
    } catch (error) {
      if (error instanceof Error && error.name === "AbortError" && !timedOut) throw error;
      const isTransient = timedOut
        || error instanceof TypeError
        || (error instanceof Error && error.name === "AbortError");
      if (!isTransient) throw error;
      lastError = timedOut
        ? new Error("OfferCheck timed out while extracting the page.")
        : error;
      if (attempt < PAGE_EXTRACTION_ATTEMPTS) {
        if (actionVersion !== inputActionVersion) throw error;
        extractionRetryMessage(attempt + 1);
        await new Promise((resolve) => window.setTimeout(resolve, 1200));
        continue;
      }
      if (timedOut) {
        throw new Error("OfferCheck timed out twice while extracting the page. Retry in a moment; this was not classified as a non-offer.");
      }
      throw new Error("Could not reach OfferCheck after a retry. Check your connection and CHROME_EXTENSION_ORIGINS on Render; this was not classified as a non-offer.");
    } finally {
      window.clearTimeout(timeoutId);
      if (pageExtractionController === controller) pageExtractionController = null;
    }
  }
  throw lastError || new Error("Page extraction did not complete. Please retry.");
}

async function readCurrentPage() {
  readPageButton.disabled = true;
  inputErrorMessage.hidden = true;
  setStatus("Reading visible page text…");
  const actionVersion = inputActionVersion;

  try {
    const tab = await getActiveTab();
    const [result] = await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      func: extractVisiblePageText,
      args: [MAX_PAGE_TEXT_CHARS]
    });
    const captured = result && result.result;
    if (!captured || typeof captured.text !== "string" || !captured.text.trim()) {
      throw new Error(captured && captured.source === "gmail_inbox"
        ? "Open a Gmail message first, or capture the screen."
        : "No readable page text was found. Try selecting the offer or using a screenshot.");
    }
    if (actionVersion !== inputActionVersion) return;

    const extraction = await requestPageExtraction({
      text: captured.text,
      title: captured.title,
      url: captured.url,
      truncated: captured.truncated
    }, actionVersion);
    if (!extraction) return;
    if (actionVersion !== inputActionVersion) return;
    if (!extraction.is_offer) {
      readPageButton.classList.remove("is-captured");
      readPageButton.setAttribute("aria-pressed", "false");
      const reason = extraction.reason.trim()
        || "No job, internship, or freelance offer found on this page.";
      if ([
        "extractor_error",
        "extractor_unavailable",
        "extractor_validation"
      ].includes(extraction.source)) {
        setStatus("OfferCheck could not confirm whether this is an offer.");
        showInputError(`${reason} Paste the offer manually or capture the screen.`);
        return;
      }
      setStatus(`${reason} Paste text manually or use Capture screen.`);
      return;
    }
    const extractedText = extraction.offer_text.trim();
    if (!extractedText) {
      throw new Error("OfferCheck found an offer but returned no offer text.");
    }
    offerText.value = extractedText;
    updateCharacterCount();
    readPageButton.classList.add("is-captured");
    readPageButton.setAttribute("aria-pressed", "true");
    const shortened = captured.truncated
      ? ` Page text was limited to ${MAX_PAGE_TEXT_CHARS.toLocaleString()} characters.`
      : "";
    setStatus(`Offer letter extracted (${extractedText.length.toLocaleString()} characters).${shortened} Review it before checking.`);
  } catch (error) {
    if (actionVersion !== inputActionVersion) return;
    setStatus("Could not read this page.");
    let message = error instanceof Error
      ? error.message
      : "Page reading failed. Chrome may block access on this page.";
    showInputError(message);
  } finally {
    readPageButton.disabled = false;
  }
}

function imageFileFromDataUrl(dataUrl) {
  const separator = dataUrl.indexOf(",");
  if (separator < 0) throw new Error("Chrome returned an invalid screenshot.");

  const binary = atob(dataUrl.slice(separator + 1));
  const bytes = new Uint8Array(binary.length);
  for (let index = 0; index < binary.length; index += 1) {
    bytes[index] = binary.charCodeAt(index);
  }
  const blob = new Blob([bytes], { type: "image/png" });
  return new File([blob], `offercheck-screen-${Date.now()}.png`, {
    type: "image/png",
    lastModified: Date.now()
  });
}

async function captureCurrentScreen() {
  captureScreenButton.disabled = true;
  inputErrorMessage.hidden = true;
  setStatus("Capturing the visible tab…");
  const actionVersion = inputActionVersion;

  try {
    await getActiveTab();
    const dataUrl = await chrome.tabs.captureVisibleTab(null, { format: "png" });
    const file = imageFileFromDataUrl(dataUrl);
    if (file.size > MAX_FILE_BYTES) {
      throw new Error("This screenshot is over 10 MB. Reduce the page zoom or capture a smaller area.");
    }
    if (actionVersion !== inputActionVersion) return;

    offerFile.value = "";
    setSelectedImage(file);
    setStatus("Screen captured. Review the preview; it will be sent when you check the offer.");
  } catch (error) {
    if (actionVersion !== inputActionVersion) return;
    setStatus("Could not capture this screen.");
    showInputError(error instanceof Error
      ? error.message
      : "Chrome could not capture this tab. Try a regular webpage.");
  } finally {
    captureScreenButton.disabled = false;
  }
}

function readErrorBody(text, status) {
  try {
    const body = JSON.parse(text);
    const detail = body.detail || body.message;
    if (typeof detail === "string" && detail.trim()) return detail;
  } catch {
    if (text.trim()) return text.trim().slice(0, 300);
  }
  return `OfferCheck returned HTTP ${status}. Please try again.`;
}

function addProgressStep(event, steps) {
  const key = String(event.id || event.label || `step-${steps.size}`);
  let item = steps.get(key);
  if (!item) {
    item = document.createElement("li");
    item.className = "progress-step is-waiting";
    const indicator = document.createElement("span");
    indicator.className = "progress-step-indicator";
    indicator.setAttribute("aria-hidden", "true");
    const label = document.createElement("span");
    label.className = "progress-step-label";
    const state = document.createElement("span");
    state.className = "progress-step-state";
    item.append(indicator, label, state);
    steps.set(key, item);
    progressList.append(item);
  }

  const status = ["waiting", "running", "done", "error"].includes(event.status)
    ? event.status
    : "waiting";
  item.className = `progress-step is-${status}`;
  item.querySelector(".progress-step-label").textContent = String(event.label || "Checking offer");
  item.querySelector(".progress-step-state").textContent = {
    waiting: "Queued",
    running: "Checking",
    done: "Done",
    error: "Unavailable"
  }[status];
  item.querySelector(".progress-step-indicator").textContent = status === "done"
    ? "✓"
    : status === "error"
      ? "!"
      : "";
  progressPanel.hidden = false;
}

function normalizeVerdictLevel(verdict) {
  const normalized = String(verdict || "")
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

function verdictDetails(verdict) {
  const level = normalizeVerdictLevel(verdict);
  if (level === "HIGH_RISK") return { level, label: "High Risk", className: "high-risk" };
  if (level === "NO_RED_FLAGS_FOUND") {
    return { level, label: "Verified", className: "verified" };
  }
  return { level, label: "Ask to Confirm", className: "ask-to-confirm" };
}

function renderList(list, items, renderItem, emptyMessage = "None returned.") {
  list.replaceChildren();
  if (!items.length) {
    const empty = document.createElement("li");
    empty.textContent = emptyMessage;
    list.append(empty);
    return;
  }
  for (const item of items) list.append(renderItem(item));
}

function reportId() {
  return window.crypto && typeof window.crypto.randomUUID === "function"
    ? window.crypto.randomUUID()
    : `extension-report-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

function renderReport(report) {
  notOfferPanel.hidden = true;
  currentReport = {
    ...report,
    report_id: report.report_id || reportId(),
    created_at: report.created_at || new Date().toISOString()
  };
  report = currentReport;
  const verdict = verdictDetails(report.verdict_level);
  resultPanel.className = `result-panel verdict-${verdict.className}`;
  const badge = document.getElementById("verdictBadge");
  badge.className = `verdict-badge ${verdict.className}`.trim();
  badge.textContent = verdict.label;
  document.getElementById("resultHeadline").textContent =
    typeof report.headline === "string" ? report.headline : "Offer check complete";
  document.getElementById("resultSummary").textContent =
    typeof report.summary === "string" ? report.summary : "";

  const riskSignals = Array.isArray(report.red_flags)
    ? report.red_flags.filter((item) => typeof item === "string" && item.trim())
    : [];
  const riskSignalList = document.getElementById("riskSignals");
  riskSignalList.classList.toggle("is-empty", riskSignals.length === 0);
  renderList(riskSignalList, riskSignals, (signal) => {
    const item = document.createElement("li");
    item.className = "risk-signal";
    item.textContent = signal;
    return item;
  }, "No risk signals returned.");

  const claims = Array.isArray(report.claims) ? report.claims : [];
  renderList(document.getElementById("claimsList"), claims, (claim) => {
    const item = document.createElement("li");
    item.className = "claim-item";
    const status = document.createElement("span");
    status.className = `claim-status ${String(claim.status || "").toLowerCase()}`;
    status.textContent = claim.status === "SUPPORTED"
      ? "Supported"
      : claim.status === "CONTRADICTED"
        ? "Contradicted"
        : "Could not confirm";
    const text = document.createElement("span");
    text.textContent = String(claim.text || claim.reason || "");
    item.append(status, text);
    return item;
  });

  const sources = Array.isArray(report.sources) ? report.sources : [];
  document.getElementById("sourceCount").textContent =
    `${sources.length} source${sources.length === 1 ? "" : "s"}`;
  document.getElementById("sourceCountSummary").textContent = String(sources.length);
  renderList(document.getElementById("sourcesList"), sources, (source) => {
    const item = document.createElement("li");
    const title = String(source.title || source.domain || source.url || "Source");
    try {
      const url = new URL(source.url);
      if (!["https:", "http:"].includes(url.protocol)) throw new Error("Unsupported source protocol");
      const link = document.createElement("a");
      link.className = "source-link";
      link.href = url.href;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.textContent = title;
      item.append(link);
    } catch {
      item.textContent = title;
    }
    if (typeof source.snippet === "string" && source.snippet.trim()) {
      const snippet = document.createElement("p");
      snippet.textContent = source.snippet;
      item.append(snippet);
    }
    return item;
  });

  const renderTextItem = (value) => {
    const item = document.createElement("li");
    item.textContent = String(value);
    return item;
  };
  renderList(
    document.getElementById("cantVerifyList"),
    Array.isArray(report.cant_verify) ? report.cant_verify : [],
    renderTextItem,
    "No open questions returned."
  );
  renderList(
    document.getElementById("nextStepsList"),
    Array.isArray(report.do_this) ? report.do_this : [],
    renderTextItem
  );
  renderList(
    document.getElementById("questionsList"),
    Array.isArray(report.ask_them) ? report.ask_them : [],
    renderTextItem
  );
  const relevanceScore = document.getElementById("relevanceScore");
  relevanceScore.hidden = !Number.isInteger(report.relevance_score);
  relevanceScore.textContent = Number.isInteger(report.relevance_score)
    ? `Profile relevance: ${report.relevance_score}/100${report.relevance_summary ? ` · ${report.relevance_summary}` : ""}`
    : "";
  document.getElementById("rawReport").textContent = JSON.stringify(report, null, 2);
  saveReportButton.disabled = false;
  saveReportButton.textContent = "Save";
  saveStatus.textContent = "";
  saveStatus.className = "save-status";

  document.getElementById("notGuarantee").hidden =
    verdict.level !== "NO_RED_FLAGS_FOUND";
  hideProgressPreloader();
  resultPanel.hidden = false;
  resultPanel.scrollIntoView({ block: "nearest" });
}

function renderNotOfferResult(title, message) {
  currentReport = null;
  resultPanel.hidden = true;
  hideProgressPreloader();
  errorMessage.hidden = true;
  document.getElementById("notOfferTitle").textContent = title;
  document.getElementById("notOfferMessage").textContent = message;
  notOfferPanel.hidden = false;
  notOfferPanel.scrollIntoView({ block: "nearest" });
}

function setSaveStatus(message, kind = "") {
  saveStatus.textContent = message;
  saveStatus.className = `save-status ${kind}`.trim();
}

async function saveReport() {
  if (!currentReport) return;

  saveReportButton.disabled = true;
  saveReportButton.textContent = "Saving…";
  setSaveStatus("Checking your OfferCheck sign-in…");
  try {
    const authResponse = await fetch(`${API_BASE}/api/auth/me`, {
      credentials: "include",
      headers: { Accept: "application/json" }
    });
    if (!authResponse.ok) {
      throw new Error(`Sign-in check returned HTTP ${authResponse.status}.`);
    }

    const auth = await authResponse.json();
    if (!auth.authenticated) {
      const pendingReport = {
        id: currentReport.report_id,
        report: currentReport,
        saved: true,
        created_at: currentReport.created_at,
        timestamp: new Date().toISOString()
      };
      await chrome.storage.local.set({ [PENDING_REPORT_KEY]: pendingReport });
      await chrome.tabs.create({ url: `${API_BASE}/#offercheck-import` });
      saveReportButton.textContent = "Continue on OfferCheck";
      setSaveStatus("Sign in in the OfferCheck tab to finish saving this report.");
      return;
    }

    const response = await fetch(
      `${API_BASE}/api/reports/${encodeURIComponent(currentReport.report_id)}/save`,
      {
        method: "POST",
        credentials: "include",
        headers: {
          Accept: "application/json",
          "Content-Type": "application/json"
        },
        body: JSON.stringify({
          saved: true,
          report: currentReport,
          created_at: currentReport.created_at
        })
      }
    );
    if (!response.ok) {
      throw new Error(`Saving the report returned HTTP ${response.status}.`);
    }
    const result = await response.json();
    if (result.saved !== true || result.stored !== true) {
      throw new Error("OfferCheck account storage is unavailable. Please try again later.");
    }

    saveReportButton.textContent = "Saved to OfferCheck";
    setSaveStatus("Saved to your account. Find it in History and Saved.", "is-success");
  } catch (error) {
    saveReportButton.disabled = false;
    saveReportButton.textContent = "Save";
    const message = error instanceof TypeError
      ? "Could not connect to OfferCheck. Check CHROME_EXTENSION_ORIGINS on Render and sign in again if needed."
      : error instanceof Error
        ? error.message
        : "Could not save this report. Please try again.";
    setSaveStatus(message, "is-error");
  }
}

function buildReportSummary(report) {
  const verdict = verdictDetails(report.verdict_level).label;
  const lines = [
    `OfferCheck: ${verdict}`,
    `Summary: ${String(report.summary || report.headline || "Offer check complete").trim()}`
  ];
  const risks = Array.isArray(report.red_flags)
    ? report.red_flags.filter((item) => typeof item === "string" && item.trim())
    : [];
  lines.push(`Risk signals: ${risks.length ? risks.join("; ") : "No risk signals returned."}`);

  const claims = Array.isArray(report.claims) ? report.claims : [];
  const evidence = claims
    .slice(0, 5)
    .map((claim) => `${String(claim.status || "Could not confirm")}: ${String(claim.text || claim.reason || "").trim()}`)
    .filter((line) => !line.endsWith(":"));
  lines.push(`Evidence: ${evidence.length ? evidence.join("; ") : "No evidence checks returned."}`);

  const source = Array.isArray(report.sources)
    ? report.sources.find((item) => {
      try {
        return ["https:", "http:"].includes(new URL(item.url).protocol);
      } catch {
        return false;
      }
    })
    : null;
  lines.push(`Source: ${source ? source.url : "No source link returned."}`);
  return lines.join("\n");
}

async function copyReportSummary() {
  if (!currentReport) return;
  copySummaryButton.disabled = true;
  copyStatus.textContent = "";
  copyStatus.className = "save-status";
  try {
    await navigator.clipboard.writeText(buildReportSummary(currentReport));
    copySummaryButton.textContent = "Copied";
    copyStatus.textContent = "Summary copied to clipboard.";
    window.setTimeout(() => {
      copySummaryButton.textContent = "Copy summary";
      copySummaryButton.disabled = false;
    }, 1400);
  } catch {
    copySummaryButton.disabled = false;
    copyStatus.textContent = "Could not copy the summary. Check clipboard access and try again.";
    copyStatus.className = "save-status is-error";
  }
}

async function createPublicShareUrl(report, kind) {
  const response = await fetch(`${API_BASE}/api/reports/share`, {
    method: "POST",
    credentials: "include",
    headers: { Accept: "application/json", "Content-Type": "application/json" },
    body: JSON.stringify({ kind, report })
  });
  if (!response.ok) {
    const responseText = await response.text();
    throw new Error(readErrorBody(responseText, response.status));
  }
  const result = await response.json();
  const shareUrl = new URL(result.share_url);
  const apiUrl = new URL(API_BASE);
  if (
    shareUrl.origin !== apiUrl.origin ||
    !/^\/share\/[A-Za-z0-9_-]{20,128}\/?$/.test(shareUrl.pathname)
  ) {
    throw new Error("OfferCheck returned an invalid share link.");
  }
  return shareUrl;
}

async function copyPublicReportLink(report, kind, button, status) {
  if (!report || button.disabled) return;
  button.disabled = true;
  button.textContent = "Creating link…";
  status.className = "save-status";
  status.textContent = "Creating a public report snapshot…";
  try {
    const shareUrl = await createPublicShareUrl(report, kind);
    await navigator.clipboard.writeText(shareUrl.href);
    button.textContent = "Copied ✓";
    status.textContent = "Public report link copied.";
    window.setTimeout(() => {
      button.textContent = "Share link";
      button.disabled = false;
    }, 1600);
  } catch (error) {
    button.textContent = "Share link";
    button.disabled = false;
    status.className = "save-status is-error";
    status.textContent = error instanceof Error ? error.message : "Could not create or copy the share link.";
  }
}

async function openPrintableReport(report, kind, button, status) {
  if (!report || button.disabled) return;
  button.disabled = true;
  button.textContent = "Preparing…";
  status.className = "save-status";
  status.textContent = "Preparing the printable report…";
  try {
    const shareUrl = await createPublicShareUrl(report, kind);
    shareUrl.searchParams.set("print", "1");
    if (typeof chrome !== "undefined" && chrome.tabs && chrome.tabs.create) {
      await chrome.tabs.create({ url: shareUrl.href });
    } else {
      const tab = window.open(shareUrl.href, "_blank", "noopener,noreferrer");
      if (!tab) throw new Error("The printable report tab was blocked by the browser.");
    }
    status.textContent = "Printable report opened in a new tab.";
  } catch (error) {
    status.className = "save-status is-error";
    status.textContent = error instanceof Error ? error.message : "Could not open the printable report.";
  } finally {
    button.disabled = false;
    button.textContent = "Download PDF";
  }
}

function parseSseFrame(frame, onEvent) {
  const data = frame
    .split("\n")
    .filter((line) => line.startsWith("data:"))
    .map((line) => line.slice(5).replace(/^ /, ""))
    .join("\n");
  if (!data) return;
  onEvent(JSON.parse(data));
}

async function consumeSse(response, onEvent) {
  if (!response.body) throw new Error("The live results stream was empty. Please retry.");
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  try {
    while (true) {
      const { value, done } = await reader.read();
      buffer += decoder.decode(value, { stream: !done }).replace(/\r\n/g, "\n");
      let boundary = buffer.indexOf("\n\n");
      while (boundary !== -1) {
        parseSseFrame(buffer.slice(0, boundary), onEvent);
        buffer = buffer.slice(boundary + 2);
        boundary = buffer.indexOf("\n\n");
      }
      if (done) break;
    }
    if (buffer.trim()) parseSseFrame(buffer, onEvent);
  } finally {
    reader.releaseLock();
  }
}

function networkErrorMessage(error, timedOut) {
  if (timedOut) {
    return "Render took more than 3 minutes to respond. It may still be waking up; wait a moment and retry.";
  }
  if (error instanceof TypeError) {
    return "Could not reach Render. Check your connection and confirm this extension ID is allowed in Render's CHROME_EXTENSION_ORIGINS setting.";
  }
  return error instanceof Error ? error.message : "The analysis could not be completed. Please retry.";
}

async function analyzeOffer() {
  const text = offerText.value.trim();
  const file = selectedImage;
  if (!text && !file) {
    showInputError("Paste offer text or choose a screenshot first.");
    offerText.focus();
    return;
  }
  if (file && !ALLOWED_FILE_TYPES.has(file.type)) {
    showInputError("Choose a PNG, JPEG or WebP screenshot.");
    return;
  }
  if (file && file.size > MAX_FILE_BYTES) {
    showInputError("The screenshot must be 10 MB or smaller.");
    return;
  }

  clearResult();
  showReportView();
  setBusy(true);
  setStatus("Connecting to OfferCheck. Render may be waking up; this can take a few minutes.");
  const controller = new AbortController();
  analysisController = controller;
  analysisCancelled = false;
  let timedOut = false;
  const timeoutId = window.setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, REQUEST_TIMEOUT_MS);

  try {
    const body = new FormData();
    body.append("text", text);
    body.append("language", "simple_english");
    if (file) body.append("file", file);

    const startResponse = await fetch(`${API_BASE}/analyze`, {
      method: "POST",
      body,
      credentials: "omit",
      signal: controller.signal
    });
    if (!startResponse.ok) {
      const responseText = await startResponse.text();
      throw new Error(readErrorBody(responseText, startResponse.status));
    }

    const job = await startResponse.json();
    if (typeof job.job_id !== "string" || !job.job_id) {
      throw new Error("OfferCheck did not return an analysis job. Please retry.");
    }

    setStatus("Analysis started. Gathering live evidence…");
    const streamResponse = await fetch(`${API_BASE}/stream/${encodeURIComponent(job.job_id)}`, {
      method: "GET",
      credentials: "omit",
      headers: { Accept: "text/event-stream" },
      signal: controller.signal
    });
    if (!streamResponse.ok) {
      const responseText = await streamResponse.text();
      throw new Error(readErrorBody(responseText, streamResponse.status));
    }

    let receivedTerminalResult = false;
    const steps = new Map();
    await consumeSse(streamResponse, (event) => {
      if (event.type === "step") {
        addProgressStep(event, steps);
      } else if (event.type === "error") {
        throw new Error(String(event.message || "OfferCheck could not finish this analysis."));
      } else if (event.type === "report") {
        const report = { ...event };
        delete report.type;
        renderReport(report);
        receivedTerminalResult = true;
        setStatus("Analysis complete.");
      } else if (event.type === "not_offer") {
        if (
          event.title !== "Not an offer letter"
          || typeof event.message !== "string"
          || !event.message.trim()
        ) {
          throw new Error("OfferCheck returned an invalid non-offer result.");
        }
        renderNotOfferResult(event.title, event.message);
        receivedTerminalResult = true;
        setStatus("This input does not appear to be an offer.");
      }
    });
    if (!receivedTerminalResult) throw new Error("The live stream ended before a result arrived. Please retry.");
  } catch (error) {
    if (!analysisCancelled) {
      showError(networkErrorMessage(error, timedOut));
      setStatus("Analysis did not complete.");
    }
  } finally {
    window.clearTimeout(timeoutId);
    if (analysisController === controller) analysisController = null;
    setBusy(false);
  }
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  void analyzeOffer();
});

readPageButton.addEventListener("click", () => {
  void readCurrentPage();
});

document.getElementById("backToInputButton").addEventListener("click", () => {
  if (analysisController) {
    analysisCancelled = true;
    analysisController.abort();
    setStatus("Analysis stopped. Your offer text and screenshot are still here.");
  }
  errorMessage.hidden = true;
  hideProgressPreloader();
  showInputView();
  setBusy(false);
});

captureScreenButton.addEventListener("click", () => {
  void captureCurrentScreen();
});

offerText.addEventListener("input", () => {
  updateCharacterCount();
  readPageButton.classList.remove("is-captured");
  readPageButton.setAttribute("aria-pressed", "false");
});

offerFile.addEventListener("change", () => {
  const file = offerFile.files && offerFile.files[0];
  setSelectedImage(file || null);
  if (file) {
    inputErrorMessage.hidden = true;
    setStatus("Screenshot selected. It will be sent when you check the offer.");
  }
});

document.getElementById("removeImageButton").addEventListener("click", () => {
  offerFile.value = "";
  setSelectedImage(null);
  setStatus("Screenshot removed.");
});

clearInputButton.addEventListener("click", resetInput);

copySummaryButton.addEventListener("click", () => {
  void copyReportSummary();
});
shareOfferLinkButton.addEventListener("click", () => {
  void copyPublicReportLink(currentReport, "offer", shareOfferLinkButton, offerShareStatus);
});
downloadOfferPdfButton.addEventListener("click", () => {
  void openPrintableReport(currentReport, "offer", downloadOfferPdfButton, offerPdfStatus);
});

saveReportButton.addEventListener("click", () => {
  void saveReport();
});

document.getElementById("openOfferCheck").addEventListener("click", () => {
  chrome.tabs.create({ url: `${API_BASE}/` });
});

window.addEventListener("pagehide", () => {
  if (imagePreviewUrl) URL.revokeObjectURL(imagePreviewUrl);
  if (jobImagePreviewUrl) URL.revokeObjectURL(jobImagePreviewUrl);
});

/* ==================== JOB POST [BETA] MODE ==================== */
const modeOfferBtn = document.getElementById("modeOfferBtn");
const modeJobPostBtn = document.getElementById("modeJobPostBtn");
const jobInputView = document.getElementById("jobInputView");
const jobReportView = document.getElementById("jobReportView");
const jobForm = document.getElementById("jobForm");
const jobText = document.getElementById("jobText");
const jobFile = document.getElementById("jobFile");
const jobCharacterCount = document.getElementById("jobCharacterCount");
const jobImagePreview = document.getElementById("jobImagePreview");
const jobImagePreviewImage = document.getElementById("jobImagePreviewImage");
const jobImagePreviewName = document.getElementById("jobImagePreviewName");
const checkJobButton = document.getElementById("checkJobButton");
const checkJobButtonLabel = checkJobButton.querySelector("span");
const readJobPageButton = document.getElementById("readJobPageButton");
const captureJobScreenButton = document.getElementById("captureJobScreenButton");
const clearJobInputButton = document.getElementById("clearJobInputButton");
const jobStatusMessage = document.getElementById("jobStatusMessage");
const jobInputErrorMessage = document.getElementById("jobInputErrorMessage");
const jobErrorMessage = document.getElementById("jobErrorMessage");
const jobProgressSlot = document.getElementById("jobProgressSlot");
const jobResultPanel = document.getElementById("jobResultPanel");
const saveJobButton = document.getElementById("saveJobButton");
const shareJobLinkButton = document.getElementById("shareJobLinkButton");
const downloadJobPdfButton = document.getElementById("downloadJobPdfButton");
const jobShareStatus = document.getElementById("jobShareStatus");
const jobPdfStatus = document.getElementById("jobPdfStatus");
const savedJobsToggle = document.getElementById("savedJobsToggle");
const savedJobsCount = document.getElementById("savedJobsCount");
const savedJobsDrawer = document.getElementById("savedJobsDrawer");
const savedJobsList = document.getElementById("savedJobsList");
const savedJobsStatus = document.getElementById("savedJobsStatus");
const copyJobTakeawaysButton = document.getElementById("copyJobTakeawaysButton");
const jobSaveStatus = document.getElementById("jobSaveStatus");
const jobCopyStatus = document.getElementById("jobCopyStatus");

let activeMode = "offer";
let jobSelectedImage = null;
let jobImagePreviewUrl = null;
let jobActiveUrl = "";
let currentJobReport = null;
let jobAnalysisController = null;
let jobAnalysisCancelled = false;

function restoreOfferProgressHost() {
  if (progressPanel.parentElement !== reportView) {
    reportView.insertBefore(progressPanel, notOfferPanel);
  }
}

function setMode(mode) {
  activeMode = mode === "job" ? "job" : "offer";
  const isJob = activeMode === "job";
  modeOfferBtn.classList.toggle("is-active", !isJob);
  modeOfferBtn.setAttribute("aria-selected", String(!isJob));
  modeJobPostBtn.classList.toggle("is-active", isJob);
  modeJobPostBtn.setAttribute("aria-selected", String(isJob));

  if (isJob) {
    inputView.hidden = true;
    reportView.hidden = true;
    if (currentJobReport && !jobResultPanel.hidden) {
      jobInputView.hidden = true;
      jobReportView.hidden = false;
    } else {
      jobReportView.hidden = true;
      jobInputView.hidden = false;
    }
  } else {
    restoreOfferProgressHost();
    jobInputView.hidden = true;
    jobReportView.hidden = true;
    if (currentReport && !resultPanel.hidden) {
      inputView.hidden = true;
      reportView.hidden = false;
    } else {
      reportView.hidden = true;
      inputView.hidden = false;
    }
  }
}

function setJobStatus(message) {
  jobStatusMessage.textContent = message;
}

function setJobBusy(busy) {
  checkJobButton.disabled = busy;
  checkJobButtonLabel.textContent = busy ? "Checking…" : "Check job post →";
}

function updateJobCharacterCount() {
  const count = jobText.value.length;
  jobCharacterCount.textContent = `${count.toLocaleString()} character${count === 1 ? "" : "s"}`;
}

function setJobSelectedImage(file) {
  if (jobImagePreviewUrl) {
    URL.revokeObjectURL(jobImagePreviewUrl);
    jobImagePreviewUrl = null;
  }
  jobSelectedImage = file || null;
  if (!jobSelectedImage) {
    jobImagePreview.hidden = true;
    jobImagePreviewImage.removeAttribute("src");
    jobImagePreviewName.textContent = "";
    captureJobScreenButton.classList.remove("is-captured");
    captureJobScreenButton.setAttribute("aria-pressed", "false");
    return;
  }
  jobImagePreviewUrl = URL.createObjectURL(jobSelectedImage);
  jobImagePreviewImage.src = jobImagePreviewUrl;
  jobImagePreviewName.textContent = `${jobSelectedImage.name} (${formatFileSize(jobSelectedImage.size)})`;
  jobImagePreview.hidden = false;
}

function clearJobResult() {
  currentJobReport = null;
  jobResultPanel.hidden = true;
  jobErrorMessage.hidden = true;
  jobInputErrorMessage.hidden = true;
  hideProgressPreloader();
  saveJobButton.disabled = false;
  saveJobButton.textContent = "Save job";
  jobSaveStatus.textContent = "";
  jobSaveStatus.className = "save-status";
  shareJobLinkButton.disabled = false;
  shareJobLinkButton.textContent = "Share link";
  downloadJobPdfButton.disabled = false;
  jobShareStatus.textContent = "";
  jobShareStatus.className = "save-status";
  jobPdfStatus.textContent = "";
  jobPdfStatus.className = "save-status";
  copyJobTakeawaysButton.disabled = false;
  copyJobTakeawaysButton.textContent = "Copy takeaways";
  jobCopyStatus.textContent = "";
  jobCopyStatus.className = "save-status";
}

function normalizeSavedJobs(value) {
  if (!Array.isArray(value)) return [];
  return value
    .filter(item => item && typeof item === "object" && typeof item.id === "string" && item.report)
    .slice(0, MAX_SAVED_JOBS);
}

async function readSavedJobs() {
  try {
    if (typeof chrome !== "undefined" && chrome.storage && chrome.storage.local) {
      const stored = await chrome.storage.local.get(SAVED_JOBS_KEY);
      return normalizeSavedJobs(stored[SAVED_JOBS_KEY]);
    }
  } catch (chromeError) {
    try {
      const fallback = JSON.parse(localStorage.getItem(SAVED_JOBS_KEY) || "[]");
      return normalizeSavedJobs(fallback);
    } catch (localError) {
      throw new Error("Saved jobs could not be read from extension or browser storage.");
    }
  }

  try {
    const fallback = JSON.parse(localStorage.getItem(SAVED_JOBS_KEY) || "[]");
    return normalizeSavedJobs(fallback);
  } catch (error) {
    throw new Error("Saved jobs could not be read from browser storage.");
  }
}

async function writeSavedJobs(jobs) {
  const boundedJobs = normalizeSavedJobs(jobs);
  try {
    if (typeof chrome !== "undefined" && chrome.storage && chrome.storage.local) {
      await chrome.storage.local.set({ [SAVED_JOBS_KEY]: boundedJobs });
      return;
    }
  } catch (chromeError) {
    try {
      localStorage.setItem(SAVED_JOBS_KEY, JSON.stringify(boundedJobs));
      return;
    } catch (localError) {
      throw new Error("Saved jobs could not be written to extension or browser storage.");
    }
  }

  try {
    localStorage.setItem(SAVED_JOBS_KEY, JSON.stringify(boundedJobs));
  } catch (error) {
    throw new Error("Saved jobs could not be written to browser storage.");
  }
}

function renderSavedJobs(jobs) {
  savedJobsCount.textContent = String(jobs.length);
  savedJobsList.replaceChildren();

  if (!jobs.length) {
    const empty = document.createElement("p");
    empty.className = "saved-job-empty";
    empty.textContent = "No saved jobs yet";
    savedJobsList.append(empty);
    return;
  }

  for (const job of jobs) {
    const card = document.createElement("article");
    card.className = "saved-job-card";

    const openReport = document.createElement("button");
    openReport.className = "saved-job-open";
    openReport.type = "button";
    openReport.setAttribute("aria-label", `Open ${job.title || job.role || "saved job"} report`);
    const title = document.createElement("strong");
    title.textContent = job.title || job.role || "Role not listed";
    const meta = document.createElement("span");
    meta.className = "saved-job-meta";
    const company = document.createElement("span");
    company.textContent = job.company || "Company not listed";
    const verdict = document.createElement("span");
    const worthApplying = job.verdict === "Worth Applying";
    verdict.className = `saved-job-verdict${worthApplying ? " is-worth" : ""}`;
    verdict.textContent = worthApplying ? "Worth Applying" : "Check Carefully";
    const score = document.createElement("span");
    const fitScore = Number.isFinite(Number(job.fit_score)) ? Number(job.fit_score) : 0;
    score.textContent = `${fitScore}/100`;
    meta.append(company, verdict, score);
    openReport.append(title, meta);
    openReport.addEventListener("click", () => openSavedJob(job));

    const actions = document.createElement("div");
    actions.className = "saved-job-actions";
    const openUrl = document.createElement("button");
    openUrl.className = "saved-job-action";
    openUrl.type = "button";
    openUrl.textContent = "↗";
    openUrl.title = "Open job URL";
    openUrl.setAttribute("aria-label", "Open job URL");
    openUrl.disabled = !getSafeJobUrl(job.url);
    openUrl.addEventListener("click", () => { void openSavedJobUrl(job.url); });
    const remove = document.createElement("button");
    remove.className = "saved-job-action";
    remove.type = "button";
    remove.textContent = "×";
    remove.title = "Remove saved job";
    remove.setAttribute("aria-label", "Remove saved job");
    remove.addEventListener("click", () => { void removeSavedJob(job.id); });
    actions.append(openUrl, remove);
    card.append(openReport, actions);
    savedJobsList.append(card);
  }
}

async function refreshSavedJobs() {
  try {
    const jobs = await readSavedJobs();
    savedJobsStatus.textContent = "";
    savedJobsStatus.className = "save-status";
    renderSavedJobs(jobs);
    await refreshJobSaveButton(jobs);
  } catch (error) {
    savedJobsList.replaceChildren();
    savedJobsStatus.className = "save-status is-error";
    savedJobsStatus.textContent = error instanceof Error ? error.message : "Could not load saved jobs.";
  }
}

function getSafeJobUrl(value) {
  if (typeof value !== "string" || !value.trim()) return "";
  try {
    const url = new URL(value);
    return url.protocol === "https:" || url.protocol === "http:" ? url.href : "";
  } catch (error) {
    return "";
  }
}

async function openSavedJobUrl(value) {
  const url = getSafeJobUrl(value);
  if (!url) return;
  try {
    if (typeof chrome !== "undefined" && chrome.tabs && chrome.tabs.create) {
      await chrome.tabs.create({ url });
    } else {
      window.open(url, "_blank", "noopener,noreferrer");
    }
  } catch (error) {
    savedJobsStatus.className = "save-status is-error";
    savedJobsStatus.textContent = "Could not open this job URL.";
  }
}

function openSavedJob(job) {
  if (!job || !job.report) return;
  savedJobsDrawer.hidden = true;
  savedJobsToggle.setAttribute("aria-expanded", "false");
  setMode("job");
  jobInputView.hidden = true;
  jobReportView.hidden = false;
  renderJobReport({ ...job.report, url: job.url || job.report.url || "" });
}

async function removeSavedJob(id) {
  try {
    const jobs = await readSavedJobs();
    await writeSavedJobs(jobs.filter(job => job.id !== id));
    savedJobsStatus.textContent = "";
    await refreshSavedJobs();
  } catch (error) {
    savedJobsStatus.className = "save-status is-error";
    savedJobsStatus.textContent = error instanceof Error ? error.message : "Could not remove this saved job.";
  }
}

async function refreshJobSaveButton(jobs = null) {
  if (!currentJobReport) return;
  try {
    const savedJobs = jobs || await readSavedJobs();
    const isSaved = savedJobs.some(job => job.id === currentJobReport.report_id);
    saveJobButton.textContent = isSaved ? "Saved job" : "Save job";
  } catch (error) {
    saveJobButton.textContent = "Save job";
    jobSaveStatus.className = "save-status is-error";
    jobSaveStatus.textContent = error instanceof Error ? error.message : "Could not read saved jobs.";
  }
}

function resetJobInput() {
  if (jobAnalysisController) {
    jobAnalysisCancelled = true;
    jobAnalysisController.abort();
  }
  jobText.value = "";
  jobFile.value = "";
  jobActiveUrl = "";
  setJobSelectedImage(null);
  readJobPageButton.classList.remove("is-captured");
  readJobPageButton.setAttribute("aria-pressed", "false");
  updateJobCharacterCount();
  clearJobResult();
  setJobStatus("Paste a job post, LinkedIn/Internshala URL, or read the active page.");
}

async function readJobPage() {
  readJobPageButton.disabled = true;
  jobInputErrorMessage.hidden = true;
  setJobStatus("Reading active job page…");
  const actionVersion = inputActionVersion;
  try {
    const tab = await getActiveTab();
    const [result] = await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      func: extractVisiblePageText,
      args: [MAX_PAGE_TEXT_CHARS]
    });
    const captured = result && result.result;
    if (!captured || typeof captured.text !== "string" || !captured.text.trim()) {
      throw new Error("No readable text found on this page. Paste the job description or capture the screen.");
    }
    if (actionVersion !== inputActionVersion) return;

    setJobStatus("Extracting job post details…");
    const extraction = await requestPageExtraction({
      text: captured.text,
      title: captured.title || "",
      url: captured.url || "",
      truncated: Boolean(captured.truncated),
      mode: "job"
    }, actionVersion);
    if (!extraction || actionVersion !== inputActionVersion) return;

    if (!extraction.is_offer || !String(extraction.offer_text || "").trim()) {
      readJobPageButton.classList.remove("is-captured");
      readJobPageButton.setAttribute("aria-pressed", "false");
      const reason = String(extraction.reason || "").trim()
        || "No job or internship posting found on this page.";
      setJobStatus(reason);
      jobInputErrorMessage.textContent = `${reason} Paste the job description manually or use Capture screen.`;
      jobInputErrorMessage.hidden = false;
      return;
    }

    jobActiveUrl = captured.url || "";
    jobText.value = extraction.offer_text.trim();
    updateJobCharacterCount();
    readJobPageButton.classList.add("is-captured");
    readJobPageButton.setAttribute("aria-pressed", "true");
    setJobStatus(`Job post extracted (${jobText.value.length.toLocaleString()} characters). Review before checking.`);
  } catch (error) {
    if (actionVersion !== inputActionVersion) return;
    setJobStatus("Could not read this page.");
    jobInputErrorMessage.textContent = error instanceof Error ? error.message : "Could not read this page.";
    jobInputErrorMessage.hidden = false;
  } finally {
    readJobPageButton.disabled = false;
  }
}

async function captureJobScreen() {
  captureJobScreenButton.disabled = true;
  jobInputErrorMessage.hidden = true;
  setJobStatus("Capturing visible tab…");
  try {
    const tab = await getActiveTab();
    const dataUrl = await chrome.tabs.captureVisibleTab(tab.windowId, { format: "png" });
    if (!dataUrl || !dataUrl.startsWith("data:image/png;base64,")) {
      throw new Error("Could not capture a screenshot of this tab.");
    }
    const blob = await (await fetch(dataUrl)).blob();
    const file = new File([blob], "job-post-screenshot.png", { type: "image/png" });
    setJobSelectedImage(file);
    captureJobScreenButton.classList.add("is-captured");
    captureJobScreenButton.setAttribute("aria-pressed", "true");
    setJobStatus("Screenshot captured. Click Check job post → to analyze.");
  } catch (error) {
    setJobStatus("Could not capture this tab.");
    jobInputErrorMessage.textContent = error instanceof Error ? error.message : "Could not capture this tab.";
    jobInputErrorMessage.hidden = false;
  } finally {
    captureJobScreenButton.disabled = false;
  }
}

function renderJobSignalPill(el, text, variant) {
  el.textContent = text;
  el.className = `job-signal-pill ${variant || ""}`.trim();
}

function renderJobSkills(container, skills, chipClass, emptyLabel) {
  container.replaceChildren();
  if (!Array.isArray(skills) || !skills.length) {
    const empty = document.createElement("span");
    empty.className = "job-chip-none";
    empty.textContent = emptyLabel;
    container.append(empty);
    return;
  }
  for (const skill of skills) {
    const chip = document.createElement("span");
    chip.className = chipClass;
    chip.textContent = skill;
    container.append(chip);
  }
}

function renderJobReport(data) {
  const isWorth = data.verdict_level === "WORTH_APPLYING";
  const score = Number.isInteger(data.fit_score) ? Math.max(0, Math.min(100, data.fit_score)) : 0;
  currentJobReport = {
    ...data,
    report_id: data.report_id || reportId(),
    created_at: data.created_at || new Date().toISOString()
  };

  const badge = document.getElementById("jobVerdictBadge");
  badge.className = `verdict-badge ${isWorth ? "verified" : "ask-to-confirm"}`;
  badge.textContent = data.verdict_label || (isWorth ? "Worth Applying" : "Check Carefully");

  document.getElementById("jobFitScore").textContent = `${score} / 100`;
  const bar = document.getElementById("jobFitBar");
  bar.setAttribute("aria-valuenow", String(score));
  const fill = document.getElementById("jobFitBarFill");
  fill.style.width = `${Math.max(score, 4)}%`;
  fill.className = `job-fit-bar-fill ${isWorth && score >= 60 ? "" : "is-confirm"}`.trim();

  document.getElementById("jobResultHeadline").textContent = data.headline || "Job post evaluated";
  document.getElementById("jobResultSummary").textContent = data.summary || "";

  const signals = data.signals || {};
  const verified = signals.company_verified === "Confirmed";
  renderJobSignalPill(
    document.getElementById("jobCompanyVerified"),
    signals.company_verified || "Could not confirm",
    verified ? "is-verified" : "is-confirm"
  );
  const freshness = signals.posting_freshness || "Unknown";
  renderJobSignalPill(
    document.getElementById("jobPostingFreshness"),
    freshness,
    freshness.toLowerCase().includes("active") ? "is-verified" : ""
  );
  const feeRisk = signals.fee_risk || "None found";
  renderJobSignalPill(
    document.getElementById("jobFeeRisk"),
    feeRisk,
    feeRisk === "None found" ? "" : "is-risk"
  );

  renderJobSkills(
    document.getElementById("jobMatchedSkills"),
    data.matched_skills,
    "job-chip-match",
    "None matched"
  );
  renderJobSkills(
    document.getElementById("jobMissingSkills"),
    data.missing_skills,
    "job-chip-missing",
    "None missing"
  );

  hideProgressPreloader();
  jobResultPanel.hidden = false;
  jobResultPanel.scrollIntoView({ block: "nearest" });
  void refreshJobSaveButton();
}

async function analyzeJobPost() {
  const text = jobText.value.trim();
  const file = jobSelectedImage;
  if (!text && !file) {
    jobInputErrorMessage.textContent = "Paste a job description, URL, or attach a screenshot first.";
    jobInputErrorMessage.hidden = false;
    jobText.focus();
    return;
  }

  clearJobResult();
  jobInputView.hidden = true;
  jobReportView.hidden = false;
  jobProgressSlot.append(progressPanel);
  const jobSteps = new Map();
  addProgressStep({ id: "job_extract", label: "Extracting role, skills & signals", status: "running" }, jobSteps);
  addProgressStep({ id: "job_search", label: "Checking company legitimacy via You.com", status: "waiting" }, jobSteps);
  addProgressStep({ id: "job_fit", label: "Scoring profile skill match", status: "waiting" }, jobSteps);
  setJobBusy(true);

  const controller = new AbortController();
  jobAnalysisController = controller;
  jobAnalysisCancelled = false;
  let timedOut = false;
  const timeoutId = window.setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, REQUEST_TIMEOUT_MS);

  try {
    const body = new FormData();
    if (text) body.append("text", text);
    if (jobActiveUrl) body.append("url", jobActiveUrl);
    else if (/^https?:\/\//i.test(text)) body.append("url", text);
    if (file) body.append("file", file, file.name);

    const response = await fetch(`${API_BASE}/api/analyze-job`, {
      method: "POST",
      credentials: "include",
      body,
      signal: controller.signal
    });
    if (!response.ok) {
      const responseText = await response.text();
      throw new Error(readErrorBody(responseText, response.status));
    }
    const data = await response.json();
    addProgressStep({ id: "job_extract", label: "Extracting role, skills & signals", status: "done" }, jobSteps);
    addProgressStep({ id: "job_search", label: "Checking company legitimacy via You.com", status: "done" }, jobSteps);
    addProgressStep({ id: "job_fit", label: "Scoring profile skill match", status: "done" }, jobSteps);
    renderJobReport(data);
    setJobStatus("Job post check complete.");
  } catch (error) {
    hideProgressPreloader();
    if (!jobAnalysisCancelled) {
      jobErrorMessage.textContent = networkErrorMessage(error, timedOut);
      jobErrorMessage.hidden = false;
      setJobStatus("Job post check did not complete.");
    }
  } finally {
    window.clearTimeout(timeoutId);
    if (jobAnalysisController === controller) jobAnalysisController = null;
    setJobBusy(false);
  }
}

function accountJobReportPayload(report) {
  return {
    verdict_level: report.verdict_level === "WORTH_APPLYING" ? "NO_RED_FLAGS_FOUND" : "UNVERIFIED",
    headline: report.headline,
    summary: report.summary,
    relevance_score: report.fit_score,
    relevance_summary: `Job Post [BETA] · Company: ${report.signals?.company_verified || "Unknown"}`,
    matched_roles: report.role ? [report.role] : [],
    skill_matches: report.matched_skills || [],
    gaps_or_flags: report.missing_skills || [],
    sources: report.sources || [],
    report_id: report.report_id,
    created_at: report.created_at
  };
}

async function syncJobReportToAccount(job, saved) {
  try {
    const authResponse = await fetch(`${API_BASE}/api/auth/me`, {
      credentials: "include",
      headers: { Accept: "application/json" }
    });
    if (!authResponse.ok) throw new Error(`Sign-in check returned HTTP ${authResponse.status}.`);
    const auth = await authResponse.json();
    if (!auth.authenticated) return false;

    const response = await fetch(
      `${API_BASE}/api/reports/${encodeURIComponent(job.id)}/save`,
      {
        method: "POST",
        credentials: "include",
        headers: { Accept: "application/json", "Content-Type": "application/json" },
        body: JSON.stringify({
          saved,
          report: saved ? accountJobReportPayload(job.report) : null,
          created_at: job.saved_at
        })
      }
    );
    if (!response.ok) throw new Error(`Account save returned HTTP ${response.status}.`);
    const result = await response.json();
    if (result.saved !== saved || result.stored !== true) {
      throw new Error("OfferCheck account storage is unavailable.");
    }
    return true;
  } catch (error) {
    throw new Error(error instanceof Error ? error.message : "Could not sync this job to your account.");
  }
}

function getCurrentJobUrl() {
  const candidate = currentJobReport?.url || jobActiveUrl ||
    (/^https?:\/\//i.test(jobText.value.trim())
      ? jobText.value.trim()
      : (jobText.value.match(/https?:\/\/[^\s<>"']+/i) || [""])[0].replace(/[),.;]+$/, ""));
  return getSafeJobUrl(candidate);
}

async function saveJobReport() {
  if (!currentJobReport) return;
  saveJobButton.disabled = true;
  saveJobButton.textContent = "Saving…";
  jobSaveStatus.className = "save-status";
  jobSaveStatus.textContent = "";

  try {
    const jobs = await readSavedJobs();
    const existing = jobs.find(job => job.id === currentJobReport.report_id);
    if (existing) {
      await writeSavedJobs(jobs.filter(job => job.id !== existing.id));
      renderSavedJobs(jobs.filter(job => job.id !== existing.id));
      saveJobButton.textContent = "Save job";
      jobSaveStatus.textContent = "Removed from this device's saved jobs.";
      try {
        if (await syncJobReportToAccount(existing, false)) {
          jobSaveStatus.textContent = "Removed from this device and your account.";
        }
      } catch (error) {
        jobSaveStatus.className = "save-status is-error";
        jobSaveStatus.textContent = `Removed locally; account sync failed: ${error.message}`;
      }
      await refreshJobSaveButton();
    } else {
      const report = { ...currentJobReport, url: getCurrentJobUrl() };
      const entry = {
        id: report.report_id,
        title: report.role || "Role not listed",
        role: report.role || "Role not listed",
        company: report.company || "Company not listed",
        verdict: report.verdict_label || (report.verdict_level === "WORTH_APPLYING" ? "Worth Applying" : "Check Carefully"),
        fit_score: Number.isFinite(Number(report.fit_score)) ? Number(report.fit_score) : 0,
        url: report.url,
        saved_at: new Date().toISOString(),
        report
      };
      const updatedJobs = [entry, ...jobs.filter(job => job.id !== entry.id)].slice(0, MAX_SAVED_JOBS);
      await writeSavedJobs(updatedJobs);
      renderSavedJobs(updatedJobs);
      saveJobButton.textContent = "Saved ✓";
      jobSaveStatus.textContent = "Saved on this device.";
      window.setTimeout(() => {
        if (currentJobReport && currentJobReport.report_id === entry.id) {
          void refreshJobSaveButton();
        }
      }, 1600);
      try {
        if (await syncJobReportToAccount(entry, true)) {
          jobSaveStatus.className = "save-status is-success";
          jobSaveStatus.textContent = "Saved on this device and your account.";
        }
      } catch (error) {
        jobSaveStatus.className = "save-status is-error";
        jobSaveStatus.textContent = `Saved locally; account sync failed: ${error.message}`;
      }
    }
  } catch (error) {
    saveJobButton.textContent = "Save job";
    jobSaveStatus.className = "save-status is-error";
    jobSaveStatus.textContent = error instanceof Error ? error.message : "Could not update saved jobs.";
  } finally {
    saveJobButton.disabled = false;
  }
}

async function copyJobTakeaways() {
  if (!currentJobReport) return;
  const matched = (currentJobReport.matched_skills || []).join(", ") || "None";
  const missing = (currentJobReport.missing_skills || []).join(", ") || "None";
  const text = [
    `OfferCheck Job Post [BETA]: ${currentJobReport.verdict_label} (${currentJobReport.fit_score}/100)`,
    `${currentJobReport.headline} — ${currentJobReport.summary}`,
    `Company verified: ${currentJobReport.signals?.company_verified || "Unknown"}`,
    `Matched skills: ${matched}`,
    `Missing skills: ${missing}`
  ].join("\n");
  try {
    await navigator.clipboard.writeText(text);
    copyJobTakeawaysButton.textContent = "Copied";
    jobCopyStatus.className = "save-status is-success";
    jobCopyStatus.textContent = "Takeaways copied to clipboard.";
  } catch {
    jobCopyStatus.className = "save-status is-error";
    jobCopyStatus.textContent = "Could not copy takeaways.";
  }
}

modeOfferBtn.addEventListener("click", () => setMode("offer"));
modeJobPostBtn.addEventListener("click", () => setMode("job"));
jobForm.addEventListener("submit", (event) => {
  event.preventDefault();
  void analyzeJobPost();
});
jobText.addEventListener("input", () => {
  updateJobCharacterCount();
  readJobPageButton.classList.remove("is-captured");
  readJobPageButton.setAttribute("aria-pressed", "false");
});
jobFile.addEventListener("change", () => {
  const file = jobFile.files && jobFile.files[0];
  setJobSelectedImage(file || null);
  if (file) {
    jobInputErrorMessage.hidden = true;
    setJobStatus("Screenshot selected. Click Check job post → to analyze.");
  }
});
document.getElementById("removeJobImageButton").addEventListener("click", () => {
  jobFile.value = "";
  setJobSelectedImage(null);
  setJobStatus("Screenshot removed.");
});
clearJobInputButton.addEventListener("click", resetJobInput);
savedJobsToggle.addEventListener("click", () => {
  const isOpening = savedJobsDrawer.hidden;
  savedJobsToggle.setAttribute("aria-expanded", String(isOpening));
  savedJobsDrawer.hidden = !isOpening;
  if (isOpening) void refreshSavedJobs();
});
readJobPageButton.addEventListener("click", () => { void readJobPage(); });
captureJobScreenButton.addEventListener("click", () => { void captureJobScreen(); });
document.getElementById("backToJobInputButton").addEventListener("click", () => {
  if (jobAnalysisController) {
    jobAnalysisCancelled = true;
    jobAnalysisController.abort();
    setJobStatus("Job post check stopped.");
  }
  jobErrorMessage.hidden = true;
  hideProgressPreloader();
  jobReportView.hidden = true;
  jobInputView.hidden = false;
  setJobBusy(false);
});
saveJobButton.addEventListener("click", () => { void saveJobReport(); });
copyJobTakeawaysButton.addEventListener("click", () => { void copyJobTakeaways(); });
shareJobLinkButton.addEventListener("click", () => {
  void copyPublicReportLink(currentJobReport, "job_post", shareJobLinkButton, jobShareStatus);
});
downloadJobPdfButton.addEventListener("click", () => {
  void openPrintableReport(currentJobReport, "job_post", downloadJobPdfButton, jobPdfStatus);
});
updateJobCharacterCount();
void refreshSavedJobs();

updateCharacterCount();
void refreshAuthStatus();
void loadSelectedText();
