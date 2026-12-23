const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const root = path.resolve(__dirname, "..", "..");
const appSource = fs.readFileSync(path.join(root, "frontend", "app.js"), "utf8");
const popupSource = fs.readFileSync(path.join(root, "extension", "popup.js"), "utf8");

function getFunctionSource(source, name) {
  const start = source.indexOf(`function ${name}(`);
  const asyncStart = source.indexOf(`async function ${name}(`);
  const functionStart = start < 0 || (asyncStart >= 0 && asyncStart < start)
    ? asyncStart
    : start;
  assert.notEqual(functionStart, -1, `${name} exists in source`);
  const nextFunction = source.slice(functionStart).search(/\n(?:async )?function /);
  const end = nextFunction < 0
    ? source.length
    : functionStart + nextFunction + 1;
  return source.slice(functionStart, end);
}

function classList() {
  const values = new Set();
  return {
    add: value => values.add(value),
    remove: value => values.delete(value),
    contains: value => values.has(value),
    toggle(value, force) {
      if (force === undefined ? !values.has(value) : force) values.add(value);
      else values.delete(value);
    }
  };
}

function element() {
  return {
    classList: classList(),
    style: {},
    dataset: {},
    textContent: "",
    innerHTML: "",
    className: "",
    children: [],
    replaceChildren(...children) { this.children = children; },
    append(...children) { this.children.push(...children); },
    appendChild(child) { this.children.push(child); },
    addEventListener() {},
    querySelector() { return null; },
    querySelectorAll() { return []; }
  };
}

function makeContext() {
  const elements = new Map();
  const getElementById = id => {
    if (!elements.has(id)) elements.set(id, element());
    return elements.get(id);
  };
  const document = {
    getElementById,
    createElement: () => element(),
    createTextNode: text => ({ textContent: text }),
    querySelector: () => null,
    querySelectorAll: () => []
  };
  const localStorageValues = new Map();
  const context = {
    document,
    window: {
      EventSource: null,
      location: { hash: "", pathname: "/", search: "" },
      history: { replaceState() { context.window.location.hash = ""; } }
    },
    EventSource: null,
    console,
    Date,
    Math,
    JSON,
    encodeURIComponent,
    clearTimeout,
    setTimeout,
    currentReport: null,
    currentReportId: "",
    reportAvailable: false,
    activeDemoPreset: null,
    attachedFile: null,
    currentAuthUser: { id: "test-user" },
    authStateReady: true,
    EXTENSION_PENDING_REPORT_KEY: "offercheck-extension-pending-report-v1",
    OFFER_CHECK_EXTENSION_ID: "mkpacickekcohnkpkjhdihneeaccifpj",
    EXTENSION_IMPORT_HASH: "#offercheck-import",
    offerText: { value: "Offer text" },
    localStorage: {
      getItem: key => localStorageValues.get(key) || null,
      setItem: (key, value) => localStorageValues.set(key, value),
      removeItem: key => localStorageValues.delete(key)
    },
    investigatingView: element(),
    resultView: element(),
    savedTab: { classList: classList() },
    setActiveView: view => { context.activeView = view; },
    setAnalysisRunning: value => { context.analysisRunning = value; },
    clearFileAttachment() {},
    saveDemoReport() {},
    highlightOffer: () => "Offer",
    renderVerdict() {},
    renderRelevance() {},
    renderClaims() {},
    renderActions() {},
    isReportSaved: id => context.savedIds.has(id),
    persistReport() {},
    createReportId: () => "generated-report-id",
    showCachedDemoFallback: () => false,
    updateFileAttachmentStatus() {},
    refreshAuthState: async () => {},
    openSaveLoginPrompt() {},
    localStorageKey: key => key,
    readLocalReports: () => context.localReports,
    writeLocalReports: reports => { context.localReports = reports; },
    loadReportLists: async () => {},
    savedIds: new Set(),
    localReports: [],
    fetch: async () => ({
      ok: true,
      status: 200,
      json: async () => ({ stored: true, saved: false })
    })
  };
  vm.createContext(context);
  const sources = [
    "normalizeVerdictLevel",
    "verdictPresentation",
    "verdictName",
    "isJobPostReport",
    "loadReportLists",
    "formatReportDate",
    "connectLiveSteps",
    "renderNotOfferResult",
    "renderLiveReport",
    "toggleReportSaved",
    "sendOfferCheckExtensionMessage",
    "importExtensionReportHandoff",
    "readPendingExtensionReport",
    "savePendingExtensionReportIfAuthenticated"
  ].map(name => getFunctionSource(appSource, name));
  vm.runInContext(
    `${sources.join("\n")}\nglobalThis.testApi = { normalizeVerdictLevel, verdictPresentation, verdictName, loadReportLists, connectLiveSteps, renderNotOfferResult, renderLiveReport, toggleReportSaved, importExtensionReportHandoff, readPendingExtensionReport, savePendingExtensionReportIfAuthenticated };`,
    context
  );
  return { context, elements, getElementById, localStorageValues };
}

test("Web verdict labels normalize current and legacy values", () => {
  const { context } = makeContext();
  const expected = [
    ["HIGH_RISK", "High Risk", "high-risk"],
    ["High Risk", "High Risk", "high-risk"],
    ["UNVERIFIED", "Ask to Confirm", "unverified"],
    ["Could Not Confirm", "Ask to Confirm", "unverified"],
    ["NO_RED_FLAGS_FOUND", "Verified", "no-red-flags"],
    ["Evidence Found", "Verified", "no-red-flags"],
    ["No Red Flags Found (not a guarantee)", "Verified", "no-red-flags"],
    ["unknown legacy value", "Ask to Confirm", "unverified"]
  ];

  for (const [value, label, className] of expected) {
    const presentation = context.testApi.verdictPresentation(value);
    assert.equal(presentation.label, label);
    assert.equal(presentation.className, className);
    assert.equal(context.testApi.verdictName(value), label);
  }
});

test("Legacy saved reports receive normalized verdict badges", async () => {
  const { context, getElementById } = makeContext();
  const records = [
    { id: "legacy-verified", report: { verdict_level: "Evidence Found" }, created_at: "2026-12-19T00:00:00Z" },
    { id: "legacy-unverified", report: { verdict_level: "Could Not Confirm" }, created_at: "2026-12-19T00:00:00Z" },
    { id: "legacy-risk", report: { verdict_level: "HIGH RISK" }, created_at: "2026-12-19T00:00:00Z" }
  ];
  context.fetch = async () => ({
    ok: true,
    json: async () => ({ reports: records, stored: true })
  });
  const container = getElementById("historyList");
  await context.testApi.loadReportLists(false);
  const badges = container.children.map(card => card.children[1].children[0]);
  assert.deepEqual(
    badges.map(badge => [badge.textContent, badge.className]),
    [
      ["Verified", "badge no-red-flags"],
      ["Ask to Confirm", "badge unverified"],
      ["High Risk", "badge high-risk"]
    ]
  );
});

test("History and Saved views exclude job-post reports but retain offer reports", async () => {
  const { context, getElementById } = makeContext();
  const records = [
    {
      id: "job-kind",
      saved: true,
      kind: "job",
      report: { headline: "Job report tagged by kind" }
    },
    {
      id: "job-mode",
      saved: true,
      report: { mode: "job", headline: "Job report tagged by mode" }
    },
    {
      id: "job-type",
      saved: true,
      report: { type: "job_post", headline: "Job report tagged by type" }
    },
    {
      id: "job-beta",
      saved: true,
      report: {
        headline: "Job report synced from extension",
        relevance_summary: "Job Post [BETA] · Company: Confirmed"
      }
    },
    {
      id: "job-payload",
      saved: true,
      report: {
        headline: "Unconverted job report",
        fit_score: 84,
        verdict_label: "Worth Applying",
        signals: {}
      }
    },
    {
      id: "offer-saved",
      saved: true,
      report: {
        headline: "Offer report",
        verdict_level: "UNVERIFIED",
        relevance_score: 84,
        relevance_summary: "Matches the saved profile"
      }
    }
  ];
  context.fetch = async () => ({
    ok: true,
    json: async () => ({ reports: records, stored: true })
  });

  const savedList = getElementById("savedList");
  await context.testApi.loadReportLists(true);

  assert.equal(savedList.children.length, 1);
  assert.equal(savedList.children[0].children[0].textContent, "Offer report");

  const historyList = getElementById("historyList");
  await context.testApi.loadReportLists(false);
  assert.equal(historyList.children.length, 1);
  assert.equal(historyList.children[0].children[0].textContent, "Offer report");
});

test("History and Saved views show empty states when only job-post reports exist", async () => {
  const { context, getElementById } = makeContext();
  context.fetch = async () => ({
    ok: true,
    json: async () => ({
      reports: [{
        id: "job-saved",
        saved: true,
        report: { relevance_summary: "Job Post [BETA] · Company: Confirmed" }
      }],
      stored: true
    })
  });

  const savedList = getElementById("savedList");
  await context.testApi.loadReportLists(true);

  assert.equal(savedList.children.length, 1);
  assert.equal(savedList.children[0].textContent, "No saved offer reports yet.");

  const historyList = getElementById("historyList");
  await context.testApi.loadReportLists(false);
  assert.equal(historyList.children.length, 1);
  assert.equal(historyList.children[0].textContent, "Your checked offers will appear here.");
});

test("Extension verdict labels normalize current and legacy values", () => {
  const normalize = getFunctionSource(popupSource, "normalizeVerdictLevel");
  const details = getFunctionSource(popupSource, "verdictDetails");
  const context = {};
  vm.createContext(context);
  vm.runInContext(
    `${normalize}\n${details}\nglobalThis.verdictDetails = verdictDetails;`,
    context
  );
  const expected = [
    ["HIGH_RISK", "High Risk", "high-risk"],
    ["UNVERIFIED", "Ask to Confirm", "ask-to-confirm"],
    ["Could Not Confirm", "Ask to Confirm", "ask-to-confirm"],
    ["NO_RED_FLAGS_FOUND", "Verified", "verified"],
    ["Evidence Found", "Verified", "verified"],
    ["unknown legacy value", "Ask to Confirm", "ask-to-confirm"]
  ];

  for (const [value, label, className] of expected) {
    const presentation = context.verdictDetails(value);
    assert.equal(presentation.label, label);
    assert.equal(presentation.className, className);
  }
});

test("Read page scopes Gmail capture to the open message, not inbox chrome", () => {
  const sender = {
    innerText: "Campus Hiring",
    getAttribute: name => name === "email" ? "careers@example.test" : null,
    getClientRects: () => [1]
  };
  const senderRoot = {
    querySelectorAll: selector => selector === ".gD[email]" ? [sender] : []
  };
  const emailBody = {
    innerText: "Congratulations, your internship offer is attached. Stipend Rs 18,000.",
    textContent: "",
    getClientRects: () => [1],
    closest: () => senderRoot
  };
  const subject = {
    innerText: "Your Data Intern selection",
    textContent: "",
    getClientRects: () => [1]
  };
  const context = {
    document: {
      title: "Gmail",
      body: { innerText: "Inbox sidebar, chat, meet, and unrelated message previews." },
      querySelectorAll(selector) {
        if (selector === "h2.hP") return [subject];
        if (selector === ".a3s.aiL") return [emailBody];
        return [];
      }
    },
    window: {
      location: {
        hostname: "mail.google.com",
        href: "https://mail.google.com/mail/u/0/#inbox/thread-123"
      },
      getComputedStyle: () => ({ display: "block", visibility: "visible" })
    }
  };
  vm.createContext(context);
  vm.runInContext(
    `${getFunctionSource(popupSource, "extractVisiblePageText")}\nglobalThis.capture = extractVisiblePageText;`,
    context
  );
  const captured = context.capture(20000);

  assert.equal(captured.source, "gmail_open_email");
  assert.match(captured.text, /Subject: Your Data Intern selection/);
  assert.match(captured.text, /From: Campus Hiring <careers@example\.test>/);
  assert.match(captured.text, /internship offer is attached/);
  assert.doesNotMatch(captured.text, /Inbox sidebar|unrelated message previews/);
});

test("Gmail Read page prefers the relevant offer message over the latest reply", () => {
  const makeMessage = (bodyText, attachmentText = "") => {
    const attachment = { innerText: attachmentText, getClientRects: () => [1] };
    const root = {
      querySelectorAll(selector) {
        if (selector === ".gD[email]") return [];
        return attachmentText ? [attachment] : [];
      }
    };
    return {
      innerText: bodyText,
      textContent: "",
      getClientRects: () => [1],
      closest: () => root
    };
  };
  const offer = makeMessage(
    "---------- Forwarded message ---------\nCongratulations, you are selected for the Data Intern role. Stipend Rs 18,000.",
    "Data Intern Offer Letter.pdf"
  );
  const unrelatedReply = makeMessage("Thanks for your time. I will follow up soon.");
  const context = {
    document: {
      title: "Gmail",
      body: { innerText: "Inbox sidebar and unrelated message previews." },
      querySelectorAll(selector) {
        if (selector === "h2.hP") {
          return [{ innerText: "Data Intern selection", textContent: "", getClientRects: () => [1] }];
        }
        if (selector === ".a3s.aiL") return [offer, unrelatedReply];
        return [];
      }
    },
    window: {
      location: {
        hostname: "mail.google.com",
        href: "https://mail.google.com/mail/u/0/#inbox/thread-123"
      },
      getComputedStyle: () => ({ display: "block", visibility: "visible" })
    }
  };
  vm.createContext(context);
  vm.runInContext(
    `${getFunctionSource(popupSource, "extractVisiblePageText")}\nglobalThis.capture = extractVisiblePageText;`,
    context
  );
  const captured = context.capture(20000);

  assert.match(captured.text, /Forwarded message/);
  assert.match(captured.text, /selected for the Data Intern role/);
  assert.match(captured.text, /Attachments: Data Intern Offer Letter\.pdf/);
  assert.doesNotMatch(captured.text, /Thanks for your time/);
});

test("Clear resets the input, image and captured-page state", () => {
  const readPageButton = {
    classList: classList(),
    setAttribute(name, value) { this[name] = value; }
  };
  readPageButton.classList.add("is-captured");
  let aborted = false;
  const context = {
    offerText: { value: "Offer text" },
    offerFile: { value: "selected-image.png" },
    pageExtractionController: { abort() { aborted = true; } },
    inputActionVersion: 0,
    readPageButton,
    setSelectedImage(file) { context.selectedImage = file; },
    updateCharacterCount() { context.countUpdated = true; },
    clearResult() { context.resultCleared = true; },
    setStatus(message) { context.status = message; }
  };
  vm.createContext(context);
  vm.runInContext(
    `${getFunctionSource(popupSource, "resetInput")}\nglobalThis.reset = resetInput;`,
    context
  );
  context.reset();

  assert.equal(context.offerText.value, "");
  assert.equal(context.offerFile.value, "");
  assert.equal(context.selectedImage, null);
  assert.equal(context.pageExtractionController, null);
  assert.equal(aborted, true);
  assert.equal(readPageButton.classList.contains("is-captured"), false);
  assert.equal(context.countUpdated, true);
  assert.equal(context.resultCleared, true);
  assert.match(context.status, /Paste an offer/);
});

test("Read page retries transient server failures instead of treating them as non-offers", async () => {
  let requests = 0;
  const statuses = [];
  const context = {
    API_BASE: "https://offercheck.example",
    PAGE_EXTRACTION_TIMEOUT_MS: 55000,
    PAGE_EXTRACTION_ATTEMPTS: 2,
    pageExtractionController: null,
    inputActionVersion: 0,
    AbortController,
    TypeError,
    fetch: async () => {
      requests += 1;
      if (requests === 1) return { status: 503, ok: false };
      return {
        status: 200,
        ok: true,
        text: async () => JSON.stringify({
          is_offer: true,
          offer_text: "Data internship offer",
          source: "llm",
          reason: ""
        })
      };
    },
    setStatus: message => statuses.push(message),
    window: {
      setTimeout(callback, delay) {
        if (delay === 1200) callback();
        return delay;
      },
      clearTimeout() {}
    }
  };
  vm.createContext(context);
  vm.runInContext(
    `${getFunctionSource(popupSource, "readErrorBody")}\n${getFunctionSource(popupSource, "extractionRetryMessage")}\n${getFunctionSource(popupSource, "requestPageExtraction")}\nglobalThis.requestPageExtraction = requestPageExtraction;`,
    context
  );
  const result = await context.requestPageExtraction({ text: "page" }, 0);

  assert.equal(requests, 2);
  assert.equal(result.is_offer, true);
  assert.match(statuses[0], /retrying page extraction/);

  context.fetch = async () => ({ status: 503, ok: false });
  await assert.rejects(
    context.requestPageExtraction({ text: "page" }, 0),
    /not classified as a non-offer/
  );
});

test("Copy summary includes verdict, signals, and a valid source link", async () => {
  let copied = "";
  const context = {
    currentReport: {
      verdict_level: "UNVERIFIED",
      summary: "Confirm the internship details.",
      red_flags: ["Upfront payment requested"],
      claims: [{ status: "SUPPORTED", text: "Company has a public website" }],
      sources: [
        { url: "javascript:alert(1)" },
        { url: "https://example.test/company" }
      ]
    },
    copySummaryButton: { textContent: "Copy summary", disabled: false },
    copyStatus: { textContent: "", className: "" },
    URL,
    navigator: { clipboard: { writeText: async text => { copied = text; } } },
    window: { setTimeout() { return 1; } }
  };
  vm.createContext(context);
  vm.runInContext(
    `${getFunctionSource(popupSource, "normalizeVerdictLevel")}\n${getFunctionSource(popupSource, "verdictDetails")}\n${getFunctionSource(popupSource, "buildReportSummary")}\n${getFunctionSource(popupSource, "copyReportSummary")}\nglobalThis.copy = copyReportSummary;`,
    context
  );
  await context.copy();

  assert.match(copied, /Ask to Confirm/);
  assert.match(copied, /Upfront payment requested/);
  assert.match(copied, /SUPPORTED: Company has a public website/);
  assert.match(copied, /https:\/\/example\.test\/company/);
  assert.doesNotMatch(copied, /javascript:/);
  assert.equal(context.copyStatus.textContent, "Summary copied to clipboard.");
});

test("Saved jobs keep the complete job report payload and reopen inside the popup", async () => {
  const saved = [];
  const report = {
    report_id: "job-report-1",
    verdict_level: "WORTH_APPLYING",
    verdict_label: "Worth Applying",
    fit_score: 84,
    headline: "Strong skill match",
    summary: "A relevant role.",
    signals: { company_verified: "Confirmed", posting_freshness: "Active", fee_risk: "None found" },
    matched_skills: ["Python"],
    missing_skills: ["Tableau"],
    role: "Data Analyst",
    company: "Example Co",
    url: "https://jobs.example.test/role",
    created_at: "2026-12-20T00:00:00Z"
  };
  const context = {
    currentJobReport: report,
    saveJobButton: { disabled: false, textContent: "Save job" },
    jobSaveStatus: { className: "", textContent: "" },
    MAX_SAVED_JOBS: 20,
    readSavedJobs: async () => saved,
    writeSavedJobs: async jobs => { saved.splice(0, saved.length, ...jobs); },
    renderSavedJobs() {},
    getCurrentJobUrl: () => report.url,
    syncJobReportToAccount: async () => false,
    refreshJobSaveButton: async () => {},
    window: { setTimeout() { return 1; } },
    Date,
    Number
  };
  vm.createContext(context);
  vm.runInContext(
    `${getFunctionSource(popupSource, "saveJobReport")}\nglobalThis.save = saveJobReport;`,
    context
  );
  await context.save();

  const entry = saved[0];
  assert.equal(saved.length, 1);
  assert.equal(entry.title, "Data Analyst");
  assert.equal(entry.company, "Example Co");
  assert.equal(entry.verdict, "Worth Applying");
  assert.equal(entry.fit_score, 84);
  assert.equal(entry.url, "https://jobs.example.test/role");
  assert.ok(entry.saved_at);
  for (const field of [
    "verdict_level",
    "fit_score",
    "headline",
    "summary",
    "signals",
    "matched_skills",
    "missing_skills",
    "role",
    "company",
    "url"
  ]) {
    assert.deepEqual(entry.report[field], report[field]);
  }

  let selectedReport = null;
  const reopenContext = {
    savedJobsDrawer: { hidden: false },
    savedJobsToggle: { setAttribute(name, value) { this[name] = value; } },
    setMode: mode => { reopenContext.mode = mode; },
    jobInputView: { hidden: false },
    jobReportView: { hidden: true },
    renderJobReport: value => { selectedReport = value; }
  };
  vm.createContext(reopenContext);
  vm.runInContext(
    `${getFunctionSource(popupSource, "openSavedJob")}\nglobalThis.open = openSavedJob;`,
    reopenContext
  );
  reopenContext.open(entry);
  assert.equal(reopenContext.mode, "job");
  assert.equal(reopenContext.jobInputView.hidden, true);
  assert.equal(reopenContext.jobReportView.hidden, false);
  assert.equal(selectedReport.headline, report.headline);
  assert.equal(selectedReport.url, report.url);
});

test("Saved job history keeps only the newest 20 valid entries", () => {
  const context = { MAX_SAVED_JOBS: 20 };
  vm.createContext(context);
  vm.runInContext(
    `${getFunctionSource(popupSource, "normalizeSavedJobs")}\nglobalThis.normalize = normalizeSavedJobs;`,
    context
  );
  const entries = Array.from({ length: 22 }, (_, index) => ({
    id: `job-${index}`,
    report: { role: "Analyst" }
  }));
  const normalized = context.normalize([...entries, { id: "invalid" }]);

  assert.equal(normalized.length, 20);
  assert.equal(normalized[0].id, "job-0");
  assert.equal(normalized[19].id, "job-19");
});

test("Extension share and PDF actions create and use a public print link", async () => {
  const openedTabs = [];
  const fetchCalls = [];
  const context = {
    API_BASE: "https://offercheck.example",
    URL,
    fetch: async (url, options) => {
      fetchCalls.push({ url, options });
      return {
        ok: true,
        json: async () => ({
          share_url: "https://offercheck.example/share/abcdefghijklmnopqrstuvwxyz123456"
        })
      };
    },
    readErrorBody: () => "Share request failed.",
    chrome: { tabs: { create: async options => openedTabs.push(options) } }
  };
  vm.createContext(context);
  vm.runInContext(
    `${getFunctionSource(popupSource, "createPublicShareUrl")}\n${getFunctionSource(popupSource, "openPrintableReport")}\nglobalThis.openPdf = openPrintableReport;`,
    context
  );
  const button = { disabled: false, textContent: "Download PDF" };
  const status = { className: "", textContent: "" };
  await context.openPdf({ headline: "Job report" }, "job_post", button, status);

  assert.equal(fetchCalls[0].url, "https://offercheck.example/api/reports/share");
  assert.equal(fetchCalls[0].options.credentials, "include");
  assert.deepEqual(JSON.parse(fetchCalls[0].options.body), {
    kind: "job_post",
    report: { headline: "Job report" }
  });
  assert.equal(
    openedTabs[0].url,
    "https://offercheck.example/share/abcdefghijklmnopqrstuvwxyz123456?print=1"
  );
  assert.match(status.textContent, /opened in a new tab/);
});

test("Popup Save sends authenticated cookies and saves directly without opening a tab", async () => {
  const requests = [];
  const openedTabs = [];
  const context = {
    API_BASE: "https://offercheck.example",
    currentReport: { report_id: "popup-report", created_at: "2026-12-19T00:00:00Z" },
    saveReportButton: { disabled: false, textContent: "Save" },
    saveStatus: { textContent: "", className: "" },
    fetch: async (url, options) => {
      requests.push({ url, options });
      return {
        ok: true,
        status: 200,
        json: async () => requests.length === 1
          ? { authenticated: true }
          : { saved: true, stored: true }
      };
    },
    chrome: { tabs: { create: async options => openedTabs.push(options) } }
  };
  vm.createContext(context);
  vm.runInContext(
    `${getFunctionSource(popupSource, "setSaveStatus")}\n${getFunctionSource(popupSource, "saveReport")}\nglobalThis.save = saveReport;`,
    context
  );
  await context.save();

  assert.equal(requests.length, 2);
  assert.equal(requests[0].url, "https://offercheck.example/api/auth/me");
  assert.equal(requests[0].options.credentials, "include");
  assert.equal(requests[1].url, "https://offercheck.example/api/reports/popup-report/save");
  assert.equal(requests[1].options.credentials, "include");
  assert.equal(JSON.parse(requests[1].options.body).saved, true);
  assert.equal(context.saveReportButton.textContent, "Saved to OfferCheck");
  assert.equal(openedTabs.length, 0);
});

test("Save report is visible across all verdicts", () => {
  const { context, getElementById } = makeContext();
  for (const verdict of ["HIGH_RISK", "UNVERIFIED", "NO_RED_FLAGS_FOUND"]) {
    context.savedIds.clear();
    context.testApi.renderLiveReport({
      report_id: `report-${verdict}`,
      verdict_level: verdict,
      headline: verdict,
      summary: "Summary",
      claims: [],
      sources: [],
      cant_verify: [],
      do_this: [],
      ask_them: []
    }, false);
    const button = getElementById("toggleSaveCurrentReport");
    assert.equal(button.textContent, "Save report");
    assert.equal(button.classList.contains("hidden"), false);
  }
});

test("Unsave immediately removes a saved card and updates local state", async () => {
  const { context, getElementById } = makeContext();
  let removed = false;
  const savedList = getElementById("savedList");
  savedList.querySelector = () => null;
  context.savedTab.classList.add("active");
  context.localReports = [{
    id: "report-saved",
    saved: true,
    report: { sources: [{ id: "source-1" }] }
  }];
  const card = { remove: () => { removed = true; } };
  const button = { textContent: "Unsave", closest: () => card };

  let finishRequest;
  context.fetch = () => new Promise(resolve => { finishRequest = resolve; });
  const pendingSave = context.testApi.toggleReportSaved(context.localReports[0], button);

  assert.equal(removed, true);
  assert.equal(context.localReports[0].saved, false);
  assert.equal(button.textContent, "Save");
  assert.equal(savedList.children.length, 1);
  assert.equal(savedList.children[0].textContent, "No saved offer reports yet.");
  finishRequest({
    ok: true,
    status: 200,
    json: async () => ({ stored: true, saved: false })
  });
  await pendingSave;
});

test("SSE error and disconnect end Checking with a retryable message", () => {
  const { context, getElementById } = makeContext();
  class MockEventSource {
    static CLOSED = 2;
    constructor() {
      this.listeners = new Map();
      this.readyState = 1;
      this.closed = false;
      context.stream = this;
    }
    addEventListener(name, callback) { this.listeners.set(name, callback); }
    close() { this.closed = true; }
    dispatch(name, event = {}) { this.listeners.get(name)(event); }
  }
  context.EventSource = MockEventSource;
  context.window.EventSource = MockEventSource;
  context.testApi.connectLiveSteps("job-1");
  context.stream.readyState = MockEventSource.CLOSED;
  context.stream.dispatch("error");

  assert.equal(context.analysisRunning, false);
  assert.equal(context.stream.closed, true);
  assert.match(getElementById("errorNote").textContent, /try again/i);
  assert.equal(context.activeView, "home");
});

test("Malformed SSE payload ends Checking instead of leaving the UI stuck", () => {
  const { context, getElementById } = makeContext();
  class MockEventSource {
    static CLOSED = 2;
    constructor() {
      this.listeners = new Map();
      this.readyState = 1;
      this.closed = false;
      context.stream = this;
    }
    addEventListener(name, callback) { this.listeners.set(name, callback); }
    close() { this.closed = true; }
    dispatch(name, event = {}) { this.listeners.get(name)(event); }
  }
  context.EventSource = MockEventSource;
  context.window.EventSource = MockEventSource;
  context.testApi.connectLiveSteps("job-2");
  context.stream.dispatch("message", { data: "not-json" });

  assert.equal(context.analysisRunning, false);
  assert.equal(context.stream.closed, true);
  assert.match(getElementById("errorNote").textContent, /try again/i);
});

test("Non-offer SSE result shows an informational state without a report", () => {
  const { context, getElementById } = makeContext();
  class MockEventSource {
    static CLOSED = 2;
    constructor() {
      this.listeners = new Map();
      this.readyState = 1;
      this.closed = false;
      context.stream = this;
    }
    addEventListener(name, callback) { this.listeners.set(name, callback); }
    close() { this.closed = true; }
    dispatch(name, event = {}) { this.listeners.get(name)(event); }
  }
  context.EventSource = MockEventSource;
  context.window.EventSource = MockEventSource;
  context.testApi.connectLiveSteps("job-not-offer");
  context.stream.dispatch("message", {
    data: JSON.stringify({
      type: "not_offer",
      title: "Not an offer letter",
      message: "This doesn't look like a job, internship, or freelance offer."
    })
  });

  assert.equal(context.analysisRunning, false);
  assert.equal(context.stream.closed, true);
  assert.equal(context.activeView, "report");
  assert.equal(getElementById("notOfferView").classList.contains("hidden"), false);
  assert.equal(context.resultView.classList.contains("hidden"), true);
  assert.equal(getElementById("reportHeading").textContent, "Not an offer letter");
  assert.equal(getElementById("notOfferTitle").textContent, "Not an offer letter");
  assert.equal(getElementById("toggleSaveCurrentReport").classList.contains("hidden"), true);
});

test("Extension handoff imports a pending report and saves it after sign-in", async () => {
  const { context, localStorageValues } = makeContext();
  context.loadReportLists = async () => {};
  const pendingReport = {
    id: "extension-report-1",
    report: {
      report_id: "extension-report-1",
      verdict_level: "UNVERIFIED",
      headline: "Internship offer",
      sources: []
    },
    saved: true,
    created_at: "2026-12-19T00:00:00.000Z",
    timestamp: "2026-12-19T00:00:01.000Z"
  };
  const extensionMessages = [];
  context.window.location.hash = "#offercheck-import";
  context.window.chrome = {
    runtime: {
      sendMessage(extensionId, message, callback) {
        extensionMessages.push({ extensionId, message });
        callback(message.type === "offercheck.getPendingReport"
          ? { pendingReport }
          : { cleared: true });
      }
    }
  };
  const savedRequests = [];
  context.fetch = async (url, options) => {
    savedRequests.push({ url, options });
    return {
      ok: true,
      status: 200,
      json: async () => ({ saved: true, stored: true })
    };
  };

  assert.equal(await context.testApi.importExtensionReportHandoff(), true);
  assert.equal(context.window.location.hash, "");
  assert.equal(context.testApi.readPendingExtensionReport().id, pendingReport.id);

  await context.testApi.savePendingExtensionReportIfAuthenticated();
  await context.testApi.savePendingExtensionReportIfAuthenticated();

  assert.equal(savedRequests.length, 1);
  const savedRequest = savedRequests[0];
  assert.equal(savedRequest.url, "/api/reports/extension-report-1/save");
  assert.equal(savedRequest.options.method, "POST");
  assert.equal(savedRequest.options.credentials, "include");
  assert.equal(JSON.parse(savedRequest.options.body).saved, true);
  assert.equal(context.localReports[0].id, pendingReport.id);
  assert.equal(context.localReports[0].saved, true);
  assert.equal(context.testApi.readPendingExtensionReport(), null);
  assert.deepEqual(
    extensionMessages.map(item => item.message.type),
    ["offercheck.getPendingReport", "offercheck.clearPendingReport"]
  );
  assert.equal(localStorageValues.has("offercheck-extension-pending-report-v1"), false);
});
