const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const root = path.resolve(__dirname, "..", "..");
const appSource = fs.readFileSync(path.join(root, "frontend", "app.js"), "utf8");

function getFunctionSource(name) {
  const start = appSource.indexOf(`function ${name}(`);
  const asyncStart = appSource.indexOf(`async function ${name}(`);
  const functionStart = start < 0 || (asyncStart >= 0 && asyncStart < start)
    ? asyncStart
    : start;
  assert.notEqual(functionStart, -1, `${name} exists in app.js`);
  const nextFunction = appSource.slice(functionStart).search(/\n(?:async )?function /);
  const end = nextFunction < 0
    ? appSource.length
    : functionStart + nextFunction + 1;
  return appSource.slice(functionStart, end);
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
    append(child) { this.children.push(child); },
    appendChild(child) { this.children.push(child); },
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
    "connectLiveSteps",
    "renderLiveReport",
    "toggleReportSaved",
    "sendOfferCheckExtensionMessage",
    "importExtensionReportHandoff",
    "readPendingExtensionReport",
    "savePendingExtensionReportIfAuthenticated"
  ].map(getFunctionSource);
  vm.runInContext(
    `${sources.join("\n")}\nglobalThis.testApi = { connectLiveSteps, renderLiveReport, toggleReportSaved, importExtensionReportHandoff, readPendingExtensionReport, savePendingExtensionReportIfAuthenticated };`,
    context
  );
  return { context, elements, getElementById, localStorageValues };
}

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

test("Extension handoff imports a pending report and saves it after sign-in", async () => {
  const { context, localStorageValues } = makeContext();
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
