const statusMessage = document.getElementById("shareStatus");
const sharedReport = document.getElementById("sharedReport");
const sourceLinks = new Map();

function appendList(container, values) {
  container.replaceChildren();
  for (const value of values) {
    const item = document.createElement("li");
    item.textContent = value;
    container.append(item);
  }
}

function appendSourceLink(container, source) {
  const link = document.createElement("a");
  link.className = "share-source-link";
  link.href = source.url;
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  link.textContent = source.title || source.domain || source.url;
  container.append(link);
}

function renderSources(sources) {
  const section = document.getElementById("shareSourcesSection");
  const list = document.getElementById("shareSources");
  list.replaceChildren();
  for (const source of sources) {
    const item = document.createElement("li");
    appendSourceLink(item, source);
    if (source.domain) item.append(document.createTextNode(` · ${source.domain}`));
    list.append(item);
  }
  section.hidden = sources.length === 0;
}

function renderClaims(claims, sources) {
  const section = document.getElementById("shareClaimsSection");
  const container = document.getElementById("shareClaims");
  container.replaceChildren();
  for (const claim of claims) {
    const card = document.createElement("article");
    card.className = "share-claim";
    const heading = document.createElement("div");
    heading.className = "share-claim-head";
    const title = document.createElement("strong");
    title.textContent = claim.text || "Evidence check";
    const state = document.createElement("span");
    state.className = "share-claim-status";
    state.textContent = claim.status || "UNVERIFIED";
    heading.append(title, state);
    card.append(heading);

    if (claim.reason) {
      const reason = document.createElement("p");
      reason.textContent = claim.reason;
      card.append(reason);
    }

    const citations = document.createElement("p");
    for (const sourceId of claim.evidence_ids || []) {
      const source = sourceLinks.get(sourceId);
      if (source) {
        if (citations.childNodes.length) citations.append(document.createTextNode(" · "));
        appendSourceLink(citations, source);
      }
    }
    if (citations.childNodes.length) card.append(citations);
    container.append(card);
  }
  section.hidden = claims.length === 0;
}

function renderShare(snapshot) {
  const report = snapshot.report || {};
  const sources = Array.isArray(report.sources) ? report.sources : [];
  sourceLinks.clear();
  for (const source of sources) {
    if (source && typeof source.id === "string") sourceLinks.set(source.id, source);
  }

  const isJobPost = snapshot.kind === "job_post";
  const verdict = report.verdict_label || ({
    HIGH_RISK: "High Risk",
    NO_RED_FLAGS_FOUND: "No red flags found",
    UNVERIFIED: "Ask to Confirm",
    WORTH_APPLYING: "Worth Applying",
    CHECK_CAREFULLY: "Check Carefully"
  })[report.verdict_level] || "Ask to Confirm";
  const verdictBadge = document.getElementById("shareVerdict");
  verdictBadge.textContent = verdict;
  verdictBadge.className = "share-verdict";
  if (report.verdict_level === "HIGH_RISK" || report.verdict_level === "CHECK_CAREFULLY") {
    verdictBadge.classList.add("is-risk");
  } else if (report.verdict_level === "NO_RED_FLAGS_FOUND" || report.verdict_level === "WORTH_APPLYING") {
    verdictBadge.classList.add("is-good");
  }

  const score = isJobPost ? report.fit_score : report.relevance_score;
  const fitScore = document.getElementById("shareFitScore");
  fitScore.hidden = !Number.isInteger(score);
  fitScore.textContent = Number.isInteger(score)
    ? `${isJobPost ? "Fit" : "Profile fit"}: ${score}/100`
    : "";
  document.getElementById("shareContext").textContent = [
    isJobPost ? "Job post report" : "Offer report",
    report.role,
    report.company
  ].filter(Boolean).join(" · ");
  document.getElementById("shareHeadline").textContent = report.headline || "OfferCheck report";
  document.getElementById("shareSummary").textContent = report.summary || "No summary was provided.";

  const signalItems = [];
  if (isJobPost) {
    for (const [label, value] of Object.entries(report.signals || {})) {
      if (value) signalItems.push(`${label.replaceAll("_", " ")}: ${value}`);
    }
    if (report.matched_skills?.length) signalItems.push(`Matched skills: ${report.matched_skills.join(", ")}`);
    if (report.missing_skills?.length) signalItems.push(`Missing skills: ${report.missing_skills.join(", ")}`);
  } else {
    signalItems.push(...(report.red_flags || []));
  }
  const signalsSection = document.getElementById("shareSignalsSection");
  appendList(document.getElementById("shareSignals"), signalItems);
  signalsSection.hidden = signalItems.length === 0;

  renderClaims(Array.isArray(report.claims) ? report.claims : [], sources);
  const advice = [...(report.do_this || []), ...(report.cant_verify || []).map(item => `Could not confirm: ${item}`)];
  const adviceSection = document.getElementById("shareAdviceSection");
  appendList(document.getElementById("shareAdvice"), advice);
  adviceSection.hidden = advice.length === 0;
  renderSources(sources);

  document.title = `${report.headline || "OfferCheck report"} · OfferCheck`;
  statusMessage.hidden = true;
  sharedReport.hidden = false;
}

async function loadSharedReport() {
  const match = window.location.pathname.match(/^\/share\/([A-Za-z0-9_-]{20,128})\/?$/);
  if (!match) throw new Error("This share link is invalid.");
  const response = await fetch(`/api/share/${encodeURIComponent(match[1])}`, {
    headers: { Accept: "application/json" },
    credentials: "omit"
  });
  if (!response.ok) {
    if (response.status === 404) throw new Error("This shared report was not found.");
    throw new Error(`Could not load this shared report (HTTP ${response.status}).`);
  }
  renderShare(await response.json());
}

document.getElementById("downloadSharedPdf").addEventListener("click", () => window.print());

loadSharedReport().then(() => {
  if (new URLSearchParams(window.location.search).get("print") === "1") {
    const printAfterFonts = document.fonts?.ready || Promise.resolve();
    printAfterFonts.then(() => window.setTimeout(() => window.print(), 250));
  }
}).catch(error => {
  statusMessage.textContent = error instanceof Error ? error.message : "Could not load this shared report.";
});
