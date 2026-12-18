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
  assert.equal(savedList.children[0].textContent, "No saved reports yet.");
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
  let savedRequest;
  context.fetch = async (url, options) => {
    savedRequest = { url, options };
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

  assert.equal(savedRequest.url, "/api/reports/extension-report-1/save");
  assert.equal(savedRequest.options.method, "POST");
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
